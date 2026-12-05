"""Candidate blocking, pairwise similarity, and record clustering.

Blocking: inverted index over normalized tokens — records sharing a
sufficiently-rare token become candidate pairs (avoids O(n^2) on large
datasets). Similarity: per-column blend of token Jaccard + edit ratio,
weighted into a composite record score. Clustering: union-find over
matched pairs gives transitive duplicate clusters ("Tundra 4X4" ~
"Tundra 4WD" ~ "Tundra Four Wheel Drive" -> one cluster).
"""
from __future__ import annotations

import difflib
from collections import defaultdict

try:                                  # C-accelerated Ratcliff-Obershelp;
    from rapidfuzz import fuzz as _rfuzz          # ~50x faster than difflib

    def _edit_ratio(a: str, b: str) -> float:
        return _rfuzz.ratio(a, b) / 100.0
except ImportError:                   # fallback: identical algorithm, pure python
    def _edit_ratio(a: str, b: str) -> float:
        return difflib.SequenceMatcher(None, a, b).ratio()

from typing import Optional


class _DSU:
    """Union-find with path compression."""
    def __init__(self, n: int):
        self.parent = list(range(n))

    def find(self, x: int) -> int:
        p = self.parent
        while p[x] != x:
            p[x] = p[p[x]]
            x = p[x]
        return x

    def union(self, a: int, b: int) -> bool:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return False
        self.parent[rb] = ra
        return True


def _numeric(v: str) -> Optional[float]:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _token_align(ta: list[str], tb: list[str]) -> float:
    """Symmetric token alignment (Monge-Elkan): each token's best fuzzy
    match in the other list, averaged. Handles typos inside tokens
    ('jonathan'~'jonathon') far better than strict set Jaccard."""
    if not ta or not tb:
        return 0.0
    fwd = sum(max(_edit_ratio(t, u) for u in tb) for t in ta) / len(ta)
    rev = sum(max(_edit_ratio(t, u) for u in ta) for t in tb) / len(tb)
    return (fwd + rev) / 2


def col_similarity(a: str, b: str) -> float:
    """0..1 similarity between two *normalized* column strings."""
    if a == b:
        return 1.0
    na, nb = _numeric(a), _numeric(b)
    if na is not None and nb is not None:
        return 1.0 if na == nb else 0.0
    align = _token_align(a.split(), b.split())
    r = _edit_ratio(a, b)
    return 0.65 * align + 0.35 * r


def record_similarity(norm_a: tuple, norm_b: tuple,
                      weights: list[float]) -> float:
    """Weighted mean of per-column similarity.

    Columns empty on both sides are skipped; a column empty on one side
    contributes 0 (missing info weakens, but does not zero, the match).
    """
    total = wsum = 0.0
    for i, (a, b) in enumerate(zip(norm_a, norm_b)):
        if not a and not b:
            continue
        w = weights[i]
        wsum += w
        if a and b:
            total += w * col_similarity(a, b)
    return total / wsum if wsum else 0.0


def pair_reason(norm_a: tuple, norm_b: tuple, sim: float) -> str:
    if all(a == b for a, b in zip(norm_a, norm_b)):
        return "normalized/synonym-equal"
    return f"fuzzy {sim:.2f}"


def candidate_pairs(norm_records: list[tuple], *,
                    max_block: int = 500,
                    max_pairs: int = 500_000) -> tuple[list, bool]:
    """Token-blocking candidate pairs over distinct normalized records.

    A record's block keys are its distinct tokens across all columns.
    Tokens shared by more than `max_block` records are too common to be
    useful blockers and are skipped (e.g. "st" in address data).
    Returns (sorted pair list, truncated flag).
    """
    index: dict[str, list[int]] = defaultdict(list)
    for rid, nrm in enumerate(norm_records):
        toks = set()
        for col in nrm:
            toks.update(col.split())
        for t in toks:
            index[t].append(rid)

    pairs: set[tuple] = set()
    truncated = False
    for rids in index.values():
        if len(rids) > max_block:
            continue
        for i in range(len(rids)):
            for j in range(i + 1, len(rids)):
                pairs.add((rids[i], rids[j]))
        if len(pairs) > max_pairs:
            truncated = True
            break
    return sorted(pairs), truncated
