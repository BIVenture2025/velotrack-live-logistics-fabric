"""GPS ping interpolation along route waypoints. See GENERATOR_SPEC.md section 4.

One ping every PING_INTERVAL_SECONDS (30s) for every trip's active duration.
Position is interpolated along [origin, *waypoints, destination] with jitter;
speed drops during a route_congestion episode window (intensity_param_1, the
same value shipments.py already used to inflate trip duration -- the two must
agree, which is why dim_trip carries congestion_speed_drop_pct rather than
telemetry.py re-deriving it from ground_truth independently).

Ping volume for a given trip = ceil(actual_duration_seconds / 30) -- this is
the "exact, not sketched" answer to GENERATOR_SPEC.md section 9, open
question 1: sum this across every trip dim_trip contains, not an
active-vehicle-hours guess. See manifest.py / the run report for the summed
total on a given value set.

Per-trip ping arrays are built with numpy (vectorized across pings within a
trip), looping only over trips -- a pure-Python loop over every individual
ping was the first cut of this module and was too slow at the 25k-shipment /
~1.3M-ping dev scale (measured: did not finish inside a 2-minute local test
budget). Looping per trip and vectorizing per ping is the fix; it is also the
shape Spark will want when this runs inside the Fabric notebook.
"""

from __future__ import annotations

import json

import pandas as pd
import numpy as np

from .core import rng_for, PING_INTERVAL_SECONDS


def _parse_waypoints(waypoints_json: str):
    return [tuple(p) for p in json.loads(waypoints_json)]


def build_gps_pings(dim_trip: pd.DataFrame, dim_route: pd.DataFrame, dim_depot: pd.DataFrame,
                     fact_shipment: pd.DataFrame, master_seed: int) -> pd.DataFrame:
    rng = rng_for("telemetry", master_seed)
    if len(dim_trip) == 0:
        return pd.DataFrame(columns=[
            "ping_id", "vehicle_id", "shipment_ids", "ts", "lat", "lon",
            "speed_kmh", "heading", "odometer_km", "ignition_on",
        ])

    depot_lookup = dim_depot.set_index("depot_id")[["lat", "lon"]]
    route_lookup = dim_route.set_index("route_id")
    shipments_by_trip = fact_shipment.groupby("trip_id")["shipment_id"].apply(list)

    odometer: dict[str, float] = {}  # vehicle_id -> running km total, deterministic accumulation order
    chunks: list[pd.DataFrame] = []

    for trip in dim_trip.itertuples():
        route = route_lookup.loc[trip.route_id]
        origin_ll = tuple(depot_lookup.loc[trip.depot_origin])
        dest_ll = tuple(depot_lookup.loc[trip.depot_destination])
        waypoints = _parse_waypoints(route["waypoints_json"])
        path = np.array([origin_ll] + waypoints + [dest_ll], dtype=float)  # (n_segments+1, 2)
        n_segments = len(path) - 1

        duration_s = max(trip.actual_duration_min * 60.0, PING_INTERVAL_SECONDS)
        n_pings = max(1, int(np.ceil(duration_s / PING_INTERVAL_SECONDS)))
        distance_km = float(route["distance_km"])

        base_speed = distance_km / (duration_s / 3600.0) if duration_s > 0 else 0.0
        speed_mult = (1.0 - trip.congestion_speed_drop_pct) if trip.congestion_hit else 1.0

        veh = trip.vehicle_id
        start_odo = odometer.get(veh, float(rng.uniform(2000, 60000)))  # plausible starting mileage

        shipment_ids = shipments_by_trip.get(trip.trip_id, [])
        ship_ids_str = ";".join(shipment_ids)

        k = np.arange(n_pings)
        frac = k / (n_pings - 1) if n_pings > 1 else np.zeros(n_pings)
        seg_pos = frac * n_segments
        seg_idx = np.minimum(seg_pos.astype(int), n_segments - 1)
        seg_frac = seg_pos - seg_idx

        p0 = path[seg_idx]        # (n_pings, 2)
        p1 = path[seg_idx + 1]    # (n_pings, 2)
        jitter_lat = rng.normal(0, 0.0015, size=n_pings)
        jitter_lon = rng.normal(0, 0.0015, size=n_pings)
        lat = p0[:, 0] + (p1[:, 0] - p0[:, 0]) * seg_frac + jitter_lat
        lon = p0[:, 1] + (p1[:, 1] - p0[:, 1]) * seg_frac + jitter_lon

        edge_damp = np.ones(n_pings)
        if n_pings >= 1:
            edge_damp[0] = 0.05
            edge_damp[-1] = 0.05
        speed_noise = rng.normal(1.0, 0.08, size=n_pings)
        speed_kmh = np.clip(base_speed * speed_mult * speed_noise * edge_damp, 0.0, None)

        dlat_km = (p1[:, 0] - p0[:, 0]) * 111.0
        dlon_km = (p1[:, 1] - p0[:, 1]) * 111.0 * np.cos(np.radians((p0[:, 0] + p1[:, 0]) / 2))
        heading = (np.degrees(np.arctan2(dlon_km, dlat_km)) + 360) % 360

        step_km = speed_kmh * (PING_INTERVAL_SECONDS / 3600.0)
        odo_series = start_odo + np.cumsum(step_km)
        start_odo = float(odo_series[-1]) if n_pings else start_odo

        ts = trip.depart_ts + pd.to_timedelta(k * PING_INTERVAL_SECONDS, unit="s")

        chunk = pd.DataFrame({
            "vehicle_id": veh,
            "shipment_ids": ship_ids_str,
            "ts": ts,
            "lat": lat.round(6),
            "lon": lon.round(6),
            "speed_kmh": speed_kmh.round(1),
            "heading": heading.round(1),
            "odometer_km": odo_series.round(1),
            "ignition_on": speed_kmh > 0.5,
        })
        chunks.append(chunk)
        odometer[veh] = start_odo

    pings = pd.concat(chunks, ignore_index=True)
    pings = pings.sort_values(["ts", "vehicle_id"]).reset_index(drop=True)
    pings["ping_id"] = [f"PNG-{i+1:09x}" for i in range(len(pings))]
    pings["ts"] = pd.to_datetime(pings["ts"]).astype("datetime64[us]")
    return pings[[
        "ping_id", "vehicle_id", "shipment_ids", "ts", "lat", "lon",
        "speed_kmh", "heading", "odometer_km", "ignition_on",
    ]]
