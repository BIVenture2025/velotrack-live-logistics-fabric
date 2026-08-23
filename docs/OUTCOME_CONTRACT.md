# Outcome Contract — Project 26

**Fabric E2E Live Logistics & Fleet Telemetry — VeloTrack Logistics (fictional)**
**Rev 2 — 2026-08-20, Session 1.** Changes from Rev 1: trial expiry corrected from a fresh
banner reading (§4) · Data Agent **killed on capacity SKU**, replaced by OperationsAgent (§3 #7) ·
Ontology **gated PASS**, and its kill criterion recorded as unsound (§3 #6) · MLV still open, and
**probe v1's FAIL is withdrawn as a probe defect** (§3 #3) · export dates pulled forward one day
(§6, §7).

Type D (platform build) · opened 2026-08-20 · Skill 8 Step 0 · intake answered by the user
2026-08-20 (scenario, purpose, trial window, scale — all four recorded below, none inferred).

Re-read this file at the **start of every session** and report plan-versus-built in one line
before doing anything else.

**This is the first project of the deployment-channel era** (Skill 8 amendment 2026-08-20):
author definitions on disk → deploy via `deploy_items.py` / Fabric Core MCP → verify by query.
Part of this project's stated purpose is to MEASURE whether that loop compresses build time
against the P25 baseline.

---

## 1. What does *done* look like?

> A parcel-logistics operator watches its fleet live. GPS pings and depot scan events stream
> through an Eventstream into OneLake; declarative Materialized Lake Views turn the raw feed into
> shipment-status and route-performance tables with no hand-orchestrated Spark ETL; an ML model
> scores every active shipment's late-delivery risk; a Direct Lake model and a four-page report
> show the network live; and an ontology + Data Agent on top means an ops manager can *ask*
> "where is order X, and which routes are slipping today?" and get a grounded answer. The whole
> estate deploys from a Git-integrated folder of item definitions in one command.

The last sentence is the pitch this time: **the estate is its own CI/CD demo.**

## 2. What is this for?

**Portfolio piece #4** — public-facing: GitHub repo, rebuild guide, pitch deck, portfolio card
(same closure/publishing chain as P23–P25, Skills 10 then 9). Data synthetic and declared.
The component list is part of the point — it closes the engine's four biggest gaps in one story:
**Eventstream · Materialized Lake Views · ML scoring · Fabric IQ (ontology + agent)**.

## 3. Components — non-negotiable vs nice-to-have

**Availability gate status — ALL 7 RESOLVED, 2026-08-20 (Sessions 0 and 1).**
Eventstream ✓ · OperationsAgent ✓ · GraphModel ✓ · MLModel ✓ · **Ontology ✓** · **Materialized
Lake Views ✓** · **DataAgent ✗ KILLED on capacity SKU → OperationsAgent substitutes.**
Every type created and read back on this tenant (trial FTL64, Malaysia West). **No component
remains ungated, and no component was lost.**

**Non-negotiable (the build fails without these):**

| # | Component | Gate status | Note |
|---|---|---|---|
| 1 | **Eventstream ×1** (GPS pings + scan events, multiplexed) | ✓ PROBED | The P25 gap, closed first. A 2nd stream is nice-to-have |
| 2 | **Lakehouse** `LH_VeloTrack` — Bronze landing from the Eventstream | ✓ (P23-proven type) | Schema-enabled |
| 3 | **Materialized Lake Views** — Silver + Gold, declarative | **✓ PASSED S1** (probe v2, 2026-08-20: unconstrained MLV created + listed + DDL stored + 2 rows read; constraints supported against the OUTPUT schema; negative control reproduced v1's error) | **Kill criterion disarmed.** ≤ 2 notebook cap is safe. Phase 3 notes: Fabric rewrites the stored DDL to a `default.`-prefixed four-part name, and an MLV is a Delta table tagged `xCatalogTableType = MATERIALIZED_LAKE_VIEW` — count the 6–8 views by that tag, not by naming convention |
| 4 | **ML scoring** — late-delivery risk; MLModel + MLExperiment + one scoring notebook | ✓ PROBED (MLModel) | Scores land in Gold; grading discipline per P25 (cohorts, controls, no tuning to the injection) |
| 5 | **Direct Lake semantic model** over Gold, ~20 measures | ✓ (proven type) | Measures via XMLA/TMDL, never portal-typed |
| 6 | **Ontology** bound to the model | **✓ PASSED S1** (created via Core MCP, listed, definition read back, 2026-08-20) | Costs **4 items**: it auto-provisions a Lakehouse, a SQLEndpoint and a GraphModel. **Its Rev 1 kill criterion was unsound** — GraphModel is a *component* of an Ontology, not an alternative. Still open: whether ontology *content* can be authored offline |
| 7 | ~~**Data Agent**~~ → **OperationsAgent** | **✗ KILLED S1** — `UnsupportedCapacitySKU: FTL64 SKU Not Supported`, control-tested against `AISkill` → `InvalidItemType` | **Criterion executed 2026-08-20, zero build hours.** OperationsAgent (✓ probed S0) carries the agent layer. Exit criterion unchanged: 5 scripted ops questions answered correctly. A SKU limit — no channel change fixes it |
| 8 | **Power BI report, 4 pages** live-connected | ✓ | Mockup-first (Skill 0) for all 4 pages |
| 9 | **Variable Library** — FIRST item deployed | ✓ (fabric-cicd type) | Every environment-specific value reads from it |
| 10 | **Git integration** on the workspace from Phase 0 | ✓ (P25-proven) | The repo folder IS the estate |

**Nice-to-have (drop in this order):** 2nd Eventstream (job/depot events) · Activator/Reflex rule
on late-risk spikes · GraphModel route visualisation · Warehouse snapshot for month-end.

**Committed numbers** (drift is measured against these): report pages **4** · measures **20** ·
MLVs **6–8** · notebooks **≤ 2** (generator/replay + ML scoring — the P25 anti-drift cap, held) ·
Eventstream **1** · ML model **1** · ontology **1** · agent **1**.

## 4. Hard constraints

| Constraint | Value | Consequence |
|---|---|---|
| **Trial capacity** | **20 days left**, banner-read **2026-08-20** (Session 1) → expiry **~2026-09-09**. Rev 1 said ~2026-09-10 from a 21-day reading; **one day has been lost**. `list_capacities` confirms the capacity `Active` but **returns no expiry field**, so this stays banner-only and must be re-read every session open | Export checkpoints early: E1 end S3, E2 end S5, E3 end S6 |
| Capacity | `Trial-20260222…` FTL64, Malaysia West, **id `14e682a7-70e3-4636-a78c-76aaa2e11be1`** | All P26 items on this capacity |
| Region/SKU gates | Malaysia West + trial: **no component enters this list ungated** | Session 1 closes the 3 open probes before any build |
| Execution route | **deploy-channel first** (Core MCP in-session · `deploy_items.py` · `fab`); manual import fallback; browser automation stays approval-gated | `az login` needed once on the device for fabric-cicd |
| Sessions | **Compact: 5–7, one per phase** | Session plan below; P24's 16-vs-11 overrun is the cautionary baseline |

## 5. What must be true about the data?

Synthetic, generated, **declared** (repo README + report disclaimer footer, as P23–P25):

- Fleet of ~120 vehicles, ~8 depots, ~15 routes, ~25k shipments over a 30-day window, replayed
  into the Eventstream so the estate is *live*, plus a backfill for history.
- Injected truth for the ML story: late-delivery episodes with known causes (route congestion
  windows, depot backlog days) — **thresholds and features must not be tuned to the injection**
  (P25 rule, held).
- Fixed seed; generator versioned in the repo; must survive a rebuild from empty.
- Dirty-data layer: duplicate scan events and out-of-order GPS pings, so the MLV layer's dedupe
  and ordering logic is real work, not decoration.

## 6. Session plan (compact — 6 planned, 7 is the hard stop)

| Session | Phase | Ends when |
|---|---|---|
| 0 *(this one)* | Phase 0a — contract + gates | Contract written; MCP channel live-fired; 4 of 7 component gates probed |
| **1** *(run)* | Phase 0b + 1 — close gates, scaffold | **Delivered:** Ontology PASS · Data Agent KILLED + criterion executed · banner re-read (20 days) · `VeloTrack-Dev` + `VL_VeloTrack` + `LH_VeloTrack` deployed at 0% browser · generator specified. **Also delivered late in the session:** MLV gate PASSED on probe v2 (**all 7 gates now resolved**) · Git integration connected to `BIVenture2025/velotrack-fabric-estate` `p26/dev` `/fabric`, commit `33a37ae`, serialisation verified type-safe. **Deviation that stands:** 2 items were built before Git |
| 2 | Phase 2 — source + stream | Generator emitting; Eventstream live into Bronze; counts verified by query |
| 3 | Phase 3 — MLV layer | Silver+Gold MLVs built + DQ checks persisted. **→ E1 export** |
| 4 | Phase 4 — ML + model | Scoring in Gold with graded precision/recall (cohorted); semantic model + 20 measures |
| 5 | Phase 5 — IQ + report | Ontology + Data Agent answering 5 scripted questions; 4 report pages at mockup fidelity. **→ E2 export** |
| 6 | Phase 6 — closure + publishing | Skill 10 (C1–C8) then Skill 9 (repo, guide, deck, card). **→ E3 export** |

Session close ritual every time: cost snapshot → `HANDOVER.md` → `00_Plan/SESSIONnn_KICKOFF.md`.

## 7. Exit criteria (graded at close; unchecked lines get reported, not hidden)

- [ ] All 3 open gates probed in Session 1, results + kill-criterion decisions in `Gate_Check_Results.md`
- [ ] Estate deploys from the Git repo folder via `deploy_items.py` — **demonstrated once from scratch**
- [ ] Eventstream live: event counts in Bronze match generator counts, by query
- [ ] MLVs: 6–8 views, lineage visible, dedupe/order logic evidenced against the dirty-data layer
- [ ] ML: late-risk scores graded by maturity cohort; one control that could have refuted the number, run before the number is read
- [ ] Model: 20 measures, every definition read back against a rendered value; both validators 0 errors
- [ ] Agent: 5 scripted ops questions answered correctly, screenshots captured
- [ ] 4 pages at mockup fidelity, first pass
- [ ] E1/E2/E3 exports closed on schedule; E3 before **2026-09-07** (2-day buffer on the corrected 2026-09-09 banner date)
- [ ] Closure C1–C8 + publishing chain complete; lessons dual-written; cost ledger row with basis stated
- [ ] **The era measurement:** sessions used, tool calls, and browser share reported against P25's baseline (8 sessions · 19% browser) — this is the number the deployment-channel era is judged on

## 8. Baseline to beat (P25, measured)

Sessions **8** · browser share **19%** · first-pass validator errors **26** · components **10/11**.
P26 targets: sessions **≤ 6** · browser share **≤ 5%** (the channels exist now) · first-pass
validator errors **≤ 10** · components **10/10 non-negotiable, or every degradation gated and
recorded in the session it happened**.
