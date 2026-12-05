"""Dataset + column-level lineage graph.

Persisted at ``{app_dir}/lineage.json``. Nodes are ``"source.dataset"``
ids shared with the catalog. Each edge records *where data flows*:

    {
      "id": "...", "upstream": "crm.customers",
      "downstream": "dw.dim_customers",
      "job": "mapping:daily_sync",        # what moves the data
      "kind": "mapping" | "manual",
      "column_map": [{"src": "email", "tgt": "email_addr",
                      "transform": "lower(email)"}],
      "created_at": "..."
    }

Best practice this implements (OpenLineage-style):
  * edges carry the *job* that produces the flow — lineage answers
    "which pipeline moves this", not just "A -> B"
  * column_map makes lineage column-level — including transform
    expressions for derived columns
  * reconcile mappings auto-harvest into edges — lineage is captured
    as a by-product of work the tool already does, not double entry
  * cycles are rejected at write time
"""
from __future__ import annotations

import datetime
import uuid
from pathlib import Path
from typing import Optional

from .catalog import load_catalog, node_id
from ..core import jsonstore


def _utcnow() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(
        timespec="seconds")


def _path(app_dir: str) -> Path:
    return Path(app_dir) / "lineage.json"


def load_edges(app_dir: str) -> list[dict]:
    return jsonstore.read_json(_path(app_dir), {}).get("edges", [])


def save_edges(app_dir: str, edges: list[dict]) -> None:
    jsonstore.write_json(_path(app_dir),
                         {"version": 1, "edges": edges})


# ---------------------------------------------------------------------------
# Graph helpers
# ---------------------------------------------------------------------------
def _adjacency(edges: list[dict]) -> tuple[dict, dict]:
    """(down_map, up_map): node -> set of neighbors."""
    down_map: dict[str, set] = {}
    up_map: dict[str, set] = {}
    for e in edges:
        down_map.setdefault(e["upstream"], set()).add(e["downstream"])
        up_map.setdefault(e["downstream"], set()).add(e["upstream"])
    return down_map, up_map


def _reachable(start: str, adj: dict[str, set]) -> list[str]:
    """BFS — nodes reachable from `start` (excluding start), depth-first
    order stable by discovery."""
    seen, order, stack = {start}, [], [start]
    while stack:
        nxt = []
        for n in stack:
            for m in sorted(adj.get(n, ())):
                if m not in seen:
                    seen.add(m)
                    order.append(m)
                    nxt.append(m)
        stack = nxt
    return order


def _creates_cycle(edges: list[dict], upstream: str, downstream: str) -> bool:
    """Adding up->down creates a cycle iff `upstream` is already reachable
    from `downstream`."""
    down_map, _ = _adjacency(edges)
    return upstream in _reachable(downstream, down_map)


def _parse_node(node: str) -> tuple[str, str]:
    src, _, ds = node.partition(".")
    if not ds:
        raise ValueError(
            f"node '{node}' must be 'source.dataset' form")
    return src, ds


# ---------------------------------------------------------------------------
# Edge CRUD
# ---------------------------------------------------------------------------
def add_edge(app_dir: str, upstream: str, downstream: str,
             job: str = "manual", column_map: Optional[list] = None,
             kind: str = "manual") -> dict:
    """Insert or refresh an edge. Same (up, down, job) -> update in place.
    Rejects self-loops and cycles."""
    _parse_node(upstream)
    _parse_node(downstream)
    if upstream == downstream:
        raise ValueError("self-loop edges are not allowed")
    with jsonstore.lock_for(_path(app_dir)):
        edges = load_edges(app_dir)
        existing = next((e for e in edges
                         if e["upstream"] == upstream
                         and e["downstream"] == downstream
                         and e["job"] == job), None)
        if existing is None and _creates_cycle(edges, upstream, downstream):
            raise ValueError(
                f"edge {upstream} -> {downstream} would create a cycle")
        now = _utcnow()
        if existing is not None:
            existing["column_map"] = (column_map
                                      or existing.get("column_map") or [])
            existing["created_at"] = now
            save_edges(app_dir, edges)
            return existing
        edge = {
            "id": uuid.uuid4().hex[:12],
            "upstream": upstream, "downstream": downstream,
            "job": job, "kind": kind,
            "column_map": column_map or [],
            "created_at": now,
        }
        edges.append(edge)
        save_edges(app_dir, edges)
        return edge


def remove_edge(app_dir: str, edge_id: str) -> bool:
    with jsonstore.lock_for(_path(app_dir)):
        edges = load_edges(app_dir)
        kept = [e for e in edges if e["id"] != edge_id]
        if len(kept) == len(edges):
            return False
        save_edges(app_dir, kept)
        return True


def remove_edges_for_job(app_dir: str, job: str) -> int:
    """Drop all edges emitted by a job (e.g. a deleted mapping)."""
    with jsonstore.lock_for(_path(app_dir)):
        edges = load_edges(app_dir)
        kept = [e for e in edges if e["job"] != job]
        save_edges(app_dir, kept)
        return len(edges) - len(kept)


def edge_from_mapping(mapping) -> dict:
    """Convert a DatasetMapping into an edge payload — this is the
    auto-harvest: a reconcile mapping IS a lineage edge with a
    column-level map (transforms included)."""
    cmap = [{"src": getattr(c, "src", None), "tgt": c.tgt,
             "transform": getattr(c, "transform", None)}
            for c in (mapping.columns or [])]
    return {
        "upstream": node_id(mapping.source_a, mapping.dataset_a),
        "downstream": node_id(mapping.source_b, mapping.dataset_b),
        "job": f"mapping:{mapping.name}",
        "kind": "mapping",
        "column_map": cmap,
    }


def sync_mapping_edge(app_dir: str, mapping) -> dict:
    e = edge_from_mapping(mapping)
    return add_edge(app_dir, e["upstream"], e["downstream"],
                    job=e["job"], column_map=e["column_map"],
                    kind=e["kind"])


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------
def graph(app_dir: str) -> dict:
    """Whole graph: edges plus a node list enriched with catalog metadata
    (level/tier/owner) so the UI can render governed nodes differently."""
    edges = load_edges(app_dir)
    catalog = load_catalog(app_dir)
    nodes = {}
    for e in edges:
        nodes.setdefault(e["upstream"], {"id": e["upstream"]})
        nodes.setdefault(e["downstream"], {"id": e["downstream"]})
    for nid, n in nodes.items():
        src, _, ds = nid.partition(".")
        cat = catalog.get(nid)
        n.update({"source": src, "dataset": ds,
                  "in_catalog": cat is not None,
                  "level": (cat or {}).get("level", "internal"),
                  "tier": (cat or {}).get("tier"),
                  "owner": (cat or {}).get("owner")})
    return {"nodes": sorted(nodes.values(), key=lambda n: n["id"]),
            "edges": edges}


def upstream(app_dir: str, node: str) -> dict:
    """Everything that feeds `node`, nearest-first."""
    _, up_map = _adjacency(load_edges(app_dir))
    return {"node": node, "upstream": _reachable(node, up_map)}


def downstream(app_dir: str, node: str) -> dict:
    down_map, _ = _adjacency(load_edges(app_dir))
    return {"node": node, "downstream": _reachable(node, down_map)}


def impact(app_dir: str, node: str) -> dict:
    """Blast-radius analysis: every downstream node annotated with its
    catalog level/tier so "what breaks if this changes" includes
    sensitivity (a confidential gold asset downstream is a bigger deal
    than a bronze one)."""
    down_map, _ = _adjacency(load_edges(app_dir))
    catalog = load_catalog(app_dir)
    affected = []
    for nid in _reachable(node, down_map):
        cat = catalog.get(nid) or {}
        affected.append({"node": nid,
                         "level": cat.get("level", "internal"),
                         "tier": cat.get("tier"),
                         "owner": cat.get("owner"),
                         "in_catalog": nid in catalog})
    return {"node": node, "impact_count": len(affected),
            "affected": affected}


def column_lineage(app_dir: str, node: str) -> dict:
    """Column-level view for one node: which upstream columns feed its
    columns and which downstream columns its columns feed."""
    edges = load_edges(app_dir)
    feeds, feeds_into = {}, {}
    for e in edges:
        if e["downstream"] == node:
            for cm in e.get("column_map") or []:
                feeds.setdefault(cm.get("tgt"), []).append({
                    "from": f"{e['upstream']}.{cm.get('src')}",
                    "transform": cm.get("transform"),
                    "job": e["job"]})
        if e["upstream"] == node:
            for cm in e.get("column_map") or []:
                if cm.get("src"):
                    feeds_into.setdefault(cm["src"], []).append({
                        "to": f"{e['downstream']}.{cm.get('tgt')}",
                        "transform": cm.get("transform"),
                        "job": e["job"]})
    return {"node": node,
            "columns_fed": feeds,          # this node's cols <- upstream cols
            "columns_feeding": feeds_into}  # this node's cols -> downstream cols
