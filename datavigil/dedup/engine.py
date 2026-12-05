"""Semantic duplicate detection — the public entry point.

find_duplicates(df, columns, ...) builds a normalized key per record
(synonym-mapped, sorted tokens), finds candidate pairs by token
blocking, scores them, and unions matches into DuplicateClusters.
Operates on *distinct* records internally, so wide tables with heavy
repetition stay cheap.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Optional

import numpy as np
import pandas as pd

from ..core.models import DedupResult, DuplicateCluster
from .normalize import normalize, synonym_maps
from .match import _DSU, candidate_pairs, pair_reason, record_similarity


def find_duplicates(df: pd.DataFrame,
                    columns: Optional[list[str]] = None, *,
                    threshold: float = 0.85,
                    synonyms: Optional[dict] = None,
                    use_builtin_synonyms: bool = True,
                    domains: Optional[list[str]] = None,
                    weights: Optional[dict] = None,
                    max_block: int = 500,
                    max_pairs: int = 500_000,
                    max_clusters: Optional[int] = 500,
                    max_members: int = 50,
                    dataset: str = "") -> DedupResult:
    """Cluster rows whose `columns` are semantically equal.

    columns:   match on these columns (default: all). Multi-column
               records match on the weighted composite similarity.
    threshold: pair similarity needed to link two records (0..1).
    synonyms:  custom {alias: canonical} map, merged over the built-ins.
    domains:   built-in dictionaries to enable ("generic", "address",
               "business", "auto"); None = all.
    weights:   optional {column: weight} for the composite score.
    """
    cols = list(columns) if columns else list(df.columns)
    missing = [c for c in cols if c not in df.columns]
    if missing:
        raise KeyError(f"Column(s) not found: {missing}")
    n_rows = len(df)
    result = DedupResult(dataset=dataset, columns=cols,
                         threshold=threshold, rows_evaluated=n_rows)
    if n_rows == 0 or not cols:
        return result

    phrases, token_map = synonym_maps(synonyms, use_builtin_synonyms,
                                      domains)
    col_w = [float((weights or {}).get(c, 1.0)) for c in cols]

    # -- normalize every distinct record once -----------------------------
    df = df.reset_index(drop=True)
    sub = df[cols].astype("string")
    phrases_, tmap_ = phrases, token_map
    norm_cols = [sub[c].map(lambda v: normalize(v, phrases_, tmap_)
                           if pd.notna(v) else "")
                 for c in cols]
    raw_records = list(sub.itertuples(index=False, name=None))
    norm_tuples = list(zip(*(s.tolist() for s in norm_cols)))

    rec_id: dict[tuple, int] = {}
    rec_norm: list[tuple] = []
    rec_rows: list[list[int]] = []
    for i, (raw, nrm) in enumerate(zip(raw_records, norm_tuples)):
        key = tuple(None if pd.isna(v) else str(v) for v in raw)
        rid = rec_id.get(key)
        if rid is None:
            rid = len(rec_norm)
            rec_id[key] = rid
            rec_norm.append(nrm)
            rec_rows.append([])
        rec_rows[rid].append(i)
    result.distinct_records = len(rec_norm)

    # -- empty records (all match-columns blank) share one exact cluster --
    dsu = _DSU(len(rec_norm))
    empties = {r for r, nrm in enumerate(rec_norm) if not any(nrm)}
    for e in sorted(empties)[1:]:
        dsu.union(min(empties), e)
    candidate = [r for r in range(len(rec_norm)) if r not in empties]

    # -- candidate pairs -> score -> union --------------------------------
    pairs, truncated = candidate_pairs(
        [rec_norm[r] for r in candidate], max_block=max_block,
        max_pairs=max_pairs)
    result.candidate_pairs = len(pairs)
    result.pairs_truncated = truncated

    # pair indices are positions into `candidate`; map back to record ids.
    # match info is keyed by record id (not DSU root — roots change on union)
    matched: dict[int, dict] = {}
    for pa, pb in pairs:
        ra, rb = candidate[pa], candidate[pb]
        sim = record_similarity(rec_norm[ra], rec_norm[rb], col_w)
        if sim >= threshold and dsu.union(ra, rb):
            m = matched.setdefault(ra, {"score": 1.0, "reasons": set()})
            m["score"] = min(m["score"], sim)
            m["reasons"].add(pair_reason(rec_norm[ra], rec_norm[rb], sim))

    # -- assemble clusters -------------------------------------------------
    groups: dict[int, list[int]] = defaultdict(list)
    for r in range(len(rec_norm)):
        groups[dsu.find(r)].append(r)

    clusters: list[DuplicateCluster] = []
    dup_rows = semantic = 0
    for root, rids in groups.items():
        if len(rids) == 1 and len(rec_rows[rids[0]]) == 1:
            continue                      # singleton — not a duplicate
        rows = sorted(i for r in rids for i in rec_rows[r])
        freq = Counter()
        for r in rids:
            freq[r] = len(rec_rows[r])
        canon_rid = max(rids, key=lambda r: (freq[r], -r))
        raw = sub.iloc[rec_rows[canon_rid][0]]
        if len(cols) == 1:
            canonical = None if pd.isna(raw[cols[0]]) else raw[cols[0]]
        else:
            canonical = {c: (None if pd.isna(raw[c]) else raw[c])
                         for c in cols}
        distinct = len(rids)
        exact = distinct == 1
        m_score, m_reasons = 1.0, set()
        for r in rids:
            if r in matched:
                m_score = min(m_score, matched[r]["score"])
                m_reasons |= matched[r]["reasons"]
        reasons = (sorted(m_reasons) or
                   (["exact"] if exact else ["normalized/empty-equal"]))
        members = [{"row": i,
                    "value": ((None if pd.isna(sub.iloc[i][cols[0]])
                               else sub.iloc[i][cols[0]])
                              if len(cols) == 1 else
                              {c: (None if pd.isna(sub.iloc[i][c])
                                   else sub.iloc[i][c])
                               for c in cols})}
                   for i in rows[:max_members]]
        clusters.append(DuplicateCluster(
            cluster_id=len(clusters) + 1,
            canonical=canonical,
            size=len(rows), distinct_records=distinct, exact=exact,
            score=round(m_score, 4), match_reasons=reasons,
            member_rows=rows, members=members,
        ))
        dup_rows += len(rows)
        if not exact:
            semantic += 1

    clusters.sort(key=lambda c: (-c.size, c.cluster_id))
    for i, c in enumerate(clusters):
        c.cluster_id = i + 1
    result.clusters = (clusters if max_clusters is None
                       else clusters[:max_clusters])
    result.cluster_count = len(clusters)
    result.semantic_clusters = semantic
    result.duplicate_rows = dup_rows
    result.duplicate_row_pct = round(dup_rows / n_rows, 4) if n_rows else 0.0
    return result


def failed_row_mask(result: DedupResult, n_rows: int,
                    include_exact: bool = False) -> np.ndarray:
    """Boolean mask (positional) of rows belonging to duplicate clusters.

    include_exact=False flags only *semantic* clusters — rows whose values
    differ in raw form — leaving pure exact duplicates to the `unique` rule.
    """
    mask = np.zeros(n_rows, dtype=bool)
    for c in result.clusters:
        if include_exact or not c.exact:
            mask[c.member_rows] = True
    return mask
