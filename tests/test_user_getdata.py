"""Web 首页 per-lib user/getData：虚拟库本地回 code0，真实库透传官方。"""
from __future__ import annotations

import asyncio
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "proxy"))

import app as appmod
from starlette.requests import Request


def _call(body):
    async def run():
        scope = {"type": "http", "method": "POST",
                 "path": "/v/api/v1/user/getData", "headers": [],
                 "query_string": b"", "app": appmod.app}
        req = Request(scope)
        req._body = json.dumps(body).encode()
        return await appmod.user_get_data(req)
    return asyncio.run(run())


class UserGetDataTests(unittest.TestCase):
    def test_virtual_chart_key_answered_locally(self):
        resp = _call({"key": appmod.CHART_LIB_GUIDS["movie"], "lan": "zh-CN"})
        data = json.loads(resp.body)
        self.assertEqual(data["code"], 0)
        self.assertEqual(data["data"], {})

    def test_virtual_chart_guid_answered_locally(self):
        resp = _call({"guid": appmod.CHART_LIB_GUIDS["tv"]})
        self.assertEqual(json.loads(resp.body)["code"], 0)

    def test_virtual_catalog_key_answered_locally(self):
        resp = _call({"key": appmod.CATALOG_LIB_GUIDS["movie"]})
        self.assertEqual(json.loads(resp.body)["code"], 0)

    def test_unknown_guid_forwards_to_official(self):
        sentinel = object()

        async def fake_fwd(request):
            return sentinel

        with patch.object(appmod, "forward_upstream", fake_fwd):
            self.assertIs(_call({"key": "some-real-local-guid"}), sentinel)
            self.assertIs(_call({"guid": "not-a-virtual-lib"}), sentinel)

    def test_empty_body_forwards(self):
        sentinel = object()

        async def fake_fwd(request):
            return sentinel

        with patch.object(appmod, "forward_upstream", fake_fwd):
            self.assertIs(_call({}), sentinel)


if __name__ == "__main__":
    unittest.main()
