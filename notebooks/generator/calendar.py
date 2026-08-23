"""Window, weekday/weekend/holiday profile, per-depot opening hours.
See GENERATOR_SPEC.md section 2 (Calendar) and section 3.
"""

from __future__ import annotations

import pandas as pd


def build_dim_calendar(window_days: int, sim_now) -> pd.DataFrame:
    """One row per day in [sim_now - window_days, sim_now). A single fixed
    public holiday lands on the middle day of the window, deterministic (no
    RNG needed -- it is a calendar fact, not a random draw)."""
    window_start = sim_now - pd.Timedelta(days=window_days)
    dates = pd.date_range(window_start, periods=window_days, freq="D")
    holiday_idx = window_days // 2
    rows = []
    for i, d in enumerate(dates):
        rows.append({
            "date": d.date(),
            "day_of_week": int(d.weekday()),  # 0=Mon .. 6=Sun
            "day_name": d.strftime("%a"),
            "is_weekend": bool(d.weekday() >= 5),
            "is_public_holiday": bool(i == holiday_idx),
        })
    return pd.DataFrame(rows)


def day_volume_weight(is_weekend: bool, is_holiday: bool) -> float:
    """Weekend volume is ~45% of a weekday's; the one public holiday is
    treated as a weekend-shaped day (skeleton ops, not zero)."""
    if is_holiday:
        return 0.45
    return 0.45 if is_weekend else 1.0
