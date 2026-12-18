"""Early discovery sentinel blocking `python -m unittest discover -s tests`.

When CPython runs `unittest discover -s tests` without `-t .`, it walks `tests/`
alphabetically without invoking `tests/__init__.py:load_tests`. Because this file
sorts before all `test_*.py` modules, its `load_tests` hook aborts full-suite
discovery immediately before heavier test modules are imported or executed.

Targeted module runs (`python -m unittest tests.test_ps_bridge -v` or
`python -m unittest discover -s tests -p test_ps_bridge.py`) never load this file.
In CI (`CI=1`) or explicit full-test runs (`HENJI_ALLOW_FULL_TEST=1`), this module
is a zero-test no-op.
"""

from __future__ import annotations

import os
import re
import sys

_GLOB_RE = re.compile(r"[*?\[\]]")

_BLOCK_MESSAGE = (
    "拦截全量 Python 测试（unittest discover -s tests）：日常改动禁止全量扫描 tests/。\n"
    "请运行具体测试模块（≤ 5 个），例如：\n"
    "  python -m unittest tests.test_ps_bridge -v\n"
    "确属 L3 且用户明确要求全量测试时，显式设置 HENJI_ALLOW_FULL_TEST=1 放行。"
)


def _full_test_allowed() -> bool:
    return bool(os.environ.get("CI")) or os.environ.get("HENJI_ALLOW_FULL_TEST") == "1"


def load_tests(loader, standard_tests, pattern):
    if not _full_test_allowed() and (not pattern or _GLOB_RE.search(pattern)):
        print(_BLOCK_MESSAGE, file=sys.stderr)
        raise SystemExit(2)
    return standard_tests
