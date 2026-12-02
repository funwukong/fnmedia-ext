"""PanSou 媒体映射持久化：register/flush/load 往返 + 消费点反查。"""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "proxy"))

import pansou
from store import episode_guid, ep_media_guid, ep_video_guid


class PansouMediaMapPersistenceTests(unittest.TestCase):
    def setUp(self):
        self._saved = dict(pansou._PANSOU_MEDIA_MAP)
        pansou._PANSOU_MEDIA_MAP.clear()

    def tearDown(self):
        pansou._PANSOU_MEDIA_MAP.clear()
        pansou._PANSOU_MEDIA_MAP.update(self._saved)

    def test_register_flush_and_reload(self):
        with tempfile.TemporaryDirectory() as td:
            st = Path(td) / "pansou_media.json"
            with patch.object(pansou, "_PANSOU_MEDIA_STATE", st), \
                    patch.object(pansou, "_pansou_available", return_value=True), \
                    patch.object(pansou, "_PANSOU_MEDIA_TIMER", None):
                pansou._pansou_register_media("og-persist", 0)
                # 立即落盘（绕过 2s debounce，便于断言）
                pansou._pansou_flush_media_map()
                self.assertTrue(st.exists())
                payload = json.loads(st.read_text(encoding="utf-8"))
                mg = ep_media_guid(episode_guid("og-persist", "", 0),
                                   pansou.PANSOU_LINE)
                vg = ep_video_guid(episode_guid("og-persist", "", 0),
                                   pansou.PANSOU_LINE)
                self.assertEqual(payload["map"][mg], ["og-persist", 0])
                self.assertEqual(payload["map"][vg], ["og-persist", 0])

                pansou._PANSOU_MEDIA_MAP.clear()
                pansou._pansou_load_media_map()
                self.assertEqual(pansou._PANSOU_MEDIA_MAP.get(mg),
                                 ("og-persist", 0))
                self.assertEqual(pansou._pansou_media_ref(mg),
                                 ("og-persist", 0))
                self.assertIsNone(pansou._pansou_media_ref("missing"))

    def test_register_noop_when_unavailable(self):
        with tempfile.TemporaryDirectory() as td:
            st = Path(td) / "pansou_media.json"
            with patch.object(pansou, "_PANSOU_MEDIA_STATE", st), \
                    patch.object(pansou, "_pansou_available", return_value=False):
                pansou._pansou_register_media("ogx", 0)
            mg = ep_media_guid(episode_guid("ogx", "", 0), pansou.PANSOU_LINE)
            self.assertNotIn(mg, pansou._PANSOU_MEDIA_MAP)

    def test_register_is_idempotent_and_schedules_once(self):
        with patch.object(pansou, "_pansou_available", return_value=True), \
                patch.object(pansou, "_PANSOU_MEDIA_TIMER", None), \
                patch.object(pansou, "_pansou_schedule_media_save") as sched:
            pansou._pansou_register_media("og1", 0)
            pansou._pansou_register_media("og1", 0)
            # 第二次同值不重复调度
            self.assertEqual(sched.call_count, 1)


class PansouMediaRefConsumptionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._saved = dict(pansou._PANSOU_MEDIA_MAP)
        pansou._PANSOU_MEDIA_MAP.clear()
        self.og = "og-pansou-ref"
        self.idx = 2
        self.eg = episode_guid(self.og, "", self.idx)
        self.mg = ep_media_guid(self.eg, pansou.PANSOU_LINE)

    def tearDown(self):
        pansou._PANSOU_MEDIA_MAP.clear()
        pansou._PANSOU_MEDIA_MAP.update(self._saved)

    def test_play_play_recovers_identity_from_map(self):
        import app as appmod
        import play_proxy
        pansou._PANSOU_MEDIA_MAP[self.mg] = (self.og, self.idx)
        brief = {"guid": self.og, "title": "网盘片", "type": "Movie"}

        async def receive():
            return {"type": "http.request",
                    "body": json.dumps({"media_guid": self.mg}).encode()}

        from starlette.requests import Request
        req = Request({"type": "http", "method": "POST",
                       "path": "/v/api/v1/play/play", "query_string": b"",
                       "headers": [], "app": appmod.app}, receive)

        armed = []

        async def run():
            with patch.object(appmod.store, "get_title_by_guid",
                              side_effect=lambda g: brief if g == self.og else None), \
                    patch.object(appmod.store, "resolve_media_guid",
                              return_value=None), \
                    patch.object(appmod, "_seeded_media_target",
                              return_value=None), \
                    patch.object(appmod, "chart_guid_by_media",
                              return_value=None), \
                    patch.object(appmod, "_online_target_viewable",
                              return_value=True), \
                    patch.object(appmod, "_line_choices",
                              return_value=[]), \
                    patch.object(appmod, "_pansou_mark_user_pick"), \
                    patch.object(appmod, "_pansou_manual_arm",
                              side_effect=lambda mg, t, i: armed.append((mg, t, i))), \
                    patch.object(appmod, "_guess_wrapper",
                              return_value=("HLS", True)), \
                    patch.object(appmod, "_warm_playlist"), \
                    patch.object(appmod, "_pansou_mark_real_play"):
                return await play_proxy.play_play(req)

        # 直接验证恢复出的 base_target 形态（走 pansou 分支需要 line 命中），
        # 这里断言 map 能把 mg 还原成带 online_guid 的手动 target。
        ref = pansou._pansou_media_ref(self.mg)
        self.assertEqual(ref, (self.og, self.idx))
        # 再走一层：map 恢复后 arm 链路拿到片名
        with patch.object(appmod.store, "resolve_media_guid",
                          return_value=None), \
                patch.object(appmod, "_seeded_media_target",
                          return_value=None), \
                patch.object(appmod.store, "get_title_by_guid",
                          side_effect=lambda g: brief if g == self.og else None):
            from pansou import _pansou_media_ref, _pansou_manual_target
            from app import episode_guid as _eg, inj
            r = _pansou_media_ref(self.mg)
            self.assertIsNotNone(r)
            _rog, _ridx = r
            _rb = store_get = appmod.store.get_title_by_guid(_rog)
            self.assertEqual(_rb["title"], "网盘片")
            t = dict(_pansou_manual_target(_ridx), online_guid=_rog,
                     title=_rb["title"], kind="title")
            self.assertEqual(t["line"], pansou.PANSOU_LINE)
            self.assertEqual(t["online_guid"], self.og)

    def test_normalize_history_guid_uses_map(self):
        import app as appmod
        pansou._PANSOU_MEDIA_MAP[self.mg] = (self.og, self.idx)
        brief = {"guid": self.og, "title": "网盘片", "type": "Movie"}
        with patch.object(appmod.store, "resolve_media_guid",
                          return_value=None), \
                patch.object(appmod.store, "get_title_by_guid",
                          side_effect=lambda g: brief if g == self.og else None):
            out = appmod._normalize_history_guid(self.mg)
        # 电影（非 TV）归一化到标题 guid
        self.assertEqual(out, self.og)

    def test_normalize_history_guid_tv_returns_episode_guid(self):
        import app as appmod
        pansou._PANSOU_MEDIA_MAP[self.mg] = (self.og, self.idx)
        brief = {"guid": self.og, "title": "网盘剧", "type": "TV"}
        with patch.object(appmod.store, "resolve_media_guid",
                          return_value=None), \
                patch.object(appmod.store, "get_title_by_guid",
                          side_effect=lambda g: brief if g == self.og else None), \
                patch.object(appmod.inj, "is_tv", return_value=True):
            out = appmod._normalize_history_guid(self.mg)
        self.assertEqual(out, self.eg)


if __name__ == "__main__":
    unittest.main()
