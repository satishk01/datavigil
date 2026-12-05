"""ETL run manager - Informatica-style workflow execution + session logs.

A run executes a pipeline spec in a background thread while emitting
timestamped lifecycle events (run start, per-node start/success/failure,
write counts, run end). Events are appended to a JSONL log file under
``{app_dir}/etl/runs/<run_id>.jsonl`` as they happen, so the UI can poll
for near-real-time progress and anyone can export the log afterwards.

Event shape::

    {"ts": "2026-01-01T12:00:00.123Z", "level": "info|success|warn|error",
     "event": "run_start|node_start|node_success|node_error|node_skipped|run_end",
     "node": "...", "type": "...", "message": "...",
     "rows_in": n, "rows_out": n, "ms": 12.3, "writes": [...]}
"""
from __future__ import annotations

import json
import threading
import time
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .engine import run_pipeline


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class RunLog:
    """One active or completed run: thread-safe in-memory events mirrored
    to a JSONL file on disk."""

    def __init__(self, run_id: str, pipeline: str, log_path: Path):
        self.run_id = run_id
        self.pipeline = pipeline
        self.log_path = log_path
        self.events: list[dict] = []
        self.status = "RUNNING"          # RUNNING | SUCCESS | FAILED | ERROR
        self.started = _now()
        self.finished: Optional[str] = None
        self._lock = threading.Lock()
        log_path.parent.mkdir(parents=True, exist_ok=True)

    def log(self, event: dict) -> None:
        event = dict(event)
        event.setdefault("ts", _now())
        with self._lock:
            self.events.append(event)
            with open(self.log_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(event, default=str) + "\n")

    def finish(self, status: str, message: str = "") -> None:
        self.status = status
        self.finished = _now()
        self.log({"level": "success" if status == "SUCCESS" else "error",
                  "event": "run_end", "message": message or status})

    def events_since(self, index: int) -> tuple[list[dict], int]:
        with self._lock:
            return list(self.events[index:]), len(self.events)

    def summary(self) -> dict:
        writes = []
        nodes = {}
        errors = 0
        with self._lock:
            for e in self.events:
                if e.get("event") == "node_success" and e.get("writes"):
                    writes.extend(e["writes"])
                if e.get("node"):
                    st = {"node_start": "RUNNING", "node_success": "SUCCESS",
                          "node_error": "FAILED", "node_skipped": "SKIPPED"}.get(
                              e["event"])
                    if st:
                        nodes[e["node"]] = {
                            "type": e.get("type"), "status": st,
                            "rows_in": e.get("rows_in"),
                            "rows_out": e.get("rows_out"),
                            "ms": e.get("ms"),
                            "message": e.get("message", "")}
                    if e["event"] == "node_error":
                        errors += 1
        return {"run_id": self.run_id, "pipeline": self.pipeline,
                "status": self.status, "started": self.started,
                "finished": self.finished, "event_count": len(self.events),
                "writes": writes, "nodes": nodes, "errors": errors,
                "log_file": str(self.log_path)}


class RunManager:
    """Owns active runs and scans persisted history."""

    def __init__(self, app_dir):
        self.dir = Path(app_dir) / "etl" / "runs"
        self.dir.mkdir(parents=True, exist_ok=True)
        self._active: dict[str, RunLog] = {}
        self._guard = threading.Lock()

    # -- execution -----------------------------------------------------------
    def start(self, spec: dict, svc) -> str:
        run_id = (datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
                  + "_" + uuid.uuid4().hex[:6])
        pipeline = spec.get("name") or "unnamed"
        run = RunLog(run_id, pipeline, self.dir / f"{run_id}.jsonl")
        with self._guard:
            self._active[run_id] = run

        nodes = len(spec.get("nodes", []))
        run.log({"level": "info", "event": "run_start",
                 "message": f"Pipeline '{pipeline}' started - {nodes} node(s)",
                 "nodes": nodes})

        def _work():
            try:
                ctx_log = run.log
                result = run_pipeline_logged(spec, svc, ctx_log)
                wrows = sum(w.get("rows", 0) for w in result.get("writes", []))
                if result["errors"]:
                    msgs = "; ".join(f"{e['node']}: {e['message']}"
                                     for e in result["errors"][:3])
                    run.log({"level": "error", "event": "run_error",
                             "message": f"pipeline finished with errors: {msgs}"})
                    run.finish("FAILED",
                               f"FAILED - {len(result['errors'])} error(s), "
                               f"{wrows} row(s) written")
                else:
                    run.finish("SUCCESS",
                               f"SUCCESS - {wrows} row(s) written")
            except Exception as ex:
                run.log({"level": "error", "event": "run_error",
                         "message": f"engine crashed: {ex}",
                         "trace": traceback.format_exc()[-1500:]})
                run.finish("ERROR", f"ERROR - {ex}")

        threading.Thread(target=_work, daemon=True,
                         name=f"etl-run-{run_id}").start()
        return run_id

    # -- reads ----------------------------------------------------------------
    def get(self, run_id: str) -> Optional[RunLog]:
        with self._guard:
            run = self._active.get(run_id)
        if run:
            return run
        return self._replay(run_id)

    def _replay(self, run_id: str) -> Optional[RunLog]:
        path = self.dir / f"{run_id}.jsonl"
        if not path.exists():
            return None
        run = RunLog(run_id, "?", path)
        try:
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if line:
                        run.events.append(json.loads(line))
        except Exception:
            return None
        if run.events:
            first = run.events[0]
            run.pipeline = first.get("message", "").split("'")[1] \
                if "'" in first.get("message", "") else "?"
            run.started = first.get("ts", run.started)
            last = run.events[-1]
            if last.get("event") == "run_end":
                run.status = "SUCCESS" if "SUCCESS" in last.get("message", "") \
                    else "FAILED" if "FAILED" in last.get("message", "") else "ERROR"
                run.finished = last.get("ts")
            else:
                run.status = "RUNNING"
        return run

    def list_runs(self, limit: int = 50) -> list[dict]:
        out = []
        paths = sorted(self.dir.glob("*.jsonl"),
                       key=lambda p: p.stat().st_mtime, reverse=True)[:limit]
        for path in paths:
            run_id = path.stem
            with self._guard:
                run = self._active.get(run_id)
            run = run or self._replay(run_id)
            if run:
                s = run.summary()
                out.append({k: s[k] for k in
                            ("run_id", "pipeline", "status", "started", "finished")})
        return out

    def export_text(self, run_id: str) -> Optional[str]:
        run = self.get(run_id)
        if not run:
            return None
        events, _ = run.events_since(0)
        lines = []
        for e in events:
            lvl = {"info": "INFO", "success": "OK  ", "warn": "WARN",
                   "error": "ERR "}.get(e.get("level", "info"), "INFO")
            node = f" [{e['node']}]" if e.get("node") else ""
            lines.append(f"{e.get('ts', '')} {lvl}{node} {e.get('message', '')}")
            if e.get("trace"):
                lines.append(e["trace"])
        return "\n".join(lines) + "\n"


def run_pipeline_logged(spec: dict, svc, log) -> dict:
    """run_pipeline with per-node events forwarded to `log`."""
    from .engine import _execute, _nodes
    ctx = {"service": svc, "limit": None, "writes": [], "log": log}
    out, errors = _execute(spec, ctx, collect_errors=True)
    nodes = _nodes(spec)
    counts = {nodes[nid].get("name") or nid:
              (int(len(o)) if hasattr(o, "__len__") and not isinstance(o, dict)
               else {p: int(len(d)) for p, d in o.items()})
              for nid, o in out.items() if o is not None}
    return {"name": spec.get("name"), "row_counts": counts,
            "writes": ctx.get("writes", []), "errors": errors,
            "ok": not errors}
