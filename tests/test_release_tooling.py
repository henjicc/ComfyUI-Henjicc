"""Unit tests for ComfyUI-Henjicc release version checks, changelog extraction, and clean ZIP packaging."""

from __future__ import annotations

import pathlib
import sys
import tempfile
import unittest
import zipfile

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from pack_node_release import pack_node_zip  # noqa: E402
from release_notes import build_release_notes, extract_release_notes, extract_release_notes_body  # noqa: E402
from verify_release_version import compare_semver, verify_release_version, version_from_tag  # noqa: E402


SAMPLE_CHANGELOG = """# 更新日志

## [Unreleased]

- 开发中特性。

## [0.2.0] - 2026-12-20

### Bridge

- 新增 PS 双向桥接节点。
- 新增显存自适应分辨率预算。

## 0.1.1

- 历史旧格式兼容条目。
"""


class ReleaseToolingTests(unittest.TestCase):
    def test_semver_comparison_rejects_lexicographic_order(self) -> None:
        cases = [
            ("0.2.0", "0.1.9", 1),
            ("1.0.0-beta.10", "1.0.0-beta.2", 1),
            ("1.0.0", "1.0.0-beta.99", 1),
            ("1.0.0-alpha.1", "1.0.0-beta.1", -1),
            ("1.0.0-alpha", "1.0.0-alpha.1", -1),
            ("0.1.1", "0.1.1", 0),
        ]
        for left, right, expected in cases:
            with self.subTest(left=left, right=right):
                self.assertEqual(compare_semver(left, right), expected)

    def test_extract_release_notes_handles_bracket_and_legacy_headers(self) -> None:
        section = extract_release_notes(SAMPLE_CHANGELOG, "0.2.0")
        self.assertIn("新增 PS 双向桥接节点", section)
        self.assertIn("新增显存自适应分辨率预算", section)
        self.assertNotIn("历史旧格式兼容条目", section)

        body = extract_release_notes_body(SAMPLE_CHANGELOG, "0.1.1")
        self.assertIn("历史旧格式兼容条目", body)

        rendered = build_release_notes(SAMPLE_CHANGELOG, "0.2.0", include_cnb=True)
        self.assertIn("https://henjihenji.com/t/henji-ai-ps/#comfyui", rendered)
        self.assertIn("ComfyUI-Henjicc_0.2.0.zip", rendered)

    def test_rejects_empty_or_placeholder_release_notes(self) -> None:
        bad_logs = [
            "## [0.3.0] - 2026-12-21\n\n<!-- comment only -->\n",
            "## [0.3.0] - 2026-12-21\n\n### 新增\n\n- 待补充\n",
            "## [0.3.0] - 2026-12-21\n\nTODO\n---\n",
        ]
        for bad in bad_logs:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    extract_release_notes(bad, "0.3.0")

    def test_verify_release_version(self) -> None:
        self.assertEqual(version_from_tag("v0.2.0"), "0.2.0")
        self.assertEqual(verify_release_version("v0.2.0", "0.2.0", SAMPLE_CHANGELOG), "0.2.0")
        with self.assertRaises(ValueError):
            verify_release_version("v0.2.0", "0.1.1", SAMPLE_CHANGELOG)
        with self.assertRaises(ValueError):
            version_from_tag("0.2.0")

    def test_pack_node_zip_excludes_dev_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp) / "repo"
            (root / "ps_bridge").mkdir(parents=True)
            (root / "tests").mkdir()
            (root / ".git").mkdir()
            (root / ".local").mkdir()
            (root / "__init__.py").write_text("# init\n", encoding="utf-8")
            (root / "pyproject.toml").write_text('[project]\nversion = "0.2.0"\n', encoding="utf-8")
            (root / "ps_bridge" / "routes.py").write_text("# routes\n", encoding="utf-8")
            (root / "tests" / "test_dummy.py").write_text("# test\n", encoding="utf-8")
            (root / ".git" / "config").write_text("secret", encoding="utf-8")
            (root / ".local" / "debug.log").write_text("temp", encoding="utf-8")

            out_zip = pathlib.Path(tmp) / "out.zip"
            count = pack_node_zip(root, out_zip)
            self.assertEqual(count, 3)
            with zipfile.ZipFile(out_zip) as zf:
                names = set(zf.namelist())
            self.assertEqual(
                names,
                {
                    "ComfyUI-Henjicc/__init__.py",
                    "ComfyUI-Henjicc/pyproject.toml",
                    "ComfyUI-Henjicc/ps_bridge/routes.py",
                },
            )


if __name__ == "__main__":
    unittest.main()
