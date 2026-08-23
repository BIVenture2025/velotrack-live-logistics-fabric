"""The five dirty-data faults. See GENERATOR_SPEC.md section 6.

Applied to already-generated scan_events / gps_pings. Every function returns
the mutated frame plus its own count -- a rule reporting zero faults injected
on a non-empty frame is a bug in this file, not a clean run (the fault rates
below are generated from the seed and therefore exactly known; that known
count is what the Silver MLV layer's dedupe/DQ counters get checked against).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .core import rng_for


def duplicate_scans(scans: pd.DataFrame, rng: np.random.Generator, frac: float = 0.02) -> tuple[pd.DataFrame, int]:
    """~2% of scans emitted 2-3x, identical natural key
    (shipment_id, scan_type, scan_ts), different event_id, arriving seconds to
    minutes apart (arrival modelled as ingest_ts here; scan_ts -- the business
    event time -- stays identical across the duplicate copies on purpose)."""
    n = max(1, int(round(len(scans) * frac)))
    idx = rng.choice(len(scans), size=n, replace=False)
    extra_copies = rng.integers(1, 3, size=n)  # 1 or 2 extra copies -> 2x or 3x total

    dup_pos: list[int] = []
    dup_suffix: list[int] = []
    for pos, copies in zip(idx, extra_copies):
        for c in range(int(copies)):
            # Drawn and deliberately unused. DO NOT REMOVE: `rng` is shared with
            # every later fault rule in apply_all_dq_faults(), so dropping this
            # draw shifts the whole downstream stream and the fixed-seed
            # "byte-identical rebuild" guarantee (GENERATOR_SPEC.md section 1)
            # breaks -- every published fault count would silently change.
            _delay_s_unused = float(rng.uniform(1, 300))
            dup_pos.append(int(pos))
            dup_suffix.append(c + 1)

    if not dup_pos:
        return scans.copy(), 0

    # Positional take, NOT pd.DataFrame([row_series, ...]).
    #
    # MEASURED BUG, Session 2 (this crashed Cell 4 on the tenant at dev scale):
    # the list-of-Series constructor RE-INFERS dtypes, and returns scan_ts as
    # datetime64[ns] even though `scans` holds datetime64[us] (scans.py casts
    # it). pandas 2.1.x -- which is what Fabric's Spark runtime ships -- then
    # concatenates the two mismatched datetime blocks along the WRONG axis and
    # raises "all the input array dimensions except for the concatenation axis
    # must match exactly, but along dimension 1, the array at index 0 has size
    # 100000 and the array at index 1 has size 3009". Reproduced on 2.1.4;
    # 1.5.3 (everything is ns there), 2.0.3, 2.2.3 and 3.0.2 all pass, which is
    # why this survived local testing and only failed on Fabric.
    #
    # Taking a positional slice keeps every dtype -- including the [us] unit --
    # identical to `scans`, so the concat is a same-dtype block append on every
    # pandas version. It is also markedly faster: one vectorised take instead
    # of building ~3,000 individual object-dtype Series.
    dup_df = scans.iloc[dup_pos].copy().reset_index(drop=True)
    dup_df["event_id"] = [
        f"{eid}-D{sfx}" for eid, sfx in zip(dup_df["event_id"].to_numpy(), dup_suffix)
    ]
    out = pd.concat([scans, dup_df], ignore_index=True)
    return out, len(dup_df)


def out_of_order_pings(pings: pd.DataFrame, rng: np.random.Generator, frac: float = 0.03) -> tuple[pd.DataFrame, int]:
    """~3% of pings carry an ingest_ts 30s-5min AFTER a later-timestamped
    ping's ingest_ts -- arrival (ingest_ts) genuinely disagrees with event
    time (ts). The Silver layer must order by ts, never by arrival."""
    df = pings.copy()
    df["ingest_ts"] = df["ts"]
    n = max(1, int(round(len(df) * frac)))
    idx = rng.choice(len(df), size=n, replace=False)
    delay_s = rng.uniform(30, 300, size=n)
    new_vals = (pd.to_datetime(df.iloc[idx]["ts"]) + pd.to_timedelta(delay_s, unit="s")).astype("datetime64[us]")
    df.loc[df.index[idx], "ingest_ts"] = new_vals
    return df, n


def late_arriving_scans(scans: pd.DataFrame, rng: np.random.Generator, frac: float = 0.005) -> tuple[pd.DataFrame, int]:
    """~0.5% arrive up to 2h late (ingest_ts far after scan_ts). Must not read
    as a false 'stuck at depot' state -- the fault is in arrival, not in the
    business event, which is why scan_ts (the business timestamp) is left
    untouched and only ingest_ts moves."""
    df = scans.copy()
    if "ingest_ts" not in df.columns:
        df["ingest_ts"] = df["scan_ts"]
    n = max(1, int(round(len(df) * frac)))
    idx = rng.choice(len(df), size=n, replace=False)
    delay_min = rng.uniform(5, 120, size=n)
    new_vals = (pd.to_datetime(df.iloc[idx]["scan_ts"]) + pd.to_timedelta(delay_min, unit="m")).astype("datetime64[us]")
    df.loc[df.index[idx], "ingest_ts"] = new_vals
    return df, n


def null_island(pings: pd.DataFrame, rng: np.random.Generator, frac: float = 0.001) -> tuple[pd.DataFrame, int]:
    """~0.1% of pings land at (0, 0) -- filtered by a DQ constraint, counted
    not silently dropped (the count returned here is what that constraint's
    published drop-count must match)."""
    df = pings.copy()
    n = max(1, int(round(len(df) * frac)))
    idx = rng.choice(len(df), size=n, replace=False)
    df.loc[df.index[idx], "lat"] = 0.0
    df.loc[df.index[idx], "lon"] = 0.0
    return df, n


def impossible_speed(pings: pd.DataFrame, rng: np.random.Generator, frac: float = 0.0005) -> tuple[pd.DataFrame, int]:
    """~0.05% report speed_kmh > 200 -- a DQ constraint with ON MISMATCH DROP,
    drop count published."""
    df = pings.copy()
    n = max(1, int(round(len(df) * frac)))
    idx = rng.choice(len(df), size=n, replace=False)
    df.loc[df.index[idx], "speed_kmh"] = rng.uniform(201, 260, size=n).round(1)
    return df, n


def apply_all_dq_faults(scans: pd.DataFrame, pings: pd.DataFrame, master_seed: int):
    """Orchestrates all five rules. Returns (scans_dirty, pings_dirty, fault_log)
    where fault_log is the per-rule count register that lands in `_manifest`."""
    rng = rng_for("dq_faults", master_seed)

    scans2, n_dup = duplicate_scans(scans, rng, frac=0.02)
    scans3, n_late = late_arriving_scans(scans2, rng, frac=0.005)

    pings2, n_oo = out_of_order_pings(pings, rng, frac=0.03)
    pings3, n_null = null_island(pings2, rng, frac=0.001)
    pings4, n_speed = impossible_speed(pings3, rng, frac=0.0005)

    fault_log = {
        "duplicate_scan_events": n_dup,
        "late_arriving_scans": n_late,
        "out_of_order_gps_pings": n_oo,
        "null_island_pings": n_null,
        "impossible_speed_pings": n_speed,
    }
    return scans3, pings4, fault_log
