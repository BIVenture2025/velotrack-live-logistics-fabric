"""Minimal standalone repro of the Cell 4 crash, with NO dependency on the
generator package, so it can be run under any pandas version.

Reproduces the exact frame shape/dtype situation at dev scale:
  scans  = 100,000 rows, 5 object cols + 1 datetime64[us] col  -> TWO blocks
  dup_df = pd.DataFrame(list of object-dtype row Series)       -> ONE object block
"""
import sys
import numpy as np
import pandas as pd

N = int(sys.argv[1]) if len(sys.argv) > 1 else 100_000

print("pandas", pd.__version__, "numpy", np.__version__)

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
print("scans blocks:", [(b.dtype, b.shape) for b in scans._mgr.blocks]
      if hasattr(scans, "_mgr") else "n/a")

# --- the exact shipped logic -------------------------------------------------
frac = 0.02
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
print("dup_df rows:", len(dup_df), "dtypes all object:",
      all(str(d) == "object" for d in dup_df.dtypes))
print("dup_df blocks:", [(b.dtype, b.shape) for b in dup_df._mgr.blocks]
      if hasattr(dup_df, "_mgr") else "n/a")

try:
    out = pd.concat([scans, dup_df], ignore_index=True)
    print("RESULT: concat OK ->", len(out), "rows")
except Exception as e:
    print("RESULT: concat FAILED ->", type(e).__name__, ":", e)
    sys.exit(3)
