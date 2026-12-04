"""AI 成人短剧独立库（ai_adult）回归：分类归属、标题、福利开关门控。"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "proxy"))

import catalog
import libfilter


def _welfare(monkeypatch, on: bool):
    monkeypatch.setattr(catalog, "_welfare_on", lambda: on)


def test_guid_and_title_are_stable():
    guid = catalog.CATALOG_GUIDS["ai_adult"]
    # 必须与官方 1.2.19+ 一致，否则升级后旧库卡 guid 漂移变成孤儿卡。
    assert guid == "87fb57b7264f44867010a19fac71d9e4"
    assert catalog.catalog_title("ai_adult") == "🤖AI成人短剧"
    assert catalog.catalog_mdb("ai_adult") == "Mix"
    # 与其它虚拟库 guid 不冲突
    assert len(set(catalog.CATALOG_GUIDS.values())) == len(catalog.CATALOG_GUIDS)


def test_ai_adult_is_welfare_only(monkeypatch):
    _welfare(monkeypatch, False)
    cats = [c for c, _, _ in catalog.visible_categories()]
    assert "ai_adult" not in cats
    _welfare(monkeypatch, True)
    cats = [c for c, _, _ in catalog.visible_categories()]
    assert "ai_adult" in cats
    # 不属于跨源聚合的常规四库
    assert "ai_adult" not in catalog.CATS


def test_ai_adult_names_merged(monkeypatch):
    for name in ("AI成人短剧", "AI成人漫剧", "AI擦边短剧", "AI伦理短剧",
                 "成人短剧", "成人漫剧", "成人微短剧",
                 "ai成人短剧", "Ai成人", "AI 成人", "ai 短剧"):
        _welfare(monkeypatch, True)
        assert catalog.classify_source_class(name, True) == "ai_adult", name
        _welfare(monkeypatch, False)
        assert catalog.classify_source_class(name, True) is None, name


def test_plain_ai_comic_unchanged(monkeypatch):
    _welfare(monkeypatch, False)
    assert catalog.classify("AI漫剧") == "ai_comic"
    assert catalog.classify("AI动漫") == "ai_comic"
    assert catalog.classify_source_class("AI漫剧", True) == "ai_comic"
    _welfare(monkeypatch, True)
    assert catalog.classify_source_class("AI漫剧", True) == "ai_comic"


def test_welfare_adult_shortdrama_not_leaking_into_short_library(monkeypatch):
    _welfare(monkeypatch, False)
    assert catalog.classify("成人短剧") is None
    # 纯「短剧」「擦边短剧」行为不变
    assert catalog.classify("短剧") == "shortdrama"
    assert catalog.classify("擦边短剧") == "shortdrama"


def test_parent_category_inheritance(monkeypatch):
    """父类 AI成人短剧 / 伦理片 下的中性子类必须继承父类分类。"""
    _welfare(monkeypatch, True)
    parents = {"100": "ai_adult", "200": "adult", "300": "shortdrama"}
    # 中性子类名自身判不出分类 → 继承福利父类
    for child in ("都市", "逆袭", "精选", "完结"):
        assert catalog.resolve_leaf_cat(child, "100", parents, True) == "ai_adult"
        assert catalog.resolve_leaf_cat(child, "200", parents, True) == "adult"
        # 短剧父类继承沿用旧口径（源未勾选福利时才不会被 adult 兜底吸走）
        assert catalog.resolve_leaf_cat(child, "300", parents, False) == "shortdrama"
    # 已命中更具体分类的子类不被父类覆盖
    assert catalog.resolve_leaf_cat("日韩成人", "100", parents, True) == "jp_adult"
    assert catalog.resolve_leaf_cat("国产系列", "100", parents, True) == "domestic"
    # 福利关闭时父类不产生福利分类，中性子类仍为空
    _welfare(monkeypatch, False)
    assert catalog.resolve_leaf_cat("都市", "100", parents, True) is None


def test_zero_pagecount_route_still_counts_as_unknown_pages():
    """源返回 list 但缺 pagecount 时，不能把库判成 0 条（建库中卡死）。"""
    cat = catalog.Catalog()
    key = cat._scope_key(catalog.AGG_SCOPE, "ai_adult")
    cat._routes[key] = [{"source_id": "s1", "type_id": 1,
                         "type_name": "AI成人短剧", "pagecount": 0}]
    assert cat.available("ai_adult")
    assert cat.pagecount("ai_adult") == catalog.MAX_PAGES
    assert cat.total("ai_adult") == catalog.MAX_PAGES * catalog.PAGE_SIZE


def test_refresh_routes_builds_ai_adult_from_parent_category(monkeypatch, tmp_path):
    """父类 AI成人短剧 + 中性子类（都市/逆袭）必须建出 ai_adult 路由。"""
    monkeypatch.setattr(catalog, "_welfare_on", lambda: True)
    monkeypatch.setattr(catalog, "ROUTE_STATE", tmp_path / "catalog_routes.json")

    async def fake_class_list(client, source):
        return [
            {"type_id": 100, "type_pid": 0, "type_name": "AI成人短剧"},
            {"type_id": 101, "type_pid": 100, "type_name": "都市"},
            {"type_id": 102, "type_pid": 100, "type_name": "逆袭"},
        ]

    async def fake_page(client, source, type_id, page, timeout=0):
        return ([{"vod_id": 1, "vod_name": "测试片", "vod_pic": "",
                  "vod_remarks": ""}], 0)

    monkeypatch.setattr(catalog, "_fetch_class_list", fake_class_list)
    monkeypatch.setattr(catalog, "_fetch_category_page", fake_page)

    sources = [{"id": "s1", "name": "测试源", "enabled": True,
                "api": "http://example.invalid/api.php/provide/vod/at/json"}]
    cat = catalog.Catalog()
    monkeypatch.setattr(cat, "_source_by_id", lambda sid: sources[0])
    asyncio.run(cat.refresh_routes(sources, force=True))

    assert cat.available("ai_adult")
    assert cat.total("ai_adult") == catalog.MAX_PAGES * catalog.PAGE_SIZE
    leaves = [cl for cl in cat._classes["s1"] if cl["cat"] == "ai_adult"]
    assert {cl["type_name"] for cl in leaves} == {"都市", "逆袭"}


def test_banned_categories_not_resurrected_by_parent(monkeypatch):
    """父类继承不得复活黑名单/红线类目（乱伦/SM/男同…）。"""
    _welfare(monkeypatch, True)
    parents = {"100": "ai_adult", "200": "adult"}
    for name in ("乱伦原创", "SM重口", "男同GAY", "母子乱伦", "成人动漫"):
        assert catalog.resolve_leaf_cat(name, "100", parents, True) is None, name
        assert catalog.resolve_leaf_cat(name, "200", parents, True) is None, name
        assert catalog.welfare_cat_hit(name) is None, name


def test_libfilter_ai_adult_case_insensitive_route(monkeypatch):
    """brief 的 type_name 是 AI/ai 混写时，route_cat=ai_adult 不能被改写成 tv。"""
    _welfare(monkeypatch, True)
    for typ in ("AI短剧", "ai短剧", "Ai成人", "AI成人短剧"):
        keys = libfilter.brief_lib_keys({"type_name": typ,
                                         "catalog_route": {"cat": "ai_adult"}})
        assert "catalog:ai_adult" in keys, (typ, keys)
        assert "catalog:tv" not in keys, (typ, keys)
