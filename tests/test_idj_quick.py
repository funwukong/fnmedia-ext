"""idj 独立库：有界等待（quick）与详情单飞回归测试。"""
import asyncio
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "proxy"))

import app as appmod          # noqa: E402
import providers              # noqa: E402


class IdjHomeQuickTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        providers._idj_home_cache.clear()

    async def test_quick_returns_before_slow_fetch_finishes(self):
        src = {"id": "idj-q1", "name": "q", "kind": "idj"}
        finished = []

        async def slow(_src):
            await asyncio.sleep(0.25)
            finished.append(True)
            return []

        with patch.object(providers, "_idj_home_fetch", slow):
            t0 = time.monotonic()
            titles = await providers.idj_home_quick(src, wait=0.05)
            elapsed = time.monotonic() - t0
        self.assertEqual(titles, [])
        self.assertLess(elapsed, 0.2)
        # 取数任务仍在后台跑，完成后把结果写回缓存（fut 归零）
        self.assertIsNotNone(providers._idj_home_cache["idj-q1"].fut)
        await asyncio.sleep(0.4)
        self.assertEqual(finished, [True])
        self.assertIsNone(providers._idj_home_cache["idj-q1"].fut)

    async def test_quick_serves_fresh_cache_without_fetch(self):
        src = {"id": "idj-q2", "name": "q", "kind": "idj"}
        providers._idj_home_cache["idj-q2"] = providers._IdjHomeCacheEntry(
            [SimpleNamespace(title="缓存剧")],
            time.monotonic(), fut=None)

        async def boom(_src):
            raise AssertionError("cache hit must not fetch")

        with patch.object(providers, "_idj_home_fetch", boom):
            titles = await providers.idj_home_quick(src, wait=1.0)
        self.assertEqual([t.title for t in titles], ["缓存剧"])

    async def test_warm_skips_recent_failure(self):
        src = {"id": "idj-q3", "name": "q", "kind": "idj"}
        providers._idj_home_cache["idj-q3"] = providers._IdjHomeCacheEntry(
            [], time.monotonic(), fut=None)
        started = []

        async def slow(_src):
            started.append(True)
            return []

        with patch.object(providers, "_idj_home_fetch", slow):
            await providers.idj_home_warm(src)
        self.assertEqual(started, [])


class IdjDetailSingleFlightTests(unittest.IsolatedAsyncioTestCase):
    async def test_concurrent_opens_share_one_sidecar_call(self):
        src = {"id": "idj-x", "name": "x", "kind": "idj", "_script_key": "k"}
        brief = {"guid": "g1", "locator": {"kind": "idj",
                                           "source_id": "idj-x",
                                           "vod_id": "v1"}}
        calls = []

        def fake_detail(_src, vid):
            calls.append(vid)
            time.sleep(0.25)
            return {"result": {"id": vid, "title": "T",
                               "lines": [{"name": "L",
                                          "episodes": [{"id": "e1", "name": "1"}]}]}}

        appmod._IDJ_DETAIL_FUT.clear()
        with patch.object(appmod.store, "get_title_by_guid", return_value=brief), \
                patch.object(appmod.config, "all_sources", return_value=[src]), \
                patch.object(appmod.store, "replace_t4_detail"), \
                patch("idj.detail", fake_detail):
            results = await asyncio.gather(
                appmod._load_idj_detail("g1"),
                appmod._load_idj_detail("g1"),
                appmod._load_idj_detail("g1"))
        self.assertEqual(results, [True, True, True])
        self.assertEqual(calls, ["v1"])
        self.assertEqual(appmod._IDJ_DETAIL_FUT, {})


if __name__ == "__main__":
    unittest.main()
