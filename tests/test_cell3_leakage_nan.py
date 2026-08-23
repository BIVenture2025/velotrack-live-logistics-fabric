"""Negative-control test for the real-tenant Cell 3 failure, Session 8.

Session 7 deployed NB_P26_Score_Late_Risk.ipynb byte-exact and the user ran it
against the real tenant. It FAILED: `ValueError: Input X contains NaN`,
raised from `LogisticRegression.fit()` inside Cell 3's leakage-control check
(job instance de313d72-44fa-4120-904e-d4988f7d899b). Root cause confirmed via
the real traceback plus source read of `01_Source/mlv/P26_MLV_LAYER.sql` and
a live DAX query against `SM_VeloTrack_DirectLake` (Session 8, 2026-08-23):
`n_scans` is NULL for 1,996 of 24,761 gradeable shipments, 100% of them on
the two most recent pickup_dates in the 30-day window -- a live-replay lag,
not random dirty data, and not correlated with lateness (late_rate in the
affected subset was LOWER than the cohort average). `max_arrival_lag_s` was
NOT NaN on the tenant (it is COALESCEd to 0 in the MLV; `n_scans` is not --
an inconsistency in `P26_MLV_LAYER.sql` itself, lines 203 vs 208).

This offline fixture (`synth_shipment_features.make_shipment_features_with_
scan_gap`) never existed before Session 8 -- the original synthetic frame
had no mechanism to produce a shipment with zero scan events, which is
exactly why this bug was never caught before it met the tenant.

Two checks:
  1. NEGATIVE CONTROL -- the frozen, confirmed-broken Cell 3 source (verbatim
     from build_scoring_notebook.py as of Session 7's deploy) raises the
     SAME exception on this fixture that the real tenant raised. This proves
     the fixture reproduces the real failure mode, not an easier one.
  2. REGRESSION GUARD -- the CURRENT Cell 3 source (imported live from
     build_scoring_notebook.py, so this test tracks the generator, not a
     copy that can drift) runs clean on the same fixture: no exception, the
     NaN rows are excluded from the leakage-check fit ONLY, cohort_b itself
     is untouched (still the full gradeable population -- the production
     feature set in Cell 4/5 excludes LEAKAGE_COLUMNS entirely and must see
     every gradeable shipment, not a NaN-filtered subset of it).
"""
import re
import sys

sys.path.insert(0, "/tmp/p26/test")
sys.path.insert(0, "/tmp/p26/tools")
from synth_shipment_features import make_shipment_features_with_scan_gap

# Verbatim CELL_3_LEAKAGE as deployed to the tenant in Session 7 (the source
# that produced the confirmed `ValueError: Input X contains NaN` failure).
# Frozen here, not imported, so this negative control keeps working even
# after build_scoring_notebook.py's CELL_3_LEAKAGE is patched below.
BUGGY_CELL_3_SOURCE_SESSION7 = '''
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import train_test_split

LEAKAGE_COLUMNS = ["n_scans", "max_arrival_lag_s"]
LEAKAGE_AUC_THRESHOLD = 0.90

cohort_b = pdf.loc[~pdf["has_degenerate_promise"]].copy()   # gradeable cohort
cohort_a = pdf.loc[pdf["has_degenerate_promise"]].copy()    # trivially-late cohort
assert len(cohort_a) + len(cohort_b) == len(pdf)
assert bool((cohort_a["is_late"] == True).all())
print(f"cohort split: degenerate-promise (trivial) = {len(cohort_a)}, "
      f"gradeable = {len(cohort_b)}")

Xl = cohort_b[LEAKAGE_COLUMNS].values
y = cohort_b["is_late"].astype(int).values
Xl_tr, Xl_te, yl_tr, yl_te = train_test_split(
    Xl, y, test_size=0.2, random_state=generator_seed, stratify=y)
leak_model = LogisticRegression(max_iter=1000).fit(Xl_tr, yl_tr)
leak_auc = roc_auc_score(yl_te, leak_model.predict_proba(Xl_te)[:, 1])
leakage_confirmed = leak_auc >= LEAKAGE_AUC_THRESHOLD
'''


def check_negative_control(pdf, seed):
    """The frozen Session-7 source must fail the SAME way the tenant did."""
    glb = {"pdf": pdf, "generator_seed": seed}
    try:
        exec(compile(BUGGY_CELL_3_SOURCE_SESSION7, "<buggy-cell-3-session7>", "exec"), glb)
    except ValueError as e:
        assert "Input X contains NaN" in str(e), (
            f"NEGATIVE_CONTROL_WRONG_FAILURE: fixture raised ValueError but not the "
            f"confirmed tenant message ('Input X contains NaN'); got: {e}"
        )
        return True
    raise AssertionError(
        "NEGATIVE_CONTROL_DID_NOT_REPRODUCE: the frozen Session-7 Cell 3 source did "
        "NOT raise on the NaN fixture -- the fixture does not reproduce the real "
        "tenant failure, this test is not testing what it claims to."
    )


def check_fixed_cell3(pdf, seed, n_gap):
    """The current (patched) Cell 3 source must run clean and not shrink cohort_b."""
    sys.path.insert(0, "/tmp/p26/tools")
    import importlib
    import build_scoring_notebook as gen
    importlib.reload(gen)  # pick up an edited CELL_3_LEAKAGE without a fresh interpreter

    glb = {"pdf": pdf, "generator_seed": seed}
    exec(compile(gen.CELL_3_LEAKAGE, "<current-cell-3>", "exec"), glb)

    cohort_b = glb["cohort_b"]
    n_gradeable = int((~pdf["has_degenerate_promise"]).sum())
    assert len(cohort_b) == n_gradeable, (
        f"COHORT_B_SHRUNK: fixed Cell 3 left cohort_b at {len(cohort_b)} rows, "
        f"expected the full gradeable population {n_gradeable} -- the NaN handling "
        f"must be scoped to the leakage-check fit only, never to cohort_b itself "
        f"(Cell 4/5 train and score on cohort_b and must see every gradeable "
        f"shipment, not a NaN-filtered subset)."
    )
    assert "leak_auc" in glb and "leakage_confirmed" in glb, (
        "FIXED_CELL3_INCOMPLETE: leak_auc / leakage_confirmed not produced -- "
        "Cell 4 onward depends on both."
    )
    import numpy as np
    assert not (isinstance(glb["leak_auc"], float) and glb["leak_auc"] != glb["leak_auc"]), (
        "FIXED_CELL3_NAN_AUC: leak_auc itself came back NaN"
    )
    print(f"fixed Cell 3: leak_auc={glb['leak_auc']:.4f}  "
          f"leakage_confirmed={glb['leakage_confirmed']}  "
          f"cohort_b preserved at {len(cohort_b)} rows (gap fixture injected {n_gap} NaNs)")
    return glb


def run():
    seed = 20260820
    pdf, n_gap = make_shipment_features_with_scan_gap()
    n_gradeable = int((~pdf["has_degenerate_promise"]).sum())
    assert n_gap > 0, "FIXTURE_BUILD_FAILED: scan-gap fixture injected 0 NaNs"
    print(f"fixture: {len(pdf):,} rows, {n_gradeable:,} gradeable, "
          f"{n_gap:,} with injected NaN n_scans ({n_gap / n_gradeable:.2%} of gradeable)")

    check_negative_control(pdf, seed)
    print("NEGATIVE CONTROL: frozen Session-7 Cell 3 source reproduces "
          "'Input X contains NaN' on this fixture -- confirmed.")

    check_fixed_cell3(pdf, seed, n_gap)
    print("REGRESSION GUARD: current Cell 3 source (from build_scoring_notebook.py) "
          "handles the fixture cleanly.")


if __name__ == "__main__":
    run()
    print("ALL CELL 3 NaN-LEAKAGE CHECKS PASSED")
