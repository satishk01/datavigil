"""High-level orchestration — the facade the API, CLI, and tests all use.

Holds registered data sources and saved rule sets, and exposes the end-to-end
operations: profile, suggest rules, run rules, detect anomalies, NL authoring,
and LLM insights.
"""
from __future__ import annotations

import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Optional, Union

import pandas as pd

from .config import Config
from . import jsonstore
from .models import (
    ColumnMap, DatasetMapping, Rule, RunResult, TableProfile, to_jsonable,
)
from . import schema_contract
from ..connectors import get_connector, Connector
from ..profiling import profile_dataframe, compare_tables
from ..reconcile import reconcile as _reconcile
from ..rules import run_rules, suggest_rules, load_run_history
from ..anomaly import detect
from ..llm import (
    LLMProvider, NullProvider, nl_to_rules, profile_insights, ask, analyze_run,
)


class DataVigilService:
    def __init__(self, cfg: Optional[Config] = None):
        self.cfg = cfg or Config.load()
        self.llm = LLMProvider.from_config(self.cfg.llm)
        self._sources: dict[str, dict] = {}
        self._rulesets: dict[str, list[Rule]] = {}
        self._mappings: dict[str, DatasetMapping] = {}
        self._profiles: dict[str, TableProfile] = {}
        self._last_runs: dict[str, RunResult] = {}
        self._last_audits: dict[str, dict] = {}
        self._last_schema_audits: dict[str, dict] = {}
        self._local = threading.local()   # per-thread connector cache
        self._load_state()

    # -- source registration ----------------------------------------------
    _ENV_REF = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_]*)\}$")

    @classmethod
    def _resolve_params(cls, params: dict) -> dict:
        """Expand whole-value env refs: ``"password": "${PGPASS}"`` resolves
        at connect time so state.json stores the *reference*, not the
        secret. Unset vars raise ValueError."""
        import os
        out = {}
        for k, v in params.items():
            if isinstance(v, str):
                m = cls._ENV_REF.match(v)
                if m:
                    val = os.environ.get(m.group(1))
                    if val is None:
                        raise ValueError(
                            f"param '{k}' references unset "
                            f"env var ${{{m.group(1)}}}")
                    out[k] = val
                    continue
            out[k] = v
        return out

    def register_source(self, name: str, source_type: str, **params) -> dict:
        # validate it connects
        conn = get_connector(source_type, **self._resolve_params(params))
        datasets = conn.list_datasets()
        conn.close()
        with jsonstore.lock_for(self._state_path()):
            self._sources[name] = {"type": source_type, "params": params}
            self._save_state()
        return {"name": name, "type": source_type, "datasets": datasets}

    def list_sources(self) -> list[dict]:
        return [{"name": n, "type": s["type"]} for n, s in self._sources.items()]

    _SENSITIVE_PARTS = ("password", "secret", "token", "access_key")

    @classmethod
    def _is_sensitive_key(cls, key: str) -> bool:
        return any(p in key.lower() for p in cls._SENSITIVE_PARTS)

    def source_detail(self, name: str) -> Optional[dict]:
        s = self._sources.get(name)
        if s is None:
            return None
        return {"name": name, "type": s["type"], "params": dict(s["params"])}

    def update_source(self, name: str, source_type: str, **params) -> dict:
        """Update an existing registration. Sensitive values (passwords,
        secret keys, tokens) left blank inherit the stored ones, so the UI
        never has to round-trip secrets back to the browser."""
        old = self._sources.get(name)
        if old:
            for k, v in old["params"].items():
                if self._is_sensitive_key(k) and not params.get(k):
                    params[k] = v
        return self.register_source(name, source_type, **params)

    def test_source(self, name: str) -> dict:
        """Fresh connectivity check — builds a new connector rather than
        reusing the cached one, so it reflects the current credentials."""
        if name not in self._sources:
            raise KeyError(f"Unknown source: {name}")
        s = self._sources[name]
        conn = get_connector(s["type"], **self._resolve_params(s["params"]))
        try:
            datasets = conn.list_datasets()
            return {"ok": True, "name": name,
                    "dataset_count": len(datasets),
                    "sample": datasets[:5]}
        finally:
            conn.close()

    def delete_source(self, name: str) -> Optional[dict]:
        """Unregister a source and drop its cached state. Returns the removed
        source info (type/params) or None if unknown."""
        with jsonstore.lock_for(self._state_path()):
            info = self._sources.pop(name, None)
            if info is None:
                return None
            prefix = f"{name}."
            for k in [k for k in self._rulesets if k.startswith(prefix)]:
                self._rulesets.pop(k, None)
            self._save_state()
        conns = getattr(self._local, "conns", None)
        conn = conns.pop(name, None) if conns else None
        if conn:
            try:
                conn.close()
            except Exception:
                pass
        for cache in (self._profiles, self._last_runs, self._last_audits):
            for k in [k for k in cache if k.startswith(prefix)]:
                cache.pop(k, None)
        self._last_schema_audits.pop(name, None)
        return info

    def _connector(self, source: str) -> Connector:
        """Shared connector per source per thread — keeps pools and the MCP
        server process alive across operations, while staying safe for the
        parallel batch / schema-audit paths (each worker thread gets its own
        connector instance; SQLAlchemy engines pool internally anyway)."""
        if source not in self._sources:
            raise KeyError(f"Unknown source: {source}")
        conns = getattr(self._local, "conns", None)
        if conns is None:
            conns = self._local.conns = {}
        conn = conns.get(source)
        if conn is None:
            s = self._sources[source]
            conn = get_connector(s["type"],
                                 **self._resolve_params(s["params"]))
            conns[source] = conn
        return conn

    def list_datasets(self, source: str) -> list[str]:
        return self._connector(source).list_datasets()

    def load(self, source: str, dataset: str, limit: Optional[int] = None) -> pd.DataFrame:
        # default cap protects the tester UI / reports from multi-million-row loads
        effective = limit if limit is not None else self.cfg.max_profile_sample
        return self._connector(source).load(dataset, limit=effective)

    def save_dataset(self, source: str, dataset: str, df: pd.DataFrame,
                     mode: str = "append", keys: Optional[list] = None):
        """Write a DataFrame to a registered source's dataset — the ETL
        target write path (mode: append/insert | replace/truncate | fail |
        upsert with key columns)."""
        return self._connector(source).save(dataset, df, mode=mode, keys=keys)

    def _load_and_count(self, source: str, dataset: str):
        """One connector round-trip: sampled rows + true row count."""
        conn = self._connector(source)
        df = conn.load(dataset, limit=self.cfg.max_profile_sample)
        return df, conn.row_count(dataset)

    # -- profiling ----------------------------------------------------------
    def profile(self, source: str, dataset: str, with_insights: bool = False,
                df: Optional[pd.DataFrame] = None,
                row_count: Optional[int] = None) -> TableProfile:
        if df is None:
            df, real_count = self._load_and_count(source, dataset)
        else:
            real_count = row_count
        prof = profile_dataframe(df, dataset=f"{source}.{dataset}", cfg=self.cfg)
        if real_count is not None and real_count > prof.row_count:
            prof.profiled_rows = prof.row_count   # rows actually analysed
            prof.row_count = real_count           # true table/file size
        if with_insights and self.llm.available:
            try:
                prof.llm_summary = profile_insights(prof, self.llm)
            except Exception as e:
                prof.llm_summary = f"(insight generation failed: {e})"
        self._profiles[f"{source}.{dataset}"] = prof
        return prof

    def compare(self, source_a, dataset_a, source_b, dataset_b) -> dict:
        pa = self.profile(source_a, dataset_a)
        pb = self.profile(source_b, dataset_b)
        return compare_tables(pa, pb)

    # -- mappings (source -> target reconciliation) -------------------------
    def list_mappings(self) -> list[dict]:
        return [to_jsonable(m) for m in self._mappings.values()]

    def get_mapping(self, name: str) -> Optional[DatasetMapping]:
        return self._mappings.get(name)

    def set_mapping(self, mapping: DatasetMapping) -> DatasetMapping:
        with jsonstore.lock_for(self._state_path()):
            self._mappings[mapping.name] = mapping
            self._save_state()
        # A reconcile mapping IS a lineage edge — harvest it so the
        # graph builds itself as a by-product (advisory: a cyclic or
        # otherwise rejected edge must not break the mapping).
        try:
            from ..govern import sync_mapping_edge
            sync_mapping_edge(self.cfg.app_dir, mapping)
        except Exception:
            pass
        return mapping

    def delete_mapping(self, name: str) -> bool:
        if name in self._mappings:
            with jsonstore.lock_for(self._state_path()):
                del self._mappings[name]
                self._save_state()
            try:
                from ..govern import remove_edges_for_job
                remove_edges_for_job(self.cfg.app_dir, f"mapping:{name}")
            except Exception:
                pass
            return True
        return False

    def suggest_mapping(self, source_a: str, dataset_a: str,
                        source_b: str, dataset_b: str) -> dict:
        """Auto-propose a mapping: same-named columns pair up, columns unique
        on both sides are offered as candidate keys."""
        pa = self.profile(source_a, dataset_a)
        pb = self.profile(source_b, dataset_b)
        cols_a = {c.name: c for c in pa.columns}
        cols_b = {c.name: c for c in pb.columns}
        shared = sorted(set(cols_a) & set(cols_b))
        keyish = re.compile(r"(^|_)(id|key|no|num|number|code|pk|sk)($|_)|"
                            r"(id|key|num|no|code)$", re.IGNORECASE)
        key_candidates = sorted(
            [{"src": c, "tgt": c} for c in shared
             if cols_a[c].is_unique and cols_b[c].is_unique],
            key=lambda k: (not keyish.search(k["src"]), k["src"]),
        )
        columns = [{"src": c, "tgt": c, "transform": None, "tolerance": 0.0}
                   for c in shared]
        return {
            "name": f"{dataset_a}_to_{dataset_b}",
            "source_a": source_a, "dataset_a": dataset_a,
            "source_b": source_b, "dataset_b": dataset_b,
            "cardinality": "1:1",
            "key_pairs": key_candidates[:2],
            "columns": columns,
            "aggregates": [],
            "unmatched_source": sorted(set(cols_a) - set(cols_b)),
            "unmatched_target": sorted(set(cols_b) - set(cols_a)),
        }

    def reconcile(self, mapping: Union[str, DatasetMapping, dict]) -> dict:
        if isinstance(mapping, str):
            mp = self._mappings.get(mapping)
            if mp is None:
                raise KeyError(f"Mapping '{mapping}' not found")
        elif isinstance(mapping, dict):
            mapping = {k: v for k, v in mapping.items()
                       if k in DatasetMapping.__dataclass_fields__}
            mp = DatasetMapping(**mapping)
        else:
            mp = mapping
        df_a = self.load(mp.source_a, mp.dataset_a)
        df_b = self.load(mp.source_b, mp.dataset_b)
        if mp.columns == "auto":
            # expand on a COPY — mutating the stored mapping would freeze
            # "auto" into today's column list and blind future schema changes
            import dataclasses
            keys = {k.get("tgt") or k.get("src") for k in mp.key_pairs}
            mp = dataclasses.replace(
                mp, columns=[ColumnMap(src=c, tgt=c) for c in df_a.columns
                             if c in df_b.columns and c not in keys])
        # harvest lineage edge — running the mapping proves the flow exists
        try:
            from ..govern import sync_mapping_edge
            sync_mapping_edge(self.cfg.app_dir, mp)
        except Exception:
            pass
        return _reconcile(df_a, df_b, mp)

    # -- schema contracts (baseline -> gate) ---------------------------------
    def pin_schema(self, source: str, dataset: str) -> dict:
        prof = self.profile(source, dataset)
        return schema_contract.pin_baseline(
            self.cfg.app_dir, f"{source}.{dataset}", prof)

    def schema_versions(self, source: str, dataset: str) -> list[dict]:
        return schema_contract.list_versions(
            self.cfg.app_dir, f"{source}.{dataset}")

    def schema_gate(self, source: str, dataset: str,
                    version: Optional[int] = None,
                    pin_if_missing: bool = False,
                    df: Optional[pd.DataFrame] = None) -> dict:
        prof = self.profile(source, dataset, df=df)
        return schema_contract.gate(
            self.cfg.app_dir, f"{source}.{dataset}", prof,
            version=version, pin_if_missing=pin_if_missing)

    def schema_diff(self, source: str, dataset: str,
                    version: Optional[int] = None) -> dict:
        return self.schema_gate(source, dataset, version=version)

    # -- rules --------------------------------------------------------------
    def suggest(self, source: str, dataset: str) -> list[Rule]:
        prof = self.profile(source, dataset)
        rules = suggest_rules(prof)
        with jsonstore.lock_for(self._state_path()):
            self._rulesets[f"{source}.{dataset}"] = rules
            self._save_state()
        return rules

    def set_rules(self, source: str, dataset: str, rules: list[Rule]) -> None:
        with jsonstore.lock_for(self._state_path()):
            self._rulesets[f"{source}.{dataset}"] = rules
            self._save_state()

    def add_rules(self, source: str, dataset: str, rules: list[Rule]) -> list[Rule]:
        key = f"{source}.{dataset}"
        with jsonstore.lock_for(self._state_path()):
            self._rulesets.setdefault(key, [])
            self._rulesets[key].extend(rules)
            self._save_state()
            return self._rulesets[key]

    def get_rules(self, source: str, dataset: str) -> list[Rule]:
        return self._rulesets.get(f"{source}.{dataset}", [])

    def nl_add_rules(self, source: str, dataset: str, request: str) -> list[Rule]:
        prof = self._profiles.get(f"{source}.{dataset}") or self.profile(source, dataset)
        new_rules = nl_to_rules(request, self.llm, profile=prof)
        return self.add_rules(source, dataset, new_rules)

    def run(self, source: str, dataset: str,
            rules: Optional[list[Rule]] = None,
            df: Optional[pd.DataFrame] = None) -> RunResult:
        if df is None:
            df = self.load(source, dataset)
        rules = rules if rules is not None else self.get_rules(source, dataset)
        if not rules:   # nothing defined yet — suggest on the fly
            prof = profile_dataframe(df, dataset=f"{source}.{dataset}", cfg=self.cfg)
            rules = suggest_rules(prof)
            self.set_rules(source, dataset, rules)
        result = run_rules(df, rules, dataset=f"{source}.{dataset}", cfg=self.cfg)
        self._last_runs[f"{source}.{dataset}"] = result
        return result

    def history(self, source: Optional[str] = None,
                dataset: Optional[str] = None) -> list[dict]:
        key = f"{source}.{dataset}" if source and dataset else None
        return load_run_history(key, self.cfg)

    # -- anomalies ----------------------------------------------------------
    def anomalies(self, source: str, dataset: str,
                  methods: Optional[list[str]] = None,
                  df: Optional[pd.DataFrame] = None):
        if df is None:
            df = self.load(source, dataset)
        return detect(df, dataset=f"{source}.{dataset}", methods=methods, cfg=self.cfg)

    # -- semantic de-duplication --------------------------------------------
    def dedup(self, source: str, dataset: str,
              columns: Optional[list[str]] = None, *,
              threshold: float = 0.85,
              synonyms: Optional[dict] = None,
              use_builtin_synonyms: bool = True,
              domains: Optional[list[str]] = None,
              weights: Optional[dict] = None,
              df: Optional[pd.DataFrame] = None) -> "DedupResult":
        """Find semantic (near) duplicate records — equal after synonym/
        normalization mapping ("4X4"~"4WD", "St"~"Street") or fuzzy-similar
        at `threshold`. `columns` selects the match key (default: all).

        The persisted synonym dictionary (~/.datavigil/synonyms.json) is
        merged automatically; `synonyms` here overrides it per call."""
        from ..dedup import find_duplicates
        from ..dedup.dictionary import merged_synonyms
        if df is None:
            df = self.load(source, dataset)
        return find_duplicates(
            df, columns=columns, threshold=threshold,
            synonyms=merged_synonyms(self.cfg.app_dir, synonyms),
            use_builtin_synonyms=use_builtin_synonyms, domains=domains,
            weights=weights, dataset=f"{source}.{dataset}")

    # -- shared synonym dictionary (managed via API/UI/CLI) ------------------
    def get_synonyms(self) -> dict:
        from ..dedup.dictionary import load_dictionary
        return load_dictionary(self.cfg.app_dir)

    def set_synonyms(self, mapping: dict) -> dict:
        from ..dedup.dictionary import set_aliases
        return set_aliases(self.cfg.app_dir, mapping)

    def delete_synonym(self, alias: str) -> bool:
        from ..dedup.dictionary import delete_alias
        return delete_alias(self.cfg.app_dir, alias)

    # -- governance: catalog / lineage / glossary -----------------------------
    def catalog(self) -> list[dict]:
        from ..govern import list_entries
        return list_entries(self.cfg.app_dir)

    def catalog_entry(self, source: str, dataset: str) -> dict:
        from ..govern import ensure_entry
        return ensure_entry(self.cfg.app_dir, source, dataset)

    def update_catalog(self, source: str, dataset: str, fields: dict) -> dict:
        from ..govern import update_entry
        return update_entry(self.cfg.app_dir, source, dataset, fields)

    def classify_dataset(self, source: str, dataset: str) -> dict:
        """Run sensitivity classification over live data and merge the
        proposals into the catalog entry."""
        from ..govern import enrich_entry
        return enrich_entry(self.cfg.app_dir, source, dataset,
                            self.load(source, dataset))

    def lineage(self) -> dict:
        from ..govern import graph
        return graph(self.cfg.app_dir)

    def add_lineage(self, upstream: str, downstream: str,
                    job: str = "manual", column_map: Optional[list] = None,
                    kind: str = "manual") -> dict:
        from ..govern import add_edge
        return add_edge(self.cfg.app_dir, upstream, downstream,
                        job=job, column_map=column_map, kind=kind)

    def delete_lineage(self, edge_id: str) -> bool:
        from ..govern import remove_edge
        return remove_edge(self.cfg.app_dir, edge_id)

    def lineage_upstream(self, node: str) -> dict:
        from ..govern import upstream
        return upstream(self.cfg.app_dir, node)

    def lineage_downstream(self, node: str) -> dict:
        from ..govern import downstream
        return downstream(self.cfg.app_dir, node)

    def lineage_impact(self, node: str) -> dict:
        from ..govern import impact
        return impact(self.cfg.app_dir, node)

    def lineage_columns(self, node: str) -> dict:
        from ..govern import column_lineage
        return column_lineage(self.cfg.app_dir, node)

    def glossary(self) -> list[dict]:
        from ..govern import list_terms
        return list_terms(self.cfg.app_dir)

    def set_term(self, name: str, definition: str = "",
                 owner: Optional[str] = None,
                 columns: Optional[list] = None) -> dict:
        from ..govern import set_term
        return set_term(self.cfg.app_dir, name, definition, owner, columns)

    def delete_term(self, name: str) -> bool:
        from ..govern import delete_term
        return delete_term(self.cfg.app_dir, name)

    # -- ETL designer -------------------------------------------------------
    def etl_components(self) -> list[dict]:
        from ..etl import component_catalog
        return component_catalog()

    def etl_list(self) -> list[str]:
        from ..etl import list_pipelines
        return list_pipelines(self.cfg.app_dir)

    def etl_get(self, name: str) -> dict:
        from ..etl import load_pipeline
        spec = load_pipeline(self.cfg.app_dir, name)
        if spec is None:
            raise KeyError(f"Pipeline '{name}' not found")
        return spec

    def _etl_harvest_lineage(self, spec: dict) -> None:
        """Each source node feeding a target records a lineage edge —
        pipelines contribute to the graph like reconcile mappings do."""
        from ..govern import add_edge, remove_edges_for_job
        from ..etl.engine import _in_edges
        job = f"etl:{spec.get('name')}"
        remove_edges_for_job(self.cfg.app_dir, job)
        nodes = {n["id"]: n for n in spec.get("nodes", [])}
        # reverse-BFS ancestors of each target
        for t in (n for n in nodes.values() if n["type"] == "target"):
            cfg = t.get("config") or {}
            if cfg.get("source") and cfg.get("dataset"):
                down = f"{cfg['source']}.{cfg['dataset']}"
            else:
                down = f"{spec.get('name')}.{t.get('name') or t['id']}"
            seen, frontier = set(), [t["id"]]
            while frontier:
                nid = frontier.pop()
                for e in _in_edges(spec, nid):
                    up = nodes.get(e["from"])
                    if up is None or e["from"] in seen:
                        continue
                    seen.add(e["from"])
                    c = up.get("config") or {}
                    if c.get("source") and c.get("dataset"):
                        add_edge(self.cfg.app_dir,
                                 f"{c['source']}.{c['dataset']}", down,
                                 job=job, kind="etl")
                    if up["type"] != "source":
                        frontier.append(e["from"])

    def etl_save(self, spec: dict) -> dict:
        from ..etl import save_pipeline
        saved = save_pipeline(self.cfg.app_dir, spec)
        try:
            self._etl_harvest_lineage(saved)
        except Exception:
            pass                    # lineage is advisory, never blocking
        return saved

    def etl_delete(self, name: str) -> bool:
        from ..etl import delete_pipeline
        ok = delete_pipeline(self.cfg.app_dir, name)
        if ok:
            try:
                from ..govern import remove_edges_for_job
                remove_edges_for_job(self.cfg.app_dir, f"etl:{name}")
            except Exception:
                pass
        return ok

    def etl_validate(self, spec: dict, sample: int = 500) -> dict:
        from ..etl import validate
        return validate(spec, self, sample=sample)

    def etl_preview(self, spec: dict, sample: int = 500,
                    rows: int = 25) -> dict:
        from ..etl import preview
        return preview(spec, self, sample=sample, rows=rows)

    def etl_pseudocode(self, spec: dict) -> str:
        from ..etl import pseudocode
        return pseudocode(spec)

    # -- run monitor (Informatica-style background execution + logs) ------
    @property
    def _run_manager(self):
        if getattr(self, "_run_mgr", None) is None:
            from ..etl.runs import RunManager
            self._run_mgr = RunManager(self.cfg.app_dir)
        return self._run_mgr

    def etl_start_run(self, spec: Optional[dict] = None,
                      pipeline: Optional[str] = None) -> dict:
        """Start a background run of a pipeline spec (or a saved pipeline
        by name). Returns the run id — poll etl_run_status for events."""
        if spec is None:
            if not pipeline:
                raise ValueError("provide spec or pipeline name")
            spec = self.etl_get(pipeline)
            if not spec:
                raise KeyError(f"pipeline not found: {pipeline}")
        if not spec.get("nodes"):
            raise ValueError("pipeline has no nodes")
        run_id = self._run_manager.start(spec, self)
        return {"run_id": run_id, "pipeline": spec.get("name") or pipeline}

    def etl_run_status(self, run_id: str, since: int = 0) -> dict:
        run = self._run_manager.get(run_id)
        if run is None:
            raise KeyError(f"unknown run: {run_id}")
        events, total = run.events_since(since)
        return {"summary": run.summary(), "events": events,
                "next_index": total}

    def etl_run_list(self, limit: int = 50) -> list[dict]:
        return self._run_manager.list_runs(limit)

    def etl_run_export(self, run_id: str) -> tuple[str, str]:
        """(filename, text log) for download."""
        text = self._run_manager.export_text(run_id)
        if text is None:
            raise KeyError(f"unknown run: {run_id}")
        return f"etl_run_{run_id}.log", text

    def etl_run(self, spec: dict, limit: Optional[int] = None) -> dict:
        from ..etl import run_pipeline
        r = run_pipeline(spec, self, limit=limit)
        if r.get("ok"):
            try:
                self._etl_harvest_lineage(spec)   # running proves the flow
            except Exception:
                pass                            # lineage is advisory
        return r

    # -- conversational -----------------------------------------------------
    def ask(self, source: str, dataset: str, question: str) -> str:
        key = f"{source}.{dataset}"
        prof = self._profiles.get(key)
        context = {"profile": to_jsonable(prof) if prof else None}
        hist = self.history(source, dataset)
        if hist:
            context["latest_run"] = hist[0]
        return ask(question, context, self.llm)

    def llm_health(self) -> dict:
        return self.llm.health()

    def update_llm(self, **kwargs) -> dict:
        """Reconfigure the LLM at runtime (from the settings UI) and persist."""
        for k, v in kwargs.items():
            if hasattr(self.cfg.llm, k) and v is not None:
                setattr(self.cfg.llm, k, v)
        self.cfg.save()
        self.llm = LLMProvider.from_config(self.cfg.llm)
        return self.llm.health()

    # -- AI analysis --------------------------------------------------------
    def analyze(self, source: str, dataset: str) -> dict:
        """Root-cause analysis of the latest run for this dataset."""
        key = f"{source}.{dataset}"
        run = self._last_runs.get(key) or self.run(source, dataset)
        prof = self._profiles.get(key)
        return analyze_run(run, self.llm, profile=prof)

    # -- one-click audit + report -------------------------------------------
    def audit(self, source: str, dataset: str, use_ai: bool = True) -> dict:
        """Full pipeline for non-technical users:
        profile → suggest rules (if none) → run & score → anomalies → AI analysis.
        Returns the report-ready bundle (also cached for report export).
        """
        key = f"{source}.{dataset}"
        df, real_count = self._load_and_count(source, dataset)
        prof = self.profile(source, dataset, with_insights=use_ai,
                            df=df, row_count=real_count)
        with jsonstore.lock_for(self._state_path()):
            if not self.get_rules(source, dataset):
                self._rulesets[key] = suggest_rules(prof)
                self._save_state()
        run = self.run(source, dataset, df=df)
        try:
            anomalies = self.anomalies(source, dataset, df=df)
        except Exception:
            anomalies = None
        analysis = analyze_run(run, self.llm if use_ai else NullProvider(self.cfg.llm),
                               profile=prof)

        # governance capture: classify sensitivity into the catalog and
        # record where this dataset sits in the lineage graph — an audit
        # is exactly the moment governance should be written down
        governance = None
        try:
            from ..govern import enrich_entry, upstream, downstream
            nid = f"{source}.{dataset}"
            cat = enrich_entry(self.cfg.app_dir, source, dataset, df)
            governance = {
                "catalog": cat,
                "level": cat.get("level"),
                "owner": cat.get("owner"),
                "tier": cat.get("tier"),
                "flagged_columns": {
                    c: {"classification": m["classification"],
                        "level": m.get("level"),
                        "signals": m.get("signals", []),
                        "confirmed": m.get("confirmed", False)}
                    for c, m in cat.get("columns", {}).items()
                    if m.get("classification")},
                "upstream": upstream(self.cfg.app_dir, nid)["upstream"],
                "downstream": downstream(self.cfg.app_dir, nid)["downstream"],
            }
        except Exception:
            governance = None

        from ..report import build_report_data
        data = build_report_data(
            dataset=key, profile=prof, run=run, anomalies=anomalies,
            analysis=analysis, history=self.history(source, dataset),
            governance=governance)
        self._last_audits[key] = data
        return data

    def report(self, source: str, dataset: str, fmt: str = "docx",
               out_dir: Optional[str] = None, use_ai: bool = True) -> str:
        """Run (or reuse) an audit and render it to a DOCX/PDF file. Returns path."""
        from ..report import render_report
        key = f"{source}.{dataset}"
        data = self._last_audits.get(key) or self.audit(source, dataset, use_ai=use_ai)
        out = Path(out_dir) if out_dir else Path(self.cfg.app_dir) / "reports"
        out.mkdir(parents=True, exist_ok=True)
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in key)
        stamp = data["generated_at"][:19].replace(":", "-").replace("T", "_")
        path = str(out / f"datavigil_report_{safe}_{stamp}.{fmt.lower()}")
        return render_report(data, path, fmt)

    # -- whole-schema audit --------------------------------------------------
    def audit_schema(self, source: str, use_ai: bool = True,
                     max_tables: Optional[int] = None,
                     workers: Optional[int] = None) -> dict:
        """Audit every table/dataset in a source — the one-click
        'audit the whole schema' flow for non-technical testers.

        Tables are audited in parallel (cfg.parallel_workers). Each table gets
        the standard audit pipeline; one bad table is reported in `errors`
        instead of aborting the run.
        """
        max_tables = max_tables or self.cfg.audit_max_tables
        workers = max(workers or self.cfg.parallel_workers, 1)
        datasets = self.list_datasets(source)
        audits: dict[str, dict] = {}
        errors: dict[str, str] = {}
        todo = datasets[:max_tables]

        def _one(ds):
            return ds, self.audit(source, ds, use_ai=use_ai)

        if workers == 1 or len(todo) <= 1:
            for ds in todo:
                try:
                    audits[ds] = self.audit(source, ds, use_ai=use_ai)
                except Exception as e:  # noqa: BLE001 — per-table resilience
                    errors[ds] = str(e)[:300]
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futs = {pool.submit(_one, ds): ds for ds in todo}
                for fut in as_completed(futs):
                    ds = futs[fut]
                    try:
                        _, audits[ds] = fut.result()
                    except Exception as e:  # noqa: BLE001
                        errors[ds] = str(e)[:300]
        if len(datasets) > max_tables:
            for ds in datasets[max_tables:]:
                errors[ds] = (f"skipped — schema audit is capped at "
                              f"{max_tables} tables per run")

        from ..report import build_schema_report_data
        schema = (self._sources.get(source) or {}).get("params", {}).get("schema")
        data = build_schema_report_data(source, audits, errors, schema=schema)
        self._last_schema_audits[source] = data
        return data

    def report_schema(self, source: str, fmt: str = "docx",
                      out_dir: Optional[str] = None,
                      use_ai: bool = True) -> str:
        """Render the latest schema audit (or run it) to DOCX/PDF. Returns path."""
        from ..report import render_report
        data = (self._last_schema_audits.get(source)
                or self.audit_schema(source, use_ai=use_ai))
        out = Path(out_dir) if out_dir else Path(self.cfg.app_dir) / "reports"
        out.mkdir(parents=True, exist_ok=True)
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in source)
        stamp = data["generated_at"][:19].replace(":", "-").replace("T", "_")
        path = str(out / f"datavigil_schema_report_{safe}_{stamp}.{fmt.lower()}")
        return render_report(data, path, fmt)

    # -- persistence of registered sources + rulesets ----------------------
    def _state_path(self) -> Path:
        return Path(self.cfg.app_dir) / "state.json"

    def _save_state(self) -> None:
        with jsonstore.lock_for(self._state_path()):
            state = {
                "sources": self._sources,
                "rulesets": {
                    k: [to_jsonable(r) for r in v] for k, v in self._rulesets.items()
                },
                "mappings": {
                    k: to_jsonable(m) for k, m in self._mappings.items()
                },
            }
            jsonstore.write_json(self._state_path(), state)

    def _load_state(self) -> None:
        p = self._state_path()
        if not p.exists():
            return
        try:
            state = json.loads(p.read_text())
        except Exception:
            return
        self._sources = state.get("sources", {})
        for k, rules in state.get("rulesets", {}).items():
            self._rulesets[k] = [Rule(**{kk: vv for kk, vv in r.items()
                                         if kk in Rule.__dataclass_fields__})
                                 for r in rules]
        for k, m in state.get("mappings", {}).items():
            try:
                self._mappings[k] = DatasetMapping(
                    **{kk: vv for kk, vv in m.items()
                       if kk in DatasetMapping.__dataclass_fields__})
            except Exception:
                continue

    # -- batch ---------------------------------------------------------------
    def run_batch(self, manifest, parallelism: Optional[int] = None,
                  fail_fast: bool = False) -> dict:
        """Run a batch manifest (path/dict) — see core.batch for the format."""
        from .batch import load_manifest, run_batch
        if isinstance(manifest, (str, Path)):
            manifest = load_manifest(str(manifest))
        return run_batch(self, manifest, parallelism=parallelism,
                         fail_fast=fail_fast)
