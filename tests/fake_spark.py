"""A faithful-enough stand-in for the Fabric Spark session, so the
reconciliation cell can be exercised OUTSIDE the tenant.

Fidelity claims, stated so they can be argued with:
  * spark.table(name) raises AnalysisException for an unknown name, the way
    Fabric's Spark does -- so "table missing from Bronze" is a real path here.
  * .toPandas() returns a pandas DataFrame; .count() returns an int.
  * three-part `lakehouse.schema.table` and two-part `schema.table` are BOTH
    accepted only if registered, so a naming mistake fails here exactly as it
    would on the tenant.
It does NOT model Delta, types, or Spark SQL. It models name resolution and
row counts, which is all this cell touches.
"""
import pandas as pd


class AnalysisException(Exception):
    pass


class _FakeDF:
    def __init__(self, pdf):
        self._pdf = pdf

    def toPandas(self):
        return self._pdf.copy()

    def count(self):
        return int(len(self._pdf))


class FakeSpark:
    def __init__(self, tables: dict):
        # tables: fully-qualified name -> pandas DataFrame
        self._tables = dict(tables)
        self.reads = []

    def table(self, name):
        self.reads.append(name)
        if name not in self._tables:
            raise AnalysisException(
                f"[TABLE_OR_VIEW_NOT_FOUND] The table or view `{name}` cannot be found."
            )
        return _FakeDF(self._tables[name])


SMOKE_COUNTS = {
    "dim_depot": 8, "dim_route": 15, "dim_vehicle": 12, "dim_driver": 14,
    "dim_calendar": 3, "fact_shipment": 500, "_truth_episodes": 7,
    "gps_pings": 27_989, "scan_events": 777,
}
SMOKE_TOTALS = {"gps_pings": 84_968, "scan_events": 2_061}   # backfill + live
SMOKE_ATTRIBUTION = {
    "shipments_read": 500, "trips_read": 111, "n_late": 102, "n_late_episode": 88,
    "n_late_congestion": 0, "n_late_backlog": 88, "n_late_background": 14,
    "pct_late_episode_attributed": 86.27, "n_trips_congestion_hit": 2,
    "n_trips_backlog_hit": 23, "n_shipments_on_episode_trips": 118,
    "p_late_given_episode": 0.7458,
}


def build_manifest_pdf(counts=None, totals=None, session3_schema=True,
                       attribution=SMOKE_ATTRIBUTION, n_streams=None):
    import json
    counts = dict(counts or SMOKE_COUNTS)
    totals = dict(totals or SMOKE_TOTALS)
    rows = []
    for name in sorted(counts):
        backfill = counts[name]
        total = totals.get(name, backfill)
        row = {"stream_name": name, "row_count": total,
               "generator_version": "0.3.0", "master_seed": 20260820,
               "value_set_name": "smoke", "run_id": "seed20260820-smoke"}
        if session3_schema:
            row.update({"row_count_backfill": backfill,
                        "row_count_live": total - backfill,
                        "is_streamed": name in ("gps_pings", "scan_events")})
        rows.append(row)
    if n_streams is not None:
        rows = rows[:n_streams]
    mdf = pd.DataFrame(rows)
    mdf["fault_log_json"] = json.dumps({"dup_scan_events": 7}, sort_keys=True)
    if session3_schema:
        mdf["backfill_live_cutover"] = "2026-08-18 00:00:00"
        mdf["attribution_json"] = json.dumps(attribution or {}, sort_keys=True)
    return mdf


def build_spark(mdf, bronze_counts=None, bronze="LH_VeloTrack.bronze",
                also_two_part=True, drop_tables=()):
    """Register _manifest plus one table per manifest row."""
    bronze_counts = bronze_counts if bronze_counts is not None else dict(SMOKE_COUNTS)
    tables = {}

    def _reg(short, pdf):
        tables[f"{bronze}.{short}"] = pdf
        if also_two_part:
            tables[f"{bronze.split('.')[-1]}.{short}"] = pdf

    _reg("_manifest", mdf)
    for short, n in bronze_counts.items():
        if short in drop_tables:
            continue
        _reg(short, pd.DataFrame({"x": range(n)}))
    return FakeSpark(tables)
