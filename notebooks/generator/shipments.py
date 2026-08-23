"""Shipment headers + promised times, and the trip layer that groups shipments
onto vehicle runs (multi-drop -- "a van carries many"). See GENERATOR_SPEC.md
section 3.

DOCUMENTED SIMPLIFICATION (Session 2, recorded because a silent one is worse
than a stated one): the five-event lifecycle in the spec is
    pickup -> depot_in(origin) -> depot_out(origin) -> [depot_in/out(hub)]* -> delivered
The bracketed transit-hub leg is OPTIONAL in the spec's own notation. This
generator implements the four mandatory events for every shipment
(pickup, depot_in origin, depot_out origin, delivered) and does not add a
transit-hub sub-leg, because dim_route stores one distance/duration for the
whole route rather than hub-split sub-legs -- decomposing it would need
invented sub-leg geometry the spec does not define. Route selection is already
70% hub-biased (estate.py), so hub traffic concentration is real without it.
If a later session wants the transit leg, route.py needs sub-leg waypoints
first.

Late is defined once, here, and used everywhere downstream: actual_delivery_ts
> promised_delivery_ts.
"""

from __future__ import annotations

import pandas as pd
import numpy as np

from .core import rng_for
from .calendar import day_volume_weight

SERVICE_LEVELS = ["next_day", "two_day", "economy"]
SERVICE_LEVEL_WEIGHTS = [0.35, 0.40, 0.25]

# promised_delivery_ts = depart_ts + route.planned_duration_min * buffer_factor
#                         + extra_calendar_hours (by service level)
#
# CALIBRATED empirically against a numpy simulation of the jitter (0.90-1.15x,
# this module's trip loop) vs buffer race, not sketched -- GENERATOR_SPEC.md
# section 3 explicitly licenses tuning "episode intensity" (never the late
# threshold) until the 8-12% band is hit; buf=U(0.98,1.18) measured
# P(late)=0.289 for next_day shipments with NO episode involved (a 2,000,000-
# draw local simulation, seed 1), and next_day carries 35% of shipment volume,
# so background alone predicts ~10.1% overall before any episode contribution
# -- landing inside the target band. two_day/economy get the same buffer
# shape plus a large extra_hours pad, so they are almost never late by
# background noise alone (matches the spec: episodes concentrate the signal).
#
# Basis is depart_ts, not pickup_ts -- an earlier version based the promise on
# pickup_ts, which silently eroded the effective buffer by the pickup-to-
# depart offset (15-90 min) and inflated the first measured late rate to
# 18.7% overall (53.7% for next_day) before this was caught and fixed.
# SESSION 3 recalibration (GENERATOR_SPEC.md 5c, lever c) -- see that section
# for the measurements. Two things were wrong and neither was tunable through
# episode intensity, the only lever section 3 licenses:
#
#   1. SLA_EXTRA_HOURS of 26 h / 74 h left two_day and economy STRUCTURALLY
#      IMMUNE: measured minimum slack was 22.98 h and 71.06 h across 10,024 and
#      6,272 shipments, against a maximum credible episode effect near 11 h. In
#      25,000 shipments neither service level was ever late, by any cause. All
#      lateness lived in next_day -- 65% of the estate could not carry a signal,
#      and any model would have learned `service_level == next_day` first.
#   2. The buffer at (0.98, 1.18) put next_day background lateness at 31.6%,
#      which alone filled the 8-12% band, leaving episodes contributing on top
#      of a target already met rather than concentrating a signal.
#
# These set the PROMISE, never the threshold: "late" is still exactly
# actual_delivery_ts > promised_delivery_ts (section 3), untouched. Chosen from
# a 36-point sweep at dev scale, seed 20260820 -- see 5d for the grid.
SLA_BUFFER_FACTOR = {"next_day": (1.06, 1.26), "two_day": (1.06, 1.26), "economy": (1.06, 1.26)}
SLA_EXTRA_HOURS = {"next_day": 0.0, "two_day": 8.0, "economy": 20.0}

TRIP_BATCH_MIN, TRIP_BATCH_MAX = 2, 9


def _daily_shipment_counts(dim_calendar: pd.DataFrame, n_shipments: int, rng: np.random.Generator) -> np.ndarray:
    weights = np.array([
        day_volume_weight(bool(r.is_weekend), bool(r.is_public_holiday))
        for r in dim_calendar.itertuples()
    ])
    raw = weights / weights.sum() * n_shipments
    counts = np.floor(raw).astype(int)
    remainder = int(n_shipments - counts.sum())
    if remainder > 0:
        # hand out the remainder to the highest-weight days first, deterministically
        order = np.argsort(-raw, kind="stable")
        for i in range(remainder):
            counts[order[i % len(order)]] += 1
    return counts


def _route_weights(dim_route: pd.DataFrame, dim_depot: pd.DataFrame) -> np.ndarray:
    """Routes touching a hub carry more traffic -- consistent with estate.py's
    hub-and-spoke bias in route generation."""
    hub_ids = set(dim_depot.loc[dim_depot["is_hub"], "depot_id"])
    touches_hub = dim_route["origin_depot"].isin(hub_ids) | dim_route["destination_depot"].isin(hub_ids)
    w = np.where(touches_hub.to_numpy(), 2.2, 1.0)
    return w / w.sum()


def build_shipments_and_trips(
    dim_depot: pd.DataFrame,
    dim_route: pd.DataFrame,
    dim_vehicle: pd.DataFrame,
    dim_driver: pd.DataFrame,
    dim_calendar: pd.DataFrame,
    ground_truth: pd.DataFrame,
    n_shipments: int,
    master_seed: int,
):
    """Returns (fact_shipment, dim_trip) DataFrames.

    fact_shipment: one row per shipment header (spec section 3 columns, plus
    trip_id, actual_delivery_ts and is_late for downstream use -- the MLV/Gold
    layer is free to drop derived columns it does not want, but the generator
    computes them once here rather than making every consumer re-derive
    "late" from two timestamps).
    dim_trip: one row per vehicle run -- the unit telemetry.py paces pings against.
    """
    rng = rng_for("shipments", master_seed)

    depot_lookup = dim_depot.set_index("depot_id")
    route_weights = _route_weights(dim_route, dim_depot)
    route_ids = dim_route["route_id"].to_numpy()
    route_lookup = dim_route.set_index("route_id")

    daily_counts = _daily_shipment_counts(dim_calendar, n_shipments, rng)
    dates = dim_calendar["date"].to_numpy()

    congestion = ground_truth[ground_truth["episode_type"] == "route_congestion"]
    backlog = ground_truth[ground_truth["episode_type"] == "depot_backlog"]

    vehicles_by_depot: dict[str, list[str]] = {}
    for depot_id, grp in dim_vehicle.groupby("home_depot"):
        vehicles_by_depot[depot_id] = grp["vehicle_id"].tolist()
    all_vehicle_ids = dim_vehicle["vehicle_id"].to_numpy()
    all_driver_ids = dim_driver["driver_id"].to_numpy()

    shipment_rows = []
    trip_rows = []
    trip_seq = 0
    shipment_seq = 0

    for day_idx, day_date in enumerate(dates):
        n_today = int(daily_counts[day_idx])
        if n_today == 0:
            continue
        day_start = pd.Timestamp(day_date)

        # assign each of today's shipments a route, then bucket by route into
        # multi-drop trips
        today_routes = rng.choice(route_ids, size=n_today, p=route_weights)
        by_route: dict[str, list[int]] = {}
        for local_idx, r in enumerate(today_routes):
            by_route.setdefault(r, []).append(local_idx)

        for route_id, local_idxs in by_route.items():
            route = route_lookup.loc[route_id]
            origin = depot_lookup.loc[route["origin_depot"]]
            remaining = list(local_idxs)
            while remaining:
                batch_size = int(rng.integers(TRIP_BATCH_MIN, TRIP_BATCH_MAX + 1))
                batch = remaining[:batch_size]
                remaining = remaining[batch_size:]

                trip_seq += 1
                trip_id = f"TRP-{trip_seq:07d}"

                depart_hour = float(rng.uniform(max(origin["open_hour"], 5), min(origin["close_hour"], 22)))
                scheduled_depart_ts = day_start + pd.Timedelta(hours=depart_hour)

                # depot backlog: origin depot backlog window active at the
                # SCHEDULED depart time -> the actual depart is pushed back by
                # the episode's delay hours. The promise (below) is anchored
                # to scheduled_depart_ts, not the delayed depart_ts -- anchoring
                # it to the delayed time would let the promise silently absorb
                # the whole backlog delay and cancel it out, which is exactly
                # the bug the first local test run caught (backlog contributed
                # zero measurable lateness until this was fixed).
                depot_backlog_hit = backlog[
                    (backlog["affected_entity_id"] == route["origin_depot"])
                    & (backlog["window_start"] <= scheduled_depart_ts)
                    & (scheduled_depart_ts <= backlog["window_end"])
                ]
                backlog_delay_h = float(depot_backlog_hit["intensity_param_1"].sum()) if len(depot_backlog_hit) else 0.0
                depart_ts = scheduled_depart_ts + pd.Timedelta(hours=backlog_delay_h)

                planned_duration_min = float(route["planned_duration_min"])
                jitter = float(rng.uniform(0.90, 1.15))
                actual_duration_min = planned_duration_min * jitter

                # Congestion reaches a trip that OVERLAPS the window, not only
                # one that departs inside it (Session 3, GENERATOR_SPEC.md 5c
                # lever a). Trips run 6.4 h at the median and congestion windows
                # 2-6 h, so the old point-in-window test on depart_ts declared a
                # trip that departed at 08:00 and drove straight through a
                # 10:00-14:00 jam uncongested -- a modelling error, not a
                # calibration knob, and it held congestion to 21 of 4,797 trips.
                # The multiplier then applies PRO-RATA to the overlapped share
                # of the run, so a trip clipping the last 20 minutes of a jam is
                # not penalised like one that sat in all four hours of it.
                nominal_arrival_ts = depart_ts + pd.Timedelta(minutes=actual_duration_min)
                route_congestion_hit = congestion[
                    (congestion["affected_entity_id"] == route_id)
                    & (congestion["window_start"] <= nominal_arrival_ts)
                    & (depart_ts <= congestion["window_end"])
                ]
                congestion_dwell_mult = 1.0
                congestion_speed_drop_pct = 0.0
                congestion_overlap_frac = 0.0
                if len(route_congestion_hit):
                    congestion_dwell_mult = float(route_congestion_hit["intensity_param_2"].iloc[0])
                    congestion_speed_drop_pct = float(route_congestion_hit["intensity_param_1"].iloc[0])
                    window_start_ts = route_congestion_hit["window_start"].iloc[0]
                    window_end_ts = route_congestion_hit["window_end"].iloc[0]
                    overlap_min = (min(nominal_arrival_ts, window_end_ts)
                                   - max(depart_ts, window_start_ts)).total_seconds() / 60.0
                    congestion_overlap_frac = max(0.0, min(1.0, overlap_min / max(1e-9, actual_duration_min)))
                    actual_duration_min *= 1.0 + (congestion_dwell_mult - 1.0) * congestion_overlap_frac

                arrival_ts = depart_ts + pd.Timedelta(minutes=actual_duration_min)

                # depot backlog ALSO reaches a trip through its DESTINATION:
                # a backlogged depot cannot process inbound dock scans on
                # schedule either. The vehicle still arrives on time (pings /
                # arrival_ts are untouched -- this is a paperwork delay, not a
                # physics one), but the "delivered" scan and the business
                # actual_delivery_ts lag. Checked separately from the origin
                # check above because most depots in a hub-biased network are
                # far more often a destination than an origin (see
                # GENERATOR_SPEC.md "Measured" note, Session 2) -- an
                # origin-only check left 3 of 4 backlog episodes touching zero
                # shipments in the first local test run.
                dest_backlog_hit = backlog[
                    (backlog["affected_entity_id"] == route["destination_depot"])
                    & (backlog["window_start"] <= arrival_ts)
                    & (arrival_ts <= backlog["window_end"])
                ]
                dest_backlog_delay_h = float(dest_backlog_hit["intensity_param_1"].sum()) if len(dest_backlog_hit) else 0.0

                vehicle_pool = vehicles_by_depot.get(route["origin_depot"]) or list(all_vehicle_ids)
                vehicle_id = rng.choice(vehicle_pool)
                driver_id = rng.choice(all_driver_ids)

                trip_rows.append({
                    "trip_id": trip_id,
                    "route_id": route_id,
                    "vehicle_id": vehicle_id,
                    "driver_id": driver_id,
                    "depot_origin": route["origin_depot"],
                    "depot_destination": route["destination_depot"],
                    "depart_ts": depart_ts,
                    "arrival_ts": arrival_ts,
                    "planned_duration_min": planned_duration_min,
                    "actual_duration_min": round(actual_duration_min, 2),
                    "congestion_hit": bool(len(route_congestion_hit)),
                    "congestion_speed_drop_pct": congestion_speed_drop_pct,
                    "congestion_overlap_frac": round(congestion_overlap_frac, 4),
                    "backlog_hit": bool(len(depot_backlog_hit)) or bool(len(dest_backlog_hit)),
                    "backlog_delay_h": backlog_delay_h,
                    "dest_backlog_delay_h": dest_backlog_delay_h,
                    "n_shipments": len(batch),
                })

                for _ in batch:
                    shipment_seq += 1
                    shipment_id = f"SHP-{shipment_seq:07d}"
                    service_level = rng.choice(SERVICE_LEVELS, p=SERVICE_LEVEL_WEIGHTS)
                    buf_lo, buf_hi = SLA_BUFFER_FACTOR[service_level]
                    buffer_factor = float(rng.uniform(buf_lo, buf_hi))
                    extra_hours = SLA_EXTRA_HOURS[service_level]
                    pickup_ts = depart_ts - pd.Timedelta(minutes=float(rng.uniform(15, 90)))
                    promised_delivery_ts = (
                        scheduled_depart_ts
                        + pd.Timedelta(minutes=planned_duration_min * buffer_factor)
                        + pd.Timedelta(hours=extra_hours)
                    )

                    # actual_delivery_ts is the trip's own arrival time, plus a
                    # destination-side backlog delay if the destination depot
                    # was backlogged when the vehicle arrived (see above). Every
                    # shipment on the same trip shares one arrival, so "late" is
                    # decided by (this shipment's promise) vs (the trip's
                    # realised, possibly dock-delayed, delivery) -- no other
                    # synthetic delay is injected. Jitter and origin-side
                    # congestion/backlog effects already live inside
                    # actual_duration_min / depart_ts above.
                    actual_delivery_ts = arrival_ts + pd.Timedelta(hours=dest_backlog_delay_h)

                    weight_kg = round(float(rng.lognormal(mean=1.6, sigma=0.7)), 2)
                    parcel_count = int(rng.integers(1, 6))

                    shipment_rows.append({
                        "shipment_id": shipment_id,
                        "route_id": route_id,
                        "vehicle_id": vehicle_id,
                        "driver_id": driver_id,
                        "trip_id": trip_id,
                        "depot_origin": route["origin_depot"],
                        "depot_destination": route["destination_depot"],
                        "service_level": service_level,
                        "pickup_ts": pickup_ts,
                        "promised_delivery_ts": promised_delivery_ts,
                        "actual_delivery_ts": actual_delivery_ts,
                        "weight_kg": weight_kg,
                        "parcel_count": parcel_count,
                    })

    fact_shipment = pd.DataFrame(shipment_rows)
    fact_shipment["is_late"] = fact_shipment["actual_delivery_ts"] > fact_shipment["promised_delivery_ts"]
    dim_trip = pd.DataFrame(trip_rows)
    return fact_shipment, dim_trip
