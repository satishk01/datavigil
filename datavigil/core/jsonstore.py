"""Shared persistence primitives for the JSON state files.

Two guarantees every store gets:

  * Atomic writes — content goes to a temp sibling file then
    ``os.replace`` (atomic on POSIX and Windows). A crash can leave a
    stale ``*.tmp`` but never a half-written state file.
  * Per-path locks — ``lock_for(path)`` hands out a shared
    ``threading.Lock`` so mutation functions can hold a read-modify-
    write critical section and two requests can't lose each other's
    updates inside one process. Cross-process coordination is out of
    scope (single-server deployment model); atomic writes still
    prevent torn reads there.
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def lock_for(path) -> threading.RLock:
    """Per-path re-entrant lock — RLock so a locked mutation can call a
    helper that locks the same path (e.g. enrich -> ensure_entry)."""
    key = str(Path(path).resolve())
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, threading.RLock())


def read_json(path, default: Any) -> Any:
    p = Path(path)
    if not p.exists():
        return default
    try:
        return json.loads(p.read_text())
    except Exception:
        return default


def write_text_atomic(path, text: str) -> None:
    p = Path(path)
    tmp = p.with_name(p.name + f".tmp-{os.getpid()}-{threading.get_ident()}")
    tmp.write_text(text)
    os.replace(tmp, p)


def write_json(path, obj: Any) -> None:
    write_text_atomic(path, json.dumps(obj, indent=2, default=str))
