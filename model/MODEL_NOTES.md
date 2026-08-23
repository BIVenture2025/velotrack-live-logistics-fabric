# Model notes — SM_VeloTrack_DirectLake

**Pulled from the live service, not hand-maintained.** These `.tmdl` files are the semantic model's
own definition, retrieved via `Fabric_Core_MCP.get_item_definition(Format="TMDL")` against
`SM_VeloTrack_DirectLake` (workspace `VeloTrack-Dev`) on 2026-08-23 — the same route this project's
own rule requires for anything over ~8KB (author/read via a file-based channel, never hand-transcribe).
There is no separate hand-authored `.tmdl` source anywhere in this project: every measure was added
directly against the live model over XMLA/TOM, per `OUTCOME_CONTRACT.md` §3 row 5 ("Measures via
XMLA/TMDL, never portal-typed"), so this pulled copy **is** the source of truth, not a mirror of one.

## Shape

Four Direct Lake tables, all reading `gold.*` in `LH_VeloTrack` directly — no import, no refresh,
no Gold-beneath-Gold layer:

| Table | Measures | What it reads |
|---|---:|---|
| `shipment_features` | 12 | `gold.shipment_features` — one row per shipment, the late/on-time story |
| `route_performance` | 4 | `gold.route_performance` — one row per route per delivery date |
| `depot_throughput` | 3 | `gold.depot_throughput` — one row per depot per scan date |
| `shipment_risk_scores` | 9 | `gold.shipment_risk_scores` — the scoring notebook's own output table |

**29 measures total** — the contract committed to ~20; the other 9 (all on `shipment_risk_scores`)
were an explicit, contract-permitted addition made once that table existed, since the original
20-measure plan predates the scoring notebook landing (see `docs/POST_MORTEM.md` §3, item 4).

## Rebuilding this yourself

1. Create the four tables as Direct Lake entities against `LH_VeloTrack`'s `gold` schema — the
   `partition` block in each table's `.tmdl` names the exact `entityName`/`schemaName` the model
   expects (`expressionSource: 'DirectLake - LH_VeloTrack'`, defined once in `expressions.tmdl`).
2. Add the measures. They are portable DAX with **one exception**: `expressions.tmdl` embeds this
   tenant's own OneLake path (`https://onelake.dfs.fabric.microsoft.com/<workspaceId>/<lakehouseId>/…`)
   — replace both GUIDs with your own workspace's and lakehouse's before importing.
3. Every measure carries a `displayFolder` (`01 Volume & Risk` / `02 Routes` / `03 Depots` / `04 Risk`)
   — these are the report's own field-list grouping, not decoration; keep them if you want the report
   pages to bind cleanly.
4. Validate both ways this project did: the engine's own linter, and the official
   `powerbi-report-author validate` CLI — 0 errors on both, first pass, per `docs/POST_MORTEM.md`.

## What this folder does not contain

No `.pbix`, no report layout — those are `docs/ARCHITECTURE.html` (the platform picture) and the
`.pbip`/PBIR definition inside the live workspace, which this repository does not mirror (the report's
own JSON is generation output, not hand-authored source — regenerating it is `PBIP_BUILDER_SKILL.md`
territory, not this repo's scope). What's here is the part someone rebuilding the *model* actually
needs: the tables, the measures, the DAX.
