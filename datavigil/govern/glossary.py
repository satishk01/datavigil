"""Business glossary — terms mapped to columns.

Persisted at ``{app_dir}/glossary.json``. A term ties a business concept
("Customer", "Net Revenue") to a definition, an owner, and the physical
columns that implement it (``"source.dataset.column"`` refs) — the
bridge between business language and the catalog.
"""
from __future__ import annotations

import datetime
from pathlib import Path
from typing import Optional

from ..core import jsonstore


def _utcnow() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(
        timespec="seconds")


def _path(app_dir: str) -> Path:
    return Path(app_dir) / "glossary.json"


def load_terms(app_dir: str) -> dict[str, dict]:
    return jsonstore.read_json(_path(app_dir), {}).get("terms", {})


def save_terms(app_dir: str, terms: dict[str, dict]) -> None:
    jsonstore.write_json(_path(app_dir),
                         {"version": 1, "terms": terms})


def set_term(app_dir: str, name: str, definition: str = "",
             owner: Optional[str] = None,
             columns: Optional[list] = None) -> dict:
    """Upsert a term; `columns` are "source.dataset.column" refs."""
    with jsonstore.lock_for(_path(app_dir)):
        terms = load_terms(app_dir)
        t = terms.setdefault(name, {"name": name})
        t["definition"] = definition
        t["owner"] = owner
        t["columns"] = columns or []
        t["updated_at"] = _utcnow()
        terms[name] = t
        save_terms(app_dir, terms)
        return t


def delete_term(app_dir: str, name: str) -> bool:
    with jsonstore.lock_for(_path(app_dir)):
        terms = load_terms(app_dir)
        if name not in terms:
            return False
        del terms[name]
        save_terms(app_dir, terms)
        return True


def list_terms(app_dir: str) -> list[dict]:
    return sorted(load_terms(app_dir).values(),
                  key=lambda t: t["name"].lower())
