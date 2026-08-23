# ---------------------------------------------------------------------------
# P26 Bronze reconciliation -- Session 3 manifest schema, v2 (Session 4).
# Paste as a NEW cell at the end of NB_P26_Generate_And_Replay and run it
# after Cell 6 (physical cell 13) -- or after Cell 7 if the live replay ran.
#
# WHAT IT CHECKS
#   Bronze count == row_count_backfill   when the live replay has NOT run
#   Bronze count == row_count            when it HAS
#   -- one rule for all nine streams, read OUT OF BRONZE, so it does not
#   depend on the generating Spark session still holding `split`.
#
# HOW IT CAN FAIL -- seven named ways, never one word (CORE_RULES App C 24/29):
#   NAME_UNRESOLVED   neither the 3-part nor the 2-part Bronze name resolves
#   OLD_SCHEMA        _manifest predates Session 3 (no row_count_backfill)
#   EMPTY_MANIFEST    _manifest has no rows
#   MISSING_STREAM    _manifest omits one of section 7's nine streams
#   SHORT_SCAN        fewer tables counted than _manifest describes
#   TABLE_MISSING     a stream in _manifest has no table in Bronze
#   COUNT_MISMATCH    the counts disagree (with a live-replay-flag diagnosis)
# and it RAISES on every one of them -- a Run All must not sail past a red gate.
#
# v2 changes (all six found by /tmp harness against a fake Spark session,
# CPython 3.11.15 / pandas 3.0.2, BEFORE this was pasted into the tenant):
#   1. mismatches now RAISE instead of printing "FAILED:" and returning clean.
#   2. a missing Bronze table is caught per-table and named, not an opaque
#      AnalysisException halfway down the loop.
#   3. attribution_json == "{}" no longer KeyErrors -- it reports "absent".
#   4. Bronze name resolution tries lakehouse.schema.table then schema.table
#      (Cell 5/6 wrote with the 2-part form) and prints which one resolved.
#   5. TWO floors instead of a magic 10 (App C 25): a CONTRACT floor (all nine
#      of section 7's streams present in _manifest) and an OPERATION floor
#      (tables_counted == len(_manifest)+1). One number could not catch both.
#   6. a streamed table matching `row_count` while the basis is
#      `row_count_backfill` is diagnosed as a wrong LIVE_REPLAY_RAN flag.
# ---------------------------------------------------------------------------
import json

LIVE_REPLAY_RAN = False        # set True ONLY if Cell 7 actually posted events

# GENERATOR_SPEC.md section 7 -- the output contract's nine streams.
CONTRACT_STREAMS = {
    "dim_depot", "dim_route", "dim_vehicle", "dim_driver", "dim_calendar",
    "fact_shipment", "_truth_episodes", "gps_pings", "scan_events",
}

# --- make the cell runnable on a COLD session ------------------------------
# Reconciling the estate that is ALREADY in Bronze must not require re-running
# the generator. If Cell 3 has not run in this session, read the two names the
# gate needs straight from the Variable Library -- no generator import, no /tmp.
try:
    lakehouse_name, bronze_schema
except NameError:
    _lib = notebookutils.variableLibrary.getLibrary("VL_VeloTrack")
    lakehouse_name = str(_lib.lakehouse_name)
    bronze_schema = str(_lib.bronze_schema)
    print(f"[note] lakehouse_name/bronze_schema were not in this session; read from "
          f"VL_VeloTrack -> {lakehouse_name!r}.{bronze_schema!r} (active value set)")

# --- resolve the Bronze name -------------------------------------------------
# Cell 5/6 write with the 2-part form f"{bronze_schema}.{table}"; Fabric also
# documents 3-part lakehouse.schema.table for schema-enabled lakehouses. Try
# both rather than assuming, and say which one answered.
_candidates = [f"{lakehouse_name}.{bronze_schema}", f"{bronze_schema}"]
BRONZE, _mdf_sdf, _tried = None, None, []
for _cand in _candidates:
    try:
        _mdf_sdf = spark.table(f"{_cand}._manifest")
        _mdf_sdf.count()                      # force resolution, not just planning
        BRONZE = _cand
        break
    except Exception as _e:
        _tried.append(f"{_cand}._manifest -> {type(_e).__name__}: {str(_e).splitlines()[0][:120]}")
if BRONZE is None:
    raise AssertionError(
        "NAME_UNRESOLVED: could not read _manifest under any Bronze name.\n  "
        + "\n  ".join(_tried)
        + "\n  Check the lakehouse is ATTACHED to this notebook and that "
          "lakehouse_name/bronze_schema resolved in Cell 3."
    )
print(f"[scan] Bronze resolved as `{BRONZE}` "
      f"({'3-part lakehouse.schema' if BRONZE != bronze_schema else '2-part schema-only'} form)")
if len(_tried):
    print(f"       ({len(_tried)} earlier form(s) did not resolve: {[t.split(' ->')[0] for t in _tried]})")

mdf = _mdf_sdf.toPandas()
print(f"[scan] read {len(mdf)} rows from {BRONZE}._manifest")
print(f"       columns: {list(mdf.columns)}\n")

# --- schema and emptiness ----------------------------------------------------
REQUIRED = {"stream_name", "row_count", "row_count_backfill", "row_count_live",
            "is_streamed", "backfill_live_cutover", "attribution_json"}
missing = REQUIRED - set(mdf.columns)
if missing:
    raise AssertionError(
        f"OLD_SCHEMA: _manifest is missing {sorted(missing)} -- Bronze holds a "
        f"PRE-SESSION-3 estate written by the old generator. Stop the Spark session, "
        f"confirm the active value set, and Run All again before reconciling."
    )
if len(mdf) == 0:
    raise AssertionError("EMPTY_MANIFEST: refusing to report a clean reconciliation over no rows.")

# Two DIFFERENT floors, and they catch different things:
#   contract floor -- does _manifest describe all nine streams section 7 promises?
#   operation floor (below) -- did this cell actually count every row it describes?
# A single "expected 10 tables" check conflates them and passes a short manifest
# whose every row happened to be read (App C 25).
_absent = CONTRACT_STREAMS - set(mdf["stream_name"])
if _absent:
    raise AssertionError(
        f"MISSING_STREAM: _manifest describes no row for {sorted(_absent)}. "
        f"GENERATOR_SPEC.md section 7 names {len(CONTRACT_STREAMS)} streams; this manifest "
        f"carries {len(mdf)}. The generator did not emit that stream -- reconciling the rest "
        f"would pass a gate over a hole. Check Cell 4's run_report and Cell 5/6's writes."
    )

basis = "row_count" if LIVE_REPLAY_RAN else "row_count_backfill"
other = "row_count_backfill" if LIVE_REPLAY_RAN else "row_count"
print(f"reconciling on `{basis}` (live replay {'RAN' if LIVE_REPLAY_RAN else 'SKIPPED'})\n")
print(f"{'stream':<18}{'expected':>12}{'bronze':>12}   result")
print("-" * 60)

tables_counted = 0
missing_tables, mismatches, flag_suspects = [], [], []
for r in mdf.itertuples():
    expected = int(getattr(r, basis))
    try:
        actual = spark.table(f"{BRONZE}.{r.stream_name}").count()
    except Exception as _e:
        missing_tables.append((r.stream_name, type(_e).__name__))
        print(f"{r.stream_name:<18}{expected:>12,}{'--':>12}   TABLE_MISSING")
        continue
    tables_counted += 1
    if expected == actual:
        print(f"{r.stream_name:<18}{expected:>12,}{actual:>12,}   OK")
        continue
    # Not a match. Is it the flag, or is it the data?
    if actual == int(getattr(r, other)):
        flag_suspects.append((r.stream_name, expected, actual))
        print(f"{r.stream_name:<18}{expected:>12,}{actual:>12,}   MISMATCH (== {other})")
    else:
        mismatches.append((r.stream_name, expected, actual))
        print(f"{r.stream_name:<18}{expected:>12,}{actual:>12,}   MISMATCH")

# _manifest describes the other streams and never itself -- check it separately.
man_actual = spark.table(f"{BRONZE}._manifest").count()
tables_counted += 1
_man_ok = man_actual == len(mdf)
print(f"{'_manifest':<18}{len(mdf):>12,}{man_actual:>12,}   {'OK' if _man_ok else 'MISMATCH'}")
if not _man_ok:
    mismatches.append(("_manifest", len(mdf), man_actual))

# --- provenance, read back out of Bronze ------------------------------------
prov = mdf.iloc[0]
print(f"\nprovenance: value_set_name={prov.value_set_name!r} master_seed={prov.master_seed} "
      f"generator_version={prov.generator_version!r} run_id={prov.run_id!r}")
print(f"cutover:    {prov.backfill_live_cutover}")
att = json.loads(prov.attribution_json) if prov.attribution_json else {}
if not att:
    print("attribution: ABSENT from this manifest -- the run passed no attribution dict. "
          "Not fatal here, but section 5's grading contract is unmeasured for this run.")
else:
    print("attribution (read back OUT OF BRONZE, not from this session's memory):")
    print(f"    late {att.get('n_late','?')}  episode {att.get('n_late_episode','?')} "
          f"({att.get('pct_late_episode_attributed','?')}%)  background {att.get('n_late_background','?')}")
    print(f"    congestion {att.get('n_late_congestion','?')} / backlog {att.get('n_late_backlog','?')}  "
          f"P(late|episode) {att.get('p_late_given_episode','?')}")

# --- verdict: report what was read, then fail loudly and by name ------------
expected_reads = len(mdf) + 1        # every manifest row, plus _manifest itself
print(f"\n[scan] {tables_counted} of {expected_reads} Bronze tables counted by query "
      f"against {BRONZE}._manifest ({len(mdf)} manifest rows + _manifest)")

if flag_suspects:
    raise AssertionError(
        f"COUNT_MISMATCH (LIVE_REPLAY_RAN looks wrong): {flag_suspects}\n  "
        f"Each of these matches `{other}` exactly, which is what you would see if the live "
        f"replay {'had NOT run' if LIVE_REPLAY_RAN else 'HAD run'}. "
        f"Set LIVE_REPLAY_RAN = {not LIVE_REPLAY_RAN} and re-run this cell -- "
        f"do not 'fix' the data."
    )
if missing_tables:
    raise AssertionError(
        f"TABLE_MISSING: _manifest describes {[m[0] for m in missing_tables]} but Bronze has no "
        f"such table ({missing_tables}). This is NOT a count mismatch -- the write never landed. "
        f"Check Cell 5/6 output for that stream."
    )
if tables_counted != expected_reads:
    raise AssertionError(
        f"SHORT_SCAN: counted {tables_counted} tables, _manifest describes {expected_reads} "
        f"(including itself). Refusing to pass a gate that did not read what it claims to check."
    )
if mismatches:
    raise AssertionError(f"COUNT_MISMATCH: {mismatches}")
print("RECONCILED")
