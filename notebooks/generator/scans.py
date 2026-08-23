"""The scan-event lifecycle. See GENERATOR_SPEC.md section 3 and shipments.py's
documented simplification (no transit-hub leg -- four mandatory events only).

Four scan_type values per shipment: pickup, depot_in (origin), depot_out
(origin), delivered. depot_out(origin) always equals the trip's depart_ts
(every shipment in a trip leaves at the same instant -- it is one vehicle
run); delivered always equals the shipment's own actual_delivery_ts (per-
shipment, because dq_faults.py's dirty-data layer needs genuine per-row
noise, not four shipments sharing one literal timestamp downstream).
"""

from __future__ import annotations

import pandas as pd
import numpy as np

from .core import rng_for

SCAN_TYPES = ["pickup", "depot_in", "depot_out", "delivered"]


def build_scan_events(fact_shipment: pd.DataFrame, dim_trip: pd.DataFrame, master_seed: int) -> pd.DataFrame:
    rng = rng_for("scans", master_seed)
    trip_lookup = dim_trip.set_index("trip_id")

    n = len(fact_shipment)
    if n == 0:
        return pd.DataFrame(columns=[
            "event_id", "shipment_id", "scan_type", "scan_ts", "depot_id", "vehicle_id",
        ])

    depart_ts = fact_shipment["trip_id"].map(trip_lookup["depart_ts"])
    # depot_in(origin) lands between pickup and depart, closer to depart
    depot_in_offset_min = rng.uniform(5, 25, size=n)
    depot_in_ts = fact_shipment["pickup_ts"] + pd.to_timedelta(
        np.minimum(
            depot_in_offset_min,
            (depart_ts - fact_shipment["pickup_ts"]).dt.total_seconds() / 60 - 1,
        ).clip(lower=0.5),
        unit="m",
    )

    rows = []
    for stype in SCAN_TYPES:
        if stype == "pickup":
            ts = fact_shipment["pickup_ts"]
            depot_id = fact_shipment["depot_origin"]
        elif stype == "depot_in":
            ts = depot_in_ts
            depot_id = fact_shipment["depot_origin"]
        elif stype == "depot_out":
            ts = depart_ts
            depot_id = fact_shipment["depot_origin"]
        else:  # delivered
            ts = fact_shipment["actual_delivery_ts"]
            depot_id = fact_shipment["depot_destination"]

        chunk = pd.DataFrame({
            "shipment_id": fact_shipment["shipment_id"].to_numpy(),
            "scan_type": stype,
            "scan_ts": pd.to_datetime(ts).to_numpy(),
            "depot_id": depot_id.to_numpy(),
            "vehicle_id": fact_shipment["vehicle_id"].to_numpy(),
        })
        rows.append(chunk)

    scans = pd.concat(rows, ignore_index=True)
    scans = scans.sort_values(["scan_ts", "shipment_id"]).reset_index(drop=True)
    scans["event_id"] = [f"SCN-{i+1:08x}" for i in range(len(scans))]
    scans["scan_ts"] = pd.to_datetime(scans["scan_ts"]).astype("datetime64[us]")
    return scans[["event_id", "shipment_id", "scan_type", "scan_ts", "depot_id", "vehicle_id"]]
