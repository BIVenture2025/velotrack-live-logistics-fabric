-- =====================================================================
-- Project 26 (VeloTrack) — Phase 3, the declarative transformation layer.
-- 8 materialized lake views: 5 silver, 3 gold. Contract band is 6–8.
--
-- HOW TO READ THIS FILE
--   Statements are separated by a line containing exactly `-- @@`.
--   NB_P26_MLV_Layer runs them in order, one spark.sql() per statement,
--   and reports each. Do not reorder: gold reads silver, and
--   silver.shipment_status reads silver.scan_events_clean.
--
-- WHY MLVs AND NOT A NOTEBOOK OF SPARK ETL
--   OUTCOME_CONTRACT.md §3 #3 makes the declarative layer non-negotiable
--   and caps notebooks at ≤2. Fabric derives the dependency order from
--   these definitions and refreshes them on a schedule; nothing here is
--   orchestrated by hand. The notebook that runs this file AUTHORS the
--   views once — it is not in the refresh path.
--
-- THE DIRTY-DATA LAYER IS THE POINT (GENERATOR_SPEC.md §6)
--   Bronze carries five injected faults: ~2% duplicated scans on an
--   identical natural key, ~3% of pings whose ingest_ts disagrees with
--   their event time, ~0.5% of scans arriving up to 2 h late, ~0.1% of
--   pings at (0,0) and ~0.05% reporting >200 km/h. Every one of them is
--   handled below by a named mechanism, and silver.dq_observations
--   counts them so the handling can be checked rather than asserted.
--
-- INJECTED TRUTH NEVER ENTERS THESE VIEWS.
--   `congestion_hit`, `backlog_hit`, `congestion_overlap_frac` and
--   `episode_id` appear nowhere below. That is not only discipline: it
--   is STRUCTURAL. `dim_trip` — the only table carrying the per-trip
--   episode flags — is never written to Bronze (run.py's `streams`
--   dict), so a model reading gold cannot reach them even by mistake.
--   `bronze._truth_episodes` holds episode windows and is read by NO
--   view here; it is grading-only, for Phase 4.
--
--   TRAP, written down before it is hit: `_truth_episodes` has MORE ROWS
--   THAN EPISODES — 42 rows for 12 episodes at dev scale, one row per
--   affected entity in a 2–4 entity corridor sharing one `episode_id`.
--   Any future grading query must count DISTINCT episode_id. No view in
--   this file touches it, so the trap lives in Phase 4's notebook.
--
-- SYNTAX SOURCE: learn.microsoft.com/fabric/data-engineering/
--   materialized-lake-views/create-materialized-lake-view (read
--   2026-08-21). A CONSTRAINT may only reference columns in the view's
--   OUTPUT schema — Session 1's probe v1 failed on exactly that and its
--   FAIL verdict was withdrawn as a probe defect.
-- =====================================================================

-- ---------------------------------------------------------------------
-- 1/8  silver.gps_pings_clean
--      Fault handling: null-island and impossible-speed rows DROP at the
--      constraint (counted by Fabric, published in the DQ report).
--      Out-of-order arrival is NOT dropped — it is preserved and
--      measured as `arrival_lag_s`, because the fault is in arrival, not
--      in the business event. Every downstream view orders by `ts`.
-- ---------------------------------------------------------------------
CREATE OR REPLACE MATERIALIZED LAKE VIEW silver.gps_pings_clean (
    CONSTRAINT ping_not_null_island CHECK (NOT (lat = 0 AND lon = 0)) ON MISMATCH DROP,
    CONSTRAINT ping_speed_plausible CHECK (speed_kmh <= 200) ON MISMATCH DROP,
    CONSTRAINT ping_has_event_time CHECK (ts IS NOT NULL) ON MISMATCH FAIL
)
PARTITIONED BY (ping_date)
COMMENT 'Silver GPS pings. Null-island and >200km/h rows dropped at the constraint; late-arriving rows kept and measured, never reordered away.'
AS
SELECT
    vehicle_id,
    shipment_ids,
    ts,
    ingest_ts,
    CAST(unix_timestamp(ingest_ts) - unix_timestamp(ts) AS INT) AS arrival_lag_s,
    (unix_timestamp(ingest_ts) > unix_timestamp(ts))            AS arrived_out_of_order,
    lat,
    lon,
    speed_kmh,
    heading,
    odometer_km,
    ignition_on,
    CAST(ts AS DATE) AS ping_date
FROM bronze.gps_pings
-- @@

-- ---------------------------------------------------------------------
-- 2/8  silver.scan_events_clean
--      Fault handling: DEDUPE. ~2% of scans were emitted 2–3× with an
--      identical natural key (shipment_id, scan_type, scan_ts) and a
--      suffixed event_id. ORDER BY event_id keeps the ORIGINAL, because
--      a copy is always '<original>-D1'/'-D2' and sorts after it — so
--      the survivor is deterministic and explainable, not "whichever
--      row Spark saw first".
--      `n_raw_copies` KEEPS THE EVIDENCE. A dedupe that leaves no trace
--      cannot be shown to have done anything.
-- ---------------------------------------------------------------------
CREATE OR REPLACE MATERIALIZED LAKE VIEW silver.scan_events_clean (
    CONSTRAINT scan_type_known CHECK (scan_type IN ('pickup','depot_in','depot_out','delivered')) ON MISMATCH DROP,
    CONSTRAINT scan_has_shipment CHECK (shipment_id IS NOT NULL) ON MISMATCH FAIL,
    CONSTRAINT scan_has_event_time CHECK (scan_ts IS NOT NULL) ON MISMATCH FAIL
)
COMMENT 'Silver scan events, deduplicated on the natural key (shipment_id, scan_type, scan_ts). n_raw_copies preserves how many copies Bronze held.'
AS
SELECT
    event_id,
    shipment_id,
    scan_type,
    scan_ts,
    ingest_ts,
    CAST(unix_timestamp(ingest_ts) - unix_timestamp(scan_ts) AS INT) AS arrival_lag_s,
    (unix_timestamp(ingest_ts) - unix_timestamp(scan_ts) > 300)      AS arrived_late,
    depot_id,
    vehicle_id,
    n_raw_copies,
    CAST(scan_ts AS DATE) AS scan_date
FROM (
    SELECT
        event_id, shipment_id, scan_type, scan_ts, ingest_ts, depot_id, vehicle_id,
        ROW_NUMBER() OVER (PARTITION BY shipment_id, scan_type, scan_ts ORDER BY event_id) AS rn,
        COUNT(*)     OVER (PARTITION BY shipment_id, scan_type, scan_ts)                   AS n_raw_copies
    FROM bronze.scan_events
) t
WHERE rn = 1
-- @@

-- ---------------------------------------------------------------------
-- 3/8  silver.dq_observations
--      The DQ checks, PERSISTED — §7's exit criterion asks for evidence
--      against the dirty-data layer, and evidence that lives only in a
--      cell's output is not persisted.
--      Each row counts one injected fault AS IT SITS IN BRONZE. Compare
--      against `_manifest.fault_log_json`, which records what the
--      GENERATOR emitted. The two are equal only when the live replay
--      has run; with Cell 7 skipped, Bronze holds the backfill portion
--      of gps_pings/scan_events only, so these counts are legitimately
--      LOWER. The notebook checks the right one of those two rules and
--      says which.
-- ---------------------------------------------------------------------
CREATE OR REPLACE MATERIALIZED LAKE VIEW silver.dq_observations (
    CONSTRAINT dq_rule_named CHECK (rule_name IS NOT NULL) ON MISMATCH FAIL,
    CONSTRAINT dq_count_non_negative CHECK (n_observed >= 0) ON MISMATCH FAIL
)
COMMENT 'One row per injected data-quality fault, counted as it sits in Bronze. Compare with _manifest.fault_log_json.'
AS
SELECT 'duplicate_scan_events' AS rule_name, 'scan_events' AS stream,
       'copies beyond the first sharing (shipment_id, scan_type, scan_ts)' AS what_it_counts,
       CAST(COALESCE(SUM(n_copies - 1), 0) AS BIGINT) AS n_observed
FROM (SELECT COUNT(*) AS n_copies FROM bronze.scan_events
      GROUP BY shipment_id, scan_type, scan_ts) d
UNION ALL
SELECT 'late_arriving_scans', 'scan_events',
       'scans whose ingest_ts is more than 5 minutes after scan_ts',
       CAST(COUNT(*) AS BIGINT)
FROM bronze.scan_events WHERE unix_timestamp(ingest_ts) - unix_timestamp(scan_ts) > 300
UNION ALL
SELECT 'out_of_order_gps_pings', 'gps_pings',
       'pings whose ingest_ts is later than their event time ts',
       CAST(COUNT(*) AS BIGINT)
FROM bronze.gps_pings WHERE unix_timestamp(ingest_ts) > unix_timestamp(ts)
UNION ALL
SELECT 'null_island_pings', 'gps_pings',
       'pings at exactly (0,0) — dropped by silver.gps_pings_clean',
       CAST(COUNT(*) AS BIGINT)
FROM bronze.gps_pings WHERE lat = 0 AND lon = 0
UNION ALL
SELECT 'impossible_speed_pings', 'gps_pings',
       'pings reporting speed_kmh > 200 — dropped by silver.gps_pings_clean',
       CAST(COUNT(*) AS BIGINT)
FROM bronze.gps_pings WHERE speed_kmh > 200
-- @@

-- ---------------------------------------------------------------------
-- 4/8  silver.shipment_status
--      The shipment-status table the contract's pitch names. One row per
--      shipment: the header from Bronze, the lifecycle from the
--      DEDUPLICATED scans, and a derived current status.
--      Ordering discipline: every timestamp below is aggregated over
--      `scan_ts` (business event time). `ingest_ts` is carried only as
--      `max_arrival_lag_s`, so a late-arriving scan can never make a
--      shipment read as stuck at a depot.
-- ---------------------------------------------------------------------
CREATE OR REPLACE MATERIALIZED LAKE VIEW silver.shipment_status (
    CONSTRAINT status_known CHECK (current_status IN ('created','picked_up','at_depot','in_transit','delivered')) ON MISMATCH FAIL,
    CONSTRAINT status_has_shipment CHECK (shipment_id IS NOT NULL) ON MISMATCH FAIL,
    CONSTRAINT status_service_level_known CHECK (service_level IN ('next_day','two_day','economy')) ON MISMATCH DROP
)
COMMENT 'One row per shipment: header + lifecycle derived from deduplicated scans, ordered by business event time.'
AS
SELECT
    f.shipment_id,
    f.trip_id,
    f.route_id,
    f.vehicle_id,
    f.driver_id,
    f.depot_origin,
    f.depot_destination,
    f.service_level,
    f.pickup_ts,
    f.promised_delivery_ts,
    f.actual_delivery_ts,
    f.weight_kg,
    f.parcel_count,
    f.is_late,
    CAST((unix_timestamp(f.actual_delivery_ts) - unix_timestamp(f.promised_delivery_ts)) / 60.0 AS DOUBLE) AS delivery_delta_min,
    CAST((unix_timestamp(f.promised_delivery_ts) - unix_timestamp(f.pickup_ts)) / 3600.0 AS DOUBLE)        AS promised_transit_h,
    CAST(f.pickup_ts AS DATE) AS pickup_date,
    CAST(f.actual_delivery_ts AS DATE) AS delivery_date,
    s.n_scans,
    s.first_pickup_scan_ts,
    s.last_depot_in_ts,
    s.last_depot_out_ts,
    s.delivered_scan_ts,
    COALESCE(s.max_arrival_lag_s, 0) AS max_arrival_lag_s,
    CASE
        WHEN s.delivered_scan_ts IS NOT NULL THEN 'delivered'
        WHEN s.last_depot_out_ts IS NOT NULL
             AND (s.last_depot_in_ts IS NULL OR s.last_depot_out_ts > s.last_depot_in_ts) THEN 'in_transit'
        WHEN s.last_depot_in_ts IS NOT NULL THEN 'at_depot'
        WHEN s.first_pickup_scan_ts IS NOT NULL THEN 'picked_up'
        ELSE 'created'
    END AS current_status
FROM bronze.fact_shipment f
LEFT JOIN (
    SELECT
        shipment_id,
        COUNT(*) AS n_scans,
        MIN(CASE WHEN scan_type = 'pickup'    THEN scan_ts END) AS first_pickup_scan_ts,
        MAX(CASE WHEN scan_type = 'depot_in'  THEN scan_ts END) AS last_depot_in_ts,
        MAX(CASE WHEN scan_type = 'depot_out' THEN scan_ts END) AS last_depot_out_ts,
        MAX(CASE WHEN scan_type = 'delivered' THEN scan_ts END) AS delivered_scan_ts,
        MAX(arrival_lag_s) AS max_arrival_lag_s
    FROM silver.scan_events_clean
    GROUP BY shipment_id
) s ON s.shipment_id = f.shipment_id
-- @@

-- ---------------------------------------------------------------------
-- 5/8  silver.vehicle_hourly_telemetry
--      Per vehicle per hour, from the cleaned pings.
--
--      THIS VIEW STILL DOES NOT ASSERT A DISTANCE, and the history is why.
--      v1 computed `km_travelled` as max_by(odometer_km, ts) - min_by(...),
--      which assumes a per-VEHICLE cumulative odometer. Measured on the tenant:
--      2,667 hours negative, 1,476 over 500 km, range -4,326.3 to +5,504.9,
--      and `telem_distance_sane ON MISMATCH DROP` silently removed 4,143 of
--      12,223 rows (33.9%).
--      v2 summed only POSITIVE consecutive deltas, still `PARTITION BY
--      vehicle_id` alone, on the theory that the odometer restarts per trip,
--      and promised the constraint "cannot fire for any physically possible
--      hour". **It fired on the next run.** Root cause: `LAG(odometer_km)
--      OVER (PARTITION BY vehicle_id ORDER BY ts)` alternates between every
--      concurrent trip a vehicle is party to (up to 17 per vehicle-hour,
--      §13d) instead of following one continuous odometer series.
--      v3 (Session 5) windowed `LAG` by `PARTITION BY (vehicle_id,
--      shipment_ids)` instead, on the theory that this stops the LAG
--      crossing a concurrent-trip boundary, and re-added a hard
--      `telem_distance_sane CHECK (km_travelled BETWEEN 0 AND 500) ON
--      MISMATCH FAIL`. **Run against the tenant 2026-08-21: still fires**,
--      at statement 5/8, after `gps_pings_clean`, `scan_events_clean`,
--      `dq_observations`, and `shipment_status` had already been created.
--      The partition fix is real -- it does stop the LAG alternating across
--      *different* shipment_ids sets -- but it does not explain away every
--      violating hour, so a THIRD distance model is now refuted by
--      measurement rather than assumed correct because the reasoning sounded
--      right. Two wrong guesses about one column was already enough; three
--      is conclusive that this project does not yet understand this
--      estate's odometer well enough to assert a bound on it.
--
--      So v4 (this version) keeps v3's partition improvement -- it is a
--      genuine fix and there is no reason to revert it -- but goes back to
--      PUBLISHING THE EVIDENCE INSTEAD OF ASSERTING A MODEL, the same
--      posture v2's post-mortem adopted. `odo_gain_km` is descriptive and
--      carries no constraint; `n_odometer_decreases`, `odometer_min_km`,
--      `odometer_max_km` and `n_distinct_ping_groups` (distinct
--      `shipment_ids` seen in the hour) are what a future attempt reasons
--      from. **Open question, record it, do not fix it here:** why can
--      `odo_gain_km` still exceed a generous 500 km/hour bound even once the
--      LAG never crosses a concurrent-trip boundary? Candidates nobody has
--      checked yet: `shipment_ids` itself churning within one physical trip
--      (so one continuous drive is spread across several "partitions", each
--      restarting the LAG and each contributing its own positive gain), or
--      an odometer unit/scale issue independent of partitioning. This sits
--      beside the 17-concurrent-trip-groups question (also §13d) as a second
--      open structural question about how this estate's trip/shipment model
--      actually behaves.
--
--      Both constraints below are ON MISMATCH FAIL and neither can fire:
--      `vehicle_id` is the GROUP BY key and `n_pings` is COUNT(*) over a
--      non-empty group. **No row in this view is dropped by a rule whose
--      model is unproven.** The ordering discipline still holds: the LAG is
--      ordered by EVENT time, and with ~3% of pings arriving late, ordering
--      by arrival would give different answers for every column derived
--      from it.
-- ---------------------------------------------------------------------
CREATE OR REPLACE MATERIALIZED LAKE VIEW silver.vehicle_hourly_telemetry (
    CONSTRAINT telem_has_vehicle CHECK (vehicle_id IS NOT NULL) ON MISMATCH FAIL,
    CONSTRAINT telem_hour_has_pings CHECK (n_pings > 0) ON MISMATCH FAIL
)
COMMENT 'Vehicle-hour telemetry aggregated by EVENT time. v4: LAG(odometer_km) is windowed PARTITION BY (vehicle_id, shipment_ids), not vehicle_id alone, so the series never crosses a concurrent-trip boundary (the v1/v2 defect) -- but a hard distance bound (v3) was refuted by tenant measurement even with this partition, so this view publishes odometer evidence rather than asserting a distance. Three models for this column have now been refuted on this estate; see mlv/P26_MLV_LAYER.sql.'
AS
SELECT
    vehicle_id,
    DATE_TRUNC('HOUR', ts) AS ping_hour,
    CAST(ts AS DATE)       AS ping_date,
    COUNT(*)                                             AS n_pings,
    COUNT(DISTINCT shipment_ids)                         AS n_distinct_ping_groups,
    SUM(CASE WHEN arrived_out_of_order THEN 1 ELSE 0 END) AS n_out_of_order,
    MAX(arrival_lag_s)                                   AS max_arrival_lag_s,
    MIN(ts)                                              AS first_ping_ts,
    MAX(ts)                                              AS last_ping_ts,
    ROUND(SUM(CASE WHEN odo_delta > 0 THEN odo_delta ELSE 0 END), 1) AS odo_gain_km,
    SUM(CASE WHEN odo_delta < 0 THEN 1 ELSE 0 END)       AS n_odometer_decreases,
    ROUND(MIN(odometer_km), 1)                           AS odometer_min_km,
    ROUND(MAX(odometer_km), 1)                           AS odometer_max_km,
    ROUND(AVG(speed_kmh), 1)                             AS avg_speed_kmh,
    MAX(speed_kmh)                                       AS max_speed_kmh,
    SUM(CASE WHEN ignition_on THEN 1 ELSE 0 END)         AS n_pings_moving
FROM (
    SELECT vehicle_id, ts, speed_kmh, ignition_on, arrived_out_of_order, arrival_lag_s,
           shipment_ids, odometer_km,
           odometer_km - LAG(odometer_km) OVER (PARTITION BY vehicle_id, shipment_ids ORDER BY ts) AS odo_delta
    FROM silver.gps_pings_clean
) t
GROUP BY vehicle_id, DATE_TRUNC('HOUR', ts), CAST(ts AS DATE)
-- @@

-- 6/8  gold.route_performance
--      The route-performance table the contract's pitch names.
--      One row per route per delivery date.
-- ---------------------------------------------------------------------
CREATE OR REPLACE MATERIALIZED LAKE VIEW gold.route_performance (
    CONSTRAINT route_perf_rate_in_range CHECK (late_rate >= 0 AND late_rate <= 1) ON MISMATCH FAIL,
    CONSTRAINT route_perf_has_date CHECK (delivery_date IS NOT NULL) ON MISMATCH DROP
)
PARTITIONED BY (delivery_date)
COMMENT 'Route performance by delivery date: volume, on-time rate, delay distribution.'
AS
SELECT
    s.route_id,
    r.origin_depot,
    r.destination_depot,
    r.road_class,
    r.distance_km,
    r.planned_duration_min,
    COUNT(*)                                                        AS n_shipments,
    SUM(CASE WHEN s.is_late THEN 1 ELSE 0 END)                      AS n_late,
    ROUND(AVG(CASE WHEN s.is_late THEN 1.0 ELSE 0.0 END), 4)        AS late_rate,
    ROUND(AVG(s.delivery_delta_min), 1)                             AS avg_delivery_delta_min,
    ROUND(percentile_approx(s.delivery_delta_min, 0.9), 1)          AS p90_delivery_delta_min,
    ROUND(AVG(s.promised_transit_h), 2)                             AS avg_promised_transit_h,
    COUNT(DISTINCT s.vehicle_id)                                    AS n_vehicles,
    COUNT(DISTINCT s.trip_id)                                       AS n_trips,
    s.delivery_date
FROM silver.shipment_status s
JOIN bronze.dim_route r ON r.route_id = s.route_id
WHERE s.delivery_date IS NOT NULL
GROUP BY s.route_id, r.origin_depot, r.destination_depot, r.road_class,
         r.distance_km, r.planned_duration_min, s.delivery_date
-- @@

-- ---------------------------------------------------------------------
-- 7/8  gold.depot_throughput
--      One row per depot per scan date. Reads the DEDUPLICATED scans —
--      on the raw Bronze table every count here would be ~2% high.
-- ---------------------------------------------------------------------
CREATE OR REPLACE MATERIALIZED LAKE VIEW gold.depot_throughput (
    CONSTRAINT depot_tp_has_depot CHECK (depot_id IS NOT NULL) ON MISMATCH DROP,
    CONSTRAINT depot_tp_counts_sane CHECK (n_scans >= n_distinct_shipments) ON MISMATCH FAIL
)
PARTITIONED BY (scan_date)
COMMENT 'Depot throughput by day from deduplicated scans, with utilisation against declared capacity.'
AS
SELECT
    e.depot_id,
    d.depot_name,
    d.is_hub,
    d.capacity_parcels_per_day,
    COUNT(*)                                                     AS n_scans,
    COUNT(DISTINCT e.shipment_id)                                AS n_distinct_shipments,
    SUM(CASE WHEN e.scan_type = 'depot_in'  THEN 1 ELSE 0 END)   AS n_depot_in,
    SUM(CASE WHEN e.scan_type = 'depot_out' THEN 1 ELSE 0 END)   AS n_depot_out,
    SUM(CASE WHEN e.scan_type = 'pickup'    THEN 1 ELSE 0 END)   AS n_pickup,
    SUM(CASE WHEN e.arrived_late THEN 1 ELSE 0 END)              AS n_scans_arriving_late,
    ROUND(COUNT(DISTINCT e.shipment_id) / NULLIF(d.capacity_parcels_per_day, 0), 4) AS utilisation_frac,
    e.scan_date
FROM silver.scan_events_clean e
JOIN bronze.dim_depot d ON d.depot_id = e.depot_id
WHERE e.depot_id IS NOT NULL
GROUP BY e.depot_id, d.depot_name, d.is_hub, d.capacity_parcels_per_day, e.scan_date
-- @@

-- ---------------------------------------------------------------------
-- 8/8  gold.shipment_features
--      The Phase 4 feature table. `is_late` is the LABEL; everything
--      else is knowable at pickup time or is a property of the network.
--
--      READ THE COLUMN LIST AS A NEGATIVE STATEMENT TOO. There is no
--      congestion_hit, no backlog_hit, no congestion_overlap_frac, no
--      episode_id and nothing derived from them. `dim_trip`, which is
--      the only table that ever held those flags, is not written to
--      Bronze at all, so this is enforced by the estate's shape and not
--      only by this file's discipline.
--
--      `delivery_delta_min` and `actual_delivery_ts` are deliberately
--      ABSENT: both leak the label.
--
--      AMENDED 2026-08-21 AFTER THE FIRST TENANT RUN. The first version
--      carried `CONSTRAINT feat_promised_transit_positive CHECK
--      (promised_transit_h > 0) ON MISMATCH DROP`, and it dropped 239 of
--      25,000 shipments. **All 239 were LATE** -- necessarily so, because a
--      promise at or before pickup cannot be met -- so the drop removed a
--      100%-positive subgroup and moved the label rate from Bronze's 0.0960
--      to 0.0873, a 9% relative loss of the positive class, silently.
--      A DQ constraint that biases a label is worse than no constraint.
--      The rows are kept and flagged instead: `has_degenerate_promise`.
--      **Phase 4 must cohort on that flag** -- those 239 are trivially
--      predictable and would inflate any recall figure that included them
--      unlabelled (the P25 maturity-cohort lesson, in a new costume).
--      Root cause is upstream and is a GENERATOR finding: Session 3's SLA
--      recalibration (`SLA_EXTRA_HOURS` 0/8/20, `SLA_BUFFER_FACTOR`
--      U(1.06,1.26)) leaves 0.96% of shipments promised at or before pickup.
--      The 54-configuration sweep scored late_rate and attribution and never
--      looked at promise validity. Recorded, NOT regenerated: the frozen
--      figures are confirmed twice on two runtimes, and re-tuning is
--      forbidden (Session 4 kickoff, "Settled").
-- ---------------------------------------------------------------------
CREATE OR REPLACE MATERIALIZED LAKE VIEW gold.shipment_features (
    CONSTRAINT feat_has_shipment CHECK (shipment_id IS NOT NULL) ON MISMATCH FAIL,
    CONSTRAINT feat_label_present CHECK (is_late IS NOT NULL) ON MISMATCH FAIL,
    CONSTRAINT feat_promise_flagged CHECK (has_degenerate_promise IS NOT NULL) ON MISMATCH FAIL
)
COMMENT 'Phase 4 feature table. is_late is the label. Contains no injected-truth column: dim_trip is never landed in Bronze.'
AS
SELECT
    s.shipment_id,
    s.route_id,
    s.vehicle_id,
    s.driver_id,
    s.depot_origin,
    s.depot_destination,
    s.service_level,
    s.weight_kg,
    s.parcel_count,
    s.promised_transit_h,
    (s.promised_transit_h <= 0) AS has_degenerate_promise,
    s.pickup_date,
    HOUR(s.pickup_ts)      AS pickup_hour,
    DAYOFWEEK(s.pickup_ts) AS pickup_dow,
    cal.is_weekend,
    cal.is_public_holiday,
    r.distance_km,
    r.planned_duration_min,
    r.road_class,
    r.n_waypoints,
    ROUND(r.distance_km / NULLIF(r.planned_duration_min / 60.0, 0), 1) AS planned_avg_speed_kmh,
    o.is_hub                    AS origin_is_hub,
    o.capacity_parcels_per_day  AS origin_capacity_parcels_per_day,
    v.vehicle_type,
    v.capacity_parcels          AS vehicle_capacity_parcels,
    v.model_year                AS vehicle_model_year,
    dr.tenure_days              AS driver_tenure_days,
    s.n_scans,
    s.max_arrival_lag_s,
    s.is_late
FROM silver.shipment_status s
JOIN bronze.dim_route   r  ON r.route_id   = s.route_id
JOIN bronze.dim_vehicle v  ON v.vehicle_id = s.vehicle_id
JOIN bronze.dim_driver  dr ON dr.driver_id = s.driver_id
JOIN bronze.dim_depot   o  ON o.depot_id   = s.depot_origin
LEFT JOIN bronze.dim_calendar cal ON cal.date = CAST(s.pickup_ts AS DATE)
