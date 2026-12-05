"""Pipeline persistence — one JSON file per pipeline under
``{app_dir}/etl/``. Atomic writes + per-path locks via core.jsonstore.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from ..core import jsonstore


def _dir(app_dir: str) -> Path:
    d = Path(app_dir) / "etl"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _path(app_dir: str, name: str) -> Path:
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in name)
    return _dir(app_dir) / f"{safe}.json"


def list_pipelines(app_dir: str) -> list[str]:
    if not _dir(app_dir).exists():
        return []
    return sorted(p.stem for p in _dir(app_dir).glob("*.json"))


def load_pipeline(app_dir: str, name: str) -> Optional[dict]:
    spec = jsonstore.read_json(_path(app_dir, name), None)
    return spec if isinstance(spec, dict) else None


def save_pipeline(app_dir: str, spec: dict) -> dict:
    name = spec.get("name")
    if not name:
        raise ValueError("pipeline spec needs a 'name'")
    with jsonstore.lock_for(_path(app_dir, name)):
        jsonstore.write_json(_path(app_dir, name), spec)
    return spec


def delete_pipeline(app_dir: str, name: str) -> bool:
    p = _path(app_dir, name)
    if not p.exists():
        return False
    p.unlink()
    return True
