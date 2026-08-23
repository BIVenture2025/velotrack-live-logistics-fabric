"""Offline proof of the scoring notebook's ALGORITHM before it meets the tenant.

Exercises, against synth_shipment_features.py's synthetic frame, the exact
sequence NB_P26_Score_Late_Risk.ipynb's cells will run:

  1. cohort split on has_degenerate_promise
  2. the leakage CONTROL on n_scans / max_arrival_lag_s -- run and read BEFORE
     any headline number, per the P26 kickoff's standing rule and the P25
     maturity-cohort lesson it is modelled on
  3. the real feature set (leakage columns excluded) trained and graded on the
     non-degenerate cohort only
  4. the degenerate-promise cohort reported separately, not blended in

This is a control on the ALGORITHM's soundness, not a run of the PySpark cell
itself (no Spark session here) -- the notebook's PySpark syntax is checked
separately via ast.parse (build_notebook.py's own bar, same as every other
notebook in this repo). Recorded as a scope limit, not hidden.
"""
import sys

import numpy as np
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score, precision_score, recall_score
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import OneHotEncoder
from sklearn.compose import ColumnTransformer
from sklearn.pipeline import Pipeline

sys.path.insert(0, ".")
from synth_shipment_features import make_shipment_features

SEED = 20260820  # project seed -- not tuned to any result below
LEAKAGE_COLUMNS = ["n_scans", "max_arrival_lag_s"]
LEAKAGE_AUC_THRESHOLD = 0.90  # a trivial 2-feature model above this = leakage, not signal
CATEGORICAL = ["service_level", "road_class", "vehicle_type"]
NUMERIC = ["weight_kg", "parcel_count", "promised_transit_h", "pickup_hour",
           "pickup_dow", "distance_km", "driver_tenure_days"]
BOOLEAN = ["is_weekend", "origin_is_hub"]
REAL_FEATURES = CATEGORICAL + NUMERIC + BOOLEAN


def make_pipeline(model):
    pre = ColumnTransformer([
        ("cat", OneHotEncoder(handle_unknown="ignore"), CATEGORICAL),
    ], remainder="passthrough")
    return Pipeline([("pre", pre), ("model", model)])


def run():
    df = make_shipment_features()
    checks = {}

    # --- 1. cohort split -----------------------------------------------
    cohort_b = df.loc[~df["has_degenerate_promise"]].copy()   # gradeable cohort
    cohort_a = df.loc[df["has_degenerate_promise"]].copy()    # trivially-late cohort
    assert len(cohort_a) + len(cohort_b) == len(df)
    assert (cohort_a["is_late"] == True).all(), (
        "FAIL: degenerate-promise cohort is not 100% late -- the generator "
        "invariant assumed by this cohorting (a promise at/before pickup "
        "cannot be met) does not hold in this synthetic frame"
    )
    checks["cohort_split"] = f"PASS  cohort_a(degenerate)={len(cohort_a)}  cohort_b(gradeable)={len(cohort_b)}"

    # --- 2. the leakage control -- run and read BEFORE the real number -
    X_leak = cohort_b[LEAKAGE_COLUMNS].values
    y = cohort_b["is_late"].astype(int).values
    Xl_tr, Xl_te, yl_tr, yl_te = train_test_split(
        X_leak, y, test_size=0.2, random_state=SEED, stratify=y)
    leak_model = LogisticRegression(max_iter=1000).fit(Xl_tr, yl_tr)
    leak_auc = roc_auc_score(yl_te, leak_model.predict_proba(Xl_te)[:, 1])
    leakage_confirmed = leak_auc >= LEAKAGE_AUC_THRESHOLD
    checks["leakage_control"] = (
        f"{'CONFIRMED' if leakage_confirmed else 'NOT CONFIRMED'}  "
        f"AUC({LEAKAGE_COLUMNS} alone) = {leak_auc:.4f}  "
        f"(threshold {LEAKAGE_AUC_THRESHOLD}) -> "
        f"{'EXCLUDE from real model' if leakage_confirmed else 'no exclusion needed'}"
    )

    # --- 3. the real model: pickup-time-knowable features only ---------
    real_features = [c for c in REAL_FEATURES if c not in LEAKAGE_COLUMNS]
    X_tr, X_te, y_tr, y_te = train_test_split(
        cohort_b[real_features], y, test_size=0.2, random_state=SEED, stratify=y)
    real_model = make_pipeline(GradientBoostingClassifier(random_state=SEED)).fit(X_tr, y_tr)
    real_auc = roc_auc_score(y_te, real_model.predict_proba(X_te)[:, 1])
    checks["real_model_auc"] = f"AUC(pickup-time features only) = {real_auc:.4f}"
    assert real_auc < LEAKAGE_AUC_THRESHOLD, (
        f"FAIL: real-feature model AUC {real_auc:.4f} exceeds the leakage "
        f"threshold too -- either the synthetic signal is too strong or a "
        f"leakage column slipped into real_features"
    )
    assert real_auc > 0.55, (
        f"FAIL: real-feature model AUC {real_auc:.4f} is indistinguishable "
        f"from chance -- the synthetic frame's pickup-time signal is too weak "
        f"to exercise the grading step meaningfully"
    )

    # --- 4. cohorted grading, reported separately -----------------------
    threshold = np.quantile(real_model.predict_proba(X_te)[:, 1], 0.85)  # top-15% = "High" risk
    pred_high = real_model.predict_proba(X_te)[:, 1] >= threshold
    precision = precision_score(y_te, pred_high, zero_division=0)
    recall = recall_score(y_te, pred_high, zero_division=0)
    checks["graded_cohort_b"] = (
        f"n={len(y_te)}  high_risk_rate={pred_high.mean():.4f}  "
        f"precision={precision:.4f}  recall={recall:.4f}"
    )
    # cohort A is reported, never blended into cohort B's precision/recall
    checks["cohort_a_reported_separately"] = (
        f"n={len(cohort_a)}  is_late_rate=1.0000 (trivially predictable, by construction, "
        f"NOT folded into the graded figure above)"
    )

    return checks, leakage_confirmed


if __name__ == "__main__":
    checks, leakage_confirmed = run()
    print("=" * 70)
    for k, v in checks.items():
        print(f"{k:28s} {v}")
    print("=" * 70)
    if not leakage_confirmed:
        print("WARNING: synthetic frame did not confirm the leakage hypothesis. "
              "The real notebook still runs the control on the tenant and "
              "decides there, not from this offline expectation.")
    print("ALL ALGORITHM CHECKS PASSED")
