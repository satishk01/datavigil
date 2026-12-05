# DataVigil

An independent, open-source **data quality & profiling platform** — a free,
self-hostable platform built for
**non-technical (black-box) testers**: everything is one click in the browser,
no SQL or coding required.

## Feature pillars

| Pillar | What it does |
|--------|--------------|
| **Profiling** | Table/column profiling — null %, types, min/max/mean/stddev, distinct counts, value distributions, pattern detection (email, dates, structural masks), correlation analysis, auto type classification. |
| **Rules & Scoring** | A rule engine across DQ dimensions (completeness, uniqueness, validity, consistency, timeliness…), per-run execution with failed examples, and a weighted **0–100 DQ score** with per-dimension breakdown. Rule history is persisted for trends. |
| **Semantic de-dup** | Finds records that *mean* the same thing even when the text differs — synonym/abbreviation normalization ("4X4" ≈ "4WD", "St" ≈ "Street", "Apt" ≈ "Apartment"), token alignment for typos, and multi-column entity matching. Custom synonym dictionaries supported. |
| **Anomaly detection** | Statistical (z-score, IQR) + ML (Isolation Forest) + rare-category + pattern-break detection, plus a **real-time scorer** for streaming rows. |
| **AI / NL interface** | Describe a check in plain English → validated rules. Plain-language profile insights. Conversational Q&A. **AI root-cause analysis** explains every failed rule and recommends fixes. |
| **Audit & Reporting** | One-click **full audit** (profile → rules → score → anomalies → AI analysis) for a single table **or every table in a schema**, and exportable **DOCX / PDF reports** you can attach to a bug or share with stakeholders. |
| **Governance** | Data **catalog** (owner/steward/tier/tags per dataset), automatic **sensitivity classification** (PII, financial, credentials — value patterns + name heuristics), dataset & column-level **lineage** with impact analysis (reconcile mappings auto-harvest into edges), and a **business glossary**. |
| **Reconciliation** | Source→target mapping specs across 1:1, 1:N, N:1 and M:N cardinalities — key presence, value comparison, derived columns, and aggregate parity — reusable saved mappings with pass/fail verdicts. |
| **ETL designer** | A visual drag-and-drop pipeline builder (16 components: source/target, filter, dedup, expression, lookup, joiner, union, router, aggregator, sorter, rank, sequence, select/rename, pivot, unpivot) with per-component property **forms**, live **validate / preview / pseudocode**, and file **or database** targets — validate/preview are dry-runs, `run` is the only path that writes. |

## Quick start

```bash
# 1. install (core)
pip install -e .
# with database drivers:  pip install -e ".[all]"

# 2. launch the dashboard
datavigil serve            # → http://127.0.0.1:8000

# 3. or use the CLI (great for CI / scheduled jobs)
datavigil profile samples/parts_inventory.csv
datavigil run     samples/parts_inventory.csv --fail-under 80
datavigil anomalies samples/parts_inventory.csv
```

## Data sources

- **Files**: CSV, TSV, delimited text (`.txt`/`.dat` with any delimiter — `|` `;` `:` etc.),
  Excel (per-sheet), Parquet, JSON, JSON Lines (`.jsonl`/`.ndjson`), and fixed-width
  (`.fwf`) — upload in the UI or pass a path.
  Reader options (delimiter, encoding, header, widths…) are set per source:
  in the UI use the *reader options* box under the file picker; via API/CLI pass
  `options` params, e.g. `{"sep": "|", "decimal": ","}` or `--options '{"sep":"|"}'`.
- **IMS/COBOL copybooks**: fixed-length mainframe records (EBCDIC `cp037` or ASCII)
  described by a copybook — PIC X/9/S9, COMP-3 packed decimal, COMP binary,
  OCCURS, REDEFINES, FILLER, 88-levels, multiple 01 record layouts.
  Register as source type `copybook` with `path` (data file) + `copybook`
  (layout file). Each 01-level becomes a dataset.
- **Aurora PostgreSQL (AWS RDS)** — first-class support for **provisioned and
  serverless** clusters, three ways:
  - **Direct** (SQLAlchemy + psycopg2): pick "Aurora PostgreSQL" in the connect
    form; `sslmode=require` is added automatically. Tick **IAM authentication**
    to use a generated RDS token instead of a password (needs `boto3` +
    IAM-granted `rds-db:connect`). Works on every Aurora cluster.
  - **Via MCP / RDS Data API** (`rdsapi`): uses the
    [`awslabs.postgres-mcp-server`](https://github.com/awslabs/mcp) MCP server.
    **No network path to the DB needed** — queries go over the RDS Data API
    HTTPS endpoint. On provisioned clusters you must first enable it:
    `aws rds enable-http-endpoint --resource-arn <cluster-arn>`
    (or the cluster Actions menu in the console) — plus a Secrets Manager
    secret with the DB credentials and IAM perms `rds-data:ExecuteStatement` +
    `secretsmanager:GetSecretValue`. Supported engine: Aurora PG ≥ 13.11 /
    14.8 / 15.3 / 16.1 / 17.4 / 18.3.
  - **Via MCP / pgwire**: same MCP server but a direct wire connection —
    pick this if Data API is off or can't be enabled. Needs the DB endpoint
    reachable + a Secrets Manager ARN with username/password.
  - The MCP path needs `pip install mcp` and either `uv` (uvx) or
    `pip install awslabs.postgres-mcp-server`.
- **Other databases** (SQLAlchemy): PostgreSQL, MySQL/MariaDB, SQL Server, Oracle, Snowflake, SQLite.
  Connect with host/user/password or a full SQLAlchemy URL. Add a driver from the
  `optional-dependencies` extras for your database.

## AI configuration

Set the provider once in the UI (⚙ button, top-right) — no env files needed for
testers. Or via environment / `~/.datavigil/config.yaml`:

```bash
# AWS Bedrock (primary) — Nova Pro, Claude, Llama… any enabled model id
export DATAVIGIL_LLM_PROVIDER=bedrock
export DATAVIGIL_LLM_MODEL=us.amazon.nova-pro-v1:0
export DATAVIGIL_LLM_REGION=us-east-1          # or AWS_REGION / AWS_DEFAULT_REGION

# Bedrock auth — pick one (DATAVIGIL_LLM_AWS_AUTH):
#   profile      default AWS chain / named profile (env, ~/.aws, SSO, IAM role)
export DATAVIGIL_LLM_AWS_AUTH=profile
export DATAVIGIL_LLM_AWS_PROFILE=myprofile     # optional named profile
#   keys         long-term access key + secret (session token optional)
export DATAVIGIL_LLM_AWS_ACCESS_KEY_ID=AKIA…
export DATAVIGIL_LLM_AWS_SECRET_ACCESS_KEY=…
#   keys_session short-term keys — same + required session token
export DATAVIGIL_LLM_AWS_SESSION_TOKEN=…
#   api_key      Bedrock API key (bearer token — no SigV4 creds needed)
export DATAVIGIL_LLM_BEDROCK_API_KEY=…

# Other providers:
#   DATAVIGIL_LLM_PROVIDER=ollama   DATAVIGIL_LLM_BASE_URL=http://localhost:11434  DATAVIGIL_LLM_MODEL=llama3.1
#   DATAVIGIL_LLM_PROVIDER=openai / azure_openai + DATAVIGIL_LLM_API_KEY=…
#   DATAVIGIL_LLM_PROVIDER=none     (AI features off; everything else still works)
```

The NL-to-rule translator is **constrained to the rule registry** and validated
before execution, so a hallucinated rule type can never run.

## For black-box testers

1. `Start-DataVigil.bat` → browser opens.
2. Upload a file **or** connect to Aurora (direct or "via AWS (MCP)").
3. Pick a table in the **Datasets** list.
4. **Audit & Report** tab → **Audit this table** (or **Audit whole schema** to check every table in the source at once) → **Download DOCX / PDF**.

See [BLACK_BOX_TEST_GUIDE.md](BLACK_BOX_TEST_GUIDE.md) for the full walkthrough,
or **[test-steps.pdf](test-steps.pdf)** — a printable test plan covering
every feature with expected results and a sign-off matrix (regenerate with
`python docs/build_test_steps_pdf.py`).

### Sample data

`samples/` contains deterministic test data for every feature — CSV,
pipe/semicolon-delimited text, NDJSON, fixed-width, an IMS/COBOL copybook
(`custcopy.cpy` + `custcopy.dat`, EBCDIC with COMP-3), good/bad reconcile
pairs for 1:1, 1:N and N:1 cardinalities, schema-gate variants
(`customers_v2_breaking.csv`, `customers_v3_compatible.csv`), ready-made
`mappings/` reconcile specs, a batch manifest, ETL pipeline specs in
`samples/etl/`, and SQL deploy scripts (`sql/aurora_setup.sql`,
`sql/etl_demo_setup.sql`) mirroring the files for RDS/Aurora. Regenerate
with `python samples/generate_samples.py` (`--sqlite` also seeds a local
`samples/etl_demo.db` — an sqlite twin of the RDS schema, for zero-infra
end-to-end runs). See `samples/README.md` for the numbered E2E runbook
covering every pillar (P0–P11 + E1–E7).

## Reconciliation & schema contracts

- **Mappings** (`Reconcile` tab / `PUT /api/mappings/{name}`): declare how a
  source dataset maps to a target — key pairs, column renames, derived
  columns (`transform` expressions like `first + ' ' + last` or
  `qty * price`), declared **cardinality** (`1:1`, `1:N`, `N:1`, `M:N`), and
  aggregate checks (`sum`/`count`/`min`/`max`/`mean` with tolerance).
- **Reconcile** runs the checks: schema presence, row counts, key
  uniqueness per cardinality, missing/orphan keys, row-level value match on
  joined keys, and aggregate parity — returning pass/fail plus examples.
- **Schema gate**: pin a dataset's schema as a versioned baseline
  (`datavigil schema pin FILE`), then `datavigil gate FILE` on each new
  extract. Removed columns and type changes (e.g. `customer_id` string →
  int) are classified **breaking** and exit non-zero — wire it into an
  ingestion script or scheduled job to break the batch before the load.
- **Batch**: `datavigil batch manifest.yml` runs a YAML manifest of
  `audit` / `reconcile` / `gate` / `pair` jobs in parallel and fails the
  process if any job fails — built for CI and scheduled batch windows.

## Semantic de-duplication

Classic dedup removes rows identical on a key. Semantic dedup catches
records that *mean* the same thing: "Tundra 4X4" ≈ "Tundra 4WD" ≈
"Tundra Four-Wheel Drive", "123 Main St" ≈ "123 Main Street",
"Apt" ≈ "Apartment", "Inc" ≈ "Incorporated" — plus case/punctuation
variants and small typos ("Jon Smith" ≈ "John Smith").

```
datavigil dedup customers.csv                        # match on all columns
datavigil dedup vehicles.csv -c model,trim -t 0.9    # match key + threshold
datavigil dedup crm.csv -c address --synonyms '{"hwy":"highway"}'
datavigil dedup crm.csv -c address --synonyms mydict.json --no-builtin
```

In the dashboard use the **Dedup** tab; via API `POST /api/dedup`.
Each cluster reports a canonical value, its member rows, a minimum
similarity score, and why records matched — the canonical value doubles
as the standardised output for cleansing. Matching works by normalizing
tokens through a built-in dictionary plus your custom
`{alias: canonical}` map, blocking candidate pairs on shared tokens,
then scoring token-aligned + edit similarity. For pass/fail quality
gates, the `semantic_unique` rule type runs the same engine inside the
scoring pipeline (it's also reachable from "Add via AI" — e.g. *"flag
near-duplicate customer names"*).

**Built-in dictionary** (~700 aliases in `dedup/builtin.py`), grouped
into four domains so you can restrict which apply — e.g. `--domains
auto` stops "estate"→wagon from firing on real-estate data:

| Domain | Coverage |
|--------|----------|
| `generic` | ordinals (1st/first), roman numerals, titles (jr/dr), `and`→`&` |
| `address` | USPS street suffixes (street→st…), units (apartment→apt), directionals (north→n), all US states + multi-word forms, common city abbreviations (nyc→ny, vegas→lv, philly→philadelphia), countries |
| `business` | org suffixes (incorporated→inc, limited→ltd), dept words (manufacturing→mfg, associates→assoc…), institutions |
| `auto` | **deep Toyota + broad multi-make**: drivetrain (4x4/awd/quattro/4matic/xdrive/all-trac→awd), transmissions (automatic/at→auto, cvt/dct/mt), engines (v6/v8/d-4d/tdi→diesel, hsd→hybrid, plug-in→phev), cab styles (crewmax/double cab/supercrew→crew cab, access cab→extended cab), body styles (saloon→sedan, estate→wagon, cabriolet→convertible, coupe/suv…), Toyota model aliases (hilux surf→4runner, gr86→gt86, landcruiser, prius prime→phev…), trims (le/xle/se/limited/platinum/trd/sr5…), features (moonroof→sunroof, running boards/nerf bars→side steps, smart key→keyless), make abbreviations (chevy→chevrolet, vw→volkswagen, merc→mercedes…) |

Normalization also splits letter/digit boundaries, so concatenated
model codes equal spaced forms: `RX350` ≈ `RX 350`, `V-6` ≈ `V6`,
`F-150` ≈ `F150`, `4Runner` ≈ `4 Runner`. Canonical values resolve
transitively — a custom alias like `{"nyc": "new york city"}` still
converges on `ny` because the canonical is run back through the
built-in pipeline.

**Shared synonym dictionary** — domain vocabulary is managed once and
applies to every dedup run and `semantic_unique` rule (stored at
`~/.datavigil/synonyms.json`; per-run synonyms override it):

```
datavigil synonyms add nyc "new york city"   # alias -> canonical
datavigil synonyms add "dept of def" dod      # multi-word works too
datavigil synonyms import mydict.json         # bulk import
datavigil synonyms list | rm ALIAS
# API: GET/PUT/DELETE /api/synonyms   —   UI: Dedup tab editor
```

### Governance — catalog, classification, lineage, glossary

```
datavigil classify people.csv                      # scan a file for sensitive columns
datavigil catalog list                             # every catalogued dataset
datavigil catalog classify crm.customers           # classify a registered dataset
datavigil catalog set crm.customers --owner team --tier gold --tags "pii,core"
datavigil lineage add a.raw b.clean --job etl_daily
datavigil lineage impact a.raw                     # blast radius + sensitivity
datavigil lineage columns b.clean                  # column-level lineage
datavigil glossary add "Net Revenue" -d "rev minus returns" --columns dw.m.rev
# API: /api/catalog, /api/lineage, /api/glossary  —  UI: Govern tab
```

- **Catalog** (`~/.datavigil/catalog.json`) — owner, steward, tier
  (bronze/silver/gold), tags, description, and per-column classification
  per dataset. Auto-classification marks columns `confirmed: false`;
  anything you set in the UI/API is `confirmed: true` and survives
  re-classification — machine proposals, human confirmations.
- **Classification** — two evidence layers per column: value patterns
  (email, SSN, credit card, IBAN, phone, ZIP, IP…) and column-name
  heuristics (`dob`, `salary`, `password`, `passport`…). Each flag lists
  its signals so it's explainable. Levels: `internal` <
  `confidential` < `restricted`; the dataset inherits the max.
- **Lineage** (`~/.datavigil/lineage.json`) — edges record
  `source.dataset -> source.dataset` + the *job* that moves the data +
  an optional column map (`src`, `tgt`, `transform`). **Reconcile
  mappings become edges automatically** — lineage is a by-product of
  work you already do, not double entry. Cycles are rejected;
  `impact` shows the blast radius with each downstream node's
  sensitivity/tier.
- **Glossary** (`~/.datavigil/glossary.json`) — business terms with
  definitions, owners, and the physical `source.dataset.column` refs
  that implement them.

### Visual ETL designer

Design File→Table and Table→Table flows on a canvas (Informatica-style
components), **prove the logic on a data sample**, then export ordered
pseudocode — before any real run. UI: **ETL** tab.

```
datavigil etl save SPEC.json             persist a pipeline (~/.datavigil/etl/*.json)
datavigil etl list|show|rm               saved pipelines
datavigil etl validate SPEC.json         static + executable checks on a sample
datavigil etl preview  SPEC.json         per-node sample output (columns + rows)
datavigil etl export   SPEC.json         ordered pseudocode
datavigil etl run      NAME              execute for real — writes the targets
# API: /api/etl/components, /api/etl CRUD, validate, preview, pseudocode, run
```

Components (all in the palette): `source`, `target`, `expression`,
`filter`, `sorter`, `rank`, `sequence`, `select`, `lookup`, `joiner`
(master/detail ports), `union`, `router` (named output groups +
default), `aggregator`, `dedup` (exact or **semantic** — reuses the
dedup engine), `pivot`, `unpivot`.

- **Executable validation** — `validate` doesn't just check the DAG:
  it *runs* every node on a sample of the real source data, so a bad
  filter expression, a missing join key, or a broken lookup is caught
  with an error that names the node — before export, not in prod.
- **Pseudocode export** — topological order, one line per node
  (`src := LOAD s.orders`, `pos := FILTER src WHERE amt > 0`…) — a
  handoff spec a developer can implement in any stack.
- **Lineage harvest** — saving a pipeline records `source.dataset →
  target` edges (including lookup reference datasets) in the lineage
  graph automatically; deleting it removes them.
- Targets write to `preview` (no side effects), `file`/`dataset` (path),
  or **`table`** — `{"source","dataset","if_exists"}` writes into a
  registered DB table (RDS/Aurora via SQLAlchemy) or file source.
  `validate`/`preview` are dry-runs — they prove reachability but never
  write. `run` / `POST /api/etl/run` executes for real and harvests
  lineage. Ready-made specs in `samples/etl/` (see `samples/README.md`).

## CLI reference

```
datavigil serve [--host H --port P]      launch dashboard + API
datavigil sources list|add|rm            register file/DB sources (-p '{json params}')
datavigil profile PATH [--insights]      profile a file, print JSON
datavigil run PATH [--fail-under N]      suggest+run rules, exit non-zero if score < N
datavigil anomalies PATH [--methods ...] detect anomalies
datavigil dedup PATH [-c cols] [-t 0.85] [-s synonyms.json] [-d domains]   semantic duplicates
datavigil synonyms list|add|import|rm      manage the shared synonym dictionary
datavigil classify PATH                    scan a file for sensitive columns
datavigil catalog  list|show|set|classify  data catalog: owners, tiers, tags, PII
datavigil lineage  list|add|rm|upstream|downstream|impact|columns   flow graph
datavigil glossary list|add|rm             business terms -> columns
datavigil etl list|show|rm                 saved ETL pipelines
datavigil etl save SPEC.json | run NAME    persist / execute a pipeline
datavigil etl validate|preview|export SPEC.json   prove + export a pipeline
datavigil audit   PATH [--no-ai] [--all]  one-shot audit summary (per file or --all = whole source)
datavigil report  PATH --format docx|pdf [--out DIR] [--all]   export a report file
datavigil reconcile NAME|SPEC.json       run a saved mapping or a spec file
datavigil schema pin PATH                pin current schema as baseline vN
datavigil schema versions|diff PATH      list baselines / diff vs latest
datavigil gate   PATH [--pin-if-missing] fail (exit 1) on breaking schema changes
datavigil batch  MANIFEST.yml [--parallel N] [--fail-fast]   run a job manifest
datavigil llm-health                     check the configured LLM
```

All file commands accept `--options '{"sep":"|"}'` for reader options.

## Architecture

```
connectors/   source abstraction (files, copybook, SQLAlchemy DBs, Aurora/MCP Data API)
profiling/    profiler + pattern inference
rules/        rule registry, engine+scoring, auto-suggester
dedup/        semantic dedup: normalization+synonyms, token blocking, clustering
govern/       catalog, sensitivity classification, lineage graph, glossary
etl/          pipeline engine: 16 components, dry-run validate/preview, pseudocode export
reconcile/    source->target reconciliation (keys, values, cardinality, aggregates)
anomaly/      statistical + ML detectors, real-time scorer
llm/          pluggable provider (bedrock/ollama/openai/azure), NL→rules,
              insights, Q&A, failure root-cause analysis
report/       DOCX + PDF report renderers
core/         models, config, schema contracts, batch runner, DataVigilService orchestrator
api/          FastAPI app (REST + dashboard)
web/          dashboard (HTML/CSS/JS)
cli.py        Typer CLI
```

Everything flows through `DataVigilService` (`core/service.py`) — the API, CLI, and
tests all use the same facade, so new surfaces are thin.

## Deployment notes

- **State** lives under `DATAVIGIL_HOME` (default `~/.datavigil`) —
  sources, rulesets, mappings, catalog, lineage, glossary, synonyms,
  schema contracts, run history. All writes are **atomic** (temp file +
  `os.replace`) and mutation paths are **lock-guarded** in-process, so a
  crash can't leave a torn state file and concurrent API calls can't
  lose updates. All timestamps are **UTC**.
- **API auth**: set `DATAVIGIL_API_KEY` to require an `X-API-Key`
  header on every `/api/*` call (`/api/health` stays open for
  monitoring). Unset = open, for local use.
- **Secrets**: source params accept env references — register with
  `"password": "${PGPASS}"` and the reference (not the secret) is what
  lands in `state.json`; it's resolved at connect time.
- **Row caps**: `load()` caps at `cfg.max_profile_sample` by default to
  keep the UI/reports responsive; pass an explicit `limit` to override.

## Tests

```bash
pytest -q
```

## Extending

- **New rule type**: add a `@rule(...)`-decorated function in `rules/registry.py`.
  It is automatically available to the engine, the suggester, the NL translator, and the UI.
- **New connector**: implement `Connector` (`list_datasets` + `load`, plus `save` if the
  source can be a pipeline write target) and register it in `connectors/__init__.py`.
- **New LLM provider**: add a subclass in `llm/provider.py`.

