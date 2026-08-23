"""_manifest -- seed, value-set name, every count the generator emitted.
See GENERATOR_SPEC.md section 7. Not optional bookkeeping: the exit criterion
"event counts in Bronze match generator counts, by query" is unverifiable
without it.

run_id is deterministic (seed + value-set name), never a wall-clock stamp --
that is what keeps a rebuild-from-empty comparable. Real wall-clock
provenance is the caller's job (outside this module).

SESSION 3 (GENERATOR_SPEC.md section 12a): a single total `row_count` could
not verify Bronze for `gps_pings`/`scan_events`, because Bronze holds only the
BACKFILL portion of those two whenever Cell 7 (live replay) is skipped -- the
exact two streams the project is built around. `row_count_backfill` /
`row_count_live` fix that: reconciliation now compares Bronze against
`row_count_backfill` when the live replay has not run and `row_count` when it
has, with no dependency on the generating Spark session still being alive.
For every batch-written table the two are (row_count, 0) by definition, which
keeps one reconciliation rule for all nine streams instead of two.
"""

from __future__ import annotations

import json

import pandas as pd

from .core import GENERATOR_VERSION

# The only two streams that are split backfill/live (GENERATOR_SPEC.md 7).
STREAMED = ("gps_pings", "scan_events")


def episode_attribution(fact_shipment: pd.DataFrame, dim_trip: pd.DataFrame) -> dict:
    """How much of the lateness the injected episodes actually explain.

    Section 5's grading contract targets ~65-75% of late shipments inside an
    episode. Session 2 had to measure this with a one-off script because it was
    surfaced nowhere; it is a first-class output now, so every future run
    reports it without anyone remembering to look.

    Reports how much it read (CORE_RULES Appendix C 24): a join that loses rows
    raises instead of returning a clean-looking percentage of nothing.
    """
    n = int(len(fact_shipment))
    if n == 0 or len(dim_trip) == 0:
        raise ValueError(
            f"episode_attribution read fact_shipment={n} dim_trip={len(dim_trip)} -- "
            "refusing to report an attribution rate over no rows"
        )
    flags = dim_trip[["trip_id", "congestion_hit", "backlog_hit"]]
    j = fact_shipment[["trip_id", "is_late"]].merge(flags, on="trip_id", how="left", validate="m:1")
    n_orphan = int(j["congestion_hit"].isna().sum())
    if n_orphan:
        raise ValueError(f"episode_attribution: {n_orphan} of {n} shipments joined to no trip")
    late = j[j["is_late"]]
    n_late = int(len(late))
    n_cong = int(late["congestion_hit"].sum())
    n_back = int(late["backlog_hit"].sum())
    n_ep = int((late["congestion_hit"] | late["backlog_hit"]).sum())
    on_ep = int((j["congestion_hit"] | j["backlog_hit"]).sum())
    return {
        "shipments_read": n,
        "trips_read": int(len(dim_trip)),
        "n_late": n_late,
        "n_late_episode": n_ep,
        "n_late_congestion": n_cong,
        "n_late_backlog": n_back,
        "n_late_background": n_late - n_ep,
        "pct_late_episode_attributed": round(100.0 * n_ep / n_late, 2) if n_late else None,
        "n_trips_congestion_hit": int(dim_trip["congestion_hit"].sum()),
        "n_trips_backlog_hit": int(dim_trip["backlog_hit"].sum()),
        "n_shipments_on_episode_trips": on_ep,
        "p_late_given_episode": round(n_ep / on_ep, 4) if on_ep else None,
    }


def build_manifest(streams: dict[str, pd.DataFrame], value_set_name: str, master_seed: int,
                    fault_log: dict, run_id: str, split: dict | None = None,
                    attribution: dict | None = None) -> pd.DataFrame:
    rows = []
    for name, df in streams.items():
        total = int(len(df))
        if split is not None and name in STREAMED:
            n_backfill = int(len(split[f"{name}_backfill"]))
            n_live = int(len(split[f"{name}_live"]))
            if n_backfill + n_live != total:
                raise ValueError(
                    f"{name}: backfill {n_backfill} + live {n_live} != total {total} -- "
                    "the split does not partition the stream; manifest would lie to reconciliation"
                )
        else:
            # Batch-written straight to Bronze: all of it is "backfill" by definition.
            n_backfill, n_live = total, 0
        rows.append({
            "stream_name": name,
            "row_count": total,
            "row_count_backfill": n_backfill,
            "row_count_live": n_live,
            "is_streamed": name in STREAMED,
            "generator_version": GENERATOR_VERSION,
            "master_seed": master_seed,
            "value_set_name": value_set_name,
            "run_id": run_id,
        })
    manifest = pd.DataFrame(rows).sort_values("stream_name").reset_index(drop=True)
    manifest["fault_log_json"] = json.dumps(fault_log, sort_keys=True)
    manifest["backfill_live_cutover"] = str(split["cutover"]) if split is not None else ""
    manifest["attribution_json"] = json.dumps(attribution or {}, sort_keys=True)
    return manifest
