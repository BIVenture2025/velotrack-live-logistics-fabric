"""Old vs new duplicate_scans: values, row order, AND rng state must match.

The rng object is shared with every later fault rule, so if the new code
consumes a different number of draws, all downstream fault counts shift and the
fixed-seed guarantee in GENERATOR_SPEC.md section 1 is broken. Run under a
pandas where the OLD code still works (2.0.3), so both can be compared.
"""
import sys
import numpy as np
import pandas as pd

sys.path.insert(0, ".")
from generator.core import rng_for, SIM_NOW
from generator.estate import build_dim_estate
from generator.calendar import build_dim_calendar
from generator.episodes import inject_episodes
from generator.shipments import build_shipments_and_trips
from generator.scans import build_scan_events
from generator.dq_faults import duplicate_scans as new_duplicate_scans

print("pandas", pd.__version__, "numpy", np.__version__)


def old_duplicate_scans(scans, rng, frac=0.02):
    """Verbatim copy of the shipped implementation, pre-fix."""
    n = max(1, int(round(len(scans) * frac)))
    idx = rng.choice(len(scans), size=n, replace=False)
    extra_copies = rng.integers(1, 3, size=n)
    dup_rows = []
    for pos, copies in zip(idx, extra_copies):
        row = scans.iloc[pos]
        for c in range(int(copies)):
            delay_s = float(rng.uniform(1, 300))
            new_row = row.copy()
            new_row["event_id"] = f"{row['event_id']}-D{c+1}"
            dup_rows.append(new_row)
    dup_df = pd.DataFrame(dup_rows)
    out = pd.concat([scans, dup_df], ignore_index=True) if len(dup_df) else scans.copy()
    return out, len(dup_df)


def build_scans(window_days, n_vehicles, n_shipments, ms=20260820):
    dd, dr, dv, ddr = build_dim_estate(8, 15, n_vehicles, ms, SIM_NOW)
    dc = build_dim_calendar(window_days, SIM_NOW)
    gt = inject_episodes(dr, dd, window_days, SIM_NOW, ms)
    fs, dt = build_shipments_and_trips(dd, dr, dv, ddr, dc, gt, n_shipments, ms)
    return build_scan_events(fs, dt, ms)


def check(label, window_days, n_vehicles, n_shipments):
    scans = build_scans(window_days, n_vehicles, n_shipments)

    rng_old = rng_for("dq_faults", 20260820)
    rng_new = rng_for("dq_faults", 20260820)
    old_out, old_n = old_duplicate_scans(scans, rng_old, frac=0.02)
    new_out, new_n = new_duplicate_scans(scans, rng_new, frac=0.02)

    ok = True

    if old_n != new_n:
        print(f"  [FAIL] dup count {old_n} != {new_n}"); ok = False
    if len(old_out) != len(new_out):
        print(f"  [FAIL] row count {len(old_out)} != {len(new_out)}"); ok = False
    if list(old_out.columns) != list(new_out.columns):
        print(f"  [FAIL] columns differ"); ok = False

    # Values, compared as strings so the old frame's object-dtype round trip
    # does not itself cause a spurious mismatch. Row ORDER must match too.
    a = old_out.astype(str).reset_index(drop=True)
    b = new_out.astype(str).reset_index(drop=True)
    if not a.equals(b):
        ok = False
        diff = (a != b).any(axis=0)
        print(f"  [FAIL] values differ in columns: {list(diff[diff].index)}")
        bad = (a != b).any(axis=1)
        print(a[bad].head(3)); print(b[bad].head(3))

    # THE important one: identical rng state afterwards.
    probe_old = rng_old.uniform(0, 1, size=5)
    probe_new = rng_new.uniform(0, 1, size=5)
    if not np.array_equal(probe_old, probe_new):
        print(f"  [FAIL] rng state diverged: {probe_old} vs {probe_new}"); ok = False

    print(f"  {label}: {'PASS' if ok else 'FAIL'} "
          f"(base={len(scans):,} dups={new_n:,} out={len(new_out):,})")
    print(f"    old scan_ts dtype={old_out['scan_ts'].dtype}  "
          f"new scan_ts dtype={new_out['scan_ts'].dtype}")
    return ok


all_ok = True
all_ok &= check("smoke", 3, 12, 500)
all_ok &= check("dev", 30, 120, 25000)
print("\nOVERALL:", "PASS" if all_ok else "FAIL")
sys.exit(0 if all_ok else 1)
