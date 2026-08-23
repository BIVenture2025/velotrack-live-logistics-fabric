"""Depots, routes, vehicles, drivers. See GENERATOR_SPEC.md section 2.

Fictional network -- no real city coordinates. Depot coordinates are placed on
a synthetic local grid (kilometres from an arbitrary origin, then converted to
a plausible-looking lat/lon offset) so distances and routing math stay simple
and nothing here could be mistaken for a real operator's estate.
"""

from __future__ import annotations

import json

import pandas as pd
import numpy as np

from .core import rng_for

VEHICLE_TYPES = ["van", "rigid", "artic"]
VEHICLE_TYPE_WEIGHTS = [0.65, 0.25, 0.10]
VEHICLE_CAPACITY_PARCELS = {"van": 80, "rigid": 220, "artic": 500}

ROAD_CLASSES = ["urban", "mixed", "highway"]
# (weight, mean speed km/h) -- used to derive planned_duration_min from distance
ROAD_CLASS_PROFILE = {"urban": (0.35, 32.0), "mixed": (0.45, 52.0), "highway": (0.20, 78.0)}

# Base city names -- entirely fictional, chosen for plausibility only.
DEPOT_CITY_NAMES = [
    "Northgate", "Rivermede", "Fenchurst", "Oakleigh", "Portvale",
    "Millbrook", "Ashford Cross", "Kellwick",
]


def build_dim_depot(n_depots: int, master_seed: int) -> pd.DataFrame:
    rng = rng_for("estate:depot", master_seed)
    names = DEPOT_CITY_NAMES[:n_depots]
    while len(names) < n_depots:
        names.append(f"Depot-{len(names)+1}")
    # place depots on a synthetic +/-150km grid around an arbitrary origin
    origin_lat, origin_lon = 3.1390, 101.6869  # arbitrary synthetic anchor, fictional network
    dx = rng.uniform(-150, 150, size=n_depots)
    dy = rng.uniform(-150, 150, size=n_depots)
    lat = origin_lat + dy / 111.0
    lon = origin_lon + dx / (111.0 * np.cos(np.radians(origin_lat)))
    # first two depots (by construction) are the hubs -- higher throughput
    is_hub = np.zeros(n_depots, dtype=bool)
    is_hub[:2] = True
    capacity = np.where(is_hub, rng.integers(4000, 6500, size=n_depots),
                         rng.integers(800, 2200, size=n_depots))
    open_hour = rng.choice([5, 6, 7], size=n_depots)
    close_hour = rng.choice([20, 21, 22, 23], size=n_depots)
    dim_depot = pd.DataFrame({
        "depot_id": [f"DEP-{i+1:02d}" for i in range(n_depots)],
        "depot_name": names,
        "city": names,
        "is_hub": is_hub,
        "lat": lat.round(5),
        "lon": lon.round(5),
        "capacity_parcels_per_day": capacity.astype(int),
        "open_hour": open_hour.astype(int),
        "close_hour": close_hour.astype(int),
    })
    return dim_depot


def _waypoints(rng: np.random.Generator, o_lat, o_lon, d_lat, d_lon, n_wp: int):
    """n_wp intermediate points, linearly interpolated between origin and
    destination with lateral jitter, so a route is a plausible bent polyline
    rather than a straight line."""
    ts = np.linspace(0.0, 1.0, n_wp + 2)[1:-1]
    lat = o_lat + (d_lat - o_lat) * ts
    lon = o_lon + (d_lon - o_lon) * ts
    jitter_lat = rng.uniform(-0.05, 0.05, size=n_wp)
    jitter_lon = rng.uniform(-0.05, 0.05, size=n_wp)
    lat_r = (lat + jitter_lat).round(5)
    lon_r = (lon + jitter_lon).round(5)
    return [(float(a), float(b)) for a, b in zip(lat_r, lon_r)]


def build_dim_route(dim_depot: pd.DataFrame, n_routes: int, master_seed: int) -> pd.DataFrame:
    rng = rng_for("estate:route", master_seed)
    depot_ids = dim_depot["depot_id"].to_numpy()
    depot_lookup = dim_depot.set_index("depot_id")[["lat", "lon"]]
    hub_ids = dim_depot.loc[dim_depot["is_hub"], "depot_id"].to_numpy()

    rows = []
    for i in range(n_routes):
        # bias toward at least one hub endpoint, like a real hub-and-spoke network
        if rng.random() < 0.7 and len(hub_ids) > 0:
            origin = rng.choice(hub_ids)
            others = depot_ids[depot_ids != origin]
            dest = rng.choice(others)
        else:
            origin, dest = rng.choice(depot_ids, size=2, replace=False)
        o = depot_lookup.loc[origin]
        d = depot_lookup.loc[dest]
        # haversine-ish flat-earth approx is fine at this scale (<=~300km)
        dlat_km = (d["lat"] - o["lat"]) * 111.0
        dlon_km = (d["lon"] - o["lon"]) * 111.0 * np.cos(np.radians(o["lat"]))
        straight_km = float(np.hypot(dlat_km, dlon_km))
        # actual road distance > straight-line; routes rarely go dead-straight
        distance_km = round(straight_km * rng.uniform(1.15, 1.45) + rng.uniform(5, 20), 1)
        road_class = rng.choice(ROAD_CLASSES, p=[w for w, _ in ROAD_CLASS_PROFILE.values()])
        speed = ROAD_CLASS_PROFILE[road_class][1]
        n_wp = int(rng.integers(4, 10))  # 4-9 inclusive
        waypoints = _waypoints(rng, o["lat"], o["lon"], d["lat"], d["lon"], n_wp)
        # planned duration: distance/speed, plus ~12% overhead for waypoint stops/turns
        planned_duration_min = round((distance_km / speed) * 60 * 1.12, 1)
        rows.append({
            "route_id": f"RTE-{i+1:03d}",
            "origin_depot": origin,
            "destination_depot": dest,
            "distance_km": distance_km,
            "planned_duration_min": planned_duration_min,
            "road_class": road_class,
            "n_waypoints": n_wp,
            "waypoints_json": json.dumps(waypoints),  # [[lat,lon], ...] origin->dest order
        })
    return pd.DataFrame(rows)


def build_dim_vehicle(dim_depot: pd.DataFrame, n_vehicles: int, master_seed: int) -> pd.DataFrame:
    rng = rng_for("estate:vehicle", master_seed)
    depot_ids = dim_depot["depot_id"].to_numpy()
    v_type = rng.choice(VEHICLE_TYPES, size=n_vehicles, p=VEHICLE_TYPE_WEIGHTS)
    home_depot = rng.choice(depot_ids, size=n_vehicles)
    model_year = rng.integers(2018, 2027, size=n_vehicles)
    capacity = np.array([VEHICLE_CAPACITY_PARCELS[t] for t in v_type])
    dim_vehicle = pd.DataFrame({
        "vehicle_id": [f"VEH-{i+1:04d}" for i in range(n_vehicles)],
        "vehicle_type": v_type,
        "home_depot": home_depot,
        "capacity_parcels": capacity,
        "model_year": model_year.astype(int),
    })
    return dim_vehicle


def build_dim_driver(dim_vehicle: pd.DataFrame, master_seed: int, sim_now, n_drivers: int | None = None) -> pd.DataFrame:
    """~1.17 drivers per vehicle (derived count, per GENERATOR_SPEC.md section 2).
    Tenure exists so grading can cohort by driver maturity."""
    rng = rng_for("estate:driver", master_seed)
    if n_drivers is None:
        n_drivers = max(1, round(len(dim_vehicle) * 1.1667))
    home_depot = rng.choice(dim_vehicle["home_depot"].to_numpy(), size=n_drivers)
    tenure_days = rng.integers(5, 3650, size=n_drivers)
    dim_driver = pd.DataFrame({
        "driver_id": [f"DRV-{i+1:04d}" for i in range(n_drivers)],
        "home_depot": home_depot,
        "tenure_days": tenure_days.astype(int),
    })
    return dim_driver


def build_dim_estate(n_depots: int, n_routes: int, n_vehicles: int, master_seed: int, sim_now):
    dim_depot = build_dim_depot(n_depots, master_seed)
    dim_route = build_dim_route(dim_depot, n_routes, master_seed)
    dim_vehicle = build_dim_vehicle(dim_depot, n_vehicles, master_seed)
    dim_driver = build_dim_driver(dim_vehicle, master_seed, sim_now)
    return dim_depot, dim_route, dim_vehicle, dim_driver
