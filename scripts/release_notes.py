"""CHANGELOG extraction and Release Notes assembly for ComfyUI-Henjicc."""

from __future__ import annotations

import argparse
import os
import pathlib
import re
import sys

try:
    import tomllib  # type: ignore[import-not-found]
except ModuleNotFoundError:  # Python 3.10 compatibility
    tomllib = None


def read_pyproject_version(pyproject_path: pathlib.Path) -> str:
    text = pyproject_path.read_text(encoding="utf-8")
    if tomllib is not None:
        return str(tomllib.loads(text)["project"]["version"])
    sections = re.split(r"(?m)^\[", text)
    for part in sections:
        if part.startswith("project]"):
            match = re.search(r'(?m)^version\s*=\s*"([^"]+)"', part)
            if match:
                return match.group(1)
    raise ValueError(f"无法从 {pyproject_path} 读取 [project].version")

GITHUB_REPO = "henjicc/ComfyUI-Henjicc"
CNB_REPO = "henjicc/ComfyUI-Henjicc"
SITE_COMFY_URL = "https://henjihenji.com/t/henji-ai-ps/#comfyui"

_PLACEHOLDER_RE = re.compile(
    r"^(?:[-*+]\s+)?(?:todo|tbd|待补充|暂无|占位)\.?$",
    re.IGNORECASE,
)


def _has_substantive_content(body: str) -> bool:
    without_comments = re.sub(r"<!--[\s\S]*?-->", "", body)
    for raw_line in without_comments.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if re.match(r"^#{1,6}\s+", line):
            continue
        if re.match(r"^[-*_]{3,}$", line):
            continue
        if re.match(r"^[-*+]\s*$", line):
            continue
        if _PLACEHOLDER_RE.match(line):
            continue
        return True
    return False


def extract_release_notes(changelog: str, version: str) -> str:
    """Extract the full changelog section for `version` (supports `## [x.y.z]` and legacy `## x.y.z`)."""
    escaped = re.escape(str(version).strip())
    # Deliberately avoid re.MULTILINE so `$` only matches end-of-string, never end-of-heading-line.
    pattern = re.compile(
        rf"(?:^|\n)## (?:\[{escaped}\]|{escaped})(?:[^\n]*)\n([\s\S]*?)(?=\n## |\Z)"
    )
    match = pattern.search(changelog)
    if not match:
        raise ValueError(f"CHANGELOG.md 中未找到版本 {version} 的更新日志小节。")
    section = match.group(0).strip()
    body = match.group(1).strip()
    if not _has_substantive_content(body):
        raise ValueError(f"CHANGELOG.md 中版本 {version} 的更新日志缺少实质内容。")
    return section


def extract_release_notes_body(changelog: str, version: str) -> str:
    section = extract_release_notes(changelog, version)
    newline_idx = section.find("\n")
    return section[newline_idx + 1 :].strip() if newline_idx >= 0 else ""


def build_release_notes(changelog: str, version: str, *, include_cnb: bool = False) -> str:
    tag = f"v{version}"
    filename = f"ComfyUI-Henjicc_{version}.zip"
    gh_url = f"https://github.com/{GITHUB_REPO}/releases/download/{tag}/{filename}"
    cnb_url = f"https://cnb.cool/{CNB_REPO}/-/releases/download/{tag}/{filename}"

    lines = [
        "## 安装与下载",
        "",
        f"产品介绍与 Photoshop 联动指南：[痕迹AI · ComfyUI 节点专题]({SITE_COMFY_URL})",
        "",
        "- **推荐方式一（ComfyUI Manager）**：在 ComfyUI Manager 搜索 `comfyui-henjicc` 一键安装或更新。",
        "- **推荐方式二（桌面一键安装器）**：使用[痕迹AI（Photoshop 版）桌面安装器](https://henjihenji.com/t/henji-ai-ps/)自动检测 ComfyUI 并校验安装。",
        "",
    ]
    if include_cnb:
        lines.extend(
            [
                "| 节点包 | 国内高速下载（CNB） | GitHub 下载 |",
                "| --- | --- | --- |",
                f"| 手动解压包（`custom_nodes/`） | [{filename}]({cnb_url}) | [{filename}]({gh_url}) |",
            ]
        )
    else:
        lines.extend(
            [
                "| 节点包 | GitHub 下载 |",
                "| --- | --- |",
                f"| 手动解压包（`custom_nodes/`） | [{filename}]({gh_url}) |",
            ]
        )

    lines.extend(["", "---", "", extract_release_notes(changelog, version), ""])
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Extract release notes for ComfyUI-Henjicc.")
    parser.add_argument("output", nargs="?", help="Output file path (prints to stdout if omitted)")
    parser.add_argument("--version", help="Override version from pyproject.toml")
    parser.add_argument("--body-only", action="store_true", help="Output section body only (for Comfy Registry)")
    parser.add_argument("--include-cnb", action="store_true", help="Include CNB domestic mirror links")
    args = parser.parse_args(argv)

    root = pathlib.Path.cwd()
    version = args.version or read_pyproject_version(root / "pyproject.toml")
    changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")

    if args.body_only:
        content = extract_release_notes_body(changelog, version) + "\n"
    else:
        include_cnb = args.include_cnb or bool(os.environ.get("CNB_TOKEN", "").strip())
        content = build_release_notes(changelog, version, include_cnb=include_cnb)

    if args.output:
        pathlib.Path(args.output).write_text(content, encoding="utf-8")
        print(f"已写入 {args.output}（{version}）")
    else:
        sys.stdout.write(content)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
