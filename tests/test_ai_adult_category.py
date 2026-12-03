"""AI 成人短剧独立库（ai_adult）回归：分类归属、标题、福利开关门控。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "proxy"))

import catalog


def _welfare(monkeypatch, on: bool):
    monkeypatch.setattr(catalog, "_welfare_on", lambda: on)


def test_guid_and_title_are_stable():
    guid = catalog.CATALOG_GUIDS["ai_adult"]
    assert guid == "4990241919c24774c776e4b5b1ef8cc4"
    assert catalog.catalog_title("ai_adult") == "🔞🤖AI成人短剧"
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
                 "成人短剧", "成人漫剧", "成人微短剧"):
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
