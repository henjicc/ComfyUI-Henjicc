"""Pytest runtime guard preventing accidental full-suite local runs."""

from __future__ import annotations

import os
import re

import pytest

_GLOB_RE = re.compile(r"[*?\[\]{}]")
_MAX_FILES = 5
_FLAGS_WITH_VALUE = {
    "-k",
    "-m",
    "-c",
    "-o",
    "--rootdir",
    "--maxfail",
    "--tb",
    "-n",
    "--junitxml",
    "-W",
}


def _extract_positional_targets(raw_args) -> list[str]:
    targets: list[str] = []
    skip_next = False
    for raw in raw_args or ():
        arg = str(raw)
        if skip_next:
            skip_next = False
            continue
        if arg.startswith("-"):
            if arg in _FLAGS_WITH_VALUE:
                skip_next = True
            continue
        targets.append(arg)
    return targets


def pytest_configure(config):
    if os.environ.get("CI") or os.environ.get("HENJI_ALLOW_FULL_TEST") == "1":
        return
    targets = _extract_positional_targets(config.invocation_params.args)
    if not targets:
        raise pytest.UsageError(
            "拦截全量 pytest：禁止无参数运行全量测试，请指定具体测试文件（如 pytest tests/test_ps_bridge.py）；"
            "确需全量时设置 HENJI_ALLOW_FULL_TEST=1。"
        )
    if len(targets) > _MAX_FILES:
        raise pytest.UsageError(
            f"拦截批量 pytest：单次指定了 {len(targets)} 个目标（上限 {_MAX_FILES} 个）；"
            "确需全量时设置 HENJI_ALLOW_FULL_TEST=1。"
        )
    for arg in targets:
        file_part = arg.split("::")[0]
        if _GLOB_RE.search(file_part) or os.path.isdir(file_part) or not file_part.endswith(".py"):
            raise pytest.UsageError(
                f"拦截目录/通配符 pytest（{arg}）：请指定具体 test_*.py 文件；"
                "确需全量时设置 HENJI_ALLOW_FULL_TEST=1。"
            )
