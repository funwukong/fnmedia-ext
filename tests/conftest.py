"""P0 测试骨架：只测纯函数与配置，不碰真实 socket / 网络 / 飞牛。

proxy 模块用裸 import（``import providers``），所以把 proxy 目录
加到 sys.path 前面；测试不启动 uvicorn，不读真实 state/。
"""
import os
import sys
import tempfile
from pathlib import Path

PROXY = Path(__file__).resolve().parent.parent / "proxy"
if str(PROXY) not in sys.path:
    sys.path.insert(0, str(PROXY))

# 测试绝不读写真实 state/：catalog_dense.json / pansou_media.json 等
# 新落盘状态经 FNM_STATE_DIR 隔离到临时目录（模块级路径常量在 import
# 时读取 env，故必须在任何 proxy 模块 import 之前 setdefault）。
os.environ.setdefault("FNM_STATE_DIR",
                      tempfile.mkdtemp(prefix="fnmedia-test-state-"))
