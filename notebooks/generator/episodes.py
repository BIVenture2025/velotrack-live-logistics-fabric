"""Injected truth -- route congestion windows + depot backlog days.
See GENERATOR_SPEC.md section 5. Generated BEFORE shipments/telemetry so both
can bias their output inside each window and the episode is actually
detectable, not just labelled. The model never reads this table -- grading
only (section 5, "the grading contract").
"""

from __future__ import annotations

import pandas as pd
import numpy as np

from .core import rng_for

N_CONGESTION_MIN, N_CONGESTION_MAX = 6, 10
N_BACKLOG_MIN, N_BACKLOG_MAX = 4, 6
MIN_CONGESTION_ROUTES = 5
MIN_BACKLOG_DEPOTS = 3

# SESSION 3 (GENERATOR_SPEC.md 5c, lever a). One episode affects a SET of
# entities, not one: a congested corridor slows every route over it, and a
# depot backlog day spills into the depot it feeds. Each affected entity gets
# its own truth ROW; the rows share one `episode_id`, so section 5a/5b's
# "~6-10 congestion / ~4-6 backlog episodes" still counts distinct episode_ids
# -- the row count is now larger than the episode count and _truth_episodes
# must be read accordingly. Measured reason: with one entity per episode the
# 11 windows intersect 3.0% of trips over a 30-day window, which caps
# episode-attributed lateness far below section 5's 65-75% contract no matter
# how hard the episodes hit (see 5c).
CONGESTION_ENTITIES_MIN, CONGESTION_ENTITIES_MAX = 2, 4
BACKLOG_ENTITIES_MIN, BACKLOG_ENTITIES_MAX = 2, 4

# Section 5a/5b state their episode counts "across the window", and the window
# they describe is the 30-day dev one. Those counts are therefore a DENSITY,
# not an absolute: left unscaled, `smoke` (window_days=3) got the full 30-day
# episode budget compressed into a tenth of the time and a tenth of the
# vehicles. Measured Session 3, before this scaling existed: smoke came out at
# late_rate 0.432 with 98.6% episode-attributed -- 58 of its 111 trips inside a
# backlog window -- against dev's 0.096 / 72.5% from the identical parameters.
# The old generator hid this only because its episodes barely caused lateness
# at all; making them bite exposed it.
# Scaling is exactly 1.0 at window_days=30, so dev output is unchanged.
WINDOW_REFERENCE_DAYS = 30

# Episode intensity -- the one lever section 3 licenses. Raised in Session 3
# from (1.3, 2.2) / (1.0, 4.0): a backlog DAY means missing the outbound
# cutover, which is a next-cutover consequence measured in shift-lengths, not
# a 1-4 hour nudge. Section 3's threshold (actual > promised) is untouched.
DWELL_MULTIPLIER_RANGE = (1.6, 3.0)
BACKLOG_DELAY_HOURS_RANGE = (4.0, 14.0)


def _scale_to_window(count: int, window_days: int) -> int:
    """Hold episodes-per-day constant against the 30-day reference window.
    Never returns 0: a value set with no injected truth at all would make the
    rebuild-from-empty test pass while testing nothing the project is about."""
    return max(1, int(round(count * window_days / WINDOW_REFERENCE_DAYS)))


def _episode_id(rng: np.random.Generator, prefix: str) -> str:
    return f"{prefix}-" + "".join(f"{rng.integers(0, 16):x}" for _ in range(10))


def _corridor(rng: np.random.Generator, all_ids: np.ndarray, seed_id,
               n_min: int, n_max: int) -> np.ndarray:
    """The entity set one episode affects: the seed entity plus 1-3 neighbours
    drawn without replacement. Returns at least the seed entity, so an episode
    can never affect nothing.

    The fan-out is NOT scaled to the window, though the episode COUNT is. The
    invariant worth holding across value sets is the share of trips an episode
    reaches, and that was measured both ways at smoke (Session 3): scaling the
    count alone lands smoke at 20.7% of trips touched against dev's 13.0%;
    scaling the fan-out as well drops it to 2.7%. Count-only is the closer of
    the two, and it is also the one the spec supports -- 5a/5b state episode
    counts "across the window", while the fan-out is a property of the road
    network, which does not shrink between value sets."""
    n = int(rng.integers(n_min, n_max + 1))
    n = max(1, min(n, len(all_ids)))
    others = np.array([e for e in all_ids if e != seed_id], dtype=object)
    extra = (rng.choice(others, size=min(n - 1, len(others)), replace=False)
             if n > 1 and len(others) else np.array([], dtype=object))
    return np.concatenate([np.array([seed_id], dtype=object), np.asarray(extra, dtype=object)])


def inject_episodes(dim_route: pd.DataFrame, dim_depot: pd.DataFrame, window_days: int,
                     sim_now, master_seed: int) -> pd.DataFrame:
    rng = rng_for("episodes", master_seed)
    window_start = pd.Timestamp(sim_now) - pd.Timedelta(days=window_days)
    route_ids = dim_route["route_id"].to_numpy()
    depot_ids = dim_depot["depot_id"].to_numpy()

    rows = []

    # -- 5a. route congestion windows --------------------------------------
    n_congestion = _scale_to_window(int(rng.integers(N_CONGESTION_MIN, N_CONGESTION_MAX + 1)), window_days)
    min_routes = _scale_to_window(MIN_CONGESTION_ROUTES, window_days)
    n_congestion = max(n_congestion, min(min_routes, len(route_ids)))
    # guarantee >= min_routes distinct routes: sample without replacement for
    # the first min_routes, then allow repeats
    n_forced = min(min_routes, len(route_ids))
    forced_routes = rng.choice(route_ids, size=n_forced, replace=False)
    extra_routes = rng.choice(route_ids, size=max(0, n_congestion - n_forced), replace=True)
    chosen_routes = np.concatenate([forced_routes, extra_routes])
    for route_id in chosen_routes:
        day_offset = int(rng.integers(0, window_days))
        hour_offset = float(rng.uniform(5, 21))  # start during plausible operating hours
        start = window_start + pd.Timedelta(days=day_offset, hours=hour_offset)
        duration_h = float(rng.uniform(2, 6))
        end = start + pd.Timedelta(hours=duration_h)
        speed_drop_pct = float(rng.uniform(0.50, 0.70))  # speed falls to (1-drop) of normal
        dwell_multiplier = float(rng.uniform(*DWELL_MULTIPLIER_RANGE))
        episode_id = _episode_id(rng, "EPC")
        for entity_id in _corridor(rng, route_ids, route_id,
                                    CONGESTION_ENTITIES_MIN, CONGESTION_ENTITIES_MAX):
            rows.append({
                "episode_id": episode_id,
                "episode_type": "route_congestion",
                "affected_entity_type": "route",
                "affected_entity_id": entity_id,
                "window_start": start,
                "window_end": end,
                "intensity_param_1": speed_drop_pct,
                "intensity_param_2": dwell_multiplier,
            })

    # -- 5b. depot backlog days ---------------------------------------------
    n_backlog = _scale_to_window(int(rng.integers(N_BACKLOG_MIN, N_BACKLOG_MAX + 1)), window_days)
    n_forced_d = min(_scale_to_window(MIN_BACKLOG_DEPOTS, window_days), len(depot_ids))
    forced_depots = rng.choice(depot_ids, size=n_forced_d, replace=False)
    extra_depots = rng.choice(depot_ids, size=max(0, n_backlog - n_forced_d), replace=True)
    chosen_depots = np.concatenate([forced_depots, extra_depots])
    for depot_id in chosen_depots:
        day_offset = int(rng.integers(0, window_days))
        day_start = window_start + pd.Timedelta(days=day_offset)
        start = day_start + pd.Timedelta(hours=6)
        end = day_start + pd.Timedelta(hours=23)
        backlog_delay_hours = float(rng.uniform(*BACKLOG_DELAY_HOURS_RANGE))
        throughput_drop_pct = float(rng.uniform(0.30, 0.55))
        episode_id = _episode_id(rng, "EPB")
        for entity_id in _corridor(rng, depot_ids, depot_id,
                                    BACKLOG_ENTITIES_MIN, BACKLOG_ENTITIES_MAX):
            rows.append({
                "episode_id": episode_id,
                "episode_type": "depot_backlog",
                "affected_entity_type": "depot",
                "affected_entity_id": entity_id,
                "window_start": start,
                "window_end": end,
                "intensity_param_1": backlog_delay_hours,
                "intensity_param_2": throughput_drop_pct,
            })

    truth = pd.DataFrame(rows)
    truth["window_start"] = pd.to_datetime(truth["window_start"]).dt.floor("us")
    truth["window_end"] = pd.to_datetime(truth["window_end"]).dt.floor("us")
    return truth.reset_index(drop=True)
