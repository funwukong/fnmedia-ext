"""全局测试隔离。

`config.config` 是进程级单例：用例里 monkeypatch/`save()` 改过的配置会泄漏到
后续用例，造成 5 个“单跑通过、全量失败”的顺序污染。这里在每个用例前后
快照/恢复内存配置（不碰磁盘 state），让用例之间互不影响。
"""
from __future__ import annotations

import copy
import importlib
import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "proxy"))

# 测试绝不读写真实 state/：catalog_dense.json 等新落盘状态经 FNM_STATE_DIR
# 隔离到临时目录（catalog._dense_path_obj() 每次读 env）。
os.environ.setdefault("FNM_STATE_DIR",
                      tempfile.mkdtemp(prefix="fnmedia-test-state-"))
_TEST_STATE = Path(os.environ["FNM_STATE_DIR"])

# 更关键的是把 config 的落盘路径也指向临时目录：有些用例会调用真实
# `config.save()`（不 patch `_STATE`），把测试配置写进仓库 state/config.json，
# 之后任何没 patch config 的用例都会读到这份脏配置（顺序污染）。
try:
    _configmod = importlib.import_module("config")
    _configmod._STATE = _TEST_STATE / "config.json"
    _configmod.config.load()  # 按空 state 重建默认配置，丢弃仓库真实配置
except Exception:  # noqa: BLE001 - 个别用例可能刻意破坏 config 导入
    _configmod = None


@pytest.fixture(autouse=True)
def _isolate_config_singleton():
    try:
        import config as configmod
        cfg_obj = configmod.config
    except Exception:  # noqa: BLE001 - 个别用例可能刻意破坏 config 导入
        yield
        return
    snapshot = (copy.deepcopy(getattr(cfg_obj, "_cfg", {})),
                getattr(cfg_obj, "_mtime", 0),
                getattr(cfg_obj, "_rev", 0),
                getattr(cfg_obj, "_restored_from_backup", False))
    try:
        yield
    finally:
        cfg_obj._cfg = snapshot[0]
        cfg_obj._mtime = snapshot[1]
        cfg_obj._rev = snapshot[2]
        cfg_obj._restored_from_backup = snapshot[3]
        # 磁盘可能已被本用例真实 save() 改写：把 mtime 对齐到当前文件，
        # 避免下一个用例的 maybe_reload() 把上一个用例的配置重新读回来。
        try:
            state_file = getattr(configmod, "_STATE", None)
            cfg_obj._mtime = state_file.stat().st_mtime if state_file else 0
        except OSError:
            cfg_obj._mtime = 0
