"""Pack a clean, deterministic ComfyUI-Henjicc release ZIP (excluding dev/test/hidden files)."""

from __future__ import annotations

import argparse
import pathlib
import zipfile

from release_notes import read_pyproject_version

EXCLUDED_TOP_DIRS = frozenset(
    {
        ".git",
        ".github",
        ".githooks",
        ".claude",
        ".agents",
        ".local",
        ".local-data",
        ".worktrees",
        ".pytest_cache",
        "__pycache__",
        "rules",
        "scripts",
        "tests",
    }
)
EXCLUDED_TOP_FILES = frozenset(
    {
        ".gitattributes",
        ".gitignore",
        ".comfyignore",
        "AGENTS.md",
    }
)


def pack_node_zip(repo_root: pathlib.Path, out_zip: pathlib.Path, *, root_folder: str = "ComfyUI-Henjicc") -> int:
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    files: list[pathlib.Path] = []
    for path in sorted(repo_root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(repo_root)
        parts = rel.parts
        if not parts:
            continue
        if parts[0] in EXCLUDED_TOP_DIRS:
            continue
        if len(parts) == 1 and parts[0] in EXCLUDED_TOP_FILES:
            continue
        if any(p == "__pycache__" or p.startswith(".") for p in parts):
            continue
        if path.suffix == ".pyc":
            continue
        files.append(path)

    rel_names = {p.relative_to(repo_root).as_posix() for p in files}
    for required in ("__init__.py", "pyproject.toml"):
        if required not in rel_names:
            raise RuntimeError(f"打包校验失败：缺少必需文件 {required}")

    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for file_path in files:
            arcname = f"{root_folder}/{file_path.relative_to(repo_root).as_posix()}"
            zf.write(file_path, arcname)
    return len(files)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build clean ComfyUI-Henjicc release ZIP.")
    parser.add_argument("--out-dir", default="release-assets", help="Output directory")
    args = parser.parse_args(argv)

    root = pathlib.Path.cwd()
    version = read_pyproject_version(root / "pyproject.toml")
    out_zip = root / args.out_dir / f"ComfyUI-Henjicc_{version}.zip"
    count = pack_node_zip(root, out_zip)
    print(f"Packed {count} files -> {out_zip}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
