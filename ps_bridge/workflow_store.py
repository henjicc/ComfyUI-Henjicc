"""Atomic JSON persistence for Henji Bridge workflow packages."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import threading
from typing import Any
import uuid

from .protocol import (
    MAX_WORKFLOW_BYTES,
    MAX_WORKFLOW_COUNT,
    validate_workflow_id,
    validate_workflow_package,
    workflow_summary,
)

log = logging.getLogger(__name__)

_ROOT_LOCKS_GUARD = threading.Lock()
_ROOT_LOCKS: dict[Path, threading.Lock] = {}


def _get_root_lock(root: Path) -> threading.Lock:
    with _ROOT_LOCKS_GUARD:
        lock = _ROOT_LOCKS.get(root)
        if lock is None:
            lock = threading.Lock()
            _ROOT_LOCKS[root] = lock
        return lock


class PsWorkflowStore:
    """Stores validated HenjiWorkflowPackage JSON files under `<root_dir>/<id>.json`."""

    def __init__(self, root_dir: str | os.PathLike[str]) -> None:
        self.root = Path(root_dir).resolve()
        self._io_lock = _get_root_lock(self.root)

    def _ensure_root(self) -> Path:
        self.root.mkdir(parents=True, exist_ok=True)
        return self.root.resolve(strict=True)

    def _workflow_path(self, workflow_id: Any) -> Path:
        wid = validate_workflow_id(workflow_id)
        candidate = (self.root / f"{wid}.json").resolve()
        if not candidate.is_relative_to(self.root) or candidate.parent != self.root:
            raise ValueError("工作流路径越界")
        return candidate

    def _iter_workflow_files(self) -> list[Path]:
        if not self.root.is_dir():
            return []
        files: list[Path] = []
        for entry in self.root.glob("*.json"):
            if entry.name.startswith("."):
                continue
            try:
                resolved = entry.resolve(strict=True)
            except OSError:
                continue
            if not resolved.is_relative_to(self.root) or resolved.parent != self.root:
                continue
            if resolved.is_file():
                files.append(resolved)
        return files

    def list_summaries(self) -> list[dict[str, Any]]:
        summaries: list[dict[str, Any]] = []
        for path in self._iter_workflow_files():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                pkg = validate_workflow_package(data)
                summaries.append(workflow_summary(pkg))
            except (OSError, ValueError, TypeError) as exc:
                log.warning("Skipping invalid Henji workflow file %s: %s", path.name, exc)
                continue
        summaries.sort(key=lambda item: (item["updatedAt"], item["id"]), reverse=True)
        return summaries

    def get(self, workflow_id: str) -> dict[str, Any]:
        wid = validate_workflow_id(workflow_id)
        path = self._workflow_path(wid)
        if not path.is_file():
            raise FileNotFoundError(f"工作流不存在: {wid}")
        resolved = path.resolve(strict=True)
        if not resolved.is_relative_to(self.root) or resolved.parent != self.root:
            raise ValueError("工作流路径越界")
        data = json.loads(resolved.read_text(encoding="utf-8"))
        pkg = validate_workflow_package(data)
        if pkg["id"] != wid:
            raise ValueError("工作流文件内容 ID 与路径不一致")
        return pkg

    def save(self, package_data: Any) -> dict[str, Any]:
        pkg = validate_workflow_package(package_data)
        with self._io_lock:
            root = self._ensure_root()
            target = (root / f"{pkg['id']}.json").resolve()
            if not target.is_relative_to(root) or target.parent != root:
                raise ValueError("工作流路径越界")

            if target.is_file():
                resolved = target.resolve(strict=True)
                if not resolved.is_relative_to(root) or resolved.parent != root:
                    raise ValueError("工作流路径越界")
                try:
                    existing = json.loads(resolved.read_text(encoding="utf-8"))
                    existing_rev = existing.get("revision") if isinstance(existing, dict) else None
                except (OSError, ValueError):
                    existing_rev = None
                if type(existing_rev) is int and pkg["revision"] <= existing_rev:
                    pkg["revision"] = existing_rev + 1
            else:
                existing_count = len(self._iter_workflow_files())
                if existing_count >= MAX_WORKFLOW_COUNT:
                    raise ValueError(f"工作流数量已达上限（最多 {MAX_WORKFLOW_COUNT} 个）")

            encoded = json.dumps(pkg, ensure_ascii=False, indent=2).encode("utf-8")
            if len(encoded) > MAX_WORKFLOW_BYTES:
                raise ValueError(f"工作流包体积超出上限（{MAX_WORKFLOW_BYTES} 字节）")

            tmp_path = root / f".{pkg['id']}.{uuid.uuid4().hex}.tmp"
            try:
                with tmp_path.open("wb") as handle:
                    handle.write(encoded)
                    handle.flush()
                os.replace(tmp_path, target)
            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise
            return pkg

    def delete(self, workflow_id: str) -> None:
        wid = validate_workflow_id(workflow_id)
        with self._io_lock:
            path = self._workflow_path(wid)
            if not path.is_file():
                raise FileNotFoundError(f"工作流不存在: {wid}")
            resolved = path.resolve(strict=True)
            if not resolved.is_relative_to(self.root) or resolved.parent != self.root:
                raise ValueError("工作流路径越界")
            resolved.unlink()
