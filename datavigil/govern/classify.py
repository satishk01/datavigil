"""Column sensitivity classification — the governance layer's answer to
"which of my columns contain PII / credentials / financial data?"

Two evidence signals per column, both stdlib-only:

  1. Value patterns — extends profiling.NAMED_PATTERNS with high-risk
     formats (SSN, credit card, passport, IBAN). A column is flagged when
     >= `threshold` of sampled non-null values match.
  2. Name heuristics — column-name tokens matched against a curated
     vocabulary ("ssn", "dob", "salary", "password"...) because sensitive
     columns often carry revealing names even when values are masked or
     sampled too thinly for a pattern to dominate.

Each column gets:
  classification : pii.direct | pii.indirect | financial | health |
                   credential | identifier
  level          : restricted > confidential > internal (highest wins)
  signals        : list of evidence strings, e.g. "pattern:email (98%)",
                   "name:phone" — surfaced in the catalog/UI so the tag
                   is explainable, not a black box.

Everything here is detection, not enforcement — classifications land in
the catalog where owners/stewards confirm or override them.
"""
from __future__ import annotations

import re
from typing import Optional

import pandas as pd

from ..profiling.patterns import NAMED_PATTERNS

# ---------------------------------------------------------------------------
# Sensitivity levels — highest matching level wins
# ---------------------------------------------------------------------------
LEVELS = ["internal", "confidential", "restricted"]

# classification -> base level
_CLASS_LEVEL = {
    "pii.indirect": "internal",
    "identifier": "internal",
    "financial": "confidential",
    "pii.direct": "confidential",
    "health": "confidential",
    "credential": "restricted",
}

# ---------------------------------------------------------------------------
# Value-level evidence. Named patterns we reuse from the profiler plus
# high-risk formats it doesn't cover.
# ---------------------------------------------------------------------------
_EXTRA_PATTERNS: list[tuple[str, re.Pattern, str]] = [
    ("us_ssn", re.compile(r"^\d{3}-\d{2}-\d{4}$"), "pii.direct"),
    ("credit_card",
     re.compile(r"^(?:\d[ -]*?){13,19}$"), "financial"),
    ("us_passport", re.compile(r"^[A-Z0-9]{6,9}$", re.I), "pii.direct"),
    ("iban", re.compile(r"^[A-Z]{2}\d{2}[A-Z0-9]{11,30}$", re.I), "financial"),
]

# profiler named-pattern -> classification (None = not sensitive)
_NAMED_CLASS = {
    "email": "pii.direct",
    "us_phone": "pii.direct",
    "ipv4": "pii.indirect",
    "us_zip": "pii.indirect",
    "uuid": "identifier",
    "currency": "financial",
}

# ---------------------------------------------------------------------------
# Name-level evidence: (regex on folded column name, classification, note).
# Word-ish boundaries so "standard" doesn't trip "ssn"-style hits; evaluated
# on the name with separators normalized to _.
# ---------------------------------------------------------------------------
_NAME_RULES: list[tuple[re.Pattern, str]] = [
    (re.compile(r"(^|_)(ssn|social_security|tax_id|national_id|itin)(_|$)"),
     "pii.direct"),
    (re.compile(r"(^|_)(passport|drivers?_licen[sc]e|license_no|dl_number)(_|$)"),
     "pii.direct"),
    (re.compile(r"(^|_)(e?_?mail|email_address)(_|$)"), "pii.direct"),
    (re.compile(r"(^|_)(phone|mobile|cell|telephone|tel|fax)(_?(no|num|number))?(_|$)"),
     "pii.direct"),
    (re.compile(r"(^|_)(first_?name|last_?name|full_?name|sur?name|"
                r"given_?name|middle_?name|maiden_?name|"
                r"(customer|patient|employee|user|client|person)_?name)(_|$)"),
     "pii.direct"),
    (re.compile(r"(^|_)(dob|date_?of_?birth|birth_?date|birthday|age)(_|$)"),
     "pii.indirect"),
    (re.compile(r"(^|_)(gender|sex|race|ethnicity|religion|nationality|"
                r"marital_?status)(_|$)"),
     "pii.indirect"),
    (re.compile(r"(^|_)(zip|zip_?code|postal|city|state|country|"
                r"addr|address|street|latitude|longitude|lat|lng|geo)(_|$)"),
     "pii.indirect"),
    (re.compile(r"(^|_)(ip|ip_?addr|ip_?address|mac|mac_?addr|device_?id)(_|$)"),
     "pii.indirect"),
    (re.compile(r"(^|_)(salary|wage|income|compensation|pay|bonus|"
                r"credit_?card|card_?(no|num|number)|cvv|cvc|"
                r"bank|account_?(no|num|number)|acct|iban|routing|swift|"
                r"amount|price|cost|revenue|balance|payment)(_|$)"),
     "financial"),
    (re.compile(r"(^|_)(pass?word|passwd|pwd|secret|token|api_?key|apikey|"
                r"auth|credential|private_?key|session_?id)(_|$)"),
     "credential"),
    (re.compile(r"(^|_)(diagnosis|medical|health|disease|icd|"
                r"prescription|treatment|symptom|patient_?id)(_|$)"),
     "health"),
    (re.compile(r"(^|_)(id|uuid|guid|key|pk|sk|ssn)(_|$)|"
                r"(id|uuid|guid|key)$|^(id|key)$"),
     "identifier"),
]


def _fold_name(name: str) -> str:
    """'EmailAddress'/'email-address'/'email address' -> 'email_address'."""
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(name))   # camel -> snake
    s = re.sub(r"[\s.\-]+", "_", s.lower())
    return re.sub(r"_+", "_", s).strip("_")


def classify_values(values: pd.Series,
                    threshold: float = 0.6,
                    numeric: bool = False) -> Optional[tuple[str, str, float]]:
    """(classification, pattern_name, pct) if a sensitive format dominates the
    sample, else None.

    `numeric=True` (numeric-dtype column) skips string-format patterns —
    a 5-digit salary isn't a ZIP code — but still tries the high-risk
    formats that can be stored as numbers (card numbers)."""
    vals = [str(v) for v in values if v is not None and not pd.isna(v)
            and str(v) != ""]
    if not vals:
        return None
    best = None
    if not numeric:
        for name, rx in NAMED_PATTERNS:
            cls = _NAMED_CLASS.get(name)
            if cls is None:
                continue
            pct = sum(1 for v in vals if rx.match(v)) / len(vals)
            if pct >= threshold and (best is None or pct > best[2]):
                best = (cls, name, pct)
    for name, rx, cls in _EXTRA_PATTERNS:
        pct = sum(1 for v in vals if rx.match(v)) / len(vals)
        if pct >= threshold and (best is None or pct > best[2]):
            best = (cls, name, pct)
    return best


def classify_name(name: str) -> Optional[tuple[str, str]]:
    """(classification, evidence-note) from the column name alone."""
    folded = _fold_name(name)
    for rx, cls in _NAME_RULES:
        if rx.search(folded):
            return cls, f"name:{folded}"
    return None


def classify_dataset(df: pd.DataFrame,
                     threshold: float = 0.6,
                     sample: int = 5000) -> dict[str, dict]:
    """Classify every column of `df`.

    Returns {column: {"classification", "level", "signals": [...]}} —
    only for columns with at least one signal; unclassified columns are
    omitted (callers show them as unclassified/internal).
    """
    out: dict[str, dict] = {}
    for col in df.columns:
        signals: list[str] = []
        classes: list[str] = []

        named = classify_name(col)
        if named:
            cls, note = named
            classes.append(cls)
            signals.append(note)

        val_hit = classify_values(
            df[col].head(sample), threshold,
            numeric=pd.api.types.is_numeric_dtype(df[col]))
        if val_hit:
            cls, pat, pct = val_hit
            classes.append(cls)
            signals.append(f"pattern:{pat} ({pct:.0%})")

        if not classes:
            continue
        # most severe classification wins (restricted > confidential > internal)
        cls = max(classes, key=lambda c: LEVELS.index(_CLASS_LEVEL[c]))
        out[col] = {"classification": cls,
                    "level": _CLASS_LEVEL[cls],
                    "signals": signals}
    return out


def dataset_level(col_classes: dict[str, dict]) -> str:
    """Highest sensitivity level present in a dataset, else 'internal'."""
    if not col_classes:
        return "internal"
    return max((c["level"] for c in col_classes.values()),
               key=lambda l: LEVELS.index(l))
