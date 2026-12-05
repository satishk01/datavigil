# DataVigil — Black-Box Test Guide

For a non-technical tester. No coding required — **every test step runs in the
dashboard UI**. The only non-UI actions in this guide are *environment setup*
(copying a sample file to simulate a new extract, or running a SQL script to
build a demo database) — never the test execution itself. Tick each ✅ when
the expected result appears; if anything differs, record it under
*Reporting a problem* at the end.

> The same plan exists as a printable checklist in **`test-steps.pdf`**
> (regenerate with `python docs/build_test_steps_pdf.py`).

**What's covered:** every feature of the tool — the connections hub (files,
S3, databases, Aurora MCP; stored-connection test/edit/use/delete), file
formats (CSV, custom delimiters, JSON/NDJSON, fixed-width, IMS/COBOL
copybooks), profiling, rules & scoring (including different rules per table),
anomaly detection, source→target reconciliation (1:1 / 1:N / N:1 / M:N,
derived columns, aggregates), schema versioning & the breaking-change gate,
batch manifests, audits & report export, exact & semantic deduplication,
governance (PII classification, catalog, lineage, glossary), the **ETL
designer** (drag-and-drop pipelines, validate, preview, pseudocode), the
**ETL run monitor** (Informatica-style live execution logs, insert / truncate
/ upsert target loads, failure diagnosis, run history, log export) — and the
same feature set run against a live Aurora PostgreSQL schema (section 15).
AI-dependent cases are marked *optional* and need an LLM key.

---

## 0. Start the app & sample data

**Windows (packaged build):** double-click `Start-DataVigil.bat`.
**From source:** `datavigil serve`, then open <http://127.0.0.1:8000>.

✅ **Expected:** Dashboard with eleven tabs — *Connections, Profiling,
Rules & Score, Anomalies, Dedup, Reconcile, Audit & Report, Govern,
ETL Design, ETL Run, Ask* — and a left sidebar with **quick file upload**
plus the source/dataset selectors. All connection registration forms live in
the **Connections** tab.

Also check:

- ⚙ button (top-right) opens **LLM settings** — pick provider (AWS Bedrock /
  Ollama / OpenAI / Disabled) → Save. Everything except the AI-marked cases
  works with `LLM: offline`.
- 🌙/☀ theme toggle (top-right corner) switches dark/light — cosmetic only.

**Sample files** live in `samples/` — regenerate any time:

```
python samples/generate_samples.py
```

| File | Rows × Cols | Used for |
|------|-------------|----------|
| `parts_inventory.csv` | 2000 × 9 | profiling / rules / anomalies / audit |
| `customers_src.csv` + `stg_customers.csv` / `_bad` | 8 | 1:1 reconcile + derived `full_name` |
| `orders_src.csv` + `stg_orders.csv` / `_bad` | 12 | 1:1 reconcile + aggregate sum |
| `order_lines.csv` | 24 | 1:N fanout |
| `txn.csv` + `daily_summary.csv` / `_bad` | 20 / 4 | N:1 aggregate reconcile |
| `parts_pipe.txt`, `parts_semicolon.csv` | 30 | custom delimiters |
| `customers.ndjson` | 8 | JSON Lines |
| `customers_fwf.fwf` | 8 | fixed-width |
| `custcopy.cpy` + `custcopy.dat` | 3 | IMS/COBOL copybook (EBCDIC, COMP-3) |
| `customers_v2_breaking.csv`, `customers_v3_compatible.csv` | 8 | schema-gate scenarios |
| `enroll_src.csv` + `enroll_tgt.csv` / `enroll_tgt_bad.csv` | 5 | M:N junction reconcile (composite key) |
| `batch_manifest.yml` | 6 jobs | batch runner |
| `sql/aurora_setup.sql` | 14 tables | Aurora demo schema `demo` |
| `mappings/*.json` | 4 specs | ready-made reconcile mappings |
| `etl_orders_raw.csv` | 20 × 8 | ETL fact table (planted dirty rows) |
| `etl_customers_ref.csv` / `etl_products_ref.csv` | 8 / 6 | ETL lookup dimensions |
| `etl_returns.csv`, `etl_wide_sales.csv` | 8 / 9 | ETL union + unpivot inputs |
| `etl/*.json` | 4 pipelines | ETL specs (file→table, table→table, union, reshape) |
| `sql/etl_demo_setup.sql` | 9 tables | RDS schema `etl` (5 sources + 4 empty targets) |

> For a zero-infrastructure ETL target, `python samples/generate_samples.py --sqlite`
> also builds `samples/etl_demo.db` — the same 9 tables in SQLite. The ETL
> sections register it through the Connections UI as a SQLite connection.

> Section 8 (schema gate) has you create `samples/gate_input.csv` yourself by
> copying another file over it — that simulates "a new extract landed with the
> same filename". Delete it when you are done (or leave it; it is ignored).

---

## 1. Connections hub — file connections

All registration happens in the **Connections** tab (first tab). The left
side holds the creation forms; the right side lists every stored connection.

### 1.1 Upload a CSV (file picker) ✅

1. Sidebar → **Upload a file** → Choose File → `samples/parts_inventory.csv`.
2. Click `parts_inventory.csv` in the **Datasets** list.

✅ Toast *"Uploaded parts_inventory.csv → source \"parts_inventory\""*; the source dropdown switches to
the new source **and its dataset is auto-selected and activated** — no need
to pick anything manually. File datasets display by basename
(`parts_inventory.csv`) with the full path on hover; the same file can be
re-uploaded immediately (the picker resets).

### 1.2 Upload with reader options ✅

1. **First** paste `{"sep":";","decimal":","}` into the **reader options**
   box under the file picker — options must be filled in *before* you pick
   the file, because they are sent with the upload.
2. **Then** Choose File → `samples/parts_semicolon.csv`.
3. Profile it (Profiling tab → Profile dataset).

✅ **30 rows × 2 columns**; `unit_cost` is numeric. If you see 1 column of
garbage instead, you uploaded without the options — re-upload (the picker
resets, so choosing the same file again works).

### 1.3 Pipe-delimited `.txt` via the file connection form ✅

1. **Connections** tab → *register a local file / copybook*: name `pipe_src`,
   path `samples/parts_pipe.txt`, options & copybook blank → **Register file source**.
2. Profile the dataset.

✅ **30 rows × 3 columns** — `|` auto-sniffed (or force `{"sep":"|"}`).

### 1.4 JSON Lines ✅

Register `nd_src`, path `samples/customers.ndjson`. Profile.

✅ **8 rows × 5 columns**; `customer_id` gets the **key** tag.

### 1.5 Fixed-width ✅

Register `fwf_src`, path `samples/customers_fwf.fwf`, options
`{"widths":[4,12,12,8],"names":["id","first","last","segment"]}`. Profile.

✅ **8 rows × 4 columns** named `id, first, last, segment`.

### 1.6 IMS/COBOL copybook (EBCDIC + COMP-3) ✅

Register `cb_src`: path `samples/custcopy.dat`, copybook `samples/custcopy.cpy`.

✅ Dataset **CUSTOMER-RECORD** (the 01-level); profile shows
**3 rows × 8 columns** — `CUST-ID, CUST-NAME, CUST-BALANCE, CUST-STATUS,
ORDER-COUNT, TAG-CD_1, TAG-CD_2, CUST-TYPE`. FILLER and the REDEFINES field
stay hidden. Packed-decimal balances decode to `12345.67, -9999.50, 500.00`;
binary `ORDER-COUNT` = `42, 7, 15`.

### 1.7 Register a folder ✅

Register `files` with path `samples` (a directory, not a file).

✅ Every file in the folder becomes a dataset — this is what "audit whole
schema" iterates over in section 10, and what the ETL sections read from.

### 1.8 Remove a source (no restart needed) ✅

1. Pick any source in the sidebar **source dropdown** → click **Remove source** →
   confirm. (Or use the **Delete** action in the Connections table.)
2. Re-upload or re-register the same file — it works immediately.

✅ The source and its datasets disappear; its cached profiles/rules/runs are
cleared; you can immediately re-upload or re-register — no restart. For an
**uploaded** file the copy under `~/.datavigil/uploads/` is deleted too;
**path-registered** files are only unregistered (your file stays on disk).

---

## 2. Connections hub — manage stored connections

### 2.1 Connections table ✅

1. Open the **Connections** tab after registering a few sources (section 1).

✅ The **stored connections** table lists every connection with its name, a
type badge (`file` / `s3` / `database` / `aurora-mcp`), and a connection
summary (path / host / `s3://bucket`). Each row has four actions:
**Use · Test · Edit · Delete**.

### 2.2 Test a connection ✅

Click **Test** on any row.

✅ A toast confirms reachability and reports the dataset count plus sample
dataset names — e.g. *"… OK — 20 dataset(s)"* for the `files` folder
connection. Testing re-validates live connectivity, not just stored config.

### 2.3 Use a connection ✅

Click **Use** on a row.

✅ That connection becomes the active source in the sidebar selector and its
datasets load — the fastest way to switch context.

### 2.4 Edit a connection without retyping secrets ✅

1. Click **Edit** on a database or S3 row.
   ✅ The matching creation form prefills with the stored configuration —
   secret fields show a masked placeholder, and `${ENV_VAR}` references (if
   used) stay visible because they are references, not secrets.
2. Change something non-secret (e.g. the schema or prefix), leave the
   password/secret fields blank → save.

✅ The connection revalidates and saves — the stored secret is inherited, you
never retype it. If you break the config on purpose (bad host), the save is
**rejected** with a clear error and the working config stays intact.

### 2.5 Environment-variable secrets ✅

1. Set an environment variable (e.g. `MY_DB_PASS`) before starting the app.
2. In a database or S3 form, type `${MY_DB_PASS}` into the password/secret
   field instead of the real secret → connect.

✅ The connection works — and `~/.datavigil/state.json` afterwards contains
only the `${MY_DB_PASS}` *reference*, never the plaintext secret. An unset
variable is rejected with a clear error naming the missing variable.

---

## 3. Connections hub — S3 object storage

*Needs any S3-compatible endpoint: a real AWS bucket, or a local
MinIO/LocalStack container. Upload two small CSVs first — e.g. `orders.csv`
and `customers.csv` under a prefix such as `landing/`.*

### 3.1 Register an S3 connection ✅

1. **Connections** tab → *register an S3 location*: name `s3demo`, bucket +
   prefix `landing`, region, and — only for non-AWS endpoints — the endpoint
   URL. Fill access key / secret key (or use `${ENV}` references).
2. Save.

✅ *"Saved connection 's3demo' (s3) — N dataset(s)"* — every object under the
prefix becomes a dataset; the source appears in the sidebar with an `(s3)`
badge.

### 3.2 Profile an object straight from the bucket ✅

Select `s3demo` → `orders.csv` → **Profiling** → **Profile dataset**.

✅ Row/column cards and the full column profile render exactly like a local
file — CSV, delimited text, Parquet, JSON/NDJSON and Excel objects all read
directly from S3. Reader options (delimiter, encoding…) work the same way.

### 3.3 S3 in ETL ✅

S3 connections are valid everywhere a connection is used — proven end to end
in section 13/14: an ETL **source** node can read a bucket object, a
**lookup** can enrich from one, and a **target** node can write results back
into the bucket (the written object then appears in the dataset list).

---

## 4. Profiling

### 4.1 parts_inventory.csv ✅

Select the dataset → **Profiling** tab → **Profile dataset**.

✅ Cards: **Rows 2,000 · Columns 9 · Duplicate rows 0 · Correlated pairs 1**.
Columns table: `part_id` **key** (mask `A9{5}` 100%); `supplier` ~5.65% null
amber badge; `supplier_email` shows **email** pattern; `unit_cost` numeric
with **15 neg** in red; `last_restock_date` datetime. Correlations:
`unit_cost ↔ list_price r = 1.00`.

### 4.2 AI insights checkbox (optional, needs LLM) ✅

Tick **AI insights** → Profile again.

✅ A plain-language insight block appears above the columns table.

### 4.3 Compare two datasets — ad-hoc schema drift ✅

*What this proves:* the tool can diff any two datasets' schemas and column
stats on demand — no baseline, no mapping spec. Useful to eyeball "what
changed between my source extract and the staging table" before mapping.

**Step 1 — register the two datasets (once)**

1. **Connections** tab → file form: Name `cust_src`, Path
   `samples/customers_src.csv` → **Register file source**
2. ✅ Toast: *"Registered 'cust_src' (file) — 1 dataset(s)"*.
3. Repeat with Name: `v2`, Path: `samples/customers_v2_breaking.csv`.

**Step 2 — compare them**

1. Open the **Reconcile** tab.
2. Under **Source A (from)**: pick `cust_src` in the dropdown, then click
   `customers_src.csv` in the dataset list below it.
3. Under **Source B (to)**: pick `v2`, then `customers_v2_breaking.csv`.
4. Click **Compare schemas** (top-right, next to Suggest mapping).

✅ Five summary cards appear — **Rows A 8 · Rows B 8 · Row delta 0 ·
Only in A 1 · Only in B 0** — followed by a red pill `segment` under
*"Only in A — removed on B"*, and a column table where the
`customer_id` row shows `numeric → categorical` with a red **changed**
pill; the other three rows show green **same**.

✅ **PASS if** `segment` is the only red "Only in A" chip and exactly one
row (`customer_id`) is marked **changed**.

**Step 3 — negative check: comparing a file to itself**

Set Source B to `cust_src` / `customers_src.csv` as well →
**Compare schemas**.

✅ **0 Only in A, 0 Only in B**, no removed/added chips, and every row in
the column table is green **same** — a clean "no drift" result.

*Tip:* the same button compares a file against a database table or two
tables — just pick different sources for A and B (see 15.9).

---

## 5. Rules & Score

### 5.1 Suggest, run, score ✅

Select `files`/`parts_inventory.csv` → **Rules & Score** tab →
**Suggest rules** → **Run & score**.

✅ ~18 rules appear (not-null on keys, ranges, set membership). Gauge shows a
0–100 score (**≈99.5** on the sample) with per-dimension bars; each rule row
shows pass/fail, pass-rate, failed count and example bad values
(e.g. `supplier mostly populated` passes at 94.3% with `null` examples).

> **Timing expectation:** the *first* run on a large file takes seconds to
> tens of seconds — the `semantic_unique` rules compare fuzzy record pairs
> and are the heaviest computation in the product (C-accelerated, but
> inherently costly). Later runs reuse the saved ruleset. If fuzzy duplicate
> detection is not needed on a big table, disable its `semantic_unique`
> rules — the exact `unique` checks are instant.

### 5.2 Different rules per table ✅

1. Select `parts_inventory.csv` → Suggest rules (set A) → Run.
2. Select `customers_src.csv` → Suggest rules (set B — email format rule on
   `email`, etc.).
3. Switch datasets back and forth — the rules table **swaps automatically**
   the moment the dataset changes (no tab reopen needed), and the previous
   dataset's score/run results are cleared.

✅ Each dataset keeps **its own** rule set — A's rules never appear on B.
Rule sets persist across restarts in `~/.datavigil/state.json`.

### 5.3 Natural-language rule (optional, needs LLM) ✅

Type *"list_price must always be at least unit_cost"* → **Add via AI** → run.

✅ An **expression** rule appears (source = AI); on `parts_inventory.csv` it
fails ~0.4% of rows — the planted `list_price < unit_cost` violations.

### 5.4 Explain failures (optional, needs LLM) ✅

**Explain failures (AI)** → summary + issues table: each failing rule gets a
likely root cause and recommended fix, ordered by priority.

### 5.5 Rule run history ✅

1. With `parts_inventory.csv` selected, run **Run & score** once or twice
   in **Rules & Score**.
2. Switch to the **Audit & Report** tab — the **"Recent runs for this
   dataset"** table loads automatically at the bottom (no audit needed).

✅ Each run appears as a row — time (UTC), DQ score, rules passed/failed —
newest first, up to 15 rows. Selecting a different dataset swaps the table
to that dataset's history.

### 5.6 Rule set persistence via UI ✅

1. With `parts_inventory.csv` selected, open **Rules & Score** — the rules
   table lists the saved set (count shown in the header, e.g. *Rules (18)*).
2. Switch to `customers_src.csv` → a **different** ruleset shows.
3. Switch back → the original rules are still there.

✅ Each dataset keeps its own persistent ruleset — nothing leaks between
datasets.

### 5.7 Rules catch data drift — the production pattern ✅

Suggested rules describe the data *as currently observed* — so a file that
is already dirty gets lenient thresholds. The real enforcement appears when
**new** data drifts away from the baseline. This test mimics exactly that:

1. Register `samples/quality_snapshot.csv` (39 rows, clean) — or copy it to
   a working folder and register the copy, since you will overwrite it.
2. Select it → **Rules & Score** → **Suggest rules** → **Run & score**.

   ✅ Score is **100 / 100** — the clean baseline passes every strict rule
   (`not_null` at threshold 1.0 on every column, valid date dtype, …).

3. **Outside the app** (file explorer), copy `samples/quality_snapshot_dirty.csv`
   **over** the registered file — this mimics a degraded upstream extract
   arriving at the same path.
4. Back in the UI, click **Run & score** again (no re-suggest!).

   ✅ The score **drops** and several rules fail: `not_null` on
   `customer_id`, `qty`, `unit_price` (the planted blank cells) and the
   `order_date` dtype rule (`not-a-date`). The failing-example values show
   exactly which rows degraded — this is the drill-through a data team
   uses in production.
5. Restore the clean file (copy `quality_snapshot.csv` back) when done.

---

## 6. Anomalies

### 6.1 parts_inventory.csv ✅

**Anomalies** tab → **Detect anomalies**.

✅ Cards: rows scanned 2,000, methods used. Table lists anomalous rows with
method (`iqr`, `isolation_forest`, `rare_category`, `pattern_break`), score,
column, value and reason — the planted extreme prices and malformed values
surface.

---

## 7. Reconcile — source → target mappings

Open the **Reconcile** tab. Source A = "from", Source B = "to". Register file
connections first (Connections tab → file form): `cust_src` →
`samples/customers_src.csv`, `stg` → `samples/stg_customers.csv`, `stg_bad` →
`samples/stg_customers_bad.csv`, `ord_src` → `samples/orders_src.csv`,
`ord_stg` → `samples/stg_orders.csv`, `ord_stg_bad` →
`samples/stg_orders_bad.csv`, `lines` → `samples/order_lines.csv`, `tx` →
`samples/txn.csv`, `ds` → `samples/daily_summary.csv`, `ds_bad` →
`samples/daily_summary_bad.csv`, `enr_src` → `samples/enroll_src.csv`,
`enr` → `samples/enroll_tgt.csv`, `enr_bad` → `samples/enroll_tgt_bad.csv`
(for the M:N case, 7.7).

> **Shortcut:** `samples/mappings/` ships the same specs as files you can
> paste into the Mapping spec box instead of typing them.

### 7.1 Suggest mapping ✅

Pick A = cust_src/customers_src.csv, B = stg/stg_customers.csv →
**Suggest mapping**.

✅ Spec JSON prefilled: `customer_id` proposed as the key pair (unique both
sides — the suggester ranks id-like columns first), same-named columns
pre-mapped; toast reports unmatched columns.

### 7.2 Reconcile 1:1 — happy path (derived column) ✅

Paste into the Mapping spec box, then **Run reconciliation**:

```json
{
  "name": "customers_11", "cardinality": "1:1",
  "source_a": "cust_src", "dataset_a": "customers_src.csv",
  "source_b": "stg", "dataset_b": "stg_customers.csv",
  "key_pairs": [{"src": "customer_id", "tgt": "customer_id"}],
  "columns": [
    {"tgt": "full_name", "transform": "first_name + ' ' + last_name"},
    {"src": "email", "tgt": "email"},
    {"src": "segment", "tgt": "segment"}]
}
```

✅ **PASS** — 8 → 8 rows, 7/7 checks. `value_match` computed `full_name` on
the source (`first_name + ' ' + last_name`) and matched all 8 rows.

### 7.3 Reconcile 1:1 — missing / orphan / wrong value ✅

Same spec but `"source_b": "stg_bad", "dataset_b": "stg_customers_bad.csv"`.

✅ **FAIL**: `missing_in_target` = key **106**; `orphans_in_target` = key
**999**; `value_match:full_name` = 1 diff on key **103**
(`Cara Diaz` vs `C X`).

### 7.4 Reconcile 1:1 — derived calc + aggregate parity ✅

Source A `ord_src`, B `ord_stg`. Spec: cardinality `1:1`, key `order_id`,
columns `[{"tgt":"order_total","transform":"qty * unit_price","tolerance":0.01}]`,
aggregates `[{"src":"order_total","tgt":"order_total","op":"sum","tolerance":0.5}]`.

✅ **PASS** — 12/12 matches; `aggregate:sum(order_total)` **463.29 vs 463.29**.
Against `ord_stg_bad` → **FAIL**: missing **205**, orphan **999**, value diff
on 207 (99.99 vs 9.99), aggregate **463.29 vs 361.79** (|diff| 101.5).

### 7.5 Reconcile 1:N — orders → lines ✅

A `ord_src` vs B `lines`: cardinality `"1:N"`, key_pairs `order_id→order_id`,
columns `[]`.

✅ **PASS** — source keys unique; 12 repeated target keys reported as
expected for 1:N; 12 → 24 row count informational.

### 7.6 Reconcile N:1 — transactions → daily summary ✅

A `tx` vs B `ds`: cardinality `"N:1"`, key_pairs `txn_date→txn_date`,
columns `[]`, aggregates
`[{"src":"amount","tgt":"total_amount","op":"sum","tolerance":0.01}]`.

✅ **PASS** — target keys unique, source repeats expected,
`sum(amount->total_amount)` **3148.75 vs 3148.75**.
Against `ds_bad` → aggregate **FAIL**: 3148.75 vs 3248.75 (|diff| 100).

### 7.7 M:N (many-to-many) ✅

Cardinality `"M:N"` declares that **both** sides may repeat keys — the
junction-table pattern (e.g. students ↔ courses: one student takes many
courses, one course has many students). The sample files
`enroll_src.csv` / `enroll_tgt.csv` model exactly that: `student_id` S1 and
S3 each appear twice **and** `course_id` M101 appears three times, so no
single column is unique on either side — only the *composite*
(student_id + course_id) is.

With `enr_src`, `enr`, `enr_bad` registered, run this spec (note `key_pairs`
has **two** entries — that is how a composite key is declared):

```json
{
  "name": "enroll_mn", "cardinality": "M:N",
  "source_a": "enr_src", "dataset_a": "enroll_src.csv",
  "source_b": "enr", "dataset_b": "enroll_tgt.csv",
  "key_pairs": [{"src": "student_id", "tgt": "student_id"},
                {"src": "course_id", "tgt": "course_id"}],
  "columns": []
}
```

✅ **PASS** — 5 → 5 rows. The uniqueness checks report the repeated keys as
*expected for M:N* (severity info) instead of failing — run the identical
spec with `"cardinality": "1:1"` instead and watch it **FAIL** on duplicate
keys, then switch back to `"M:N"`. Identical M:N data with repeated keys on
both sides passes cleanly — no false mismatch explosions.

**Negative case** — change the spec to `"source_b": "enr_bad",
"dataset_b": "enroll_tgt_bad.csv"` (the bad target drops `(S3, M103)` and
adds `(S9, M999)`) → **Run reconciliation**:

✅ **FAIL** — `missing_in_target` shows key `(S3, M103)` and
`orphans_in_target` shows `(S9, M999)`. This proves M:N relaxes
*uniqueness* but still enforces **completeness** — a dropped junction row
is caught.

### 7.8 Save, reuse, delete a mapping ✅

1. With a working spec in the editor, click **Save mapping** → reload the
   page → pick the name in the **saved mappings…** dropdown.

✅ The spec JSON and both dataset selections are restored automatically.

2. With that mapping still selected in the dropdown, click **Delete** →
   confirm.

✅ It disappears from the dropdown and stays gone after a page reload.

---

## 8. Schema gate — break the batch on schema drift

### 8.1 UI: pin + gate ✅

Select `cust_src`/`customers_src.csv` in the sidebar → Reconcile tab →
Schema gate → **Pin baseline** → **Run gate**.

✅ *"Pinned baseline v1 (5 columns)"*; gate **PASS — schema compatible with
baseline v1**.

### 8.2 Make the gate FAIL — new extract with breaking drift ✅

*Setup (file system, not app CLI):* copy `samples/customers_src.csv` to
`samples/gate_input.csv`, then register `gate_src` → `samples/gate_input.csv`
in the Connections tab, select it, and **Pin baseline** (v1 captured).

1. Copy `samples/customers_v2_breaking.csv` **over** `samples/gate_input.csv`
   — a "new extract" landed under the same filename.
2. Back in the UI with `gate_src`/`gate_input.csv` still selected →
   **Run gate**.

✅ **FAIL — 2 breaking change(s) vs baseline v1**: `column_removed segment`
and `type_changed customer_id numeric → categorical`.

3. Copy `samples/customers_v3_compatible.csv` over `samples/gate_input.csv` →
   **Run gate** again.

✅ **PASS** — one `compatible column_added loyalty_tier` row.

### 8.3 Diff + versions in the UI ✅

1. Select `cust_src`/`customers_src.csv` (the pinned dataset) → Reconcile
   tab → Schema gate.
2. The line under the buttons shows the pinned versions — e.g.
   *"baselines for samples\customers_src.csv: v1 (5 cols)"* (or *"no
   baseline pinned … yet"* before the first pin).
3. **Run gate** — the result table lists each change under its
   classification: **breaking** (removed column/type change), **warning**
   (dtype drift), or **compatible** (added column).

---

## 9. Batch execution

### 9.1 Sample manifest — from the UI ✅

1. Open the **Reconcile** tab and scroll to **Batch — run a manifest** —
   a JSON manifest equivalent to `samples/batch_manifest.yml` is already
   filled in.
2. Click **Run batch**.

✅ A **PASSED** banner with *"0 / 6 jobs failed"* and a table of all six
jobs — the gate, the four reconcile pairs (customers, orders, 1:N lines,
N:1 daily) and the parts audit — each row green **pass**. The batch also
auto-registers the `batch_*` file sources, so they appear in the source
dropdown afterwards (remove them with **Remove source** when done).

### 9.2 Failure propagation ✅

In the manifest textarea, change `customers-to-stg`'s `target_file` to
`"samples/stg_customers_bad.csv"` → **Run batch**.

✅ Banner shows **FAILED — 1 / 6 jobs failed**; the `customers-to-stg` row
is red **fail** while the others pass. (`"fail_fast": true` in the manifest
stops at the first failure.)

### 9.3 A broken job never kills the batch ✅

In the manifest textarea, change one job's `source_file` to a path that does
not exist — e.g. `"samples/does_not_exist.csv"` — → **Run batch**.

✅ The batch still completes: the broken job appears as a red **fail** row
carrying its own error message, all other jobs run to completion and pass,
and the overall verdict rolls up to **FAILED**. One misconfigured entry
must never abort the whole validation pack.

---

## 10. Audit & Report

### 10.1 Single table ✅

Select `parts_inventory.csv` → **Audit & Report** → **Audit this table**.

✅ Cards (rows, cols, DQ score, rules passed, anomalies) + analysis block +
recent-runs history table.

### 10.2 Whole schema ✅

Select a multi-dataset source — e.g. the `files` folder connection you
registered in 1.7 (the `samples` folder, ~20 datasets) — → **Audit whole
schema**. This takes roughly half a minute on the samples folder; the button
stays disabled while it runs.

✅ Cards: tables audited, avg/worst score, failed rules, anomalies;
worst-first table list. Files that cannot be profiled (e.g. `custcopy.dat`
without its copybook, `.sql` scripts) show as per-table errors — they are
listed, not fatal; the run still completes. After it finishes, the
**Download schema DOCX / PDF** buttons appear — verify both download.

### 10.3 Export reports ✅

**Download DOCX / PDF** (per-table) and **Download schema DOCX / PDF**
(whole-schema buttons appear after a schema audit).

✅ Files download and land in `~/.datavigil/reports/` — profile, score,
failed rules with examples, anomalies, analysis.

---

## 11. Dedup — exact & semantic

The **Dedup** tab finds record groups that mean the same thing. Controls:
**Columns to match** (blank = whole record), **Match threshold**,
**Dictionaries**, optional per-run synonyms, and the built-in dictionary
toggle. Result clusters are labelled **exact** (byte-identical rows) or
**semantic** (equal after normalization/fuzzy match).

### 11.1 Duplicate on a key column ✅

Register `etl_orders_raw.csv` (20 rows — `O-1002` is planted twice).
Select it → **Columns to match**: `order_id` → **Find duplicates**.

✅ 1 cluster containing `O-1002` twice → 19 unique rows. (The cluster is
labelled *semantic* — "exact" is reserved for rows identical on *every*
column, and the two O-1002 rows differ elsewhere.)

### 11.2 Semantic near-duplicates ✅

Select `parts_inventory.csv` → **Columns to match**: `part_name`,
threshold `0.85` → **Find duplicates**.

✅ 6 semantic clusters of near-identical part names — the planted
truncated prefixes (`Hydrauli Part 0001` ≈ `Hydraulic Part 0001`,
`Electrica` ≈ `Electrical`, …) grouped with a canonical value.

### 11.3 Shared synonym dictionary ✅

1. In the synonym editor, add alias `nyc` → canonical `new york city` →
   **Add**.

✅ The pair appears in the shared synonym table and persists across reloads;
future dedup runs and semantic-uniqueness rules normalize `nyc` to
`new york city` automatically. Delete it again with the row's remove action.

### 11.4 Domain dictionaries + per-run synonyms — vehicles.csv ✅

Select `vehicles.csv` (9 rows — planted automotive/address duplicates) →
**Find duplicates** with default options (built-in dictionaries on).

✅ **2 semantic clusters**: the three Tundra rows (`4X4` ≈ `4WD` ≈ `4x4` —
automotive dictionary, and `St` ≈ `Street` in the addresses) and the two
Accord rows (`EX` ≈ `EX-L` fuzzy, `Rd` ≈ `Road`). The Camry pair does
**not** cluster yet — `SE` is not a built-in abbreviation.

Now open the per-run **custom synonyms** box, enter
`{"se": "special edition"}` and run again.

✅ A **3rd cluster** appears: `Camry SE` ≈ `Camry Special Edition` (and
`Ave` ≈ `Avenue` in their addresses). Turn the **built-in dictionary**
toggle off and re-run — the Tundra cluster disappears, proving the toggle
genuinely gates the domain dictionaries. Turn it back on when done.

---

## 12. Govern — classify, catalog, lineage, glossary

The **Govern** tab shows a catalog table of every registered dataset with
stewardship metadata, plus editable fields, lineage, and the glossary.

### 12.1 PII classification ✅

Register `etl_customers_ref.csv` and select it in the sidebar → **Govern**
tab → **Classify selected dataset**.

✅ `contact_email` flags as **confidential** (email pattern). `segment` may
flag via pattern — a *false positive shown on purpose*: classification
proposes, a steward confirms.

### 12.2 Catalog stewardship ✅

With `etl_customers_ref` still selected → fill owner `steward1`, tier
`gold`, tags `pii` → **Save** → **Refresh** (or reopen the tab).

✅ The catalog table keeps the values — metadata persists in
`~/.datavigil/catalog.json`.

### 12.3 Lineage ✅

Run any reconcile (7.x) or ETL save/run (13.x/14.x) first — edges are
harvested automatically. **Govern** tab → the **Lineage** table lists every
edge; type a node (e.g. `etl_db.tgt_sales_mart` or
`cust_src.customers_src.csv`) in the **impact of** box → **Impact**.

✅ The edges table shows upstream sources feeding the target; the impact
view lists everything downstream of the node with its sensitivity. Manual
edges can be added with upstream/downstream/job + **Add edge**.

### 12.4 Glossary ✅

**Govern** tab → **Business glossary** → term `Net Revenue`, a definition,
owner, columns `etl_db.tgt_sales_mart.net_revenue` → **Add / update**.

✅ The term appears in the glossary table and survives a reload.

---

## 13. ETL designer — drag-and-drop pipelines

The **ETL Design** tab is a visual pipeline builder: a palette of 16
components, a canvas, a properties panel, and action buttons — **Validate,
Preview, Run, Pseudocode, Clear, Save** — plus a **pipeline name** field, a
**load saved** dropdown (with a ✕ delete button), and a **validation sample
(rows)** limit. Clicking an edge deletes it.

**Setup once (all in the Connections tab UI):**

1. *Setup (file system):* run `python samples/generate_samples.py --sqlite`
   once to build `samples/etl_demo.db`.
2. Connections tab → file form: name `files`, path `samples` (skip if
   already registered in 1.7).
3. Connections tab → database form: name `etl_db`, dialect **SQLite**,
   database `samples/etl_demo.db` → **Connect**.

✅ `etl_db` connects with 9 datasets — five `src_*`/`ref_*` tables and four
empty `tgt_*` tables.

### 13.1 Build a pipeline by hand ✅

1. **ETL Design** tab → drag **source** from the palette onto the canvas.
2. Click the node → the properties panel opens a **form** (not raw JSON):
   pick `files` in the source dropdown → the dataset dropdown fills with the
   sample files → pick `etl_orders_raw.csv` → **Apply**.
3. Drag a **filter** node → wire it: press on source's blue out-port dot, drag
   to the filter's left in-port dot, release on the dot.
   - While dragging, every valid in-port lights up — that is your target cue.
   - Releasing on empty canvas shows an informational toast, not an error.
   - Trying to wire a node to itself shows *"can't wire a node to itself"*.
4. Configure the filter: `qty > 0 and status != 'CANCELLED'` → Apply.
5. Drag a **target** node → wire filter→target → set mode **table** → the
   form reveals source/dataset/load-type fields → `etl_db` / `tgt_filter_out`
   → Apply.

✅ Two components connect only via their port dots; the form edits sync into
the raw-config JSON shown underneath (both stay editable).

### 13.2 Validate & Preview ✅

Click **Validate**.

✅ Green **VALID** pill + the output-schema table. Validation is a *dry run* —
it proves config and reachability but **never writes to the target** (no
`tgt_filter_out` table is created yet).

Click **Preview**.

✅ Per-node sample views — `orders_raw` shows raw rows, `filter` shows the
surviving rows. Broken configs instead name the node in the results table.

### 13.3 Pseudocode export ✅

Click **Pseudocode**.

✅ Human-readable plan, e.g. `LOAD files:etl_orders_raw.csv`,
`FILTER qty > 0 ...`, `WRITE table etl_db.tgt_filter_out`.

### 13.4 Load a shipped spec — the flagship pipeline ✅

Click **Import** in the designer toolbar → pick
`samples/etl/orders_mart_file_to_table.json` from the file dialog. The canvas
loads 12 nodes with their saved positions and the pipeline name fills in —
press **Save** once to persist it into the **load saved** dropdown (a toast
reminds you). Already-saved pipelines open straight from **load saved**.

✅ **Validate** → VALID. **Preview** → views for every node incl. router ports
(`split_valid:rejects`, `split_valid:valid`), lookup, joiner, aggregator.
**Pseudocode** → `DEDUP`, `ROUTE`, `LOOKUP`, `JOIN`, `AGGREGATE`, `WRITE`.

### 13.5 Target load types in the designer ✅

Click the target node of any pipeline → set mode **table** in the properties
form. The form exposes the Informatica-style load types as a **load type**
dropdown (no JSON editing needed — the form and the JSON textarea stay in
sync automatically):

- **insert** — append rows to the target
- **truncate** — clear the target, then load
- **upsert** — update rows whose key already exists in the target, insert
  the rest; an **upsert keys** field appears — type comma-separated key
  columns, e.g. `order_id, cust_id`
- **fail** — error out if the target already exists
- legacy `"if_exists": "append|replace|fail"` in JSON still works unchanged
  (`replace` is shown as truncate in the dropdown)

✅ Section 14 proves each one end to end with visible counts in the run log.

### 13.6 The Run button hands off to the monitor ✅

With a valid pipeline on the canvas, click **Run** → confirm.

✅ The app starts a monitored background run and **switches you to the
ETL Run tab automatically**, where the live session log is already filling —
the designer and the monitor are one workflow.

### 13.7 Save / reload / delete round-trip ✅

Type a name in the **pipeline name** field → **Save** → reload the browser
page → pick the pipeline from **load saved** again.

✅ Nodes, positions, and edges are restored exactly. Clicking the ✕ beside
the dropdown deletes the saved pipeline (and its harvested lineage edges).

### 13.8 Table→table & reshape specs ✅

- `orders_mart_table_to_table` — identical flow reading `etl_db.src_orders`
  (proves DB sources/targets end to end).
- `net_movement` — union of orders + returns → `tgt_net_units`.
- `reshape_demo` — pivot + unpivot + sequence + rank → `tgt_channel_pivot`.

✅ Each validates and previews in the designer; each can run in the monitor.

---

## 14. ETL run monitor — execution, load types, live logs, export

The **ETL Run** tab executes saved pipelines the way Informatica runs a
session: background execution, live per-node logs, clear success/failure
status, exact failure detail, run history, and exportable logs.

### 14.1 A successful monitored run ✅

1. **ETL Run** tab → pipeline dropdown → `orders_mart_file_to_table` →
   **Start run** → confirm.
2. Watch the **session log** pane.

✅ Timestamped lines stream in live, node by node in pipeline order —
`[orders_raw] started … success — 20 row(s) out in N ms`, through the router,
lookup, joiner, aggregator, and finally
`[tgt_sales_mart] loaded 9 row(s) into etl_db.tgt_sales_mart [truncate] …`.
The run ends with `SUCCESS — N row(s) written` and the status line shows a
green **SUCCESS** pill with rows written. Verify the data itself: sidebar →
source `etl_db` → dataset `tgt_sales_mart` → Profiling → Rows = **9**;
`tgt_rejects` holds `O-1010` (qty −2) and `O-1011` (qty 0).

### 14.2 Per-node summary table ✅

While/after the run, inspect the table above the log.

✅ One row per node: type, status pill (SUCCESS green), **rows in / rows out**
(20 → 19 dedup → 18 filter → router `{rejects: 2, valid: 16}` → rollup 9),
milliseconds per node, and a detail message — the same operator view
Informatica gives per transformation.

### 14.3 Load types: insert vs truncate vs upsert ✅

1. In the designer, copy the simple pipeline from 13.1 and save it as
   `upsert_demo` with target `etl_db` / `tgt_filter_out`.
2. Run it in the monitor with `"load_type": "truncate"` → SUCCESS. Note the
   row count (17 rows pass the filter — 20 minus cancelled/invalid minus the
   duplicate).
3. Switch the target config to `"load_type": "insert"` → run **twice**.

   ✅ The log's loaded-row count stays the same per run, but the table now
   holds roughly **double** the rows — insert appends. (Select
   `etl_db`/`tgt_filter_out` → Profiling to confirm.)

4. Switch to `"load_type": "truncate"` → run again.

   ✅ The table collapses back to the single-run row count — truncate clears
   before loading.

5. Switch to `"load_type": "upsert"` with `"keys": ["order_id"]` → run twice
   in a row.

   ✅ The **second** run's log line reads
   `loaded N row(s) into etl_db.tgt_filter_out [upsert] … — 0 inserted, N
   updated` — every key already existed, so nothing duplicated. The table
   row count stays flat no matter how many times you rerun. That is
   Informatica's *update else insert*, with the counts in the log.

6. Remove the `keys` array and run once more.

   ✅ The run **fails** at the target node with a clear message that upsert
   needs key columns — misconfiguration is caught loudly, not silently.

### 14.4 Failure path — exact node, exact error, downstream skipped ✅

1. In the designer, break the filter expression of a copy of the pipeline —
   e.g. `qty >>> 0` — save as `broken_demo`.
2. ETL Run tab → run `broken_demo`.

✅ The status line turns red **FAILED** with an error count. The log shows
`[bad_filter] FAILED after N ms: invalid syntax …` (the exact Python error),
then `[target] skipped — upstream node failed or produced no output`, and a
final `FAILED — 1 error(s), 0 row(s) written`. The node table shows the
filter **FAILED**, the target **SKIPPED**, the source **SUCCESS** — you can
see exactly where the pipeline broke. Nothing partial is written to the
target.

### 14.5 Run history + replay ✅

Run a few pipelines, then look at the **run history** table (right side).

✅ Every run is listed newest-first with status pill, pipeline name, run id,
and start time — both successes and failures. Click any row: its **full
persisted log replays** into the log pane even though the run finished long
ago (logs are stored on disk under the app's data directory). Click a row
for a run still in flight and the live tail resumes.

### 14.6 Export the session log ✅

With any run selected, click **Export log**.

✅ A `.log` file downloads — plain text, one timestamped line per event with
INFO/OK/WARN/ERR levels, node names, row counts, timings, load types, and
the final verdict — ready to attach to a defect or hand to another team for
offline analysis.

---

## 15. Database schema testing — every feature on Aurora

This section runs the **same features** against a real database so you can
verify nothing is file-only. *Setup:* run `samples/sql/aurora_setup.sql` once
with psql — it creates schema `demo` mirroring the CSV samples (so all
expected numbers match), plus planted issues in `products`.

✅ Setup check: the final query lists 14 tables — `src_customers` (8),
`stg_customers` (8), `stg_customers_bad` (8), `src_orders` (12),
`stg_orders` (12), `stg_orders_bad` (12), `order_lines` (24), `txn` (20),
`daily_summary` (4), `daily_summary_bad` (4), `enroll_src` (5),
`enroll_tgt` (5), `enroll_tgt_bad` (5), `products` (204).

### 15.1 Connect (four variants) ✅ — all in the Connections tab

- **Direct**: database form → name `aurora`, dialect **Aurora PostgreSQL
  (AWS RDS)**, host/port/user/password/database, schema `demo` → Connect.
  `sslmode=require` is added automatically.
- **IAM auth**: tick **AWS IAM authentication** — password greys out, fill
  the region; a short-lived RDS token is generated (needs `boto3` + IAM
  `rds-db:connect` on the cluster user).
- **MCP / Data API**: Aurora MCP form → method Data API → cluster ARN,
  Secrets Manager ARN, database, region, schema `demo`. Works without a
  network path to the DB.
- **MCP / pgwire**: method pgwire → same fields + DB endpoint.

✅ *"Connected 'aurora' — 14 datasets"*; `demo.*` tables appear in the
dataset list — and in the stored-connections table, where **Test**
re-validates connectivity on demand.

### 15.2 Profile a DB table ✅

Select `products` → Profile.

✅ **204 rows** (200 + 4 planted duplicates → Duplicate-rows card = 4);
`supplier` ~6% null; `unit_cost` shows **6 neg**; `supplier_email` ~8% null
with the email pattern on the rest. Ticking **AI insights** produces the
same insight block as on files (needs LLM).

### 15.3 Rules on a DB table ✅

With `products` selected → Rules & Score → Suggest → Run.

✅ Score appears exactly like the file run; the ruleset is stored under
`aurora.products` — **independent of every file dataset's rules**
(re-select a file dataset to confirm its own rules are unchanged).

### 15.4 Anomalies on a DB table ✅

✅ The 5 planted price outliers (`product_id` 33, 77, 121, 166, 189) are
flagged by IQR / isolation forest.

### 15.5 Reconcile table → table ✅

Same Reconcile tab, but both sides are Aurora datasets — reuse the specs
from section 7 verbatim except `source_a`/`source_b` = `aurora` and the
`dataset_*` values become the **table names** (no `.csv` suffix):

| Case | A → B | Expected |
|------|-------|----------|
| 1:1 derived | `src_customers` → `stg_customers` (spec of 7.2) | **PASS**, 8/8, derived `full_name` |
| 1:1 bad | `src_customers` → `stg_customers_bad` | **FAIL**: missing 106, orphan 999, name diff on 103 |
| 1:1 + aggregate | `src_orders` → `stg_orders` (spec of 7.4) | **PASS**, `sum(order_total)` 463.29 vs 463.29 |
| 1:1 + aggregate bad | `src_orders` → `stg_orders_bad` | **FAIL**: missing 205, orphan 999, diff on 207, agg 463.29 vs 361.79 |
| 1:N | `src_orders` → `order_lines` (spec of 7.5) | **PASS**, 12 repeated keys expected, 12→24 rows |
| N:1 aggregate | `txn` → `daily_summary` (spec of 7.6) | **PASS**, `sum(amount->total_amount)` 3148.75 vs 3148.75 |
| N:1 aggregate bad | `txn` → `daily_summary_bad` | aggregate **FAIL**: 3148.75 vs 3248.75 |
| M:N junction | `enroll_src` → `enroll_tgt` (spec of 7.7, composite key) | **PASS**, 5→5, repeats expected |
| M:N junction bad | `enroll_src` → `enroll_tgt_bad` | **FAIL**: missing (S3,M103), orphan (S9,M999) |

✅ Identical results to the file runs — the engine is source-agnostic.

### 15.6 Reconcile file → table (cross-source) ✅

A = file `cust_src`/`customers_src.csv`, B = `aurora`/`stg_customers`, same
spec as 7.2.

✅ Same **PASS** — a file and a database table reconcile identically.

### 15.7 Schema gate on a live table ✅ — *the breaking-change scenario*

1. Select `aurora`/`src_customers` → Schema gate → **Pin baseline** →
   **Run gate** → PASS (v1, 5 columns).
2. *Setup (psql):* change the schema:

   ```sql
   ALTER TABLE demo.src_customers DROP COLUMN segment;
   ```

3. **Run gate** again.

   ✅ **FAIL** — `segment column_removed` classified **breaking**.

4. *Setup (psql):* restore and try a type flip:

   ```sql
   ALTER TABLE demo.src_customers ADD COLUMN segment varchar(10);
   ALTER TABLE demo.src_customers ALTER COLUMN customer_id TYPE varchar(10)
       USING customer_id::text;
   ```

5. **Run gate**.

   ✅ **FAIL** — `customer_id type_changed` breaking (this is the
   string↔int class of change that stops an ingestion batch).

6. Version history works on the DB dataset too — the line under the gate
   buttons lists the pinned versions for `src_customers`.

7. Restore the demo schema by re-running `aurora_setup.sql`.

### 15.8 Audit a table, then the whole schema ✅

1. Select `aurora`/`products` → **Audit this table** → audit cards render
   for the DB table; **Download DOCX / PDF** produce the same reports as
   for files.
2. Select source `aurora` (no dataset needed) → **Audit whole schema**.

✅ All 14 `demo` tables audited in parallel; score-by-table list
worst-first — expect the `*_bad` staging tables and `products` to score
lowest. Download **schema DOCX/PDF** → one consolidated report.

### 15.9 Compare two tables ✅

Reconcile tab → Source A: `aurora` / `src_orders`; Source B: `aurora` /
`stg_orders` → **Compare schemas**.

✅ Cards show `qty` and `unit_price` under **Only in A** (red chips) and
`order_total` under **Only in B** (green chip) — the derived-column drift
between source and staging is visible without any mapping. All shared
columns show **same**.

### 15.10 Rules history on a DB table ✅

Run & score on `aurora`/`products`, then open the **Audit & Report** tab
history table → the run appears with dataset `products`.

### 15.11 Batch against DB tables ✅

Batch jobs can reference registered DB datasets by `source`/`dataset`
instead of `source_file`. In the Reconcile tab's **Batch** box, replace the
manifest with this and click **Run batch**:

```json
{
  "parallelism": 2,
  "jobs": [
    { "name": "orders-pair", "type": "pair",
      "source": "aurora", "dataset": "src_orders",
      "target_source": "aurora", "target_dataset": "stg_orders",
      "mapping": {
        "cardinality": "1:1",
        "key_pairs": [{"src": "order_id", "tgt": "order_id"}],
        "columns": [{"tgt": "order_total", "transform": "qty * unit_price"}],
        "aggregates": [{"src": "order_total", "tgt": "order_total",
                        "op": "sum", "tolerance": 0.5}] } },
    { "name": "customers-gate", "type": "gate",
      "source": "aurora", "dataset": "src_customers",
      "pin_if_missing": true }
  ]
}
```

✅ Both jobs run against the live tables: `orders-pair` green **pass**
(sum 463.29 parity), `customers-gate` passes or fails depending on whether
15.7 left the schema altered — a real gate on real table state.

### 15.12 ETL with database targets ✅

The ETL demo setup (`sql/etl_demo_setup.sql`, or the SQLite equivalent from
section 13) proves DB sources and targets end to end: the shipped pipelines
read `etl_db.src_orders` and write `etl_db.tgt_*` — run them in the ETL Run
monitor (section 14) and watch the load-type counts in the live log.

### 15.13 Ask on a DB dataset (optional, needs LLM) ✅

Select `aurora`/`products` → **Ask** tab → *"Which columns have the worst
data quality?"*

✅ Answer references `products` columns (supplier nulls, negative costs,
price outliers) — Q&A works on database datasets exactly as on files.

---

## 16. Ask (optional, needs LLM)

With an LLM configured → **Ask** tab → *"Which columns have the worst data
quality and why?"*

✅ Plain-language answer referencing real profile findings.

---

## Feature coverage checklist

| Feature | File test | DB test |
|---|---|---|
| Upload / register source | 1.1–1.7 | 15.1 |
| Connections table — use / test / edit / delete | 2.1–2.4 | 2.1–2.4 |
| Env-var secret references | 2.5 | 2.5 |
| S3 register / profile / ETL endpoints | 3.1–3.3 | — |
| Reader options / delimiters / FWF / NDJSON | 1.2–1.5 | — |
| Copybook (EBCDIC/COMP-3) | 1.6 | — |
| DB connect direct / IAM / MCP×2 | — | 15.1 |
| Profiling (+ AI insights optional) | 4.1–4.2 | 15.2 |
| Compare / schema drift (UI button) | 4.3 | 15.9 |
| Suggested + per-table rules | 5.1–5.2 | 15.3 |
| Rules catch data drift (suggest-clean / run-dirty) | 5.7 | — |
| NL rules / explain failures (optional AI) | 5.3–5.4 | 15.3 |
| Run history / per-dataset rulesets | 5.5–5.6 | 15.10 |
| Anomaly detection | 6.1 | 15.4 |
| Reconcile 1:1 / 1:N / N:1 / M:N | 7.2–7.7 | 15.5 |
| Derived columns + aggregates | 7.2, 7.4, 7.6 | 15.5 |
| Missing/orphan/key checks | 7.3 | 15.5 |
| Cross-source reconcile | — | 15.6 |
| Mapping save/reuse/delete (UI) | 7.8 | 7.8 |
| Schema gate pin/diff/versions + breaking fail | 8.1–8.3 | 15.7 |
| Batch manifest — UI + failure isolation | 9.1–9.3 | 15.11 |
| Audit table / whole schema | 10.1–10.2 | 15.8 |
| DOCX + PDF export | 10.3 | 15.8 |
| Dedup — exact + semantic + synonyms | 11.1–11.3 | — |
| Dedup — domain dictionaries + per-run synonyms + toggle | 11.4 | — |
| Govern — classify / catalog / lineage / glossary | 12.1–12.4 | — |
| ETL designer — build / wire / validate / preview / pseudocode | 13.1–13.4 | 15.12 |
| ETL designer Run → monitor handoff | 13.6 | — |
| ETL save/reload/delete round-trip | 13.7 | — |
| ETL table→table / union / reshape specs | 13.8 | 15.12 |
| Run monitor — live logs / node summary / status | 14.1–14.2 | 15.12 |
| Load types insert / truncate / upsert + counts | 14.3 | 15.12 |
| Failure path — exact error / skip / no partial write | 14.4 | — |
| Run history + replay + log export | 14.5–14.6 | — |
| Ask / AI config / theme (optional) | 0, 16 | 15.13 |

---

## Reporting a problem

If any ✅ expected result does not match, note:
- which step number, expected vs. actual,
- a screenshot, and
- the text in the console window if the app showed an error.
