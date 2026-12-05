# Sample data pack — full end-to-end test kit

Everything needed to exercise **every** DataVigil feature, file-based and
RDS-backed. Regenerate all data with:

```bash
python samples/generate_samples.py            # CSV/copybook/manifest files
python samples/generate_samples.py --sqlite   # also seeds samples/etl_demo.db
```

`--sqlite` builds `etl_demo.db` (sources + empty typed targets) so the whole
ETL table-write flow runs locally with **zero external infrastructure** — same
SQLAlchemy write path RDS uses.

## File inventory

| File | Shape | Used for |
|------|-------|----------|
| `parts_inventory.csv` | 2000 × 9 | Profiling, rules, anomalies, dedup, audit — nulls, negatives, dup checks, correlation |
| `customers_src.csv` | 8 × 5 | Reconcile source; schema-gate baseline |
| `stg_customers.csv` / `_bad` | 8 × 4 | Reconcile 1:1 — PASS / FAIL (missing 106, orphan 999, wrong name 103) |
| `orders_src.csv` | 12 × 6 | Reconcile source (order_total = qty × unit_price) |
| `stg_orders.csv` / `_bad` | 12 × 5 | 1:1 + `sum(order_total)` = 463.29 — PASS / FAIL |
| `order_lines.csv` | 24 × 4 | 1:N fanout (2 lines per order) |
| `txn.csv` | 20 × 3 | N:1 source |
| `daily_summary.csv` / `_bad` | 4 × 3 | N:1 target — `sum(amount→total_amount)` = 3148.75 / +100 drift FAIL |
| `parts_pipe.txt` | 30 × 3 | Pipe-delimited `{"sep":"|"}` |
| `parts_semicolon.csv` | 30 × 2 | `{"sep":";","decimal":","}` |
| `customers.ndjson` | 8 × 5 | JSON Lines |
| `customers_fwf.fwf` | 8 × 4 | Fixed-width `{"widths":[4,12,12,8],"names":[...]}` |
| `custcopy.cpy` + `.dat` | 3 × 8 | IMS/COBOL copybook (EBCDIC, COMP-3, OCCURS, REDEFINES) |
| `customers_v2_breaking.csv` | 8 × 4 | Schema gate BREAKING: id→string, segment dropped |
| `customers_v3_compatible.csv` | 8 × 6 | Schema gate COMPATIBLE: +loyalty_tier |
| `vehicles.csv` | 9 × 2 | Dedup dictionary demo: `Tundra 4X4/4WD/4x4`, `Camry SE/Special Edition`, `St/Street/Ave` addresses |
| `quality_snapshot.csv` | 39 × 5 | Rules-drift demo — CLEAN baseline extract |
| `quality_snapshot_dirty.csv` | 43 × 5 | Same schema degraded: nulls + broken date — copy over the clean file to mimic drift |
| `batch_manifest.yml` | 6 jobs | `datavigil batch` — CI gate |
| `mappings/*.json` | 4 specs | Ready-made reconcile mappings (PASS, FAIL, derived, N:1) |
| `sql/aurora_setup.sql` | 11 tables | Aurora demo schema `demo` (reconcile/governance) |
| `etl_orders_raw.csv` | 20 × 8 | ETL fact — planted dirt: dup O-1002, -2/0 qty, CANCELLED, C999/SKU-999 |
| `etl_customers_ref.csv` | 8 × 5 | Lookup dim (+ `contact_email` PII for classify) |
| `etl_products_ref.csv` | 8 × 4 | Join dim (sku, unit_cost) |
| `etl_returns.csv` | 5 × 5 | Second fact — union/joiner |
| `etl_wide_sales.csv` | 10 × 4 | Unpivot source |
| `etl/*.json` | 4 pipelines | Saved ETL specs — matrix below |
| `sql/etl_demo_setup.sql` | 9 tables | RDS deploy: schema `etl` + empty typed targets |
| `etl_demo.db` | generated | sqlite twin of the above (`--sqlite` flag) |

---

## S0 — Setup (once)

```bash
# local sqlite "RDS" — mirrors etl_demo_setup.sql
python samples/generate_samples.py --sqlite

# register sources (persists in ~/.datavigil/state.json)
datavigil sources add files   file   -p '{"path":"samples"}'
datavigil sources add etl_db  sqlite -p '{"database":"samples/etl_demo.db"}'
datavigil sources list                       # expect: files, etl_db

# real RDS instead (password via env-ref — never stored in plaintext):
export RDS_PASS=secret
datavigil sources add etl_db rds -p '{"host":"<ep>","database":"<db>",
  "schema":"etl","user":"u","password":"${RDS_PASS}"}'

datavigil serve --port 8000                  # UI + API on :8000
```

**Expect**: `sources list` shows both; UI Sources panel lists them;
`${RDS_PASS}` is stored as the *reference*, resolved at connect — unset env
vars are rejected at registration.

## P1 — Profile & rules

```bash
datavigil profile samples/parts_inventory.csv
datavigil run     samples/parts_inventory.csv --fail-under 95   # exits 1
datavigil run     samples/parts_inventory.csv --fail-under 50   # exits 0
```

**Expect**: 9 columns typed (supplier_price/lead_time numerics); rule
suggestions; a score < 95 (planted nulls/negatives) but > 50.

## P2 — Anomalies

```bash
datavigil anomalies samples/parts_inventory.csv
```

**Expect**: outlier rows flagged (planted negatives/extremes).

## P3 — Dedup

```bash
datavigil dedup samples/etl_orders_raw.csv -c order_id            # dup on a key column
datavigil dedup samples/parts_inventory.csv -c part_name          # semantic
datavigil synonyms list    # shared dictionary (4WD~4X4, St~Street …)
```

**Expect**: 1 `O-1002` cluster (20 rows → 19 kept — labelled *semantic* since
"exact" requires identity on every column); 6 semantic clusters on part
names — planted truncated prefixes (`Hydrauli` ≈ `Hydraulic`,
`Electrica` ≈ `Electrical`).

## P4 — Reconcile (all cardinalities)

Ready-made mapping specs live in `samples/mappings/` — each uses
`source_file`/`target_file` so it self-registers, no source setup needed:

```bash
datavigil reconcile samples/mappings/customers_stg.json      # PASS
datavigil reconcile samples/mappings/customers_stg_bad.json  # FAIL (exit 1)
datavigil reconcile samples/mappings/orders_stg.json         # PASS + sum agg
datavigil reconcile samples/mappings/txn_daily.json          # N:1 PASS
```

**Expect**: `customers_stg` → 4/4 checks PASS (full_name derived from
first+last); `_bad` → missing `106`, orphan `999`, wrong name on `103`;
`orders_stg` → `sum(order_total)` = 463.29; `txn_daily` → `sum(amount)` =
3148.75 per day (the `_bad` files drift these — batch manifest P8 exercises
them too). Every reconcile also **harvests a lineage edge** into the Govern
tab.

## P5 — Schema contracts / gates

Baselines are keyed by the file's path — when gating a *different* filename
against it, pass `--dataset` with the pinned key:

```bash
datavigil schema pin samples/customers_src.csv                       # v1
datavigil schema diff samples/customers_v3_compatible.csv \
    --dataset samples/customers_src.csv                              # COMPATIBLE
datavigil gate samples/customers_v2_breaking.csv \
    --dataset samples/customers_src.csv                              # FAIL
```

**Expect**: v3 adds `loyalty_tier` → compatible; v2 reports
`BREAKING column_removed: segment` + `BREAKING type_changed: customer_id
numeric → categorical` → exits 1. (`schema pin` on the file itself prints
the baseline key, e.g. `samples\customers_src.csv` — use that verbatim.)

## P6 — Governance

```bash
datavigil classify samples/etl_customers_ref.csv      # PII evidence, any file
datavigil catalog classify files.etl_customers_ref    # into the catalog
datavigil catalog set files.etl_customers_ref --owner alice --tier gold \
                  --description "customer reference" --tags "ref,pii"
datavigil catalog show files.etl_customers_ref        # owner+level+signals
datavigil lineage add files.etl_orders_raw etl_db.tgt_sales_mart \
                  --job etl:orders_mart \
                  --columns '[{"src":"qty","tgt":"units"}]'
datavigil lineage upstream   etl_db.tgt_sales_mart
datavigil lineage impact     files.etl_orders_raw     # blast radius + PII
datavigil glossary add "net revenue" -d "qty*price after rejects"
datavigil glossary list
```

**Expect**: `contact_email` flagged `pii.direct (confidential)` with
`name:contact_email, pattern:email (100%)` evidence; `segment` also flags on
a passport-pattern heuristic (shows why human **confirmation** matters —
auto-classification proposes, steward confirms); catalog shows owner/tier
with `confirmed:false` until `catalog set` edits; lineage BFS walks the
edge; impact annotates downstream sensitivity.

## P7 — Audit & report

```bash
datavigil audit  samples/parts_inventory.csv
datavigil report samples/parts_inventory.csv --format docx --out ./reports
datavigil report samples/parts_inventory.csv --format pdf  --out ./reports
# --out is a directory; the file lands as datavigil_report_<ds>_<ts>.docx
```

**Expect**: audit prints score+rules+anomalies; reports include a
**Governance section** (sensitivity level, owner/tier, flagged columns w/
evidence, upstream/downstream lineage) — audit auto-classifies the dataset
into the catalog as a side effect.

## P8 — Batch / CI gate

```bash
datavigil batch samples/batch_manifest.yml
```

**Expect**: 6 jobs (schema gate, 3 reconcile, N:1, audit fail_under=50) — all
pass; edit `stg_orders.csv` → `stg_orders_bad.csv` in job 3 to see a FAIL +
non-zero exit.

## P9 — ETL designer (see matrix E1–E7 below)

```bash
datavigil etl components                               # 16 palette types
datavigil etl validate samples/etl/orders_mart_file_to_table.json  # dry-run
datavigil etl preview  samples/etl/orders_mart_file_to_table.json  # per-node
datavigil etl export   samples/etl/orders_mart_file_to_table.json  # pseudocode
datavigil etl save     samples/etl/orders_mart_file_to_table.json
datavigil etl run      orders_mart_file_to_table                   # WRITES
datavigil etl export   orders_mart_file_to_table                   # by name
```

UI path: **ETL tab** → drag palette chips onto canvas → drag wires between
port dots (out-ports right, in-ports left; router gets a port per group +
`default`, joiner gets `M`/`D`) → click a node → **property form** (per-type
fields, source/dataset dropdowns, group/agg row editors — JSON stays synced)
→ **Validate** (executable dry-run, zero writes) → **Preview** (per-node
rows incl. router group views) → **Pseudocode** → **Save** (harvests lineage).

## P10 — Security

```bash
export DATAVIGIL_API_KEY=test123
datavigil serve --port 8000
curl http://127.0.0.1:8000/api/sources                        # 401
curl -H "X-API-Key: test123" http://127.0.0.1:8000/api/sources  # 200
```

**Expect**: `/api/*` gated (health stays open); without the env var, open
(local dev default).

## P11 — RDS deployment

```sql
psql -h <rds> -U <u> -d <db> -f samples/sql/aurora_setup.sql      -- demo schema
psql -h <rds> -U <u> -d <db> -f samples/sql/etl_demo_setup.sql    -- etl schema
```

Then register `etl_db` as `rds`/`postgres` (see S0) and rerun P9/E1–E7 —
identical expected results prove dialect-independence.

---

## ETL test matrix — expected results

Each spec: `validate` (executable dry-run, **no writes**) → `preview` →
`save` + `run`.

| # | Spec | Flow | Expected |
|---|------|------|----------|
| E1 | `etl/orders_mart_file_to_table.json` | CSV → DB table | `tgt_rejects` 2 rows (O-1010, O-1011); `tgt_sales_mart` 9 rows, `sum(total_revenue)`=**3979.73**, `sum(n_orders)`=16; top row West/Silver 822.85 |
| E2 | `etl/orders_mart_table_to_table.json` | table → table | identical results — dialect-independence |
| E3 | `etl/net_movement.json` | orders ∪ returns → file | `etl_out/net_units.csv`: SKU-200→7, SKU-300→22, SKU-302→50 |
| E4 | `etl/reshape_demo.json` | pivot/unpivot/seq/rank | `long_sales.csv` 30 rows; `daily_channel.csv` matrix; `top_orders.csv` ≤3/channel |
| E5 | break any spec | negative | bad `condition` / ghost `key`/`source` → `validate` names the node, **zero writes** |
| E6 | `dedup_orders` step | dedup | 20 raw → 19 (exact `O-1002` dropped) |
| E7 | lookup `C999` / join `SKU-999` | null tolerance | rows survive w/ null region/category — visible in preview |

`etl run` **and** `etl save` harvest lineage edges (Govern tab / `lineage
list` shows `etl_orders_raw`/`ref_customers`/`src_*` → `tgt_*` under job
`etl:<pipeline>`). `validate`/`preview` never write — even with
`mode:"table"` targets (reachability is still checked).

## Automated suites

```bash
python -m pytest tests/ -q            # 102 tests: engine, API, CLI, UI wiring
python tests/e2e_ui_playwright.py     # 46 browser checks — drives the designer
                                      # like a user (drag, wire, forms, save)
```
