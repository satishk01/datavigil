"""Value normalization + synonym handling for semantic de-duplication.

Pipeline: Unicode fold -> lowercase -> punctuation to spaces ->
phrase-level synonym replacement -> token-level synonym mapping ->
letter/digit boundary split -> sorted token key.

The built-in dictionaries live in builtin.py, grouped by domain
(generic/address/business/auto) — `synonym_maps(..., domains=[...])`
enables a subset. Users supply {alias: canonical} maps; multi-word
aliases are applied at phrase level.

The letter/digit split means concatenated forms normalize the same as
spaced ones: "RX350"~"RX 350", "V6"~"V-6", "F-150"~"F150", "4WD"~"4 WD".
"""
from __future__ import annotations

import re
import unicodedata
from typing import Optional

from .builtin import DOMAINS

DOMAIN_NAMES = list(DOMAINS)


def _union(domains: Optional[list[str]] = None) -> tuple[dict, dict]:
    """(phrase map, token map) unioned over the selected built-in domains."""
    names = DOMAIN_NAMES if domains is None else list(domains)
    phrases: dict[str, str] = {}
    tokens: dict[str, str] = {}
    for d in names:
        ph, tk = DOMAINS[d]
        phrases.update(ph)
        tokens.update(tk)
    return phrases, tokens


BUILTIN_PHRASES, BUILTIN_SYNONYMS = _union()

_SEPARATORS = re.compile(r"[^\w&]+", re.UNICODE)
_ALNUM_RUN = re.compile(r"[a-z]+|\d+")


def _fold(value) -> str:
    """Unicode-fold + lowercase a scalar to a plain string."""
    s = unicodedata.normalize("NFKD", str(value))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return s.lower()


def _clean_phrase(value) -> str:
    return " ".join(_SEPARATORS.sub(" ", _fold(value)).split())


def _split_alnum(token: str) -> list[str]:
    """Split letter/digit boundaries: 'rx350'->[rx,350], 'v6'->[v,6],
    '4wd'->[4,wd], 'bz4x'->[bz,4,x]. Alphabetic/digit-only tokens pass through."""
    parts = _ALNUM_RUN.findall(token)
    return parts if len(parts) > 1 else [token]


def synonym_maps(custom: Optional[dict] = None,
                 use_builtin: bool = True,
                 domains: Optional[list[str]] = None) -> tuple[dict, dict]:
    """Returns (phrase_map, token_map) — both keyed on folded aliases.

    domains: subset of DOMAINS keys ("generic","address","business","auto");
             None = all built-in domains.
    """
    unknown = [d for d in (domains or []) if d not in DOMAINS]
    if unknown:
        raise ValueError(
            f"Unknown synonym domain(s) {unknown} — "
            f"choose from {DOMAIN_NAMES}")
    phrases, tokens = _union(domains) if use_builtin else ({}, {})
    for k, v in (custom or {}).items():
        fk, fv = _clean_phrase(k), _fold(v)
        if " " in fk:
            phrases[fk] = fv
        else:
            tokens[fk] = fv
    return phrases, tokens


def _apply_phrases(s: str, phrases: dict) -> str:
    for k, v in phrases.items():
        s = re.sub(rf"\b{re.escape(k)}\b", v, s)
    return s


def tokens(value, phrases: Optional[dict] = None,
           token_map: Optional[dict] = None) -> list[str]:
    """Normalized token list for a scalar value."""
    if phrases is None:
        phrases = BUILTIN_PHRASES
    if token_map is None:
        token_map = BUILTIN_SYNONYMS
    s = _clean_phrase(value)
    s = _apply_phrases(s, phrases)
    out = []
    for t in s.split():
        canon = token_map.get(t, t)
        if not canon:
            continue                    # canonical "" = drop the token
        # A canonical may itself contain aliases (e.g. a user maps
        # "nyc"->"new york city" while "new york city"->"ny" is a phrase).
        # Run one more phrase+token pass on the canon so equivalence
        # chains resolve transitively. A single pass can't loop.
        canon = _apply_phrases(_clean_phrase(canon), phrases)
        for piece in canon.split():
            canon2 = token_map.get(piece, piece)
            if not canon2:
                continue
            for sub in _clean_phrase(canon2).split():
                out.extend(_split_alnum(sub))
    return out


def normalize(value, phrases: Optional[dict] = None,
              token_map: Optional[dict] = None) -> str:
    """Canonical key for a value: sorted, deduped, synonym-mapped tokens."""
    return " ".join(sorted(set(tokens(value, phrases, token_map))))
