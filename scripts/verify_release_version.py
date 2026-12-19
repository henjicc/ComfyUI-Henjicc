"""Verify SemVer version consistency between pyproject.toml, Git tag, and CHANGELOG.md."""

from __future__ import annotations

import pathlib
import re
import sys

from release_notes import extract_release_notes, read_pyproject_version

SEMVER_RE = re.compile(
    r"^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$"
)
TAG_RE = re.compile(r"^v(\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?)$")


def parse_semver(version: str) -> tuple[int, int, int, tuple[int | str, ...]]:
    match = SEMVER_RE.match(str(version).strip())
    if not match:
        raise ValueError(f"非法 SemVer 版本号：{version}")
    major, minor, patch = int(match.group(1)), int(match.group(2)), int(match.group(3))
    pre_raw = match.group(4)
    if not pre_raw:
        return major, minor, patch, ()
    parts: list[int | str] = []
    for part in pre_raw.split("."):
        if not part:
            raise ValueError(f"非法 SemVer 预发布段：{version}")
        parts.append(int(part) if part.isdigit() else part)
    return major, minor, patch, tuple(parts)


def compare_semver(left: str, right: str) -> int:
    a = parse_semver(left)
    b = parse_semver(right)
    if a[:3] != b[:3]:
        return -1 if a[:3] < b[:3] else 1
    a_pre, b_pre = a[3], b[3]
    if not a_pre and not b_pre:
        return 0
    if not a_pre:
        return 1
    if not b_pre:
        return -1
    for i in range(max(len(a_pre), len(b_pre))):
        if i >= len(a_pre):
            return -1
        if i >= len(b_pre):
            return 1
        x, y = a_pre[i], b_pre[i]
        if x == y:
            continue
        x_int, y_int = isinstance(x, int), isinstance(y, int)
        if x_int and y_int:
            return -1 if x < y else 1
        if x_int != y_int:
            return -1 if x_int else 1
        return -1 if str(x) < str(y) else 1
    return 0


def version_from_tag(tag: str) -> str:
    match = TAG_RE.match(str(tag).strip())
    if not match:
        raise ValueError(f"发布 tag 必须形如 v1.2.3，收到的是：{tag}")
    parse_semver(match.group(1))
    return match.group(1)


def verify_release_version(tag: str, pyproject_version: str, changelog: str) -> str:
    expected = version_from_tag(tag)
    parse_semver(pyproject_version)
    if pyproject_version != expected:
        raise ValueError(
            f"发布 tag {tag} 对应版本 {expected}，但 pyproject.toml 是 {pyproject_version}。"
        )
    extract_release_notes(changelog, expected)
    return expected


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    root = pathlib.Path.cwd()
    version = read_pyproject_version(root / "pyproject.toml")
    changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    tag = args[0] if args else f"v{version}"
    verified = verify_release_version(tag, version, changelog)
    print(f"ComfyUI-Henjicc 版本与更新日志校验通过：{verified}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
