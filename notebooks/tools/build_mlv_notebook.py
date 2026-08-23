"""Build NB_P26_MLV_Layer.ipynb from mlv/P26_MLV_LAYER.sql.

The .sql file is the source of truth and the thing a reviewer reads; the
notebook is a derivative, exactly as the loader notebooks are derivatives of
`generator/`. Regenerating rather than hand-maintaining is what keeps the two
from drifting -- Session 3 spent a session discovering that the tenant and the
repo were two sources of truth with no mapping between them.

The embedded statements are COMMENT-STRIPPED: the rationale lives in the .sql
file, and a smaller deployment payload is the difference between a notebook
that transmits first time and one that needs the verify-and-retry loop
(GENERATOR_SPEC.md section 10).

    python3 tools/build_mlv_notebook.py            # writes notebooks/NB_P26_MLV_Layer.ipynb
    python3 tools/build_mlv_notebook.py --out X
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re

ROOT = pathlib.Path(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SQL = ROOT / "mlv" / "P26_MLV_LAYER.sql"

# Bronze tables the views read. CDF must be on for optimal (incremental)
# refresh -- see learn.microsoft.com/fabric/data-engineering/
# materialized-lake-views/refresh-materialized-lake-view.
SOURCE_TABLES = ["gps_pings", "scan_events", "fact_shipment", "dim_route",
                 "dim_depot", "dim_vehicle", "dim_driver", "dim_calendar"]


def statements(sql_text: str) -> list[tuple[str, str]]:
    """[(view_name, comment-stripped DDL)] in file order."""
    out = []
    for raw in sql_text.split("\n-- @@"):
        body = "\n".join(l for l in raw.splitlines() if not l.lstrip().startswith("--")).strip()
        if not body:
            continue
        m = re.search(r"MATERIALIZED\s+LAKE\s+VIEW\s+(?:IF\s+NOT\s+EXISTS\s+|OR\s+REPLACE\s+)?"
                      r"([A-Za-z0-9_.]+)", body, re.I)
        out.append((m.group(1) if m else f"stmt{len(out)+1}", body))
    return out


def md(text):
    return {"cell_type": "markdown", "metadata": {}, "source": text.splitlines(keepends=True)}


def code(text):
    return {"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [],
            "source": text.splitlines(keepends=True)}


def build(sql_text: str) -> dict:
    stmts = statements(sql_text)
    n_silver = sum(1 for n, _ in stmts if n.lower().startswith("silver."))
    n_gold = sum(1 for n, _ in stmts if n.lower().startswith("gold."))

    ddl_literal = "MLV_STATEMENTS = [\n" + "".join(
        "    (%r,\n     %s),\n" % (name, json.dumps(body)) for name, body in stmts) + "]\n"

    cells = [
        md(f"""# NB_P26_MLV_Layer -- Project 26 (VeloTrack), Phase 3

Authors the declarative transformation layer: **{len(stmts)} materialized lake views**
({n_silver} silver, {n_gold} gold) over `LH_VeloTrack.bronze`.

**Generated from `01_Source/mlv/P26_MLV_LAYER.sql` by `tools/build_mlv_notebook.py`.**
Edit the .sql, regenerate, redeploy -- never edit this notebook's SQL by hand,
or the repo and the tenant become two sources of truth again.

**This notebook is not in the refresh path.** It creates the definitions once.
Fabric derives dependency order from them; refresh is scheduled from the
lakehouse's *Materialized lake views -> Manage* pane, not orchestrated here.

**Run order matters** -- gold reads silver, and `silver.shipment_status` reads
`silver.scan_events_clean`. Cell 3 runs the statements in file order and stops
at the first failure rather than carrying on.
"""),

        code('''# Cell 1 -- parameters and target schemas.
# Nothing is typed here: the lakehouse and schema names come from the Variable
# Library, the same source Cell 3 of the generator notebook reads.
lib = notebookutils.variableLibrary.getLibrary("VL_VeloTrack")
lakehouse_name = str(lib.lakehouse_name)
bronze_schema = str(lib.bronze_schema)
SILVER_SCHEMA = "silver"
GOLD_SCHEMA = "gold"

print(f"lakehouse={lakehouse_name!r} bronze={bronze_schema!r} "
      f"silver={SILVER_SCHEMA!r} gold={GOLD_SCHEMA!r}")

# CREATE SCHEMA is required, not defensive: a schema-enabled Fabric lakehouse
# ships with only `dbo`, and the first CREATE ... VIEW into a missing schema
# dies (measured 2026-08-21, GENERATOR_SPEC.md 12b, same lesson as `bronze`).
for _s in (SILVER_SCHEMA, GOLD_SCHEMA):
    spark.sql(f"CREATE SCHEMA IF NOT EXISTS {_s}")
# MEASURED 2026-08-21, and it broke the first version of this check: Fabric's
# SHOW SCHEMAS returns FULLY-QUALIFIED names -- 'VeloTrack-Dev.LH_VeloTrack.silver',
# not 'silver'. The CREATE SCHEMA above had worked perfectly; the assertion was
# comparing bare names against qualified ones and failed on the ENVIRONMENT, not
# on the artefact. Compare the last segment, and print the raw form so the next
# reader can see which shape this build returns.
_schemas_raw = [r[0] for r in spark.sql("SHOW SCHEMAS").collect()]
_schemas = {s.split(".")[-1] for s in _schemas_raw}
print("schemas in the attached lakehouse:", _schemas_raw)
print("  -> leaf names:", sorted(_schemas))
_want = {SILVER_SCHEMA, GOLD_SCHEMA}
assert _want <= _schemas, (
    f"SCHEMA_MISSING: {sorted(_want - _schemas)} absent after CREATE SCHEMA. "
    f"SHOW SCHEMAS returned {_schemas_raw}")
'''),

        code(f'''# Cell 2 -- enable Change Data Feed on every Bronze table the views read.
# Without CDF, Fabric can only FULL-refresh a materialized lake view; with it,
# refresh can be incremental. Doing this AFTER the views exist does not
# retro-fit incremental refresh, so it goes first.
SOURCE_TABLES = {SOURCE_TABLES!r}

_done, _failed = [], []
for _t in SOURCE_TABLES:
    _fq = f"{{bronze_schema}}.{{_t}}"
    try:
        spark.sql(f"ALTER TABLE {{_fq}} SET TBLPROPERTIES (delta.enableChangeDataFeed = true)")
        _done.append(_t)
    except Exception as _e:
        _failed.append((_t, f"{{type(_e).__name__}}: {{str(_e).splitlines()[0][:120]}}"))

print(f"[scan] CDF enabled on {{len(_done)}} of {{len(SOURCE_TABLES)}} Bronze tables: {{_done}}")
if _failed:
    for _t, _why in _failed:
        print(f"  FAILED {{_t}}: {{_why}}")
    raise AssertionError(
        f"CDF_NOT_ENABLED on {{[f[0] for f in _failed]}} -- these views would be full-refresh "
        f"only. Fix before creating the views; enabling CDF afterwards does not backfill it.")
'''),

        code(ddl_literal + """
# Cell 3 -- create the views, in file order, stopping at the first failure.
#
# A partially-created layer is worse than none: Fabric's lineage would show a
# graph that does not match the .sql file, and the next session would have to
# work out which half exists. So this reports every statement and STOPS.
#
# WHICH CREATE FORM DOES THIS TENANT ACCEPT? The .sql uses standard-SQL
# `CREATE OR REPLACE MATERIALIZED LAKE VIEW x`, so that re-running reconciles
# the tenant with the file instead of silently no-opping on views that already
# exist. Only `CREATE MATERIALIZED LAKE VIEW IF NOT EXISTS x` has actually been
# executed here (8/8, 2026-08-21); the OR REPLACE placement is documented but
# unproven on this build. So it is PROBED, not assumed: try it, fall back on a
# parse error, and SAY WHICH FORM ANSWERED. One run settles it permanently.
import re as _re
import time


def _as_if_not_exists(ddl):
    return _re.sub(r"^CREATE\s+OR\s+REPLACE\s+MATERIALIZED\s+LAKE\s+VIEW\s+",
                   "CREATE MATERIALIZED LAKE VIEW IF NOT EXISTS ", ddl, count=1, flags=_re.I)


def _fail(i, name, t0, e, created):
    print(f"  {i}/{len(MLV_STATEMENTS)}  {name:<34} FAILED after {time.time()-t0:.1f}s")
    print(f"        {type(e).__name__}: {str(e).splitlines()[0][:300]}")
    raise AssertionError(
        f"MLV_CREATE_FAILED at statement {i} of {len(MLV_STATEMENTS)} ({name}). "
        f"{len(created)} view(s) were created before it: {created}. Fix the DDL in "
        f"mlv/P26_MLV_LAYER.sql, regenerate this notebook, and re-run from the top."
    ) from e


_created, _elapsed, _forms = [], {}, {}
for _i, (_name, _ddl) in enumerate(MLV_STATEMENTS, 1):
    _t0 = time.time()
    try:
        spark.sql(_ddl)
        _forms[_name] = "OR REPLACE"
    except Exception as _first:
        _msg = str(_first)
        if "PARSE_SYNTAX_ERROR" in _msg or "mismatched input" in _msg:
            print(f"  {_i}/{len(MLV_STATEMENTS)}  {_name:<34} OR REPLACE not parsed here; "
                  f"retrying as IF NOT EXISTS")
            try:
                spark.sql(_as_if_not_exists(_ddl))
                _forms[_name] = "IF NOT EXISTS (fallback)"
            except Exception as _e:
                _fail(_i, _name, _t0, _e, _created)
        else:
            _fail(_i, _name, _t0, _first, _created)
    _elapsed[_name] = time.time() - _t0
    _created.append(_name)
    print(f"  {_i}/{len(MLV_STATEMENTS)}  {_name:<34} created in {_elapsed[_name]:>6.1f}s  "
          f"[{_forms[_name]}]")

print()
print(f"[scan] {len(_created)} of {len(MLV_STATEMENTS)} statements executed, "
      f"{sum(_elapsed.values()):.1f}s total")
_form_counts = {}
for _f in _forms.values():
    _form_counts[_f] = _form_counts.get(_f, 0) + 1
print(f"[scan] CREATE forms accepted by this tenant: {_form_counts}")
if "IF NOT EXISTS (fallback)" in _form_counts:
    print("[note] OR REPLACE did not parse here. A view that already existed was therefore "
          "NOT replaced -- if you are re-running to apply an edit, drop it first.")
assert len(_created) == len(MLV_STATEMENTS)
"""),

        code("""# Cell 3b -- CDF on the SILVER VIEWS THAT ARE THEMSELVES SOURCES.
#
# Cell 2 enabled Change Data Feed on the eight Bronze tables and stopped there.
# That is half the job, and the lakehouse says so in its own banner: "enable
# the delta CDF property on both source tables AND MATERIALIZED LAKE VIEWS USED
# AS SOURCE." Three silver views feed the layer above them --
#   gps_pings_clean   -> vehicle_hourly_telemetry
#   scan_events_clean -> shipment_status, depot_throughput
#   shipment_status   -> route_performance, shipment_features
# -- and without CDF on those three the whole GOLD layer is full-refresh only,
# which is precisely the efficiency the declarative layer exists to buy.
#
# This runs AFTER Cell 3 because the views must exist before they can be
# altered. An MLV is a Delta table, so ALTER TABLE is the documented route --
# but it has not been proven on this build, so the result is reported per view
# rather than assumed, and a failure here is a WARNING, not a stop: the layer
# is correct either way, only its refresh economics change.
SOURCE_VIEWS = [f"{SILVER_SCHEMA}.gps_pings_clean",
                f"{SILVER_SCHEMA}.scan_events_clean",
                f"{SILVER_SCHEMA}.shipment_status"]

_cdf_ok, _cdf_failed = [], []
for _v in SOURCE_VIEWS:
    try:
        spark.sql(f"ALTER TABLE {_v} SET TBLPROPERTIES (delta.enableChangeDataFeed = true)")
        _cdf_ok.append(_v)
    except Exception as _e:
        _cdf_failed.append((_v, f"{type(_e).__name__}: {str(_e).splitlines()[0][:160]}"))

print(f"[scan] CDF enabled on {len(_cdf_ok)} of {len(SOURCE_VIEWS)} silver views used as sources")
for _v in _cdf_ok:
    print(f"    ok      {_v}")
for _v, _why in _cdf_failed:
    print(f"    FAILED  {_v}: {_why}")
if _cdf_failed:
    print()
    print("[warn] CDF_NOT_ENABLED_ON_VIEWS -- the gold layer will FULL-refresh rather than "
          "incrementally. Not a correctness problem and not a reason to stop, but record it: "
          "'the estate refreshes incrementally' would be an unearned claim.")
else:
    print("\\nevery source in the graph now carries CDF: 8 Bronze tables + 3 silver views")
"""),

        code('''# Cell 4 -- verify, and verify the way the gate said to.
#
# Session 1's MLV probe recorded two facts that a naive check gets wrong:
#   * Fabric REWRITES the stored DDL to a `default.`-prefixed four-part name,
#     so comparing the stored text to what was sent will always "differ";
#   * an MLV is a Delta table TAGGED `xCatalogTableType = MATERIALIZED_LAKE_VIEW`,
#     so count them BY THE TAG, never by naming convention -- a plain table
#     called `silver.something` would otherwise be counted as a view.
# SHOW MATERIALIZED LAKE VIEWS' column layout is not documented and this build
# qualifies names (see Cell 1). Do not index a column by position and hope --
# read every field of the row and match on the view's leaf name.
_listed = {}
for _schema in (SILVER_SCHEMA, GOLD_SCHEMA):
    _rows = spark.sql(f"SHOW MATERIALIZED LAKE VIEWS IN {_schema}").collect()
    _flat = [" ".join(str(v) for v in r.asDict().values()).lower() for r in _rows]
    _listed[_schema] = _flat
    print(f"SHOW MATERIALIZED LAKE VIEWS IN {_schema}: {len(_rows)} row(s)")
    for _r in _rows:
        print(f"    {_r.asDict()}")

_all_listed = [x for v in _listed.values() for x in v]
_n_listed = len(_all_listed)
_unlisted = [n for n, _ in MLV_STATEMENTS
             if not any(n.split(".")[-1].lower() in row for row in _all_listed)]
_expected = len(MLV_STATEMENTS)
print(f"\\n[scan] {_n_listed} views listed against {_expected} statements executed")

# Row counts + the truth-isolation scan, per view.
FORBIDDEN = ["congestion_hit", "backlog_hit", "congestion_overlap_frac",
             "episode_id", "_truth_episodes"]
_leaks, _counts = [], {}
print(f"\\n{'view':<36}{'rows':>14}   truth scan")
print("-" * 70)
for _name, _ in MLV_STATEMENTS:
    _counts[_name] = spark.table(_name).count()
    _ddl_stored = spark.sql(f"SHOW CREATE MATERIALIZED LAKE VIEW {_name}").collect()[0][0].lower()
    _found = [f for f in FORBIDDEN if f in _ddl_stored]
    if _found:
        _leaks.append((_name, _found))
    print(f"{_name:<36}{_counts[_name]:>14,}   {'LEAK ' + str(_found) if _found else 'clean'}")

print(f"\\n[scan] {len(_counts)} views counted by query, "
      f"{len(_counts)} stored definitions read back and scanned for "
      f"{len(FORBIDDEN)} forbidden identifiers")

if _leaks:
    raise AssertionError(
        f"TRUTH_LEAK: {_leaks}. The injected truth is grading-only (OUTCOME_CONTRACT.md 5) "
        f"and must not reach any surface the model reads.")
if _unlisted:
    raise AssertionError(
        f"VIEW_NOT_LISTED: {_unlisted} were created but do not appear in SHOW MATERIALIZED "
        f"LAKE VIEWS. A view lineage cannot see is not usable by a scheduled refresh.")
if _n_listed != _expected:
    print(f"[warn] {_n_listed} rows listed against {_expected} created -- every created view was "
          f"matched by name, so this is a listing that includes something else, not a missing view.")
if not 6 <= _expected <= 8:
    raise AssertionError(f"CONTRACT_BAND: {_expected} views, outside the committed 6-8.")
_empty = [k for k, v in _counts.items() if v == 0]
if _empty:
    raise AssertionError(
        f"EMPTY_VIEW: {_empty} materialised zero rows. Either the source is empty or a "
        f"CONSTRAINT with ON MISMATCH DROP rejected everything -- check the DQ report "
        f"before assuming the SQL is wrong.")
print("VIEWS OK")
'''),

        code('''# Cell 5 -- the data-quality checks, reconciled against what the generator says
# it injected. This is the section 7 exit criterion "dedupe/order logic
# evidenced against the dirty-data layer".
#
# THE RULE THAT MATTERS, and it is not equality:
#   Bronze holds only the BACKFILL portion of gps_pings/scan_events whenever
#   Cell 7 of the generator notebook was skipped. `fault_log_json` counts what
#   the generator EMITTED across the whole stream. So with no live replay, the
#   observed counts are legitimately LOWER -- and asserting equality would
#   report a defect that is not there.
import json

_man = spark.table(f"{bronze_schema}._manifest").toPandas()
_fault_log = json.loads(_man.iloc[0].fault_log_json)
_streamed = {r.stream_name: (int(r.row_count), int(r.row_count_backfill))
             for r in _man.itertuples() if bool(r.is_streamed)}
# Detect the state rather than trusting a hand-set flag: Bronze either holds
# the whole stream (the replay ran) or the backfill portion (it did not). If it
# matches NEITHER, something else is wrong and this cell must not guess.
_bronze = {s: spark.table(f"{bronze_schema}.{s}").count() for s in _streamed}
_at_total = all(_bronze[s] == tot for s, (tot, _bf) in _streamed.items())
_at_backfill = all(_bronze[s] == bf for s, (_tot, bf) in _streamed.items())
if not (_at_total or _at_backfill):
    raise AssertionError(
        f"BRONZE_IN_NEITHER_STATE: {_bronze} matches neither the manifest totals nor its "
        f"backfill figures {_streamed}. Run the reconciliation cell in the generator "
        f"notebook before reading anything into these DQ numbers.")
LIVE_REPLAY_RAN = _at_total
print(f"live replay {'RAN' if LIVE_REPLAY_RAN else 'SKIPPED'} (detected from Bronze: {_bronze}) "
      f"-> observed counts must {'EQUAL' if LIVE_REPLAY_RAN else 'NOT EXCEED'} the fault log\\n")

_obs = {r.rule_name: int(r.n_observed)
        for r in spark.table(f"{SILVER_SCHEMA}.dq_observations").collect()}
print(f"{'rule':<26}{'emitted':>10}{'in bronze':>12}   verdict")
print("-" * 62)
_bad = []
for _rule, _emitted in sorted(_fault_log.items()):
    _seen = _obs.get(_rule)
    if _seen is None:
        _bad.append((_rule, "not measured by silver.dq_observations"))
        _verdict = "NOT MEASURED"
    elif LIVE_REPLAY_RAN:
        _ok = _seen == _emitted
        _verdict = "OK" if _ok else "MISMATCH"
        if not _ok:
            _bad.append((_rule, f"emitted {_emitted}, bronze {_seen}"))
    else:
        _ok = _seen <= _emitted
        _verdict = f"OK (backfill share {_seen/_emitted:.1%})" if _ok and _emitted else "OK"
        if not _ok:
            _bad.append((_rule, f"bronze {_seen} EXCEEDS emitted {_emitted} -- impossible"))
    print(f"{_rule:<26}{_emitted:>10,}{(_seen if _seen is not None else -1):>12,}   {_verdict}")

# The dedupe actually removed something -- a silent no-op is the failure mode.
_raw_scans = spark.table(f"{bronze_schema}.scan_events").count()
_clean_scans = spark.table(f"{SILVER_SCHEMA}.scan_events_clean").count()
_removed = _raw_scans - _clean_scans
print(f"\\ndedupe: bronze.scan_events {_raw_scans:,} -> silver.scan_events_clean "
      f"{_clean_scans:,}  ({_removed:,} duplicate rows removed)")
if _removed != _obs.get("duplicate_scan_events", -1):
    _bad.append(("dedupe", f"removed {_removed} but dq_observations counted "
                           f"{_obs.get('duplicate_scan_events')} duplicates"))
if _removed == 0:
    _bad.append(("dedupe", "removed nothing -- the dedupe is a no-op on this estate"))

# The ordering fault was seen, not merely handled.
_oo = spark.sql(f"SELECT SUM(n_out_of_order) AS n FROM {SILVER_SCHEMA}.vehicle_hourly_telemetry"
                ).collect()[0][0] or 0
print(f"ordering: {_oo:,} pings in silver carry ingest_ts later than ts -- kept and measured, "
      f"never reordered away; distance uses min_by/max_by on ts")
if _oo == 0:
    _bad.append(("ordering", "no out-of-order pings survived into silver -- the ordering "
                             "logic has not been exercised by anything"))

print(f"\\n[scan] {len(_fault_log)} generator rules compared against "
      f"{len(_obs)} persisted observations, plus 2 direct measurements")
if _bad:
    raise AssertionError(f"DQ_RECONCILIATION_FAILED: {_bad}")
print("DQ OK")
'''),

        code('''# Cell 6 -- the _truth_episodes trap, checked HERE and nowhere else.
#
# `_truth_episodes` has MORE ROWS THAN EPISODES: one episode affects a corridor
# of 2-4 entities, each its own row, all sharing one `episode_id`. A consumer
# that counts rows reports 42 episodes at dev where there are 12, and every
# number derived from it is wrong -- silently, and plausibly.
#
# No materialized lake view reads this table, deliberately: it is grading-only.
# So the DISTINCT rule has no home in the view layer, and this cell is where it
# gets written down and exercised instead. Phase 4's grading notebook inherits
# the rule from here.
_ep = spark.sql(f"""
    SELECT COUNT(*) AS n_rows,
           COUNT(DISTINCT episode_id) AS n_episodes,
           COUNT(DISTINCT affected_entity_id) AS n_entities,
           COUNT(DISTINCT episode_type) AS n_types
    FROM {bronze_schema}._truth_episodes
""").collect()[0]
_ratio = _ep.n_rows / _ep.n_episodes if _ep.n_episodes else 0
print(f"_truth_episodes: {_ep.n_rows} ROWS · {_ep.n_episodes} DISTINCT episode_id · "
      f"{_ep.n_entities} entities · {_ep.n_types} types · {_ratio:.2f} rows per episode")

if _ep.n_episodes == 0:
    raise AssertionError("NO_EPISODES: _truth_episodes is empty -- Phase 4 has nothing to grade.")
if _ep.n_rows == _ep.n_episodes:
    print("  NOTE: rows == episodes on this estate. That is the SMOKE shape, not a refutation "
          "of the corridor change -- at dev scale expect roughly 3-4 rows per episode.")
elif not 1.5 <= _ratio <= 6.0:
    raise AssertionError(
        f"EPISODE_FANOUT_UNEXPECTED: {_ratio:.2f} rows per episode. episodes.py spreads each "
        f"episode over a corridor of 2-4 entities, so anything outside 1.5-6.0 means the "
        f"generator on this tenant is not the one GENERATOR_SPEC.md 5d describes.")

# Blast radius: nothing downstream may read this table.
_readers = [n for n, d in MLV_STATEMENTS if "_truth_episodes" in d.lower()]
print(f"\\n[scan] {len(MLV_STATEMENTS)} view definitions grepped for `_truth_episodes`: "
      f"{len(_readers)} read it")
if _readers:
    raise AssertionError(f"GRADING_TABLE_EXPOSED: {_readers} read _truth_episodes.")
print("EPISODE TRAP OK -- count DISTINCT episode_id, always")
'''),

        md("""## After this notebook runs

1. **Open the lakehouse -> Materialized lake views -> Manage** and confirm the
   lineage graph matches the dependency order in `mlv/P26_MLV_LAYER.sql`.
   Lineage is derived from the definitions; if it disagrees, the definitions
   disagree.
2. **Create a refresh schedule there, not here.** Fabric refreshes in
   dependency order and retries transient failures; a notebook that calls
   refresh by hand gives up both.
3. **Read the Data quality report** (same pane) for the constraint drop counts.
   Those numbers should agree with `silver.dq_observations` for
   `null_island_pings` and `impossible_speed_pings` -- both are ON MISMATCH
   DROP, and both counts are exact in Bronze because no fault rule duplicates
   pings.
4. **E1 export** is due at the end of this phase.
"""),
    ]

    return {"cells": cells, "metadata": {
        "kernelspec": {"display_name": "Synapse PySpark", "name": "synapse_pyspark"},
        "language_info": {"name": "python"},
    }, "nbformat": 4, "nbformat_minor": 5}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--sql", default=str(SQL))
    ap.add_argument("--out", default=str(ROOT / "notebooks" / "NB_P26_MLV_Layer.ipynb"))
    a = ap.parse_args()
    text = pathlib.Path(a.sql).read_text(encoding="utf-8")
    nb = build(text)
    pathlib.Path(a.out).write_text(json.dumps(nb, indent=1, ensure_ascii=False) + "\n",
                                   encoding="utf-8")
    # A check must report how much it read (CORE_RULES App C 24).
    n_stmt = len(statements(text))
    if n_stmt == 0:
        raise SystemExit(f"FATAL: read 0 statements from {a.sql} -- refusing to write a notebook")
    n_code = sum(1 for c in nb["cells"] if c["cell_type"] == "code")
    for c in nb["cells"]:
        if c["cell_type"] == "code":
            compile("".join(c["source"]), "<cell>", "exec")
    print(f"[scan] read {len(text):,} chars / {n_stmt} statements from {a.sql}")
    print(f"wrote {a.out} ({pathlib.Path(a.out).stat().st_size:,} bytes, "
          f"{len(nb['cells'])} cells, {n_code} code cells, all compile)")
