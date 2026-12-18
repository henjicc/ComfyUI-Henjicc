"""Runtime guard preventing accidental full-suite unittest discovery.

Targeted test modules (e.g. `python -m unittest tests.test_ps_bridge -v` or
`python -m unittest discover -s tests -p test_ps_bridge.py`) run normally.
Full-suite discovery is allowed only in CI (`CI=1`) or with explicit opt-in
(`HENJI_ALLOW_FULL_TEST=1`).
"""

from __future__ import annotations

import os
import re
import sys

_GLOB_RE = re.compile(r"[*?\[\]]")

_BLOCK_MESSAGE = (
    "拦截全量 Python 测试（unittest discover）：日常改动禁止全量扫描 tests/。\n"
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
    this_dir = os.path.dirname(__file__)
    return loader.discover(start_dir=this_dir, pattern=pattern or "test*.py")
