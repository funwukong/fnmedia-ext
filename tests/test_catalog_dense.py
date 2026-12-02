"""密集缓冲快照持久化：save/load 往返、FNM_STATE_DIR 隔离、reset 清盘。"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "proxy"))

import catalog as catalogmod


class CatalogDensePersistenceTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self._env = mock.patch.dict(os.environ,
                                    {"FNM_STATE_DIR": self._td.name})
        self._env.start()
        self.addCleanup(self._env.stop)
        self.cat = catalogmod.Catalog()

    def test_dense_snapshot_roundtrip(self):
        sk = self.cat._scope_key(catalogmod.AGG_SCOPE, "动作片")
        briefs = [{"guid": f"g{i}", "title": f"t{i}"} for i in range(30)]
        self.cat._dense[sk] = briefs
        self.cat._dense_count[sk] = 30
        self.cat._seen_guids[sk] = {b["guid"] for b in briefs}
        self.cat._scanned_page[sk] = 2
        self.cat._save_dense()
        path = Path(self._td.name) / "catalog_dense.json"
        self.assertTrue(path.exists())

        self.cat._dense.clear()
        self.cat._dense_count.clear()
        self.cat._seen_guids.clear()
        self.cat._scanned_page.clear()
        self.cat._load_dense()
        self.assertEqual(self.cat._dense[sk], briefs)
        self.assertEqual(self.cat._scanned_page[sk], 2)
        self.assertEqual(len(self.cat._seen_guids[sk]), 30)
        self.assertEqual(self.cat._dense_count[sk], 30)

    def test_fresh_instance_loads_snapshots(self):
        sk = self.cat._scope_key(catalogmod.AGG_SCOPE, "动作片")
        self.cat._dense[sk] = [{"guid": "x", "title": "t"}]
        self.cat._scanned_page[sk] = 3
        self.cat._save_dense()
        fresh = catalogmod.Catalog()
        self.assertEqual(fresh._dense.get(sk), [{"guid": "x", "title": "t"}])
        self.assertEqual(fresh._scanned_page.get(sk), 3)

    def test_save_is_atomic_json_shape(self):
        sk = self.cat._scope_key(catalogmod.AGG_SCOPE, "动作片")
        self.cat._dense[sk] = [{"guid": f"g{i}"} for i in range(50)]
        self.cat._scanned_page[sk] = 4
        self.cat._save_dense()
        path = Path(self._td.name) / "catalog_dense.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertIn("dense", data)
        self.assertIn("scanned", data)
        # 每类最多前 44 条
        self.assertEqual(len(data["dense"][sk]), 44)
        self.assertEqual(data["scanned"][sk], 4)

    def test_reset_unlinks_dense_file(self):
        sk = self.cat._scope_key(catalogmod.AGG_SCOPE, "动作片")
        self.cat._dense[sk] = [{"guid": "x"}]
        self.cat._save_dense()
        path = Path(self._td.name) / "catalog_dense.json"
        self.assertTrue(path.exists())
        self.cat.reset()
        self.assertFalse(path.exists())
        self.assertNotIn(sk, self.cat._dense)

    def test_load_missing_file_is_noop(self):
        self.cat._load_dense()  # 不抛
        self.assertEqual(self.cat._dense, {})

    def test_extend_dense_grows_and_save_writes(self):
        import asyncio

        async def run():
            sk = self.cat._scope_key(catalogmod.AGG_SCOPE, "动作片")
            self.cat._routes[sk] = [{"source_id": "s1", "type_id": 1,
                                     "type_name": "动作片", "pagecount": 2}]
            pages = {1: [{"guid": "a"}, {"guid": "b"}],
                     2: [{"guid": "b"}, {"guid": "c"}]}

            async def fake_get_page(cat, page, scope=catalogmod.AGG_SCOPE):
                return pages.get(page, [])

            with mock.patch.object(self.cat, "get_page", fake_get_page):
                n = await self.cat._extend_dense(
                    catalogmod.AGG_SCOPE, "动作片", 3)
            self.assertEqual(n, 3)
            self.assertEqual([b["guid"] for b in self.cat._dense[sk]],
                             ["a", "b", "c"])
            self.cat._save_dense()
            path = Path(self._td.name) / "catalog_dense.json"
            self.assertTrue(path.exists())
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["scanned"][sk], 2)

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
