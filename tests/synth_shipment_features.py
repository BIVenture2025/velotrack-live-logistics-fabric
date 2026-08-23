"""Synthetic stand-in for gold.shipment_features, shaped to match the columns
and known aggregate facts recorded in HANDOVER.md / GENERATOR_SPEC.md / the
MLV SQL comments (late_rate ~0.096, has_degenerate_promise ~0.96% of rows,
n_scans/max_arrival_lag_s aggregated over the FULL shipment lifecycle).

This does NOT reproduce the real generator's episode/congestion mechanics --
that lives in generator/shipments.py and generator/episodes.py and only runs
on the tenant. It exists to exercise the SCORING NOTEBOOK'S ALGORITHM (cohort
split, leakage control, feature selection, grading) against data with the
right shape and the right suspected defect, before that algorithm meets the
tenant. Per project memory: "a fake for the ONE interface a cell touches is
cheap."
"""
import numpy as np
import pandas as pd

RNG = np.random.default_rng(20260820)  # project seed, not tuned to any result


def make_shipment_features(n=25_000):
    promised_transit_h = RNG.uniform(4, 72, n)
    # 0.96% degenerate promise: promised at/before pickup (structurally always late)
    has_degenerate_promise = RNG.random(n) < 0.0096
    promised_transit_h = np.where(has_degenerate_promise, RNG.uniform(-4, 0, n), promised_transit_h)

    distance_km = RNG.uniform(5, 800, n)
    road_class = RNG.choice(["highway", "arterial", "local"], n, p=[0.5, 0.35, 0.15])
    origin_is_hub = RNG.random(n) < 0.3
    weight_kg = RNG.uniform(0.5, 40, n)
    parcel_count = RNG.integers(1, 12, n)
    vehicle_type = RNG.choice(["van", "truck", "bike"], n, p=[0.6, 0.3, 0.1])
    driver_tenure_days = RNG.integers(10, 2000, n)
    pickup_hour = RNG.integers(0, 24, n)
    pickup_dow = RNG.integers(1, 8, n)
    is_weekend = np.isin(pickup_dow, [1, 7])
    service_level = RNG.choice(["next_day", "two_day", "economy"], n, p=[0.3, 0.4, 0.3])

    # Genuine, MILD pickup-time signal: tighter promise vs distance, local roads,
    # non-hub origin, and weekend pickups nudge risk up. Deliberately not a hard rule.
    risk_logit = (
        -2.2
        + 0.9 * (distance_km / (promised_transit_h.clip(min=0.1) * 40) - 1).clip(-2, 3)
        + 0.5 * (road_class == "local")
        - 0.4 * origin_is_hub
        + 0.3 * is_weekend
        + 0.15 * (service_level == "economy")
        + RNG.normal(0, 1.1, n)  # noise dominates -- signal is real but weak
    )
    p_late_background = 1 / (1 + np.exp(-risk_logit))
    # calibrate background (non-degenerate) rate toward ~0.087, matching the
    # frozen figure after degenerate-promise rows are pulled out (HANDOVER).
    p_late_background = p_late_background * (0.087 / p_late_background[~has_degenerate_promise].mean())
    is_late_background = RNG.random(n) < p_late_background
    is_late = np.where(has_degenerate_promise, True, is_late_background)

    # n_scans / max_arrival_lag_s: aggregated over the FULL shipment lifecycle
    # (silver.shipment_status), not knowable at pickup. Model them as MECHANICALLY
    # inflated for late shipments (more handling events, more time for ingest lag
    # to accumulate) -- this is the leakage hypothesis under test.
    n_scans = RNG.poisson(4, n) + np.where(is_late, RNG.poisson(3, n), 0)
    max_arrival_lag_s = RNG.exponential(30, n) + np.where(is_late, RNG.exponential(400, n), 0)

    planned_duration_min = (distance_km / RNG.uniform(25, 55, n)) * 60
    n_waypoints = RNG.integers(0, 6, n)
    planned_avg_speed_kmh = np.round(distance_km / (planned_duration_min / 60.0), 1)
    is_public_holiday = RNG.random(n) < 0.03
    origin_capacity_parcels_per_day = RNG.integers(200, 5000, n)
    vehicle_capacity_parcels = RNG.integers(20, 400, n)
    vehicle_model_year = RNG.integers(2016, 2027, n)

    return pd.DataFrame({
        "shipment_id": [f"SHP{i:06d}" for i in range(n)],
        "route_id": RNG.integers(1, 16, n),
        "vehicle_id": RNG.integers(1, 121, n),
        "driver_id": RNG.integers(1, 200, n),
        "depot_origin": RNG.integers(1, 9, n),
        "depot_destination": RNG.integers(1, 9, n),
        "service_level": service_level,
        "weight_kg": weight_kg,
        "parcel_count": parcel_count,
        "promised_transit_h": promised_transit_h,
        "has_degenerate_promise": has_degenerate_promise,
        "pickup_date": pd.Timestamp("2026-08-01") + pd.to_timedelta(RNG.integers(0, 30, n), unit="D"),
        "pickup_hour": pickup_hour,
        "pickup_dow": pickup_dow,
        "is_weekend": is_weekend,
        "is_public_holiday": is_public_holiday,
        "distance_km": distance_km,
        "planned_duration_min": planned_duration_min,
        "road_class": road_class,
        "n_waypoints": n_waypoints,
        "planned_avg_speed_kmh": planned_avg_speed_kmh,
        "origin_is_hub": origin_is_hub,
        "origin_capacity_parcels_per_day": origin_capacity_parcels_per_day,
        "vehicle_type": vehicle_type,
        "vehicle_capacity_parcels": vehicle_capacity_parcels,
        "vehicle_model_year": vehicle_model_year,
        "driver_tenure_days": driver_tenure_days,
        "n_scans": n_scans,
        "max_arrival_lag_s": max_arrival_lag_s,
        "is_late": is_late,
    })


def make_shipment_features_with_scan_gap(n=25_000, tail_days=2):
    """Same frame as make_shipment_features(), plus the real-tenant defect
    confirmed in Session 8: `n_scans` is NaN for every gradeable shipment
    picked up on the most recent `tail_days` of the window -- a live-replay
    lag (scan events for the newest pickups have not yet landed in
    `silver.scan_events_clean`), not random dirty data.

    Confirmed live on the tenant 2026-08-23 via DAX against
    `SM_VeloTrack_DirectLake`.shipment_features: 1,996 of 24,761 gradeable
    rows (8.06%) had NaN `n_scans`, 100% of them on the two most recent
    pickup_dates (998 + 998), late_rate within that subset (2.81%) LOWER
    than the overall gradeable late_rate (8.73%) -- ruling out a
    lateness-correlated cause. `max_arrival_lag_s` was NOT NaN on the tenant
    (silver.shipment_status COALESCEs it to 0; `n_scans` is not COALESCEd --
    an inconsistency in the MLV itself, `P26_MLV_LAYER.sql` lines 203/208).
    This fixture reproduces that shape, not a random NaN scatter, so it
    exercises the real failure mode instead of an easier one.
    """
    df = make_shipment_features(n=n)
    gradeable = ~df["has_degenerate_promise"]
    cutoff = df.loc[gradeable, "pickup_date"].sort_values().unique()[-tail_days:]
    tail_mask = gradeable & df["pickup_date"].isin(cutoff)
    df = df.copy()
    df.loc[tail_mask, "n_scans"] = np.nan
    return df, int(tail_mask.sum())


if __name__ == "__main__":
    df = make_shipment_features()
    print(df.shape)
    print("late_rate overall:", df["is_late"].mean().round(4))
    print("late_rate excl. degenerate promise:",
          df.loc[~df["has_degenerate_promise"], "is_late"].mean().round(4))
    print("degenerate_promise share:", df["has_degenerate_promise"].mean().round(4))

    gap_df, n_gap = make_shipment_features_with_scan_gap()
    print(f"scan-gap fixture: {n_gap} rows with NaN n_scans "
          f"({n_gap / gap_df.loc[~gap_df['has_degenerate_promise']].shape[0]:.2%} of gradeable)")
