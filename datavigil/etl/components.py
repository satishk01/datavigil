"""ETL component registry — the vocabulary of the visual designer.

Modeled on Informatica's transformation palette: each component is a
typed node in a pipeline DAG. The registry entry declares:

  label        UI display name
  inputs       (min, max) upstream connections — max None = unbounded
  multi_out    True -> emits {output_name: df} (router); edges carry
               `from_port` = the output name
  required     config keys that must be present and non-empty
  apply(dfs, config, ctx) -> df | dict[str, df]
               dfs = upstream frames in edge order (port-ordered);
               ctx  = {"service": DataVigilService, "limit": int}

Every transform is a pandas op — the same engine validates (on a data
sample), previews, and executes, so "validated" means it *ran*.
"""
from __future__ import annotations

from typing import Optional

import pandas as pd


def _req(config: dict, key: str):
    v = config.get(key)
    if v is None or v == "":
        raise ValueError(f"missing required config '{key}'")
    return v


# ---------------------------------------------------------------------------
# endpoints
# ---------------------------------------------------------------------------
def _source(dfs, cfg, ctx):
    svc = ctx["service"]
    source = _req(cfg, "source")
    dataset = _req(cfg, "dataset")
    return svc.load(source, dataset, limit=cfg.get("limit") or ctx["limit"])


def _target(dfs, cfg, ctx):
    df = dfs[0]
    mode = cfg.get("mode", "preview")
    dry = ctx.get("dry_run")
    if mode == "file":
        out = _req(cfg, "path")
        if not dry:
            fmt = cfg.get("format") or ("parquet" if out.endswith(".parquet")
                                        else "csv")
            if fmt == "parquet":
                df.to_parquet(out, index=False)
            else:
                df.to_csv(out, index=False)
            ctx.setdefault("writes", []).append(
                {"path": out, "rows": len(df)})
    elif mode == "dataset":
        # registered file-backed target (data sink the catalog can see)
        out = _req(cfg, "path")
        if not dry:
            df.to_csv(out, index=False)
            ctx.setdefault("writes", []).append(
                {"path": out, "rows": len(df)})
    elif mode == "table":
        # write into a registered source's dataset — DB table (RDS via
        # SQLAlchemy), file or S3 target.
        # Informatica-style load types: insert | truncate | upsert | fail
        # (legacy if_exists = append|replace|fail still accepted)
        source = _req(cfg, "source"); dataset = _req(cfg, "dataset")
        legacy = {"append": "insert", "replace": "truncate", "fail": "fail"}
        load_type = cfg.get("load_type") or legacy.get(
            cfg.get("if_exists", "append"), "insert")
        if load_type not in ("insert", "truncate", "upsert", "fail"):
            raise ValueError(
                f"load_type must be insert|truncate|upsert|fail, got {load_type!r}")
        keys = cfg.get("keys") or []
        if load_type == "upsert" and not keys:
            raise ValueError("upsert needs config keys=[key columns]")
        conn_mode = {"insert": "append", "truncate": "replace",
                     "upsert": "upsert", "fail": "fail"}[load_type]
        svc = ctx["service"]
        svc.list_datasets(source)   # proves the target is reachable
        if not dry:
            res = svc.save_dataset(source, dataset, df,
                                   mode=conn_mode, keys=keys or None)
            write = {"table": f"{source}.{dataset}",
                     "rows": res["rows"] if isinstance(res, dict) else res,
                     "load_type": load_type,
                     "if_exists": conn_mode}
            if isinstance(res, dict):
                write["inserted"] = res.get("inserted")
                write["updated"] = res.get("updated")
            if keys:
                write["keys"] = list(keys)
            ctx.setdefault("writes", []).append(write)
    # mode == "preview": no-op sink — result is shown, not written
    return df


# ---------------------------------------------------------------------------
# row ops
# ---------------------------------------------------------------------------
def _expression(dfs, cfg, ctx):
    df = dfs[0].copy()
    for item in cfg.get("columns") or []:
        name, expr = item.get("name"), item.get("expr")
        if not name or not expr:
            raise ValueError("expression entries need {name, expr}")
        df[name] = df.eval(expr)
    return df


def _filter(dfs, cfg, ctx):
    return dfs[0].query(_req(cfg, "condition"))


def _sorter(dfs, cfg, ctx):
    by = cfg.get("by")
    if not by:
        raise ValueError("missing required config 'by'")
    order = cfg.get("order") or ["asc"] * len(by)
    return dfs[0].sort_values(
        list(by), ascending=[o != "desc" for o in order],
        kind="stable", ignore_index=True)


def _rank(dfs, cfg, ctx):
    df = dfs[0].copy()
    by = _req(cfg, "by")
    group = cfg.get("group_by") or []
    ascending = cfg.get("order", "desc") != "desc"
    if group:
        df[cfg.get("as", "_rank")] = df.groupby(group)[by].rank(
            method="dense", ascending=ascending)
    else:
        df[cfg.get("as", "_rank")] = df[by].rank(
            method="dense", ascending=ascending)
    top_n = cfg.get("top_n")
    if top_n:
        return df[df[cfg.get("as", "_rank")] <= int(top_n)]
    return df


def _sequence(dfs, cfg, ctx):
    df = dfs[0].copy()
    col = cfg.get("as") or "seq_id"
    start = int(cfg.get("start", 1))
    df[col] = range(start, start + len(df))
    return df


def _select(dfs, cfg, ctx):
    df = dfs[0]
    keep = cfg.get("columns")
    if keep:
        df = df[list(keep)]
    ren = cfg.get("rename") or {}
    if ren:
        df = df.rename(columns=ren)
    drop = cfg.get("drop") or []
    if drop:
        df = df.drop(columns=[c for c in drop if c in df.columns])
    return df.reset_index(drop=True)


# ---------------------------------------------------------------------------
# set / multi-input ops
# ---------------------------------------------------------------------------
def _lookup(dfs, cfg, ctx):
    """Left-join enrich from a reference dataset (Informatica Lookup —
    passive: unmatched rows pass through with nulls)."""
    svc = ctx["service"]
    ref = svc.load(_req(cfg, "source"), _req(cfg, "dataset"),
                   limit=cfg.get("ref_limit") or ctx["limit"])
    left_on = _req(cfg, "key")
    right_on = cfg.get("ref_key") or left_on
    ret_cols = cfg.get("return_columns")
    if ret_cols:
        ref = ref[list(dict.fromkeys([right_on] + list(ret_cols)))]
    return dfs[0].merge(ref, how="left",
                        left_on=left_on, right_on=right_on,
                        suffixes=("", "_ref"))


def _joiner(dfs, cfg, ctx):
    if len(dfs) < 2:
        raise ValueError("joiner needs two inputs (master + detail)")
    how = cfg.get("how", "inner")
    if how not in ("inner", "left", "right", "outer"):
        raise ValueError(f"how must be inner|left|right|outer, got {how!r}")
    left_on = _req(cfg, "master_key")
    right_on = cfg.get("detail_key") or left_on
    return dfs[0].merge(dfs[1], how=how, left_on=left_on,
                        right_on=right_on, suffixes=("", "_d"))


def _union(dfs, cfg, ctx):
    if len(dfs) < 2:
        raise ValueError("union needs at least two inputs")
    return pd.concat(dfs, ignore_index=True,
                     sort=bool(cfg.get("align_columns", True)))


def _router(dfs, cfg, ctx):
    """One input -> named output groups by conditions (Informatica
    Router). Rows matching no group go to 'default'."""
    groups = cfg.get("groups") or []
    if not groups:
        raise ValueError("router needs config.groups = [{name, condition}]")
    df = dfs[0]
    out, matched = {}, pd.Series(False, index=df.index)
    for g in groups:
        mask = df.eval(g["condition"])
        out[g["name"]] = df[mask]
        matched |= mask
    out["default"] = df[~matched]
    return out


# ---------------------------------------------------------------------------
# aggregates / reshape
# ---------------------------------------------------------------------------
_OPS = {"sum": "sum", "count": "count", "avg": "mean", "mean": "mean",
        "min": "min", "max": "max", "first": "first", "last": "last",
        "nunique": "nunique", "std": "std", "median": "median"}


def _aggregator(dfs, cfg, ctx):
    df = dfs[0]
    group_by = cfg.get("group_by") or []
    aggs = cfg.get("aggs") or []
    if not aggs:
        raise ValueError("aggregator needs config.aggs = "
                         "[{col, op, as}]")
    if group_by:
        grp = df.groupby(list(group_by), dropna=False)
    else:
        grp = df.groupby(lambda i: 0)          # grand total
    spec = {}
    for a in aggs:
        op = _OPS.get(a.get("op"))
        if op is None:
            raise ValueError(f"unknown agg op {a.get('op')!r} — "
                             f"choose from {sorted(_OPS)}")
        spec[a.get("as") or f"{a['col']}_{a['op']}"] = (a["col"], op)
    res = grp.agg(**spec).reset_index()
    return res[res.columns[:-1]].dropna(how="all").join(res.iloc[:, -1]) \
        if not group_by and len(res) and res.iloc[0, 0] == 0 else res


def _dedup(dfs, cfg, ctx):
    """Exact or semantic de-dup — mode='semantic' reuses the dedup
    engine and keeps each cluster's canonical row."""
    df = dfs[0]
    cols = cfg.get("columns")
    if cfg.get("mode", "exact") == "semantic":
        from ..dedup import find_duplicates
        res = find_duplicates(
            df, columns=cols or list(df.columns),
            threshold=cfg.get("threshold", 0.85),
            synonyms=cfg.get("synonyms"), domains=cfg.get("domains"))
        drop = pd.Series(False, index=df.index)
        for c in res.clusters:
            drop.iloc[c.member_rows[1:]] = True   # keep first member
        return df[~drop].reset_index(drop=True)
    return df.drop_duplicates(subset=cols).reset_index(drop=True)


def _pivot(dfs, cfg, ctx):
    df = dfs[0]
    op = _OPS.get(cfg.get("agg", "sum"), "sum")
    return df.pivot_table(index=_req(cfg, "index"),
                          columns=_req(cfg, "columns"),
                          values=_req(cfg, "values"),
                          aggfunc=op).reset_index()


def _unpivot(dfs, cfg, ctx):
    df = dfs[0]
    return df.melt(id_vars=cfg.get("id_vars") or [],
                   value_vars=cfg.get("value_vars"),
                   var_name=cfg.get("name_col", "name"),
                   value_name=cfg.get("value_col", "value"))


# ---------------------------------------------------------------------------
# registry
# ---------------------------------------------------------------------------
COMPONENTS: dict[str, dict] = {
    "source":     {"label": "Source", "inputs": (0, 0), "apply": _source,
                   "required": ["source", "dataset"],
                   "desc": "load a registered dataset or file"},
    "target":     {"label": "Target", "inputs": (1, 1), "apply": _target,
                   "required": [],
                   "desc": "write out: mode = preview | file | dataset | table"
                           " (table: source+dataset, load_type insert|truncate|upsert)"},
    "expression": {"label": "Expression", "inputs": (1, 1),
                   "apply": _expression,
                   "required": ["columns"],
                   "desc": "derived columns: [{name, expr}] (pandas eval)"},
    "filter":     {"label": "Filter", "inputs": (1, 1), "apply": _filter,
                   "required": ["condition"],
                   "desc": "keep rows where condition is true"},
    "sorter":     {"label": "Sorter", "inputs": (1, 1), "apply": _sorter,
                   "required": ["by"],
                   "desc": "order rows: by=[cols], order=[asc|desc]"},
    "rank":       {"label": "Rank", "inputs": (1, 1), "apply": _rank,
                   "required": ["by"],
                   "desc": "dense rank by value, optional group_by + top_n"},
    "sequence":   {"label": "Sequence", "inputs": (1, 1), "apply": _sequence,
                   "required": [],
                   "desc": "add a surrogate key column (1..N)"},
    "select":     {"label": "Select/Rename", "inputs": (1, 1),
                   "apply": _select, "required": [],
                   "desc": "project/rename/drop columns"},
    "lookup":     {"label": "Lookup", "inputs": (1, 1), "apply": _lookup,
                   "required": ["source", "dataset", "key"],
                   "desc": "left-join enrich from a reference dataset"},
    "joiner":     {"label": "Joiner", "inputs": (2, 2), "apply": _joiner,
                   "required": ["master_key"],
                   "desc": "join two flows: inner|left|right|outer"},
    "union":      {"label": "Union", "inputs": (2, None), "apply": _union,
                   "required": [],
                   "desc": "concatenate flows (columns aligned)"},
    "router":     {"label": "Router", "inputs": (1, 1), "apply": _router,
                   "multi_out": True, "required": ["groups"],
                   "desc": "split into named groups by conditions + default"},
    "aggregator": {"label": "Aggregator", "inputs": (1, 1),
                   "apply": _aggregator, "required": ["aggs"],
                   "desc": "group-by + sum/count/avg/min/max/…"},
    "dedup":      {"label": "De-dup", "inputs": (1, 1), "apply": _dedup,
                   "required": [],
                   "desc": "drop duplicates — mode exact | semantic"},
    "pivot":      {"label": "Pivot", "inputs": (1, 1), "apply": _pivot,
                   "required": ["index", "columns", "values"],
                   "desc": "rows to columns cross-tab"},
    "unpivot":    {"label": "Unpivot", "inputs": (1, 1), "apply": _unpivot,
                   "required": ["id_vars"],
                   "desc": "columns to rows (melt)"},
}


def component_catalog() -> list[dict]:
    """Palette metadata for the designer UI."""
    return [{"type": t, "label": c["label"], "desc": c["desc"],
             "min_inputs": c["inputs"][0],
             "max_inputs": c["inputs"][1],
             "multi_out": bool(c.get("multi_out")),
             "required": c.get("required") or []}
            for t, c in COMPONENTS.items()]
