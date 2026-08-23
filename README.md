# VeloTrack — live logistics and fleet telemetry on Microsoft Fabric

**A parcel-logistics operator's live fleet platform — Eventstream to declarative Materialized Lake
Views to a self-scoring ML model, with an agent layer answering ops questions from the same tables
the report reads.**

Roughly 120 vehicles across 8 depots and 15 routes are watched live rather than the next morning.
GPS pings and depot scan events stream through a Fabric Eventstream into OneLake; **eight declarative
Materialized Lake Views — three Silver, five Gold — do the entire transformation layer**, with no
Spark notebook orchestrating Bronze→Silver→Gold. A scoring notebook grades every active shipment's
late-delivery risk on a strict train/score split. A Direct Lake model and a five-page report read the
same Gold tables an Ontology binds to, and when the Data Agent this project wanted turned out to be
unsupported on this tenant's trial SKU, an OperationsAgent substituted in the same session, at zero
build cost.

**→ [Read the guided rebuild walkthrough](https://biventure2025.github.io/velotrack-live-logistics-fabric/docs/guide.html)** —
plain English, no prior Fabric experience assumed.

## Get the code

```bash
git clone https://github.com/BIVenture2025/velotrack-live-logistics-fabric.git
```

or download the archive directly:
**[velotrack-live-logistics-fabric-main.zip](https://github.com/BIVenture2025/velotrack-live-logistics-fabric/archive/refs/heads/main.zip)**

---

## What is unusual about this build

| | |
|---|---|
| **No Spark ETL in the transformation layer** | Eight declarative Materialized Lake Views — `CREATE MATERIALIZED VIEW ... AS SELECT` — do Silver and Gold. Only two notebooks exist in the whole build: the generator/backfill notebook and the ML scoring notebook |
| **A Data Agent killed on capacity, an OperationsAgent substituted the same session** | `UnsupportedCapacitySKU: FTL64 SKU Not Supported`, control-tested against a working item type to confirm it was the SKU and not a config mistake. The kill criterion was written before the build started, and it fired exactly as designed |
| **The estate is its own CI/CD demo** | Every item — Eventstream, Lakehouse, Variable Library, semantic model — is defined on disk in a Git-integrated folder and deployed from there, not hand-clicked in the portal |
| **The failures are published** | A live-replay leg of the pipeline posts cleanly, the stream's own monitor confirms receipt, and Bronze never reflects it — an open, unexplained defect, not a hidden one. See *What this does not do* |

## The estate, in numbers

| | |
|---|--:|
| Shipments (dev scale) | **25,000** |
| GPS pings (backfill) | **3,438,350** |
| Vehicles · depots · routes | ~120 · 8 · 15 |
| Materialized Lake Views (Silver + Gold) | **3 + 5 = 8** |
| Late-delivery rate | **9.60%** — cross-verified 3 independent ways |
| Semantic model | 4 Direct Lake tables · **29 measures** · 0 errors, both validators |
| Report | **5 pages, 53 visuals**, 0 errors first pass (engine linter + official PBIR CLI) |
| Ontology | 12/12 parts semantically verified on read-back |
| Notebooks, whole build | **2** (generator/backfill, ML scoring) |

Every figure above traces to a live query, a file read, or an explicit forward-estimate label — see
[`docs/POST_MORTEM.md`](docs/POST_MORTEM.md) §3 for the full count-by-count reconciliation.

## Repository layout

| Folder | What is in it |
|---|---|
| `notebooks/` | the 11-module event generator (seeded, versioned, byte-reproducible), the backfill/replay and loader notebooks, the ML scoring notebook, and the tools that build/deploy them |
| `mlv/` | `P26_MLV_LAYER.sql` — the entire Silver+Gold transformation layer, declaratively |
| `model/` | the semantic model's own `.tmdl` definition, pulled live from the running service — see `model/MODEL_NOTES.md` for how to point it at your own tenant |
| `tests/` | the fake-Spark test harness that caught four real defects in the scoring notebook before it ever touched the tenant |
| `docs/` | architecture, outcome contract, post-mortem, plan-vs-actual, cost analysis, closure — and the guide |

The entry points, if you only open three: `notebooks/generator/run.py` builds the estate,
`mlv/P26_MLV_LAYER.sql` is the entire transformation layer, and `notebooks/NB_P26_Score_Late_Risk.ipynb`
is the part that makes this more than a dashboard.

## Rebuild it

You need a Fabric trial on a **work or school** account — a personal Microsoft account cannot
activate one.

```bash
cd velotrack-live-logistics-fabric
pip install -r notebooks/requirements.txt   # if present; else see notebooks/GENERATOR_SPEC.md §8
python -m generator.run --seed <your-seed> --out ./output
```

Then follow the [guided walkthrough](https://biventure2025.github.io/velotrack-live-logistics-fabric/docs/guide.html).
**Everything the guide tells you to run is in this repository**, with this tenant's own workspace and
lakehouse identifiers replaced by placeholders where they appear — checked mechanically, not by eye.

## What this does not do

- **The live-replay leg of the Eventstream→Bronze path was never reconciled.** 324,854 events posted
  cleanly, the Eventstream's own monitor confirmed receipt and forward, and Bronze still showed
  backfill-only counts. Four independent checks pointed at a gap inside the write path itself. Open,
  not explained away.
- **The OperationsAgent's `Generate playbook` action fails reproducibly (3/3) for an undiagnosed
  reason.** The 5 scripted ops questions it was meant to answer are answered correctly — but
  DAX-verified against the model directly, not agent-exercised, because the agent action that would
  have exercised them does not work. The agent-config surface is opaque to both the accessibility
  tree and this project's own network/console capture tools, so the cause could not be isolated.
- **The real-tenant model AUC was never retrieved.** Only an offline proxy (0.9763) is documented.
- **The project's own central question — whether authoring definitions offline and deploying via a
  file-based channel is actually faster than the previous project's build — could not be answered.**
  The channel it depends on (`deploy_items.py` / `fab` via `az login`) was never reachable from any
  session's actual tooling; every item in this repository was deployed through Fabric Core MCP
  instead. The session-count increase against the prior project's baseline (10 vs. 8) measures defect
  discovery in Phase 4, not the channel this project set out to test.
- **The data is invented.** VeloTrack Logistics is fictional. The shape is realistic; no figure
  represents a real fleet, shipment, driver or depot, and every injected element — including the
  late-delivery episodes used to test the scoring model — is declared in
  [`notebooks/GENERATOR_SPEC.md`](notebooks/GENERATOR_SPEC.md).
- **Trial capacity only**, on a 20-day Fabric trial. Nothing here says what this would cost to run in
  production.

## The write-ups

| | |
|---|---|
| [Guided walkthrough](https://biventure2025.github.io/velotrack-live-logistics-fabric/docs/guide.html) | How to build it, step by step, with the traps already found |
| [Architecture](https://biventure2025.github.io/velotrack-live-logistics-fabric/docs/ARCHITECTURE.html) | What connects to what, and why |
| [Closure analysis](https://biventure2025.github.io/velotrack-live-logistics-fabric/docs/CLOSURE.html) | What it cost, what drifted, what broke, and what the numbers rest on |
| [`docs/OUTCOME_CONTRACT.md`](docs/OUTCOME_CONTRACT.md) | What "done" meant, written before the build, revised in place as gates closed |
| [`docs/POST_MORTEM.md`](docs/POST_MORTEM.md) | Phase by phase — including the four defects the test harness caught before the tenant did |
| [`docs/PLAN_VS_ACTUAL.md`](docs/PLAN_VS_ACTUAL.md) | Every contracted outcome classified against what was actually delivered |
| [`docs/DO_BETTER.md`](docs/DO_BETTER.md) | Ranked, with the evidence for each |
| [`docs/COST_ANALYSIS.md`](docs/COST_ANALYSIS.md) | 10 sessions, 16.6 active hours, 2% browser share — read the floor caveats before the totals |

---

Built by **Yeong Wai Son**. Questions, corrections, or if you get further than I did — particularly on
the live-replay write path or the `Generate playbook` failure — I would genuinely like to hear about
it: **waisonyeong@gmail.com**
