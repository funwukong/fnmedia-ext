"""二级库卡分类：子类来自已加载分类表，零额外联网、零落盘。

需求：一级库卡（🎞海量电影）只放最新最热，点进二级分类卡（动作片 /
爱情片 / 国产剧…）看细分类。实现不新建库、不新增探测请求：子类由
``catalog.subgenres`` 从 ``_classes`` 里同一大类的叶子归并而来，再用
``大类 + SUBCAT_SEP + 子类名`` 这个虚拟分类键复用既有分页/去重/缓存链；
界面上复用既有「Directory 卡 + 专用 guid 前缀 + parent_guid 回 item/list」
的线路文件夹机制（见 _LINE_FOLDER_PREFIX）。

本文件锁定：
  - 子类归并/过滤/排序（含 scope 单源）；
  - 子类路由只取同名叶子，页数未知时按 MAX_PAGES 兜底、首翻后收紧；
  - ``_load_page`` 只请求匹配叶子，并把真实页数回填 ``_subcat_pc``；
  - 文件夹 guid 往返与一级库首页注入（开关可关）。
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "proxy"))

import app as appmod
import catalog as catalog_mod
import store as storemod


CLASSES = {
    "s1": [
        {"type_id": 1, "type_name": "动作片", "type_pid": 6, "cat": "movie"},
        {"type_id": 2, "type_name": "爱情片", "type_pid": 6, "cat": "movie"},
        {"type_id": 3, "type_name": "电影", "type_pid": 6, "cat": "movie"},
        {"type_id": 4, "type_name": "国产剧", "type_pid": 13, "cat": "tv"},
    ],
    "s2": [
        {"type_id": 11, "type_name": "动作片", "type_pid": 6, "cat": "movie"},
        {"type_id": 12, "type_name": "动作片 高清", "type_pid": 6, "cat": "movie"},
        {"type_id": 13, "type_name": "美剧", "type_pid": 13, "cat": "tv"},
    ],
}

ROUTES = {
    catalog_mod.AGG_SCOPE: {
        "movie": [
            {"source_id": "s2", "type_id": 11, "type_name": "动作片",
             "pagecount": 50},
            {"source_id": "s1", "type_id": 2, "type_name": "爱情片",
             "pagecount": 40},
        ],
    },
}


def _new_catalog() -> catalog_mod.Catalog:
    cat = catalog_mod.Catalog()
    cat._classes = {sid: [dict(cl) for cl in cls] for sid, cls in CLASSES.items()}
    for scope, cats in ROUTES.items():
        for name, routes in cats.items():
            cat._routes[cat._scope_key(scope, name)] = [dict(r) for r in routes]
    return cat


def _vcat(cat: str, genre: str) -> str:
    return f"{cat}{catalog_mod.SUBCAT_SEP}{genre}"


# ---------------------------------------------------------------- 归一/归并

def test_genre_key_strips_decoration_and_quality():
    # 「XX片」并入「XX」：动作/动作片不再各出一张卡（v1.2.14 起）。
    assert catalog_mod._genre_key("动作片 高清") == "动作"
    assert catalog_mod._genre_key("动作") == "动作"
    assert catalog_mod._genre_key("🎞海量电影") == "海量电影"
    assert catalog_mod._genre_key(" 国产剧 ") == "国产剧"
    assert catalog_mod._genre_key("") == ""


def test_genre_key_merges_synonyms_without_mangling_docs():
    # 跨源同义归一：美剧/美国剧、港剧/香港剧 合成一张卡。
    assert catalog_mod._genre_key("美剧") == catalog_mod._genre_key("美国剧")
    assert catalog_mod._genre_key("港剧") == catalog_mod._genre_key("香港剧")
    assert catalog_mod._genre_key("记录片") == catalog_mod._genre_key("纪录片")
    # 去“片”不能造出残缺词：纪录片/故事片保持原样。
    assert catalog_mod._genre_key("纪录片") == "纪录片"
    assert catalog_mod._genre_key("故事片") == "故事片"


def test_split_subcat_roundtrip():
    assert catalog_mod._split_subcat(_vcat("movie", "动作片")) == \
        ("movie", "动作片")
    assert catalog_mod._split_subcat("movie") == ("movie", "")


def test_subgenres_merge_leaves_and_skip_generic_names():
    cat = _new_catalog()
    # “电影”是大类泛称，不能当二级卡；动作片跨两源合并成一个
    assert cat.subgenres("movie") == ["动作片", "爱情片"]
    assert cat.subgenres("tv") == ["国产剧", "美剧"]
    assert cat.subgenres("anime") == []


def test_subgenres_merges_cross_source_synonyms():
    """跨源同义归一（吸收上游 fine_key）：同一子类不同叫法只出一张卡。"""
    cat = catalog_mod.Catalog()
    cat._classes = {
        "a": [{"type_id": 1, "type_name": "动作", "type_pid": 6, "cat": "movie"},
              {"type_id": 2, "type_name": "美剧", "type_pid": 13, "cat": "tv"}],
        "b": [{"type_id": 3, "type_name": "动作片", "type_pid": 6, "cat": "movie"},
              {"type_id": 4, "type_name": "美国剧", "type_pid": 13, "cat": "tv"},
              {"type_id": 5, "type_name": "电影片", "type_pid": 6, "cat": "movie"}],
    }
    assert cat.subgenres("movie") == ["动作"]
    assert cat.subgenres("tv") == ["美剧"]
    # 归并后路由仍能同时抓到两个源的叶子
    routes = cat._subcat_routes(catalog_mod.AGG_SCOPE, "movie", "动作")
    assert sorted(r["type_id"] for r in routes) == [1, 3]
    routes = cat._subcat_routes(catalog_mod.AGG_SCOPE, "tv", "美剧")
    assert sorted(r["type_id"] for r in routes) == [2, 4]


def test_subgenres_respect_single_source_scope():
    cat = _new_catalog()
    assert cat.subgenres("movie", scope="s1") == ["动作片", "爱情片"]
    assert cat.subgenres("movie", scope="s2") == ["动作片"]


def test_subgenres_limit():
    cat = _new_catalog()
    assert cat.subgenres("movie", limit=1) == ["动作片"]


# ---------------------------------------------------------------- 路由/可用性

def test_subcat_routes_one_leaf_per_source_sorted_by_pagecount():
    cat = _new_catalog()
    routes = cat._subcat_routes(catalog_mod.AGG_SCOPE, "movie", "动作片")
    # 每源只取同名叶子（s2 的“动作片 高清”与“动作片”归一后只留一条）
    assert [(r["source_id"], r["type_id"]) for r in routes] == \
        [("s2", 11), ("s1", 1)]
    # 探测到的页数优先，未探测的按 0 排后
    assert [r["pagecount"] for r in routes] == [50, 0]


def test_subcat_routes_single_source_scope():
    cat = _new_catalog()
    routes = cat._subcat_routes("s1", "movie", "动作片")
    assert [(r["source_id"], r["type_id"]) for r in routes] == [("s1", 1)]
    assert cat._subcat_routes("s1", "movie", "恐怖片") == []


def test_available_pagecount_total_for_genre():
    cat = _new_catalog()
    vcat = _vcat("movie", "动作片")
    assert cat.available(vcat) is True
    assert cat.available(_vcat("movie", "恐怖片")) is False
    # 还没翻过：页数按 MAX_PAGES 给上界（前端可滚动，首翻后收紧）
    assert cat.pagecount(vcat) == catalog_mod.MAX_PAGES
    assert cat.total(vcat) == catalog_mod.MAX_PAGES * catalog_mod.PAGE_SIZE
    cat._subcat_pc[(catalog_mod.AGG_SCOPE, "movie", "动作")] = 30
    assert cat.pagecount(vcat) == 30
    assert cat.total(vcat) == 30 * catalog_mod.PAGE_SIZE
    # 回填值仍受 MAX_PAGES 约束
    cat._subcat_pc[(catalog_mod.AGG_SCOPE, "movie", "动作")] = 9999
    assert cat.pagecount(vcat) == catalog_mod.MAX_PAGES


def test_plain_category_untouched():
    cat = _new_catalog()
    # 普通分类仍只看 _routes，不被二级键污染：没有路由的分类照旧不可用
    assert cat.available("anime") is False
    assert cat.pagecount("anime") == 0
    assert cat.available("movie") is True
    assert cat.pagecount("movie") == 50


# ---------------------------------------------------------------- 翻页

def _client_cm(*args, **kwargs):
    class _CM:
        async def __aenter__(self):
            return None

        async def __aexit__(self, *exc):
            return False
    return _CM()


def test_load_page_genre_hits_only_matching_leaf_and_backfills_pagecount():
    cat = _new_catalog()
    calls, seen = [], []

    async def fake_fetch(client, source, type_id, page, timeout=None):
        calls.append((source["id"], str(type_id), page))
        return ([{"vod_id": f"{source['id']}-{type_id}"}], 30)

    def fake_briefs(vods, source, route, scope, base_cat):
        seen.append((scope, base_cat, route["type_id"]))
        return [{"guid": "g1", "title": "片", "catalog_cat": base_cat}]

    with patch.object(catalog_mod, "_fetch_category_page", fake_fetch), \
            patch.object(cat, "_source_by_id", lambda sid: {"id": sid}), \
            patch.object(cat, "_briefs_from_vods", fake_briefs), \
            patch.object(catalog_mod.netutil, "async_client", _client_cm), \
            patch.object(storemod, "store",
                         SimpleNamespace(remember_merged=lambda bs: bs)):
        briefs = asyncio.run(
            cat._load_page(catalog_mod.AGG_SCOPE, _vcat("movie", "动作片"), 1))

    # 只请求“动作片”叶子（s2:11 页数最多排最前），绝不请求“爱情片”s1:2
    assert calls[0] == ("s2", "11", 1)
    assert all(t != "2" for _sid, t, _page in calls)
    # 分类语义仍用大类 movie，子类名不落到 catalog_cat
    assert seen == [(catalog_mod.AGG_SCOPE, "movie", 11)]
    assert briefs and briefs[0]["catalog_cat"] == "movie"
    # 首翻回填真实页数，total() 立刻收紧
    assert cat._subcat_pc[(catalog_mod.AGG_SCOPE, "movie", "动作")] == 30


# ---------------------------------------------------------------- 文件夹 guid

def test_cat_folder_guid_roundtrip():
    guid = appmod._cat_folder_guid("movie", "动作片")
    assert guid.startswith(appmod._CAT_FOLDER_PREFIX)
    assert appmod._parse_cat_folder_guid(guid) == ("movie", "动作片")
    assert appmod._parse_cat_folder_guid(
        appmod._cat_folder_guid("tv", "美剧")) == ("tv", "美剧")
    # 其它前缀/坏值不认领，避免误抢线路文件夹
    assert appmod._parse_cat_folder_guid("fnmedia-line-folder:abc") is None
    assert appmod._parse_cat_folder_guid("garbage") is None
    assert appmod._parse_cat_folder_guid("") is None
    assert appmod._parse_cat_folder_guid(None) is None


# ---------------------------------------------------------------- 一级库首页注入

def _fake_catalog(genres, posters=None, dense=None):
    return SimpleNamespace(
        subgenres=lambda cat: list(genres),
        cached_page_posters=lambda vcat, n=8: list(posters or []),
        cached_dense=lambda cat, n=40: list(dense or []),
        available=lambda cat, scope=catalog_mod.AGG_SCOPE: True,
        get_window=_empty_window,
        total=lambda cat, scope=catalog_mod.AGG_SCOPE: 0,
        routes_stale=lambda: False,
        _refreshing=False,
    )


async def _empty_window(cat, offset, limit, scope=catalog_mod.AGG_SCOPE):
    return []


def test_catalog_subcat_cards_switch_off():
    with patch.object(appmod, "config",
                      SimpleNamespace(read=lambda key, default=None: False)):
        assert appmod._catalog_subcat_cards("movie") == []


def test_catalog_subcat_cards_builds_directory_rows():
    fake = _fake_catalog(["动作片", "爱情片"],
                         dense=[{"type_name": "动作片",
                                 "poster": "http://img/1.jpg"}])
    with patch.object(appmod, "config",
                      SimpleNamespace(read=lambda key, default=None: True)), \
            patch.object(appmod, "catalog", fake):
        rows = appmod._catalog_subcat_cards("movie")
    assert [r["title"] for r in rows] == ["动作片", "爱情片"]
    assert all(r["type"] == "Directory" for r in rows)
    assert appmod._parse_cat_folder_guid(rows[0]["guid"]) == \
        ("movie", "动作片")
    assert rows[0]["ancestor_guid"] == appmod.CATALOG_LIB_GUIDS["movie"]
    # 子类还没自己的缓存时，从父库 dense 里挑同名类型的海报（过海报代理）
    assert rows[0]["posters"] == [appmod.inj._poster("http://img/1.jpg")]
    assert rows[1]["posters"] == []


def test_catalog_subcat_cards_empty_when_no_genres():
    with patch.object(appmod, "config",
                      SimpleNamespace(read=lambda key, default=None: True)), \
            patch.object(appmod, "catalog", _fake_catalog([])):
        assert appmod._catalog_subcat_cards("movie") == []


# ---------------------------------------------------------------- item/list 接线

def test_item_list_cat_folder_returns_subcat_wall():
    async def run():
        fake = _fake_catalog(["动作片"])
        guid = appmod._cat_folder_guid("movie", "动作片")
        transport = httpx.ASGITransport(app=appmod.app)
        with patch.object(appmod, "config",
                          SimpleNamespace(read=lambda key, default=None: True)), \
                patch.object(appmod, "catalog", fake), \
                patch.object(appmod, "fnusersmod") as fnusers, \
                patch.object(appmod, "_viewer_can_open_lib",
                             lambda request, lib_guid: True):
            fnusers.resolve.return_value = {"known": False}
            async with httpx.AsyncClient(transport=transport,
                                         base_url="http://fnmedia.test") as client:
                r = await client.post("/v/api/v1/item/list",
                                      json={"parent_guid": guid, "page": 1})
        return r
    r = asyncio.run(run())
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["dir"] == appmod._cat_folder_guid("movie", "动作片")
    assert data["mdb_name"] == f"{appmod.catalogmod.catalog_title('movie')} · 动作片"
    assert data["total"] == 0
    assert data["list"] == []


def _fake_config():
    """item/list 全链路要用的 config 面：read/all_sources/enabled_sources/get。"""
    return SimpleNamespace(
        read=lambda key, default=None: default if default is not None else True,
        all_sources=lambda: [], enabled_sources=lambda: [], get=lambda: {})


def test_item_list_catalog_first_page_prepends_subcat_cards():
    async def run():
        fake = _fake_catalog(["动作片", "爱情片"])
        transport = httpx.ASGITransport(app=appmod.app)
        with patch.object(appmod, "config", _fake_config()), \
                patch.object(appmod, "catalog", fake), \
                patch.object(appmod, "fnusersmod") as fnusers, \
                patch.object(appmod, "_viewer_can_open_lib",
                             lambda request, lib_guid: True):
            fnusers.resolve.return_value = {"known": False}
            async with httpx.AsyncClient(transport=transport,
                                         base_url="http://fnmedia.test") as client:
                r = await client.post("/v/api/v1/item/list", json={
                    "ancestor_guid": appmod.CATALOG_LIB_GUIDS["movie"],
                    "page": 1})
        return r
    r = asyncio.run(run())
    assert r.status_code == 200
    rows = r.json()["data"]["list"]
    assert [row["title"] for row in rows] == ["动作片", "爱情片"]
    assert all(row["type"] == "Directory" for row in rows)


def test_catalog_folder_card_matches_proven_directory_shape():
    """真机 1.2.13 回归：分类卡字段与线路文件夹卡不一致会让整页「网络异常」。

    与 ``_vod_directory_card`` 对齐的四项：ancestor_category=Mix、季集计数全 0、
    can_play=0/play_item_guid 空、video_guid 齐全（非严格端 normalize_card 不补）。
    """
    row = appmod._catalog_folder_row("movie", "动作片", ["/online/a.jpg"])
    assert row["type"] == "Directory"
    assert row["ancestor_category"] == "Mix"
    assert row["ancestor_guid"] == appmod.CATALOG_LIB_GUIDS["movie"]
    assert row["can_play"] == 0
    assert row["play_item_guid"] == "" and row["play_error"] == ""
    for key in ("season_number", "episode_number", "number_of_seasons",
                "number_of_episodes", "local_number_of_seasons",
                "local_number_of_episodes"):
        assert row[key] == 0, key
    assert row["video_guid"]
    # 网页版不 normalize：缺 path/runtime 会整页「网络异常」（1.2.16）
    assert row["path"] == ""
    assert row["runtime"] == 0
    assert row["guid"] == appmod._cat_folder_guid("movie", "动作片")


def test_catalog_subcat_cards_never_break_item_list():
    """分类表读取抛错时整页照常出片，只是没有分类卡（1.2.13 真机回归防线）。"""
    broken = _fake_catalog(["动作片"])

    def boom(*a, **kw):
        raise RuntimeError("classes boom")

    broken.subgenres = boom
    with patch.object(appmod, "config", _fake_config()), \
            patch.object(appmod, "catalog", broken):
        assert appmod._catalog_subcat_cards("movie") == []
