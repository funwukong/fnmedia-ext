"""TV 端识别：com.trim.tv 必须被认成严格模型；裸 okhttp 不带 bundle 标识时
认不到 TV（已知缺口：该请求会按宽松处理，严格规整不生效）。"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "proxy"))

import client


def test_tv_ua_detected_strict():
    c = client.parse_user_agent("1.4.2 (com.trim.tv; build:14209; Android 35) okHttp/4.9.0")
    assert c.kind == "tv" and c.is_tv and c.strict_card


def test_tv_ua_case_insensitive():
    c = client.parse_user_agent("1.4.2 (COM.TRIM.TV; build:14209) okHttp/4.9.0")
    assert c.kind == "tv"


def test_bare_okhttp_not_tv():
    # 已知缺口：TV 若某次只发裸 okhttp UA（无 bundle 标识），会误判成安卓手机，
    # 严格卡片规整不生效，坏卡下发可能导致 TV 整页空白。
    c = client.parse_user_agent("okhttp/4.9.0")
    assert c.kind != "tv" and not c.strict_card


def test_web_and_ios_not_strict():
    assert not client.parse_user_agent("Mozilla/5.0 trimemedia-web").strict_card
    c = client.parse_user_agent("1.12.2 (com.trim.media.ios; build:1122011; iOS 27.2) Flutter/3.11.5")
    assert c.kind == "ios" and not c.strict_card


def test_strict_card_whitelist_and_date():
    c = client.Client(kind=client.TV, is_tv=True, strict_card=True)
    row = {"guid": "g1", "title": "片名", "type": "Movie",
           "release_date": "0", "can_play": True, "genres": ["动作"]}
    out = client.normalize_card(row, c)
    assert out["status"] == "1" and out["release_date"] == ""
    # 1.4.1 对齐：can_play/play_item_guid/play_error 是可播放判定必需字段，
    # 必须保留；genres 等未知字段仍裁掉。
    assert out["can_play"] is True
    assert "genres" not in out


def test_fn_tv_and_tvos_ua_detected_strict():
    # Apple TV / FnTV：必须在 Alamofire/iOS 判定之前命中 TV，否则整库模型不匹配。
    c = client.parse_user_agent(
        "FnTV/1.5.5 (com.fn.tv; build:155017; tvOS 27.2.0) Alamofire/5.11.2")
    assert c.kind == "tv" and c.is_tv and c.strict_card
    c2 = client.parse_user_agent("1.0 (tvos; build:1) okhttp/4.9.0")
    assert c2.kind == "tv" and c2.strict_card
    c3 = client.parse_user_agent("FnTV/2.0 (fntv/2.0)")
    assert c3.kind == "tv" and c3.strict_card


def test_strict_card_keeps_play_trio_and_fills_defaults():
    c = client.Client(kind=client.TV, is_tv=True, strict_card=True)
    # 线路墙卡：三要素原样保留
    row = {"guid": "fnmedia-line-item:abc", "type": "TV",
           "can_play": 1, "play_item_guid": "fnmedia-line-item:abc",
           "play_error": ""}
    out = client.normalize_card(row, c)
    assert out["can_play"] == 1
    assert out["play_item_guid"] == "fnmedia-line-item:abc"
    assert out["play_error"] == ""
    # 缺失时补默认：play_error=""；can_play 按 play_item_guid 推导或 None
    out2 = client.normalize_card({"guid": "g1", "type": "Movie"}, c)
    assert out2["play_error"] == ""
    assert "can_play" in out2 and out2["can_play"] is None
    out3 = client.normalize_card(
        {"guid": "g2", "play_item_guid": "p2"}, c)
    assert out3["can_play"] == 1


def test_strict_card_keeps_posters_backdrops():
    # 播放历史按横幅排版：backdrops/posters 必须保留，否则历史卡只剩竖幅。
    c = client.Client(kind=client.TV, is_tv=True, strict_card=True)
    out = client.normalize_card({
        "guid": "g1", "poster": "/p.jpg",
        "posters": "/p.jpg", "backdrops": "/b.jpg"}, c)
    assert out["posters"] == "/p.jpg"
    assert out["backdrops"] == "/b.jpg"
