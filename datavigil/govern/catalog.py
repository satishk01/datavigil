"""Persisted data catalog — one entry per registered dataset.

Stored at ``{app_dir}/catalog.json`` (JSON, ``{"version": 1, "entries":
{node: entry}}``). A node's id is ``"source.dataset"`` — the same id
space the lineage graph uses, so a catalog entry is the metadata side of
a lineage node.

Entry shape::

    {
      "source": "crm", "dataset": "customers",
      "owner": "team-data", "steward": "jane", "tier": "gold",
      "description": "...", "tags": ["customer"],
      "level": "confidential",                # derived: max column level
      "row_count": 1234, "col_count": 10,     # from last classification
      "columns": {"email": {"classification": "pii.direct",
                            "level": "confidential",
                            "signals": [...], "confirmed": false,
                            "description": null, "terms": []}},
      "classified_at": "...", "updated_at": "..."
    }

Stewardship model: auto-classification is a *proposal*. `update_entry`
marks touched columns ``confirmed: true``; enrichment never overwrites a
confirmed classification — that split is what makes the catalog
governance rather than just a linter report.
"""
from __future__ import annotations

import datetime
from pathlib import Path
from typing import Optional

import pandas as pd

from .classify import classify_dataset, dataset_level
from ..core import jsonstore

TIERS = ["bronze", "silver", "gold"]
_EDITABLE = ("owner", "steward", "tier", "description", "tags")


def _utcnow() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(
        timespec="seconds")


def _path(app_dir: str) -> Path:
    return Path(app_dir) / "catalog.json"


def node_id(source: str, dataset: str) -> str:
    return f"{source}.{dataset}"


def load_catalog(app_dir: str) -> dict[str, dict]:
    return jsonstore.read_json(_path(app_dir), {}).get("entries", {})


def save_catalog(app_dir: str, entries: dict[str, dict]) -> None:
    jsonstore.write_json(_path(app_dir),
                         {"version": 1, "entries": entries})


def get_entry(app_dir: str, source: str, dataset: str) -> Optional[dict]:
    return load_catalog(app_dir).get(node_id(source, dataset))


def ensure_entry(app_dir: str, source: str, dataset: str) -> dict:
    """Return the entry for a dataset, creating a stub if absent."""
    with jsonstore.lock_for(_path(app_dir)):
        entries = load_catalog(app_dir)
        nid = node_id(source, dataset)
        if nid not in entries:
            entries[nid] = {
                "source": source, "dataset": dataset,
                "owner": None, "steward": None, "tier": None,
                "description": None, "tags": [],
                "level": "internal", "row_count": None,
                "col_count": None,
                "columns": {}, "classified_at": None,
            }
            save_catalog(app_dir, entries)
        return entries[nid]


def update_entry(app_dir: str, source: str, dataset: str,
                 fields: dict) -> dict:
    """Stewardship update: owner/steward/tier/description/tags and
    per-column overrides. Column classifications set here are marked
    confirmed so enrichment won't overwrite them."""
    with jsonstore.lock_for(_path(app_dir)):
        entries = load_catalog(app_dir)
        nid = node_id(source, dataset)
        e = entries.setdefault(nid, {
            "source": source, "dataset": dataset, "columns": {},
            "tags": [], "level": "internal"})
        for k in _EDITABLE:
            if k in fields:
                v = fields[k]
                if k == "tier" and v is not None and v not in TIERS:
                    raise ValueError(f"tier must be one of {TIERS}")
                if k == "tags" and not isinstance(v, list):
                    raise ValueError("tags must be a list")
                e[k] = v
        for col, meta in (fields.get("columns") or {}).items():
            ce = e.setdefault("columns", {}).setdefault(col, {"terms": []})
            for k, v in meta.items():
                ce[k] = v
            ce["confirmed"] = True        # human-set -> survives enrich
            if "classification" in meta:
                from .classify import _CLASS_LEVEL
                ce["level"] = _CLASS_LEVEL.get(
                    meta["classification"], ce.get("level", "internal"))
        e["level"] = dataset_level(
            {c: m for c, m in e.get("columns", {}).items()
             if m.get("level")})
        e["updated_at"] = _utcnow()
        entries[nid] = e
        save_catalog(app_dir, entries)
        return e


def enrich_entry(app_dir: str, source: str, dataset: str,
                 df: pd.DataFrame) -> dict:
    """(Re)run sensitivity classification over a live frame and merge it
    into the entry. Confirmed column classifications are preserved."""
    with jsonstore.lock_for(_path(app_dir)):
        e = ensure_entry(app_dir, source, dataset)
        found = classify_dataset(df)
        cols = e.setdefault("columns", {})
        for col, meta in found.items():
            ce = cols.setdefault(col, {"terms": []})
            if not ce.get("confirmed"):
                ce.update({"classification": meta["classification"],
                           "level": meta["level"],
                           "signals": meta["signals"],
                           "confirmed": False})
        e["row_count"] = int(len(df))
        e["col_count"] = int(len(df.columns))
        e["level"] = dataset_level(
            {c: m for c, m in cols.items() if m.get("level")})
        now = _utcnow()
        e["classified_at"] = now
        e["updated_at"] = now
        entries = load_catalog(app_dir)
        entries[node_id(source, dataset)] = e
        save_catalog(app_dir, entries)
        return e


def list_entries(app_dir: str) -> list[dict]:
    return sorted(load_catalog(app_dir).values(),
                  key=lambda e: (e.get("source", ""), e.get("dataset", "")))
