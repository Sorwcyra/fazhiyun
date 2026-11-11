"""import_modelscope 脚本的纯函数单测（不联网、不连库）。"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "import_modelscope.py"


@pytest.fixture(scope="module")
def mod():
    """把 scripts/ 下的脚本当模块加载（它自带 sys.path 注入）。"""
    spec = importlib.util.spec_from_file_location("import_modelscope", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_parse_tree_files(mod):
    """解析 /repo/tree 响应：目录标记为 tree；Name 作为 Path 兜底；两者都空才丢弃。"""
    payload = {
        "Files": [
            {"Name": "README.md", "Type": "blob", "Path": "README.md", "Size": 406},
            {"Name": "train", "Type": "tree", "Path": "train", "Size": 0},
            {"Name": "只有Name", "Type": "blob", "Size": 12},   # 无 Path → 用 Name 兜底
            {"Name": "", "Type": "blob", "Size": 1},           # 两者都空 → 丢弃
        ]
    }
    assert mod.parse_tree_files(payload) == [
        {"path": "README.md", "type": "blob", "size": 406},
        {"path": "train", "type": "tree", "size": 0},
        {"path": "只有Name", "type": "blob", "size": 12},
    ]


def test_human(mod):
    assert mod._human(153) == "153.0B"
    assert mod._human(1536) == "1.5KB"
    assert mod._human(5 * 1024 * 1024) == "5.0MB"
    assert mod._human(1024 * 1024 * 1024 * 1.5) == "1.5GB"


def test_hf_default_revision_is_main(mod):
    """HF 默认分支是 main，不能沿用 ModelScope 的 master。"""
    import inspect

    src = inspect.getsource(mod.download_file)
    assert '"main" if source == "hf"' in src
