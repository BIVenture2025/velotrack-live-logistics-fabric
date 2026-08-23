"""Orchestrator -- ties every module together into one deterministic run.
Not one of the 11 spec modules; this is the shared entrypoint both the local
test harness (run_local_test.py, outside the package) and
NB_P26_Generate_And_Replay import, so the notebook's own logic stays to
orchestration + Variable Library reads only (GENERATOR_SPEC.md section 8 /
kickoff item 4), never a second copy of the generation logic.
"""

from __future__ import annotations

import pandas as pd

from .core import SIM_NOW, coerce_bool
from .estate import build_dim_estate
from .calendar import build_dim_calendar
from .episodes import inject_episodes
from .shipments import build_shipments_and_trips
from .scans import build_scan_events
from .telemetry import build_gps_pings
from .dq_faults import apply_all_dq_faults
from .live_replay import split_backfill_live
from .manifest import build_manifest, episode_attribution


def generate_all(
    window_days: int,
    n_vehicles: int,
    n_depots: int,
    n_routes: int,
    n_shipments: int,
    generator_seed: int,
    enable_dirty_data,
    value_set_name: str,
    sim_now=SIM_NOW,
):
    """Returns a dict of every named stream in the output contract
    (GENERATOR_SPEC.md section 7), plus '_run_report' with the figures a
    caller needs to print (ping count, late rate, fault counts) without
    re-deriving them."""
    master_seed = int(generator_seed)
    dirty = coerce_bool(enable_dirty_data)

    dim_depot, dim_route, dim_vehicle, dim_driver = build_dim_estate(
        n_depots, n_routes, n_vehicles, master_seed, sim_now
    )
    dim_calendar = build_dim_calendar(window_days, sim_now)
    ground_truth = inject_episodes(dim_route, dim_depot, window_days, sim_now, master_seed)

    fact_shipment, dim_trip = build_shipments_and_trips(
        dim_depot, dim_route, dim_vehicle, dim_driver, dim_calendar, ground_truth,
        n_shipments, master_seed,
    )
    scan_events = build_scan_events(fact_shipment, dim_trip, master_seed)
    gps_pings = build_gps_pings(dim_trip, dim_route, dim_depot, fact_shipment, master_seed)

    fault_log = {}
    if dirty:
        scan_events, gps_pings, fault_log = apply_all_dq_faults(scan_events, gps_pings, master_seed)

    split = split_backfill_live(gps_pings, scan_events, sim_now)

    streams = {
        "dim_depot": dim_depot,
        "dim_route": dim_route,
        "dim_vehicle": dim_vehicle,
        "dim_driver": dim_driver,
        "dim_calendar": dim_calendar,
        "fact_shipment": fact_shipment,
        "gps_pings": gps_pings,
        "scan_events": scan_events,
        "_truth_episodes": ground_truth,
    }

    run_id = f"seed{master_seed}-{value_set_name}"
    # Episode attribution is a first-class output now (GENERATOR_SPEC.md 5c
    # lever b): section 5's grading contract is scored on it, and Session 2 had
    # to measure it with a one-off script because nothing surfaced it.
    attribution = episode_attribution(fact_shipment, dim_trip)
    manifest = build_manifest(streams, value_set_name, master_seed, fault_log, run_id,
                              split=split, attribution=attribution)
    streams["_manifest"] = manifest

    n_late = int(fact_shipment["is_late"].sum()) if len(fact_shipment) else 0
    late_rate = (n_late / len(fact_shipment)) if len(fact_shipment) else 0.0

    run_report = {
        "value_set_name": value_set_name,
        "master_seed": master_seed,
        "window_days": window_days,
        "n_vehicles": n_vehicles,
        "n_depots": n_depots,
        "n_routes": n_routes,
        "n_shipments_requested": n_shipments,
        "n_shipments_generated": len(fact_shipment),
        "n_trips": len(dim_trip),
        "n_gps_pings": len(gps_pings),
        "n_scan_events": len(scan_events),
        "n_truth_episodes": len(ground_truth),
        "late_rate": round(late_rate, 4),
        "n_late": n_late,
        "dirty_data_enabled": dirty,
        "fault_log": fault_log,
        "backfill_live_cutover": str(split["cutover"]),
        "n_gps_pings_backfill": len(split["gps_pings_backfill"]),
        "n_gps_pings_live": len(split["gps_pings_live"]),
        "n_scan_events_backfill": len(split["scan_events_backfill"]),
        "n_scan_events_live": len(split["scan_events_live"]),
        "episode_attribution": attribution,
    }
    return streams, split, run_report
