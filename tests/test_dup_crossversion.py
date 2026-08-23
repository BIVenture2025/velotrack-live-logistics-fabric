"""Runs the FIXED duplicate_scans against a synthetic frame with the exact
dev-scale shape and dtypes that crashed on the tenant (100k rows, 5 object
cols + 1 datetime64[us] col). Fast, and runnable under any pandas version.
"""
import sys
import numpy as np
import pandas as pd

sys.path.insert(0, ".")
from generator.dq_faults import duplicate_scans

N = 100_000
rng = np.random.default_rng(7)
scans = pd.DataFrame({
    "event_id":    [f"E{i:07d}" for i in range(N)],
    "shipment_id": [f"SHP-{i:07d}" for i in range(N)],
    "scan_type":   ["delivered"] * N,
    "scan_ts":     pd.to_datetime(
                       pd.Series(np.arange(N) * 1_000_000_000, dtype="int64"),
                       unit="ns").astype("datetime64[us]"),
    "depot_id":    [f"D{i%8}" for i in range(N)],
    "vehicle_id":  [f"V{i%120}" for i in range(N)],
})

try:
    out, n = duplicate_scans(scans, rng, frac=0.02)
    dup_ids = [e for e in out["event_id"].to_numpy()[N:]]
    assert all("-D" in e for e in dup_ids), "duplicate suffix missing"
    assert len(out) == N + n, "row count wrong"
    print(f"pandas {pd.__version__:8s} numpy {np.__version__:8s} "
          f"-> PASS  dups={n:,} out={len(out):,} scan_ts={out['scan_ts'].dtype}")
except Exception as e:
    print(f"pandas {pd.__version__:8s} numpy {np.__version__:8s} "
          f"-> FAIL  {type(e).__name__}: {e}")
    sys.exit(3)
