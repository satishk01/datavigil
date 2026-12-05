"""DataVigil command-line interface (for CI / scheduled runs / headless use)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

import typer

from .core.config import Config
from .core.service import DataVigilService
from .core.models import to_jsonable

app = typer.Typer(help="DataVigil — independent data quality & profiling platform", add_completion=False)


def _svc() -> DataVigilService:
    return DataVigilService(Config.load())


def _file_svc(path: str, options: Optional[str] = None):
    """Service with `path` registered as file source '_cli'."""
    svc = _svc()
    opts = json.loads(options) if options else {}
    svc.register_source("_cli", "file", path=path, **opts)
    return svc


@app.command()
def serve(host: str = "127.0.0.1", port: int = 8000, reload: bool = False):
    """Launch the web dashboard + API."""
    import uvicorn
    uvicorn.run("datavigil.api.app:app", host=host, port=port, reload=reload)


@app.command()
def profile(path: str, dataset: Optional[str] = None, insights: bool = False,
            out: Optional[str] = None,
            options: Optional[str] = typer.Option(
                None, help='JSON reader options, e.g. \'{"sep":"|"}\'')):
    """Profile a file or dataset."""
    svc = _file_svc(path, options)
    ds = dataset or svc.list_datasets("_cli")[0]
    prof = svc.profile("_cli", ds, with_insights=insights)
    _emit(to_jsonable(prof), out)


@app.command()
def run(path: str, dataset: Optional[str] = None, out: Optional[str] = None,
        fail_under: float = 0.0,
        options: Optional[str] = typer.Option(
            None, help='JSON reader options, e.g. \'{"sep":"|"}\'')):
    """Suggest + run rules and print a DQ score. Exit non-zero if score < fail-under."""
    svc = _file_svc(path, options)
    ds = dataset or svc.list_datasets("_cli")[0]
    result = svc.run("_cli", ds)
    _emit(to_jsonable(result), out)
    typer.secho(f"DQ score: {result.score}/100  "
                f"({result.passed_rules}/{result.total_rules} rules passed)",
                fg="green" if result.score >= 75 else "yellow")
    if fail_under and result.score < fail_under:
        typer.secho(f"Score {result.score} below threshold {fail_under}", fg="red")
        raise typer.Exit(code=1)


@app.command()
def anomalies(path: str, dataset: Optional[str] = None,
              methods: Optional[str] = None, out: Optional[str] = None,
              options: Optional[str] = typer.Option(
                  None, help='JSON reader options, e.g. \'{"sep":"|"}\'')):
    """Detect anomalies in a dataset."""
    svc = _file_svc(path, options)
    ds = dataset or svc.list_datasets("_cli")[0]
    m = methods.split(",") if methods else None
    res = svc.anomalies("_cli", ds, methods=m)
    _emit(to_jsonable(res), out)
    typer.echo(f"{res.anomaly_count} anomalies across {res.total_rows} rows")


@app.command()
def classify(path: str, dataset: Optional[str] = None,
             options: Optional[str] = typer.Option(
                 None, help='JSON reader options, e.g. \'{"sep":"|"}\'')):
    """Classify column sensitivity (PII / financial / credential) for a file."""
    svc = _file_svc(path, options)
    ds = dataset or svc.list_datasets("_cli")[0]
    e = svc.classify_dataset("_cli", ds)
    flagged = {c: m for c, m in e.get("columns", {}).items()
               if m.get("classification")}
    typer.echo(f"{ds}: level={e['level']}  "
               f"{len(flagged)} classified column(s)")
    for c, m in flagged.items():
        typer.echo(f"  {c}: {m['classification']} ({m['level']}) "
                   f"— {', '.join(m.get('signals', []))}")


@app.command("dedup")
def dedup_cmd(path: str, dataset: Optional[str] = None,
              columns: Optional[str] = typer.Option(
                  None, "--columns", "-c",
                  help="Comma-separated match columns (default: all)"),
              threshold: float = typer.Option(
                  0.85, "--threshold", "-t",
                  help="Pair similarity needed to match (0-1)"),
              synonyms: Optional[str] = typer.Option(
                  None, "--synonyms", "-s",
                  help='Custom synonyms as JSON or a file path, '
                       'e.g. \'{"4x4":"4wd"}\''),
              no_builtin: bool = typer.Option(
                  False, "--no-builtin",
                  help="Disable the built-in synonym dictionary"),
              domains: Optional[str] = typer.Option(
                  None, "--domains", "-d",
                  help="Built-in dictionaries to use: generic,address,business,auto (default: all)"),
              out: Optional[str] = None,
              options: Optional[str] = typer.Option(
                  None, help='JSON reader options, e.g. \'{"sep":"|"}\'')):
    """Find semantic (near) duplicates — records equal after synonym/
    normalization mapping ("4X4"~"4WD", "St"~"Street") or fuzzy-similar.
    """
    svc = _file_svc(path, options)
    ds = dataset or svc.list_datasets("_cli")[0]
    cols = [c.strip() for c in columns.split(",") if c.strip()] if columns else None
    syn = None
    if synonyms:
        p = Path(synonyms)
        try:
            syn = json.loads(p.read_text()) if p.exists() else json.loads(synonyms)
        except Exception as e:
            typer.secho(f"--synonyms is not valid JSON or a file: {e}", fg="red")
            raise typer.Exit(code=2)
    doms = [d.strip() for d in domains.split(",") if d.strip()] if domains else None
    res = svc.dedup("_cli", ds, columns=cols, threshold=threshold,
                    synonyms=syn, use_builtin_synonyms=not no_builtin,
                    domains=doms)
    _emit(to_jsonable(res), out)
    typer.secho(
        f"{res.cluster_count} duplicate clusters "
        f"({res.semantic_clusters} semantic) — "
        f"{res.duplicate_rows}/{res.rows_evaluated} rows in clusters",
        fg="yellow" if res.cluster_count else "green")


# --------------------------------------------------------------------------
# registered sources
# --------------------------------------------------------------------------
src_app = typer.Typer(help="Manage registered data sources")
app.add_typer(src_app, name="sources")


@src_app.command("list")
def src_list():
    """List registered sources."""
    _emit(_svc().list_sources(), None)


@src_app.command("add")
def src_add(name: str, source_type: str,
            params: str = typer.Option("{}", "--params", "-p",
                                       help='JSON params, e.g. \'{"path":"samples"}\''),
            options: Optional[str] = None):
    """Register a source, e.g.
    `datavigil sources add files file -p '{"path":"samples"}'` or
    `datavigil sources add etl_db rds -p '{"host":"...","database":"db","schema":"etl"}'`.
    """
    p = json.loads(params)
    if options:
        p.update(json.loads(options))
    try:
        info = _svc().register_source(name, source_type, **p)
        typer.secho(f"registered {name} ({source_type}) — "
                    f"{len(info['datasets'])} datasets", fg="green")
    except Exception as e:
        typer.secho(f"register failed: {e}", fg="red", err=True)
        raise typer.Exit(1)


@src_app.command("rm")
def src_rm(name: str):
    """Unregister a source."""
    if _svc().delete_source(name):
        typer.secho(f"removed {name}", fg="green")
    else:
        typer.secho(f"unknown source: {name}", fg="red", err=True)
        raise typer.Exit(1)


# --------------------------------------------------------------------------
# shared synonym dictionary (semantic dedup)
# --------------------------------------------------------------------------
syn_app = typer.Typer(help="Manage the shared synonym dictionary used by semantic dedup")
app.add_typer(syn_app, name="synonyms")


@syn_app.command("list")
def syn_list():
    """List the persisted {alias: canonical} dictionary."""
    _emit(_svc().get_synonyms(), None)


@syn_app.command("add")
def syn_add(alias: str, canonical: str):
    """Add/update one alias, e.g. `datavigil synonyms add nyc "new york city"`."""
    d = _svc().set_synonyms({alias: canonical})
    typer.secho(f"{alias} -> {canonical}  ({len(d)} aliases total)", fg="green")


@syn_app.command("import")
def syn_import(file: str):
    """Bulk-import {alias: canonical} pairs from a JSON file."""
    p = Path(file)
    try:
        mapping = json.loads(p.read_text())
    except Exception as e:
        typer.secho(f"cannot read synonyms file: {e}", fg="red")
        raise typer.Exit(code=2)
    d = _svc().set_synonyms(mapping)
    typer.secho(f"dictionary now has {len(d)} aliases", fg="green")


@syn_app.command("rm")
def syn_rm(alias: str):
    """Remove one alias from the dictionary."""
    if not _svc().delete_synonym(alias):
        typer.secho(f"alias '{alias}' not in dictionary", fg="red")
        raise typer.Exit(code=1)
    typer.secho(f"removed {alias}", fg="green")


# --------------------------------------------------------------------------
# governance: catalog / lineage / glossary
# --------------------------------------------------------------------------
def _node(node: str) -> tuple:
    src, _, ds = node.partition(".")
    if not ds:
        typer.secho(f"node '{node}' must be 'source.dataset'", fg="red")
        raise typer.Exit(code=2)
    return src, ds


cat_app = typer.Typer(help="Data catalog — owners, tiers, tags, sensitivity classes")
app.add_typer(cat_app, name="catalog")


@cat_app.command("list")
def cat_list():
    """List catalogued datasets."""
    _emit(_svc().catalog(), None)


@cat_app.command("show")
def cat_show(node: str):
    """Show one entry: `datavigil catalog show crm.customers`."""
    src, ds = _node(node)
    _emit(_svc().catalog_entry(src, ds), None)


@cat_app.command("set")
def cat_set(node: str,
            owner: Optional[str] = None, steward: Optional[str] = None,
            tier: Optional[str] = typer.Option(None, "--tier",
                                               help="bronze|silver|gold"),
            description: Optional[str] = None,
            tags: Optional[str] = typer.Option(None, "--tags",
                                               help="comma-separated")):
    """Update stewardship fields on a dataset."""
    src, ds = _node(node)
    fields = {k: v for k, v in
              {"owner": owner, "steward": steward, "tier": tier,
               "description": description}.items() if v is not None}
    if tags is not None:
        fields["tags"] = [t.strip() for t in tags.split(",") if t.strip()]
    if not fields:
        typer.secho("nothing to update — pass --owner/--tier/etc", fg="red")
        raise typer.Exit(code=2)
    try:
        e = _svc().update_catalog(src, ds, fields)
    except ValueError as ex:
        typer.secho(str(ex), fg="red")
        raise typer.Exit(code=2)
    typer.secho(f"{node}: owner={e.get('owner')} tier={e.get('tier')} "
                f"tags={e.get('tags')}", fg="green")


@cat_app.command("classify")
def cat_classify(node: str):
    """Scan a registered dataset and classify column sensitivity."""
    src, ds = _node(node)
    try:
        e = _svc().classify_dataset(src, ds)
    except KeyError as ex:
        typer.secho(str(ex), fg="red")
        raise typer.Exit(code=1)
    flagged = {c: m for c, m in e.get("columns", {}).items()
               if m.get("classification")}
    typer.echo(f"{node}: level={e['level']}  "
               f"{len(flagged)} classified column(s)")
    for c, m in flagged.items():
        typer.echo(f"  {c}: {m['classification']} ({m['level']}) "
                   f"— {', '.join(m.get('signals', []))}")


lin_app = typer.Typer(help="Lineage graph — dataset flows & impact analysis")
app.add_typer(lin_app, name="lineage")


@lin_app.command("list")
def lin_list():
    """Full graph: nodes (with catalog metadata) + edges."""
    _emit(_svc().lineage(), None)


@lin_app.command("add")
def lin_add(upstream: str, downstream: str,
            job: str = typer.Option("manual", "--job", "-j",
                                    help="what moves the data"),
            columns: Optional[str] = typer.Option(
                None, "--columns",
                help='JSON column map, e.g. \'[{"src":"a","tgt":"b"}]\'')):
    """Record a flow edge UPSTREAM -> DOWNSTREAM (nodes are source.dataset)."""
    _node(upstream)
    _node(downstream)
    cmap = None
    if columns:
        try:
            cmap = json.loads(columns)
        except Exception as e:
            typer.secho(f"--columns is not valid JSON: {e}", fg="red")
            raise typer.Exit(code=2)
    try:
        e = _svc().add_lineage(upstream, downstream, job=job, column_map=cmap)
    except ValueError as ex:
        typer.secho(str(ex), fg="red")
        raise typer.Exit(code=2)
    typer.secho(f"{e['upstream']} -> {e['downstream']} ({e['job']})",
                fg="green")


@lin_app.command("rm")
def lin_rm(edge_id: str):
    """Remove one edge by id."""
    if not _svc().delete_lineage(edge_id):
        typer.secho(f"edge '{edge_id}' not found", fg="red")
        raise typer.Exit(code=1)
    typer.secho(f"removed {edge_id}", fg="green")


@lin_app.command("upstream")
def lin_up(node: str):
    _emit(_svc().lineage_upstream(node), None)


@lin_app.command("downstream")
def lin_down(node: str):
    _emit(_svc().lineage_downstream(node), None)


@lin_app.command("impact")
def lin_impact(node: str):
    """Blast radius: everything downstream, with sensitivity/tier."""
    _emit(_svc().lineage_impact(node), None)


@lin_app.command("columns")
def lin_cols(node: str):
    """Column-level lineage for one node."""
    _emit(_svc().lineage_columns(node), None)


gloss_app = typer.Typer(help="Business glossary — terms mapped to columns")
app.add_typer(gloss_app, name="glossary")


@gloss_app.command("list")
def gloss_list():
    _emit(_svc().glossary(), None)


@gloss_app.command("add")
def gloss_add(name: str,
              definition: Optional[str] = typer.Option(
                  "", "--definition", "-d"),
              owner: Optional[str] = typer.Option(None, "--owner", "-o"),
              columns: Optional[str] = typer.Option(
                  None, "--columns",
                  help="comma-separated source.dataset.column refs")):
    """Add/update a glossary term."""
    cols = [c.strip() for c in columns.split(",") if c.strip()] if columns else []
    _svc().set_term(name, definition, owner, cols)
    typer.secho(f"term '{name}' saved", fg="green")


@gloss_app.command("rm")
def gloss_rm(name: str):
    if not _svc().delete_term(name):
        typer.secho(f"term '{name}' not found", fg="red")
        raise typer.Exit(code=1)
    typer.secho(f"removed {name}", fg="green")


# --------------------------------------------------------------------------
# ETL designer
# --------------------------------------------------------------------------
etl_app = typer.Typer(help="ETL pipelines — visual DAGs of source/transform/target")
app.add_typer(etl_app, name="etl")


@etl_app.command("list")
def etl_list():
    """List saved pipelines."""
    _emit(_svc().etl_list(), None)


@etl_app.command("components")
def etl_components():
    """Palette: available component types + required config."""
    _emit(_svc().etl_components(), None)


@etl_app.command("show")
def etl_show(name: str):
    try:
        _emit(_svc().etl_get(name), None)
    except KeyError as e:
        typer.secho(str(e), fg="red")
        raise typer.Exit(code=1)


def _etl_spec(file: str) -> dict:
    try:
        return json.loads(Path(file).read_text())
    except Exception as e:
        typer.secho(f"cannot read pipeline spec: {e}", fg="red")
        raise typer.Exit(code=2)


@etl_app.command("validate")
def etl_validate(file: str,
                 sample: int = typer.Option(500, "--sample", "-n")):
    """Validate a pipeline spec (structure + sample execution)."""
    v = _svc().etl_validate(_etl_spec(file), sample=sample)
    for e in v["errors"]:
        typer.secho(f"  ERR  [{e.get('node')}] {e['message']}", fg="red")
    for w in v["warnings"]:
        typer.secho(f"  warn [{w.get('node')}] {w['message']}", fg="yellow")
    if v["valid"]:
        typer.secho("valid — sample execution succeeded on every node",
                    fg="green")
    else:
        raise typer.Exit(code=1)


@etl_app.command("preview")
def etl_preview(file: str,
                sample: int = typer.Option(500, "--sample", "-n")):
    """Run the pipeline on a sample and print per-node output."""
    _emit(_svc().etl_preview(_etl_spec(file), sample=sample), None)


@etl_app.command("export")
def etl_export(name_or_file: str):
    """Print pseudocode for a saved pipeline name or a spec JSON file."""
    svc = _svc()
    try:
        spec = _etl_spec(name_or_file) if Path(name_or_file).exists() \
            else svc.etl_get(name_or_file)
        typer.echo(svc.etl_pseudocode(spec))
    except (KeyError, FileNotFoundError, ValueError) as e:
        typer.secho(str(e), fg="red")
        raise typer.Exit(code=1)


@etl_app.command("save")
def etl_save(file: str):
    """Save a pipeline spec (JSON) into the app dir."""
    spec = _etl_spec(file)
    try:
        _svc().etl_save(spec)
    except ValueError as e:
        typer.secho(str(e), fg="red")
        raise typer.Exit(code=2)
    typer.secho(f"pipeline '{spec['name']}' saved", fg="green")


@etl_app.command("run")
def etl_run(name: str):
    """Execute a saved pipeline (targets with mode file/dataset write)."""
    try:
        r = _svc().etl_run(_svc().etl_get(name))
    except KeyError as e:
        typer.secho(str(e), fg="red")
        raise typer.Exit(code=1)
    _emit(r, None)
    if not r["ok"]:
        raise typer.Exit(code=1)


@etl_app.command("rm")
def etl_rm(name: str):
    if not _svc().etl_delete(name):
        typer.secho(f"pipeline '{name}' not found", fg="red")
        raise typer.Exit(code=1)
    typer.secho(f"removed {name}", fg="green")


@app.command()
def audit(path: str, dataset: Optional[str] = None, no_ai: bool = False,
          all_tables: bool = typer.Option(False, "--all",
                                          help="Audit every dataset/table in the source"),
          options: Optional[str] = typer.Option(
              None, help='JSON reader options, e.g. \'{"sep":"|"}\'')):
    """One-shot audit: profile + rules + anomalies + analysis for a file."""
    svc = _file_svc(path, options)
    if all_tables:
        data = svc.audit_schema("_cli", use_ai=not no_ai)
        s = data["summary"]
        typer.echo(f"Schema audit: {s['tables_audited']} tables  "
                   f"avg={s['avg_score']}/100  min={s['min_score']}/100  "
                   f"rules {s['total_failed_rules']}/{s['total_rules']} failed")
        for t in data["tables"][:15]:
            typer.echo(f"  {t['dataset']}: {t['score']}/100 "
                       f"({t['rules_failed']} failed rules)")
        return
    ds = dataset or svc.list_datasets("_cli")[0]
    data = svc.audit("_cli", ds, use_ai=not no_ai)
    run, prof, anom = data.get("run", {}), data.get("profile", {}), data.get("anomalies", {})
    typer.echo(f"Dataset: {data['dataset']}  rows={prof.get('row_count')}  "
               f"score={run.get('score')}/100  "
               f"rules {run.get('passed_rules')}/{run.get('total_rules')} passed  "
               f"anomalies={anom.get('count')}")
    typer.echo((data.get("analysis") or {}).get("summary", ""))
    for i in (data.get("analysis") or {}).get("issues", [])[:10]:
        typer.echo(f"  [{i.get('priority','')}] {i.get('rule','')}: "
                   f"{i.get('recommended_fix','')}")


@app.command()
def report(path: str, dataset: Optional[str] = None, format: str = "docx",
           out: Optional[str] = None, no_ai: bool = False,
           all_tables: bool = typer.Option(False, "--all",
                                           help="Audit + report every dataset in the source"),
           options: Optional[str] = typer.Option(
               None, help='JSON reader options, e.g. \'{"sep":"|"}\'')):
    """Audit a file and export a DOCX or PDF report."""
    svc = _file_svc(path, options)
    if all_tables:
        p = svc.report_schema("_cli", fmt=format, out_dir=out,
                              use_ai=not no_ai)
    else:
        ds = dataset or svc.list_datasets("_cli")[0]
        p = svc.report("_cli", ds, fmt=format, out_dir=out, use_ai=not no_ai)
    typer.secho(f"wrote {p}", fg="green")


# --------------------------------------------------------------------------
# schema contracts — pin a baseline, gate later loads against it
# --------------------------------------------------------------------------
schema_app = typer.Typer(help="Schema contracts: pin baselines, gate loads")
app.add_typer(schema_app, name="schema")


@schema_app.command("pin")
def schema_pin(path: str, dataset: Optional[str] = None,
               options: Optional[str] = None):
    """Pin the current schema as a new baseline version for a file."""
    svc = _file_svc(path, options)
    ds = dataset or svc.list_datasets("_cli")[0]
    entry = svc.pin_schema("_cli", ds)
    typer.secho(f"pinned {ds} as baseline v{entry['version']} "
                f"({len(entry['columns'])} columns)", fg="green")


@schema_app.command("versions")
def schema_versions(path: str, dataset: Optional[str] = None,
                    options: Optional[str] = None):
    """List pinned schema baseline versions for a file."""
    svc = _file_svc(path, options)
    ds = dataset or svc.list_datasets("_cli")[0]
    _emit(svc.schema_versions("_cli", ds), None)


@schema_app.command("diff")
def schema_diff(path: str, dataset: Optional[str] = None,
                version: Optional[int] = None,
                options: Optional[str] = None):
    """Diff a file's current schema against its pinned baseline."""
    svc = _file_svc(path, options)
    ds = dataset or svc.list_datasets("_cli")[0]
    _emit(svc.schema_diff("_cli", ds, version=version), None)


@app.command()
def gate(path: str, dataset: Optional[str] = None,
         version: Optional[int] = None,
         pin_if_missing: bool = False,
         options: Optional[str] = typer.Option(
             None, help='JSON reader options, e.g. \'{"sep":"|"}\'')):
    """Schema gate: fail (exit 1) if the file's schema breaks the baseline.

    Wire this into an ingestion script / ECS task before the load:
        datavigil schema pin landing/customers.csv      # once, v1 baseline
        datavigil gate landing/customers_v2.csv         # every batch
    """
    svc = _file_svc(path, options)
    ds = dataset or svc.list_datasets("_cli")[0]
    res = svc.schema_gate("_cli", ds, version=version,
                          pin_if_missing=pin_if_missing)
    for c in res.get("breaking", []):
        typer.secho(f"  BREAKING {c['kind']}: {c['column']} "
                    f"{c.get('from')} -> {c.get('to')}", fg="red")
    for c in res.get("warnings", []):
        typer.secho(f"  warning  {c['kind']}: {c['column']} "
                    f"{c.get('from')} -> {c.get('to')}", fg="yellow")
    for c in res.get("compatible", []):
        typer.echo(f"  ok       {c['kind']}: {c['column']} -> {c.get('to')}")
    typer.secho(res["message"], fg="green" if res["passed"] else "red")
    if not res["passed"]:
        raise typer.Exit(code=1)


@app.command()
def reconcile(mapping: str, name: Optional[str] = None,
              out: Optional[str] = None):
    """Run a saved or spec-file source->target reconciliation.

    `mapping` is either the name of a mapping saved in the UI/API, or a path
    to a JSON/YAML mapping spec. The spec may use `source_file`/`target_file`
    (paths) instead of registered source names.
    """
    svc = _svc()
    spec: object = mapping
    p = Path(mapping)
    if p.exists():
        text = p.read_text()
        if p.suffix.lower() in (".yaml", ".yml"):
            import yaml  # type: ignore
            spec = yaml.safe_load(text)
        else:
            spec = json.loads(text)
    if isinstance(spec, dict):
        spec = dict(spec)
        for side, fkey, skey, dkey in (
            ("a", "source_file", "source_a", "dataset_a"),
            ("b", "target_file", "source_b", "dataset_b"),
        ):
            if spec.get(fkey):
                sname = f"cli_{side}_{Path(spec[fkey]).stem}"
                svc.register_source(sname, "file", path=spec.pop(fkey))
                spec[skey] = sname
                spec.setdefault(dkey, svc.list_datasets(sname)[0])
    try:
        res = svc.reconcile(spec)
    except KeyError as e:
        typer.secho(str(e), fg="red")
        raise typer.Exit(code=2)
    _emit(res, out)
    s = res["summary"]
    typer.secho(
        f"Reconcile {res['mapping']}: {'PASS' if res['passed'] else 'FAIL'} — "
        f"{s['checks_passed']}/{s['checks_total']} checks passed",
        fg="green" if res["passed"] else "red")
    if not res["passed"]:
        raise typer.Exit(code=1)


@app.command()
def batch(manifest: str, parallel: Optional[int] = None,
          fail_fast: bool = False, out: Optional[str] = None):
    """Run a batch manifest (YAML/JSON): audits, reconciles, schema gates.

    Exit code is non-zero if any job fails — plug into CI / ECS scheduled
    tasks to break a batch on bad data.
    """
    svc = _svc()
    try:
        report = svc.run_batch(manifest, parallelism=parallel,
                               fail_fast=fail_fast)
    except Exception as e:
        typer.secho(f"batch failed: {e}", fg="red")
        raise typer.Exit(code=2)
    _emit(report, out)
    for r in report["results"]:
        mark = "PASS" if r["passed"] else "FAIL"
        extra = (f" score={r['score']}" if r.get("score") is not None
                 else f" {r.get('error', '')}"[:80])
        typer.secho(f"  [{mark}] {r['name']} ({r['type']}){extra}",
                    fg="green" if r["passed"] else "red")
    typer.secho(f"batch {'PASSED' if report['passed'] else 'FAILED'} — "
                f"{report['jobs_failed']}/{report['jobs_total']} jobs failed",
                fg="green" if report["passed"] else "red")
    if not report["passed"]:
        raise typer.Exit(code=1)


@app.command("llm-health")
def llm_health():
    """Check the configured LLM provider."""
    typer.echo(json.dumps(_svc().llm_health(), indent=2))


def _emit(obj, out: Optional[str]):
    text = json.dumps(obj, indent=2, default=str)
    if out:
        with open(out, "w") as f:
            f.write(text)
        typer.echo(f"wrote {out}")
    else:
        typer.echo(text)


if __name__ == "__main__":
    app()
