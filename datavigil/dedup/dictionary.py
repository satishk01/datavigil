"""Persistent user synonym dictionary.

Teams keep domain vocabulary here ({"nyc": "new york city",
"dept of defense": "dod", ...}) so semantic matching works on their data
without code changes. Stored as JSON under the app dir; merged over the
built-in dictionary on every dedup run — a per-request `synonyms` map
wins on key conflicts.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from ..core import jsonstore


def dictionary_path(app_dir: str) -> Path:
    return Path(app_dir) / "synonyms.json"


def load_dictionary(app_dir: str) -> dict:
    """User-managed {alias: canonical} map; {} when absent/corrupt."""
    data = jsonstore.read_json(dictionary_path(app_dir), {})
    return data if isinstance(data, dict) else {}


def save_dictionary(app_dir: str, mapping: dict) -> Path:
    p = dictionary_path(app_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    jsonstore.write_json(p, mapping)
    return p


def set_aliases(app_dir: str, mapping: dict) -> dict:
    """Upsert aliases into the persisted dictionary. Returns the full map."""
    with jsonstore.lock_for(dictionary_path(app_dir)):
        d = load_dictionary(app_dir)
        for k, v in (mapping or {}).items():
            k, v = str(k).strip(), str(v).strip()
            if not k:
                continue
            if v:
                d[k] = v
            else:
                d.pop(k, None)      # empty canonical = remove
        save_dictionary(app_dir, d)
        return d


def delete_alias(app_dir: str, alias: str) -> bool:
    with jsonstore.lock_for(dictionary_path(app_dir)):
        d = load_dictionary(app_dir)
        if alias not in d:
            return False
        del d[alias]
        save_dictionary(app_dir, d)
        return True


def merged_synonyms(app_dir: Optional[str],
                    request_synonyms: Optional[dict]) -> dict:
    """Persisted dictionary + per-request overrides (request wins)."""
    out = load_dictionary(app_dir) if app_dir else {}
    out.update(request_synonyms or {})
    return out
