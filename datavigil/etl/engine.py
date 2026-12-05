"""Pipeline DAG engine - validate-by-execution, preview, run, pseudocode.

Spec shape (persisted as JSON)::

    {
      "name": "orders_etl",
      "nodes": [{"id": "n1", "type": "source", "name": "orders",
                 "config": {...}, "pos": {"x": 60, "y": 80}}],
      "edges": [{"from": "n1", "to": "n2",
                 "from_port": null,        # router: group name
                 "to_port": null}]         # joiner: 0=master, 1=detail
    }

Validation is *executable*: after structural checks (DAG, arity,
required config, reachability) the pipeline is run against a sample of
each source - an expression that doesn't parse, a join key that doesn't
exist, a lookup dataset that can't load all surface as concrete errors
on the node that failed. A green validate means it ran, not just that
it looked right.
"""
from __future__ import annotations

import itertools
import json
from typing import Optional

import pandas as pd

from .components import COMPONENTS, _req


# ---------------------------------------------------------------------------
# spec helpers
# ---------------------------------------------------------------------------
def _nodes(spec: dict) -> dict[str, dict]:
    return {n["id"]: n for n in spec.get("nodes", [])}


def _in_edges(spec: dict, node_id: str) -> list[dict]:
    es = [e for e in spec.get("edges", []) if e["to"] == node_id]
    # joiner port order matters: to_port sorts inputs (master first)
    return sorted(es, key=lambda e: (e.get("to_port") is None,
                                     e.get("to_port") or 0))


def _out_edges(spec: dict, node_id: str) -> list[dict]:
    return [e for e in spec.get("edges", []) if e["from"] == node_id]


def topo_order(spec: dict) -> list[str]:
    """Kahn's algorithm; raises ValueError listing nodes in the cycle."""
    nodes = _nodes(spec)
    edges = spec.get("edges", [])
    indeg = {nid: 0 for nid in nodes}
    for e in edges:
        if e["to"] in indeg:
            indeg[e["to"]] += 1
    queue = [n for n, d in indeg.items() if d == 0]
    order = []
    while queue:
        nid = queue.pop(0)
        order.append(nid)
        for e in _out_edges(spec, nid):
            t = e["to"]
            if t in indeg:
                indeg[t] -= 1
                if indeg[t] == 0:
                    queue.append(t)
    if len(order) != len(indeg):
        cyclic = sorted(n for n, d in indeg.items() if d > 0)
        raise ValueError(f"pipeline has a cycle involving: {cyclic}")
    return order


def _reachable_from_sources(spec: dict) -> set:
    nodes = _nodes(spec)
    srcs = [n["id"] for n in nodes.values() if n["type"] == "source"]
    seen = set(srcs)
    frontier = list(srcs)
    while frontier:
        nxt = []
        for nid in frontier:
            for e in _out_edges(spec, nid):
                if e["to"] not in seen:
                    seen.add(e["to"])
                    nxt.append(e["to"])
        frontier = nxt
    return seen


# ---------------------------------------------------------------------------
# execution
# ---------------------------------------------------------------------------
def _rows(obj) -> object:
    """Row count of a node output - int for a frame, {group: n} for routers."""
    if isinstance(obj, dict):
        return {k: int(len(v)) for k, v in obj.items()}
    if isinstance(obj, pd.DataFrame):
        return int(len(obj))
    return 0


def _execute(spec: dict, ctx: dict,
             collect_errors: bool) -> tuple[dict, list]:
    """Run the DAG. Returns ({node_id: df|dict[str,df]}, errors[]).

    collect_errors=True records per-node failures and keeps walking
    (validation mode); False raises on the first failure (run mode).

    When ctx carries a ``log`` callable it receives one event dict per
    node lifecycle step (start/success/error/skipped) - this is what
    powers the Informatica-style run monitor."""
    nodes = _nodes(spec)
    order = topo_order(spec)                      # raises on cycles
    out: dict[str, object] = {}
    errors: list[dict] = []
    log = ctx.get("log")

    def emit(level: str, event: str, node: dict, **kw):
        if log:
            log({"level": level, "event": event,
                 "node": node.get("name") or node["id"],
                 "type": node["type"], **kw})

    for nid in order:
        node = nodes[nid]
        ctype = node["type"]
        comp = COMPONENTS.get(ctype)
        if comp is None:
            errors.append({"node": node.get("name") or nid, "type": ctype,
                           "message": f"unknown component type '{ctype}'"})
            emit("error", "node_error", node,
                 message=f"unknown component type '{ctype}'")
            continue
        inputs = []
        edge_problem = None
        for e in _in_edges(spec, nid):
            up = out.get(e["from"])
            if up is None:
                inputs.append(None)
                continue
            if isinstance(up, dict):              # multi-output node
                port = e.get("from_port") or "default"
                if port not in up:
                    msg = (f"edge references output group "
                           f"'{port}' which upstream "
                           f"'{e['from']}' doesn't emit "
                           f"(has {sorted(up)})")
                    errors.append({"node": node.get("name") or nid,
                                   "type": ctype, "message": msg})
                    edge_problem = msg
                    inputs.append(None)
                    continue
                inputs.append(up[port])
            else:
                inputs.append(up)
        if edge_problem:
            emit("error", "node_error", node, message=edge_problem)
        if any(i is None for i in inputs):
            emit("warn", "node_skipped", node,
                 message="skipped - upstream node failed or produced no output")
            continue
        rows_in = sum(len(d) for d in inputs if isinstance(d, pd.DataFrame))
        emit("info", "node_start", node, rows_in=int(rows_in),
             message=f"started ({int(rows_in)} row(s) in)")
        import time as _time
        t0 = _time.monotonic()
        writes_before = len(ctx.get("writes", []))
        try:
            out[nid] = comp["apply"](inputs, node.get("config") or {}, ctx)
            ms = round((_time.monotonic() - t0) * 1000, 1)
            ro = _rows(out[nid])
            kw = {"rows_in": int(rows_in), "rows_out": ro, "ms": ms}
            new_writes = ctx.get("writes", [])[writes_before:]
            if new_writes:
                kw["writes"] = new_writes
                tgt = new_writes[-1]
                kw["message"] = (
                    f"loaded {tgt.get('rows')} row(s) into "
                    f"{tgt.get('table') or tgt.get('path')}"
                    + (f" [{tgt.get('load_type') or tgt.get('if_exists')}]"
                       if (tgt.get('load_type') or tgt.get('if_exists')) else "")
                    + f" in {ms} ms")
                if tgt.get("inserted") is not None:
                    kw["message"] += (f" - {tgt['inserted']} inserted, "
                                      f"{tgt.get('updated', 0)} updated")
            else:
                kw["message"] = f"success - {ro if isinstance(ro, int) else sum(ro.values())} row(s) out in {ms} ms"
            emit("success", "node_success", node, **kw)
        except Exception as ex:
            ms = round((_time.monotonic() - t0) * 1000, 1)
            errors.append({"node": node.get("name") or nid,
                           "type": ctype, "message": str(ex)})
            emit("error", "node_error", node, ms=ms, rows_in=int(rows_in),
                 message=f"FAILED after {ms} ms: {ex}")
            if not collect_errors:
                raise
    return out, errors


# ---------------------------------------------------------------------------
# validate / preview / run
# ---------------------------------------------------------------------------
def validate(spec: dict, svc, sample: int = 500) -> dict:
    """Full check: static (structure/config) + executable (sample run).

    Returns {"valid": bool, "errors": [...], "warnings": [...],
             "schemas": {node: [columns]}, "row_counts": {node: n}}."""
    nodes = _nodes(spec)
    edges = spec.get("edges", [])
    errors: list[dict] = []
    warnings: list[dict] = []

    if not nodes:
        return {"valid": False,
                "errors": [{"node": None, "type": None,
                            "message": "pipeline has no nodes"}],
                "warnings": [], "schemas": {}, "row_counts": {}}

    names = [n.get("name") or n["id"] for n in nodes.values()]
    dupes = {n for n in names if names.count(n) > 1}
    if dupes:
        errors.append({"node": None, "type": None,
                       "message": f"duplicate node names: {sorted(dupes)}"})

    for n in nodes.values():
        ctype = n["type"]
        comp = COMPONENTS.get(ctype)
        if comp is None:
            errors.append({"node": n.get("name"), "type": ctype,
                           "message": f"unknown component type '{ctype}'"})
            continue
        ins = len(_in_edges(spec, n["id"]))
        lo, hi = comp["inputs"]
        if ins < lo:
            errors.append({"node": n.get("name"), "type": ctype,
                           "message": f"needs {lo} input(s), has {ins}"})
        if hi is not None and ins > hi:
            errors.append({"node": n.get("name"), "type": ctype,
                           "message": f"accepts at most {hi} input(s), "
                                      f"has {ins}"})
        for key in comp.get("required") or []:
            v = (n.get("config") or {}).get(key)
            if v is None or v == "" or v == []:
                errors.append({"node": n.get("name"), "type": ctype,
                               "message": f"missing required config "
                                          f"'{key}'"})

    for e in edges:
        for end in ("from", "to"):
            if e[end] not in nodes:
                errors.append({"node": None, "type": None,
                               "message": f"edge endpoint '{e[end]}' "
                                          f"not a node"})

    n_sources = sum(1 for n in nodes.values() if n["type"] == "source")
    if n_sources == 0:
        errors.append({"node": None, "type": None,
                       "message": "pipeline needs at least one source"})
    if not any(n["type"] == "target" for n in nodes.values()):
        warnings.append({"node": None, "type": None,
                         "message": "no target - nothing is written "
                                    "(fine for preview/validation)"})

    reachable = _reachable_from_sources(spec)
    for n in nodes.values():
        if n["id"] not in reachable:
            warnings.append({"node": n.get("name"), "type": n["type"],
                             "message": "node is not connected to any "
                                        "source - it will never run"})

    try:
        order = topo_order(spec)
    except ValueError as ex:
        return {"valid": False,
                "errors": errors + [{"node": None, "type": None,
                                     "message": str(ex)}],
                "warnings": warnings, "schemas": {}, "row_counts": {}}

    # ---- executable validation: run each node on a data sample ----
    ctx = {"service": svc, "limit": int(sample), "writes": [],
           "dry_run": True}                    # targets must not write
    out, exec_errors = _execute(spec, ctx, collect_errors=True)
    # static check may already have reported a node (e.g. unknown type) -
    # drop duplicate exec-phase errors for the same node+type
    seen = {(e.get("node"), e.get("type"), e.get("message")) for e in errors}
    exec_errors = [e for e in exec_errors
                   if (e.get("node"), e.get("type"),
                       e.get("message")) not in seen]
    schemas, counts = {}, {}
    for nid in order:
        o = out.get(nid)
        if isinstance(o, pd.DataFrame):
            schemas[nodes[nid].get("name") or nid] = list(o.columns)
            counts[nodes[nid].get("name") or nid] = int(len(o))
        elif isinstance(o, dict):
            schemas[nodes[nid].get("name") or nid] = {
                port: list(df.columns) for port, df in o.items()}
            counts[nodes[nid].get("name") or nid] = {
                port: int(len(df)) for port, df in o.items()}
    return {"valid": not errors and not exec_errors,
            "errors": errors + exec_errors,
            "warnings": warnings,
            "schemas": schemas, "row_counts": counts,
            "sample": int(sample)}


def preview(spec: dict, svc, sample: int = 500,
            rows: int = 25) -> dict:
    """Per-node sample output for the designer: columns + first rows."""
    ctx = {"service": svc, "limit": int(sample), "writes": [],
           "dry_run": True}
    out, errors = _execute(spec, ctx, collect_errors=True)
    nodes = _nodes(spec)
    views = {}
    for nid, o in out.items():
        label = nodes[nid].get("name") or nid
        frames = o if isinstance(o, dict) else {None: o}
        for port, df in frames.items():
            key = f"{label}:{port}" if port else label
            views[key] = {
                "columns": list(df.columns),
                "row_count": int(len(df)),
                # pandas' own serializer: NaN/NaT -> null, Timestamps ->
                # ISO strings - safe for JSON responses the UI renders
                "rows": json.loads(df.head(rows).to_json(
                    orient="records", date_format="iso")),
            }
    return {"views": views, "errors": errors, "sample": int(sample)}


def run_pipeline(spec: dict, svc, limit: Optional[int] = None) -> dict:
    """Execute for real - targets with mode file/dataset write."""
    ctx = {"service": svc, "limit": limit, "writes": []}
    out, errors = _execute(spec, ctx, collect_errors=True)
    nodes = _nodes(spec)
    counts = {nodes[nid].get("name") or nid:
              (int(len(o)) if isinstance(o, pd.DataFrame)
               else {p: int(len(d)) for p, d in o.items()})
              for nid, o in out.items() if o is not None}
    return {"name": spec.get("name"),
            "row_counts": counts,
            "writes": ctx.get("writes", []),
            "errors": errors,
            "ok": not errors}


# ---------------------------------------------------------------------------
# pseudocode export
# ---------------------------------------------------------------------------
_VERBS = {
    "source": "LOAD", "target": "WRITE", "expression": "DERIVE",
    "filter": "FILTER", "sorter": "SORT", "rank": "RANK",
    "sequence": "SEQUENCE", "select": "SELECT", "lookup": "LOOKUP",
    "joiner": "JOIN", "union": "UNION", "router": "ROUTE",
    "aggregator": "AGGREGATE", "dedup": "DEDUP", "pivot": "PIVOT",
    "unpivot": "UNPIVOT",
}


def _node_pseudo(node: dict, ins: list[str]) -> str:
    t, cfg = node["type"], node.get("config") or {}
    name = node.get("name") or node["id"]
    verb = _VERBS.get(t, t.upper())
    src = ins[0] if ins else "…"
    if t == "source":
        return f"{name} := LOAD {cfg.get('source')}.{cfg.get('dataset')}"
    if t == "target":
        mode = cfg.get("mode", "preview")
        dest = cfg.get("path") or cfg.get("dataset") or mode
        return f"WRITE {src} -> {name} [{dest}]"
    if t == "expression":
        cols = ", ".join(f"{c.get('name')} = {c.get('expr')}"
                         for c in cfg.get("columns") or [])
        return f"{name} := DERIVE {src} SET {cols}"
    if t == "filter":
        return f"{name} := FILTER {src} WHERE {cfg.get('condition')}"
    if t == "sorter":
        ords = ", ".join(f"{c} {o}"
                         for c, o in zip(cfg.get("by") or [],
                                         cfg.get("order") or []))
        return f"{name} := SORT {src} BY {ords}"
    if t == "rank":
        g = f" WITHIN ({', '.join(cfg.get('group_by') or [])})" \
            if cfg.get("group_by") else ""
        top = f" TOP {cfg['top_n']}" if cfg.get("top_n") else ""
        return (f"{name} := RANK {src} BY {cfg.get('by')}{g}"
                f" AS {cfg.get('as', '_rank')}{top}")
    if t == "sequence":
        return f"{name} := SEQUENCE {src} AS {cfg.get('as', 'seq_id')} " \
               f"START {cfg.get('start', 1)}"
    if t == "select":
        parts = []
        if cfg.get("columns"):
            parts.append("KEEP " + ", ".join(cfg["columns"]))
        if cfg.get("rename"):
            parts.append("RENAME " + ", ".join(
                f"{a}->{b}" for a, b in cfg["rename"].items()))
        if cfg.get("drop"):
            parts.append("DROP " + ", ".join(cfg["drop"]))
        return f"{name} := SELECT {src} {'; '.join(parts)}"
    if t == "lookup":
        rk = cfg.get("ref_key") or cfg.get("key")
        ret = (f" RETURNING {', '.join(cfg['return_columns'])}"
               if cfg.get("return_columns") else "")
        return (f"{name} := LOOKUP {src} ON {cfg.get('key')} = "
                f"{cfg.get('source')}.{cfg.get('dataset')}.{rk}{ret}")
    if t == "joiner":
        dk = cfg.get("detail_key") or cfg.get("master_key")
        return (f"{name} := JOIN {ins[0]} {cfg.get('how','inner')} "
                f"{ins[1] if len(ins) > 1 else '…'} "
                f"ON {cfg.get('master_key')} = {dk}")
    if t == "union":
        return f"{name} := UNION {', '.join(ins)}"
    if t == "router":
        gs = "; ".join(f"{g['name']} IF {g['condition']}"
                       for g in cfg.get("groups") or [])
        return f"{name} := ROUTE {src} GROUPS {gs} ELSE default"
    if t == "aggregator":
        gb = f" GROUP BY {', '.join(cfg.get('group_by') or [])}" \
            if cfg.get("group_by") else ""
        ag = ", ".join(f"{a.get('as') or a['col']+'_'+a['op']} = "
                       f"{a['op']}({a['col']})"
                       for a in cfg.get("aggs") or [])
        return f"{name} := AGGREGATE {src}{gb} : {ag}"
    if t == "dedup":
        mode = cfg.get("mode", "exact")
        cols = ", ".join(cfg.get("columns") or ["<all>"])
        return (f"{name} := DEDUP {src} [{mode}] ON {cols}"
                + (f" threshold {cfg['threshold']}"
                   if mode == "semantic" else ""))
    if t == "pivot":
        return (f"{name} := PIVOT {src} INDEX {cfg.get('index')} "
                f"COLS {cfg.get('columns')} "
                f"VALS {cfg.get('values')} AGG {cfg.get('agg','sum')}")
    if t == "unpivot":
        return (f"{name} := UNPIVOT {src} ID {', '.join(cfg.get('id_vars') or [])} "
                f"VALS {', '.join(cfg.get('value_vars') or ['<rest>'])}")
    return f"{name} := {verb} {src}"


def pseudocode(spec: dict) -> str:
    """Ordered, human-readable steps - one line per node in DAG order."""
    nodes = _nodes(spec)
    order = topo_order(spec)
    ins = {nid: [nodes[e["from"]].get("name") or e["from"]
                 for e in _in_edges(spec, nid)] for nid in order}
    lines = [f"PIPELINE {spec.get('name', 'unnamed')}", ""]
    for i, nid in enumerate(order, 1):
        lines.append(f"{i:>2}. {_node_pseudo(nodes[nid], ins[nid])}")
    if not any(nodes[n]["type"] == "target" for n in order):
        lines += ["", "-- note: no target; nothing is persisted"]
    return "\n".join(lines)
