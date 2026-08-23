"""Exercise a RECONCILE cell against the fake Spark session.

Usage: python3 run_scenarios.py <cell.py>

Reports how much it read (CORE_RULES App C 24) and fails on nothing-read.
Each scenario declares the outcome it EXPECTS, so a cell that passes when it
should have failed is itself a failure -- App C 29: a probe must be able to
fail in more than one way and say which way it failed.

NEGATIVE CONTROL -- this harness has demonstrated discriminating power, it is
not asserted to have it. Run it against Session 3's original cell:

    python3 test_reconcile_cell.py RECONCILE_CELL_v1.py   -> 6/10, exit 1
    python3 test_reconcile_cell.py RECONCILE_CELL.py      -> 10/10, exit 0

The four v1 failures it found, on code that had never been executed anywhere:
D (a count mismatch printed "FAILED:" and returned CLEAN, so Run All sails
past a red gate), F (attribution_json == "{}" raised KeyError), H (an operator
who set LIVE_REPLAY_RAN wrongly got a bare mismatch with no diagnosis), and
J (the 3-part Bronze name was the only one tried, though Cell 5/6 wrote with
the 2-part form). Reference environment: CPython 3.11.15 / pandas 3.0.2.
"""
import io, sys, contextlib, traceback
import fake_spark as fs

CELL = sys.argv[1]
SRC = open(CELL, encoding="utf-8").read()


def run(mdf, bronze_counts=None, live_replay_ran=None, drop_tables=(),
        also_two_part=True, bronze="LH_VeloTrack.bronze"):
    spark = fs.build_spark(mdf, bronze_counts, bronze=bronze,
                           also_two_part=also_two_part, drop_tables=drop_tables)
    ns = {"spark": spark, "lakehouse_name": "LH_VeloTrack", "bronze_schema": "bronze",
          "AnalysisException": fs.AnalysisException, "__name__": "__reconcile__"}
    src = SRC
    if live_replay_ran is not None:
        src = src.replace("LIVE_REPLAY_RAN = False",
                          f"LIVE_REPLAY_RAN = {live_replay_ran}")
    buf = io.StringIO()
    err = None
    try:
        with contextlib.redirect_stdout(buf):
            exec(compile(src, CELL, "exec"), ns)
    except BaseException as e:      # noqa: BLE001 - the point is to catch anything
        err = e
    return buf.getvalue(), err, spark


SCEN = []
def scenario(name, expect, why):
    def deco(fn):
        SCEN.append((name, expect, why, fn))
        return fn
    return deco


@scenario("A  happy path (smoke estate, live replay skipped)", "PASS",
          "the state Bronze is actually in right now")
def _a():
    return run(fs.build_manifest_pdf())


@scenario("B  pre-Session-3 estate (no row_count_backfill)", "RAISE",
          "how an old estate must announce itself")
def _b():
    return run(fs.build_manifest_pdf(session3_schema=False))


@scenario("C  empty _manifest", "RAISE",
          "never report a clean reconciliation over no rows")
def _c():
    mdf = fs.build_manifest_pdf().iloc[0:0]
    return run(mdf)


@scenario("D  one stream miscounted in Bronze", "RAISE",
          "the failure the gate exists to catch")
def _d():
    counts = dict(fs.SMOKE_COUNTS); counts["gps_pings"] -= 11
    return run(fs.build_manifest_pdf(), bronze_counts=counts)


@scenario("E  a Bronze table is missing entirely", "RAISE",
          "distinct from a miscount, and must say so")
def _e():
    return run(fs.build_manifest_pdf(), drop_tables=("scan_events",))


@scenario("F  attribution_json is '{}' (run wrote no attribution)", "PASS",
          "a legitimate older/partial run must not crash the gate")
def _f():
    return run(fs.build_manifest_pdf(attribution=None))


@scenario("G  short manifest: 8 streams instead of 9", "RAISE",
          "a scan floor anchored to the operation, not to a magic 10")
def _g():
    mdf = fs.build_manifest_pdf(n_streams=8)
    counts = {k: v for k, v in fs.SMOKE_COUNTS.items() if k in set(mdf["stream_name"])}
    return run(mdf, bronze_counts=counts)


@scenario("H  live replay DID land but the flag says it did not", "RAISE",
          "the operator-error mode; must name the flag, not just 'mismatch'")
def _h():
    counts = dict(fs.SMOKE_COUNTS); counts.update(fs.SMOKE_TOTALS)
    return run(fs.build_manifest_pdf(), bronze_counts=counts, live_replay_ran=False)


@scenario("I  live replay ran, flag True, Bronze holds totals", "PASS",
          "the other half of the one-rule contract")
def _i():
    counts = dict(fs.SMOKE_COUNTS); counts.update(fs.SMOKE_TOTALS)
    return run(fs.build_manifest_pdf(), bronze_counts=counts, live_replay_ran=True)


@scenario("J  three-part name does not resolve (2-part only)", "PASS",
          "Cell 5/6 wrote with 2-part names; the gate must reach the same tables")
def _j():
    mdf = fs.build_manifest_pdf()
    spark = fs.build_spark(mdf, bronze="bronze", also_two_part=False)
    ns = {"spark": spark, "lakehouse_name": "LH_VeloTrack", "bronze_schema": "bronze",
          "AnalysisException": fs.AnalysisException}
    buf = io.StringIO(); err = None
    try:
        with contextlib.redirect_stdout(buf):
            exec(compile(SRC, CELL, "exec"), ns)
    except BaseException as e:
        err = e
    return buf.getvalue(), err, spark


class _FakeLib:
    lakehouse_name = "LH_VeloTrack"
    bronze_schema = "bronze"


class _FakeNbUtils:
    class variableLibrary:
        @staticmethod
        def getLibrary(name):
            assert name == "VL_VeloTrack", name
            return _FakeLib()


@scenario("K  cold session: Cell 3 never ran this session", "PASS",
          "reconciling what is already in Bronze must not need the generator")
def _k():
    mdf = fs.build_manifest_pdf()
    spark = fs.build_spark(mdf)
    ns = {"spark": spark, "notebookutils": _FakeNbUtils,
          "AnalysisException": fs.AnalysisException}   # NO lakehouse_name/bronze_schema
    buf = io.StringIO(); err = None
    try:
        with contextlib.redirect_stdout(buf):
            exec(compile(SRC, CELL, "exec"), ns)
    except BaseException as e:
        err = e
    return buf.getvalue(), err, spark


print(f"[harness] cell under test : {CELL}")
print(f"[harness] interpreter     : CPython {sys.version.split()[0]}")
import pandas as pd
print(f"[harness] pandas          : {pd.__version__}")
print(f"[harness] scenarios       : {len(SCEN)}\n")

rows = []
for name, expect, why, fn in SCEN:
    out, err, spark = fn()
    got = "RAISE" if err is not None else ("PASS" if "RECONCILED" in out and "FAILED" not in out else "SOFT-FAIL")
    ok = (got == expect)
    rows.append((name, expect, got, ok, err, out, why, len(spark.reads)))

print(f"{'scenario':<52}{'expect':>8}{'got':>11}  {'reads':>5}  verdict")
print("-" * 92)
n_ok = 0
for name, expect, got, ok, err, out, why, nreads in rows:
    n_ok += ok
    print(f"{name:<52}{expect:>8}{got:>11}  {nreads:>5}  {'ok' if ok else '<<< WRONG'}")
    if err is not None:
        first = str(err).strip().splitlines()[0] if str(err).strip() else type(err).__name__
        print(f"{'':<52}   raised {type(err).__name__}: {first[:150]}")
    elif got == "SOFT-FAIL":
        tail = [l for l in out.strip().splitlines() if l.startswith(("FAILED", "RECONCILED"))]
        print(f"{'':<52}   printed: {tail[-1][:150] if tail else '(no verdict line printed at all)'}")

print("-" * 92)
if not rows:
    raise SystemExit("[harness] FATAL: read 0 scenarios -- refusing to report a pass")
print(f"[harness] {n_ok}/{len(rows)} scenarios behaved as specified; "
      f"{sum(r[7] for r in rows)} fake-Spark table reads across all scenarios")
sys.exit(0 if n_ok == len(rows) else 1)
