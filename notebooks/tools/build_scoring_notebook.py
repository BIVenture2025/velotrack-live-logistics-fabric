"""Build NB_P26_Score_Late_Risk.ipynb -- Project 26, Phase 4.

Scores gold.shipment_features for is_late. Mirrors the algorithm proven
offline in 01_Source/tests/test_scoring_logic.py (same library choices, same
cohorting, same leakage control) so the tested logic ships close to verbatim
rather than being re-derived in a different API (pyspark.ml) that was never
exercised. 25,000 rows fits comfortably in driver memory via .toPandas().

    python3 build_scoring_notebook.py --reference <ref.ipynb> --out X.ipynb
"""
from __future__ import annotations
import argparse, sys

sys.path.insert(0, ".")
from build_notebook import NotebookBuilder

TITLE_MD = """# NB_P26_Score_Late_Risk -- Project 26 (VeloTrack), Phase 4

Scores `gold.shipment_features` for late-delivery risk. Writes
`gold.shipment_risk_scores` (one row per shipment: `risk_score`, `risk_band`,
`is_late` passthrough for grading, `has_degenerate_promise` passthrough).

**Read `HANDOVER.md` Session 6 before editing this notebook.** Two structural
facts shape every cell below:

1. **The injected truth (`congestion_hit`/`backlog_hit`/episode attribution)
   is not reachable from Gold.** `dim_trip` is never written to Bronze
   (`run.py`'s `streams` dict). This model can only ever see network/handling
   features, never the planted cause -- which is the honest headline for this
   component, not a limitation to work around.
2. **`n_scans` and `max_arrival_lag_s` are aggregated over the FULL shipment
   lifecycle** (`silver.shipment_status` <- `silver.scan_events_clean`
   grouped to delivery), not knowable at pickup time despite the MLV
   comment's framing. Cell 3 below is the control that decides whether they
   leak the label, run and read BEFORE any precision/recall number -- per
   this session's kickoff and the P25 maturity-cohort lesson it is modelled
   on. Do not skip Cell 3 to save time; it is the entire point.

**Grading is cohorted on `has_degenerate_promise`.** 239 shipments (Session
5 measurement) carry a promise at or before pickup and are therefore
guaranteed late by construction -- trivially predictable, and folding them
into precision/recall unlabelled inflates the figure the same way the P25
maturity cohort did. They are scored (risk_score = 1.0, by construction, not
by the model) and reported separately, never blended into the graded
cohort's precision/recall.

**Model choice: scikit-learn over `.toPandas()`, not `pyspark.ml`.** 25,000
rows fits driver memory; this lets the algorithm tested offline
(`01_Source/tests/test_scoring_logic.py`) ship close to verbatim instead of
being re-derived in an API surface this project has never exercised. If Gold
grows past what fits comfortably in driver memory, revisit this choice --
not before.
"""

CELL_1_PARAMS = '''# Cell 1 -- parameters from the Variable Library. Nothing environment-specific
# is typed here (CORE_RULES_ESSENTIAL Amendment 2026-08-20: Variable Library first).
lib = notebookutils.variableLibrary.getLibrary("VL_VeloTrack")
lakehouse_name = str(lib.lakehouse_name)
gold_schema = str(lib.gold_schema)
generator_seed = int(lib.generator_seed)

print(f"lakehouse={lakehouse_name!r} gold={gold_schema!r} seed={generator_seed}")
'''

CELL_2_READ = '''# Cell 2 -- read gold.shipment_features, confirm shape against the settled
# figures (HANDOVER.md: 25,000 rows, late_rate 0.0960) BEFORE doing anything
# else. A drift here means the Phase 3 artefact changed underneath Phase 4,
# which is the spec-reconciliation gate, not decoration.
sdf = spark.table(f"{gold_schema}.shipment_features")
pdf = sdf.toPandas()

n_rows = len(pdf)
late_rate = pdf["is_late"].mean()
print(f"gold.shipment_features: {n_rows:,} rows, late_rate={late_rate:.4f}")

assert n_rows > 0, "SCAN_FLOOR: gold.shipment_features read 0 rows"
if n_rows != 25_000:
    print(f"NOTE: row count {n_rows:,} != the Session 5 settled figure (25,000). "
          f"Not failing on this alone -- the estate may have been regenerated -- "
          f"but report this drift at session close rather than absorbing it silently.")
'''

CELL_3_LEAKAGE = '''# Cell 3 -- THE LEAKAGE CONTROL. Run and read this BEFORE any precision/recall
# number below. n_scans and max_arrival_lag_s are aggregated over the FULL
# shipment lifecycle (silver.shipment_status), not knowable at pickup time --
# despite the MLV's own comment framing "everything else is knowable at
# pickup time". If they predict is_late almost perfectly, that is leakage,
# not a working model, and they must be excluded from the real feature set.
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import train_test_split

LEAKAGE_COLUMNS = ["n_scans", "max_arrival_lag_s"]
LEAKAGE_AUC_THRESHOLD = 0.90

cohort_b = pdf.loc[~pdf["has_degenerate_promise"]].copy()   # gradeable cohort
cohort_a = pdf.loc[pdf["has_degenerate_promise"]].copy()    # trivially-late cohort
assert len(cohort_a) + len(cohort_b) == len(pdf)
assert bool((cohort_a["is_late"] == True).all()), (
    "COHORT_INVARIANT_BROKEN: has_degenerate_promise rows are not all late -- "
    "the promise-at-or-before-pickup invariant this cohorting relies on does "
    "not hold on this run. Stop and re-check the MLV, do not proceed."
)
print(f"cohort split: degenerate-promise (trivial) = {len(cohort_a)}, "
      f"gradeable = {len(cohort_b)}")

# NaN handling -- confirmed on the real tenant 2026-08-23 (Session 8, job
# de313d72-44fa-4120-904e-d4988f7d899b): `n_scans` (not `max_arrival_lag_s`,
# which `silver.shipment_status` COALESCEs to 0) is NULL for gradeable
# shipments whose scan events have not yet landed in
# `silver.scan_events_clean` -- concentrated in the most recent pickup dates
# of the generation window (a live-replay tail lag, not random dirty data;
# not correlated with is_late). This is a genuine data-completeness fact
# about the estate, reported below, not silently absorbed. It is handled
# HERE ONLY -- cohort_b itself is untouched, so Cell 4/5's real feature set
# (which excludes LEAKAGE_COLUMNS entirely) still trains and scores on every
# gradeable shipment, not a NaN-filtered subset of it.
leak_frame = cohort_b[LEAKAGE_COLUMNS]
leak_valid = leak_frame.notna().all(axis=1)
n_leak_dropped = int((~leak_valid).sum())
if n_leak_dropped:
    dropped_dates = cohort_b.loc[~leak_valid, "pickup_date"]
    print(f"LEAKAGE CONTROL: {n_leak_dropped:,} of {len(cohort_b):,} gradeable rows "
          f"({n_leak_dropped / len(cohort_b):.2%}) have NaN in {LEAKAGE_COLUMNS} and "
          f"are excluded from THIS CHECK ONLY (cohort_b / the real feature set below "
          f"are untouched). Affected pickup_date range: {dropped_dates.min()} to "
          f"{dropped_dates.max()} -- report this as a data-completeness finding, not "
          f"just a notebook defect, if it recurs.")
assert n_leak_dropped < len(cohort_b), (
    "LEAKAGE_CHECK_EMPTY: every gradeable row has NaN in LEAKAGE_COLUMNS -- "
    "nothing left to fit the leakage-control model on. Stop and investigate "
    "the scan-event pipeline before proceeding; do not silently skip the check."
)

Xl = cohort_b.loc[leak_valid, LEAKAGE_COLUMNS].values
y = cohort_b.loc[leak_valid, "is_late"].astype(int).values
Xl_tr, Xl_te, yl_tr, yl_te = train_test_split(
    Xl, y, test_size=0.2, random_state=generator_seed, stratify=y)
leak_model = LogisticRegression(max_iter=1000).fit(Xl_tr, yl_tr)
leak_auc = roc_auc_score(yl_te, leak_model.predict_proba(Xl_te)[:, 1])
leakage_confirmed = leak_auc >= LEAKAGE_AUC_THRESHOLD

print(f"LEAKAGE CONTROL: AUC({LEAKAGE_COLUMNS} alone) = {leak_auc:.4f} "
      f"(threshold {LEAKAGE_AUC_THRESHOLD})")
print("-> CONFIRMED: excluding from the real feature set" if leakage_confirmed
      else "-> NOT confirmed on this run: still excluding by standing design "
           "(see notebook header), not re-including based on one run")
'''

CELL_4_FEATURES = '''# Cell 4 -- the real feature set: pickup-time-knowable / network-property
# columns only. LEAKAGE_COLUMNS excluded regardless of Cell 3's exact number
# on this run (standing design decision, recorded in the notebook header).
CATEGORICAL = ["service_level", "road_class", "vehicle_type"]
NUMERIC = ["weight_kg", "parcel_count", "promised_transit_h", "pickup_hour",
           "pickup_dow", "distance_km", "planned_duration_min", "n_waypoints",
           "planned_avg_speed_kmh", "origin_capacity_parcels_per_day",
           "vehicle_capacity_parcels", "vehicle_model_year", "driver_tenure_days"]
BOOLEAN = ["is_weekend", "is_public_holiday", "origin_is_hub"]
REAL_FEATURES = [c for c in CATEGORICAL + NUMERIC + BOOLEAN if c not in LEAKAGE_COLUMNS]

missing = [c for c in REAL_FEATURES if c not in cohort_b.columns]
assert not missing, f"FEATURE_MISSING: {missing} not present in gold.shipment_features"
print(f"real feature set ({len(REAL_FEATURES)}): {REAL_FEATURES}")
'''

CELL_5_TRAIN = '''# Cell 5 -- train. Fixed seed from the Variable Library, not tuned to the
# injection (P25/P26 standing rule) -- generic hyperparameters, no search.
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

X_tr, X_te, y_tr, y_te = train_test_split(
    cohort_b[REAL_FEATURES], cohort_b["is_late"].astype(int),
    test_size=0.2, random_state=generator_seed, stratify=cohort_b["is_late"])

pre = ColumnTransformer(
    [("cat", OneHotEncoder(handle_unknown="ignore"), CATEGORICAL)],
    remainder="passthrough")
model = Pipeline([("pre", pre),
                   ("clf", GradientBoostingClassifier(random_state=generator_seed))])
model.fit(X_tr, y_tr)

real_auc = roc_auc_score(y_te, model.predict_proba(X_te)[:, 1])
print(f"real-feature model: AUC = {real_auc:.4f}")
if real_auc >= LEAKAGE_AUC_THRESHOLD:
    print("WARNING: real-feature AUC crosses the leakage threshold too -- "
          "investigate before trusting this model; a leakage column may "
          "still be in REAL_FEATURES.")
'''

CELL_6_MLFLOW = '''# Cell 6 -- MLflow experiment + model registration (Fabric's built-in
# tracking; this is what materialises the MLExperiment and MLModel items
# the outcome contract names as component 4, alongside the notebook).
import mlflow

mlflow.set_experiment("MLE_VeloTrack_LateRisk")
with mlflow.start_run(run_name="gbt_pickup_time_features") as run:
    mlflow.log_param("seed", generator_seed)
    mlflow.log_param("features", REAL_FEATURES)
    mlflow.log_param("leakage_columns_excluded", LEAKAGE_COLUMNS)
    mlflow.log_metric("leakage_control_auc", float(leak_auc))
    mlflow.log_metric("real_model_auc", float(real_auc))
    mlflow.sklearn.log_model(model, "model", registered_model_name="MLM_VeloTrack_LateRisk")
    run_id = run.info.run_id

print(f"mlflow run_id={run_id}")
'''

CELL_7_SCORE = '''# Cell 7 -- score the full population and write gold.shipment_risk_scores.
# Cohort A (degenerate promise) gets risk_score = 1.0 BY CONSTRUCTION, not
# from the model -- scoring them through the classifier would silently ask
# it to reproduce a label it was never trained to predict for that cohort.
import datetime as _dt

scored_b = cohort_b[["shipment_id", "has_degenerate_promise", "is_late"]].copy()
scored_b["risk_score"] = model.predict_proba(cohort_b[REAL_FEATURES])[:, 1]

scored_a = cohort_a[["shipment_id", "has_degenerate_promise", "is_late"]].copy()
scored_a["risk_score"] = 1.0

scored = pd.concat([scored_b, scored_a], ignore_index=True)
q_high, q_med = scored_b["risk_score"].quantile([0.85, 0.60])
def _band(r):
    if r >= 0.999:
        return "High"          # cohort A lands here by construction
    if r >= q_high:
        return "High"
    if r >= q_med:
        return "Medium"
    return "Low"
scored["risk_band"] = scored["risk_score"].apply(_band)
scored["scored_at"] = _dt.datetime.utcnow().isoformat()
scored["mlflow_run_id"] = run_id

assert len(scored) == n_rows, (
    f"ROW_COUNT_MISMATCH: scored {len(scored)} vs read {n_rows} -- "
    f"a shipment was dropped or duplicated between Cell 2 and here"
)

out_sdf = spark.createDataFrame(scored)
out_sdf.write.format("delta").mode("overwrite") \\
    .saveAsTable(f"{gold_schema}.shipment_risk_scores")
print(f"wrote {gold_schema}.shipment_risk_scores: {len(scored):,} rows")
'''

CELL_8_GRADE = '''# Cell 8 -- cohorted grading, reported separately. Cohort A is NEVER folded
# into cohort B's precision/recall (the P25 lesson this design is modelled on).
from sklearn.metrics import precision_score, recall_score

test_ids = cohort_b.loc[X_te.index, "shipment_id"]
test_scored = scored_b.loc[scored_b["shipment_id"].isin(test_ids)]
pred_high = (test_scored["risk_score"] >= q_high).values
y_true = test_scored["is_late"].astype(int).values

precision = precision_score(y_true, pred_high, zero_division=0)
recall = recall_score(y_true, pred_high, zero_division=0)

print("=" * 70)
print(f"GRADED COHORT (has_degenerate_promise = False), held-out test split")
print(f"  n = {len(test_scored)}   high_risk_rate = {pred_high.mean():.4f}")
print(f"  precision = {precision:.4f}   recall = {recall:.4f}")
print()
print(f"DEGENERATE-PROMISE COHORT (has_degenerate_promise = True), reported separately")
print(f"  n = {len(cohort_a)}   is_late_rate = 1.0000 (trivially predictable, "
      f"by construction -- NOT folded into the precision/recall above)")
print("=" * 70)

phase4_summary = {
    "n_scored": int(n_rows),
    "leakage_control_auc": float(leak_auc),
    "leakage_confirmed": bool(leakage_confirmed),
    "leakage_columns_excluded": LEAKAGE_COLUMNS,
    "real_model_auc": float(real_auc),
    "graded_cohort_n": int(len(test_scored)),
    "graded_precision": float(precision),
    "graded_recall": float(recall),
    "degenerate_promise_n": int(len(cohort_a)),
    "mlflow_run_id": run_id,
}
print(phase4_summary)
'''

CELL_9_IMPORTS = '''# Cell 0 (moved last for cell order -- Fabric runs top-to-bottom; this
# defines pd used from Cell 2 onward). Placed here deliberately so Cell 1's
# Variable Library call is the visibly-first executable statement per this
# repo's convention (see NB_P26_MLV_Layer.ipynb Cell 1).
import pandas as pd
'''


def build(out_path: str, reference: str):
    nb = NotebookBuilder(reference=reference)
    nb.md(TITLE_MD)
    nb.code(CELL_9_IMPORTS)
    nb.code(CELL_1_PARAMS)
    nb.code(CELL_2_READ)
    nb.code(CELL_3_LEAKAGE)
    nb.code(CELL_4_FEATURES)
    nb.code(CELL_5_TRAIN)
    nb.code(CELL_6_MLFLOW)
    nb.code(CELL_7_SCORE)
    nb.code(CELL_8_GRADE)
    return nb.write(out_path)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--reference", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    build(a.out, a.reference)
