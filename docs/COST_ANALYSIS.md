# C8 — Cost Analysis, Project 26 (VeloTrack)

**Tool used:** `capture_session_cost.py --merge`, run this session against a working copy of `_cost/`
with the three superseded mid-session checkpoints removed first (`session-05-start.json`,
`session-09.json`, and the Phase-6-preflight `session-10.json`, each superseded by a later capture of
the identical transcript — see §2) and a fresh final Session 10 snapshot added
(`session-10b.json`, captured as this closure's own last action before the handover, per the
project's session-close ritual). **This is the authoritative merge; the figures below supersede any
hand-computed total drafted earlier in this session** — the tool's own arithmetic, not a manual sum,
is the number of record.

**Gate check (Skill 10 Step 0):** snapshots are present for 10 of 10 sessions with a `_cost/` entry —
**but there is no `session-00.json` for the Phase-0 contract/gates session that preceded Session 1.**
This is a genuine gap, not a floor: the pre-Session-1 work (writing `OUTCOME_CONTRACT.md`, probing 4 of
7 gates) has zero cost data anywhere on disk. Stated here as a finding, per Skill 10 Step 0's own
instruction, rather than estimated into existence.

---

## 1. Every field, every file — verbatim

| File | Session | Phase | `partial` | Compaction boundaries | Turns | Active hours | Cache-read tokens | Tool calls | Models |
|---|---:|---|:---:|---:|---:|---:|---:|---:|---|
| session-01.json | 1 | Phase 0b+1 | false | 0 | 145 | 1.09 | 28,588,842 | 98 | opus |
| session-02.json | 2 | Source+Stream | **true** | 4 | 668 | 3.96 | 145,781,741 | 400 | sonnet |
| session-03.json | 3 | Phase 2 close | false | 0 | 227 | 1.17 | 48,831,235 | 127 | opus |
| session-04.json | 4 | Phase 3 MLV built | false | 0 | 275 | 1.95 | 81,851,841 | 163 | opus |
| session-05-start.json | 5 | Session-start checkpoint | **true** | 1 | 55 | 0.80 | 8,935,749 | 32 | sonnet (synthetic+sonnet) |
| session-05.json | 5 | Live replay + Phase 4 open | **true** | 3 | 339 | 3.20 | 70,829,043 | 187 | sonnet — `browser_pct: 15.5` |
| session-06.json | 6 | Phase 4 | **true** | 1 | 208 | 0.60 | 49,762,673 | 124 | sonnet |
| session-07.json | 7 | Model+Notebook | **true** | 1 | 241 | 1.34 | 53,300,956 | 139 | sonnet |
| session-08.json | 8 | Phase 4 fix + E2 export | **true** | 1 | 236 | 0.68 | 43,151,614 | 142 | sonnet |
| session-09.json | 9 | Phase 5 (early checkpoint) | false | 0 | 55 | 0.08 | 7,153,431 | 42 | sonnet |
| session-09b.json | 9 | Phase 5 (final) | **true** | 3 | 421 | 1.71 | 87,652,907 | 264 | sonnet |
| session-10.json | 10 | Phase 6 preflight (early checkpoint) | false | 0 | 45 | 0.06 | 5,769,348 | 31 | sonnet |

## 2. Superseded checkpoints — do not sum

Two pairs of files point at the **same transcript**, captured at two different points in the same
growing session:

- **`session-05-start.json` / `session-05.json`**: identical transcript path and identical
  `window.first` timestamp; `session-05.json`'s turns (339), records, and byte count strictly contain
  `session-05-start.json`'s (55). `session-05.json` supersedes `session-05-start.json` entirely.
- **`session-09.json` / `session-09b.json`**: same pattern — identical transcript path, identical
  `window.first`; `session-09b.json` (421 turns) strictly supersedes `session-09.json` (55 turns).

**These are checkpoints of the same session at two points in time, not additive segments.** Summing
both members of either pair would double-count the session's first ~55 turns. This document uses only
`session-05.json` and `session-09b.json` for their respective sessions' totals below.

`session-10.json` is itself an early checkpoint (captured at Phase 6 preflight, 45 turns) of the
session still in progress as this document is written — a **final** Session 10 snapshot is captured at
this session's actual close (see the HANDOVER.md this closure produces) and supersedes this row the
same way.

## 3. De-duplicated, merged totals — the authoritative figures (tool output, not hand-computed)

`capture_session_cost.py --merge`, run this session over the de-duplicated 10-file set:

| Metric | Total | Basis |
|---|---:|---|
| Sessions captured | 10 of 10 | tool output header |
| Active working time | **16.6 h over 16 sittings** | tool output |
| Assistant turns | **2,894** | tool output |
| Tool calls | **1,732** | tool output |
| Browser share | **2%** | tool output — the only project-wide figure the merge tool can compute, since only Session 5's snapshot carries a non-zero `browser_pct` field (16% for that session alone; every other session's field is 0% or absent) |
| Output tokens | 5,406,888 | tool output |
| Cache-write tokens | 26,432,447 | tool output |
| Cache-read tokens | **641,141,044** | tool output |
| Cache-read per turn (project-wide) | **221,541** | tool output — "the split-session number," per the tool's own framing: this is the figure that should stay flat across sessions if the split-session hypothesis holds, and rise if it doesn't |

**This is still a floor, not a true total, for two independent reasons the tool itself states:**

1. **7 of the 10 merged sessions carry `partial: true`** (Sessions 2, 5, 6, 7, 8, 9, 10 — the tool's
   own flagged list) — each is missing content before at least one compaction boundary, permanently
   off disk.
2. **No `session-00.json` exists at all** — the Phase-0 contract/gates session has zero cost data, a
   gap rather than a floor.

**A third, newly surfaced completeness caveat, specific to this closure session:** the merge tool
reports *"SUBAGENTS: 3 transcript(s) across session(s) 10 — 1,199,173 cache-read / 3,101 output, real
spend on the same task, NOT included in the totals below."* These are the three research subagents this
session spawned to digest the session-kickoff timeline, the P25 comparison material, and the raw cost
JSON files — real work, real token spend, and by the tool's own design excluded from every figure
above. **The true Session 10 cost, and therefore the true project total, is higher than the merged
figures state** by at least that amount — named here rather than folded silently into the total, per
this closure's own house rule.

**Only 3 of the 10 sessions (1, 3, 4) produced a fully complete, non-partial capture.** Session 2 in
particular is a floor on a floor: 4 compaction boundaries inside a single session snapshot, meaning
the bulk of that session's real activity is simply not recoverable from the transcript that exists on
disk.

## 4. Cache-read per turn, session by session — the session-hygiene signal

Tool output, per-session, using the final/superseding capture for each session:

| Session | Phase | Turns | Active h | Cache-read | Cache-read/turn | Browser % | Floor? |
|---|---|---:|---:|---:|---:|---:|:---:|
| 1 | Phase 0b+1 — gates, scaffold | 145 | 1.1 | 28,588,842 | 197,164 | 0% | No — complete |
| 2 | Source+Stream | 668 | 4.0 | 145,781,741 | 218,236 | 0% | **Yes — 4 boundaries, worst floor in the project** |
| 3 | Phase 2 close | 227 | 1.2 | 48,831,235 | 215,116 | 0% | No — complete |
| 4 | Phase 3, MLV built | 275 | 1.9 | 81,851,841 | **297,643 — highest of any complete session** | 0% | No — complete |
| 5 | Live replay + Phase 4 open | 339 | 3.2 | 70,829,043 | 208,935 | 16% | Yes — 3 boundaries |
| 6 | Phase 4 | 208 | 0.6 | 49,762,673 | 239,244 | 0% | Yes — 1 boundary |
| 7 | Model+Notebook | 241 | 1.3 | 53,300,956 | 221,166 | 0% | Yes — 1 boundary |
| 8 | Phase 4 fix + E2 export | 236 | 0.7 | 43,151,614 | 182,846 | 0% | Yes — 1 boundary |
| 9 | Phase 5 | 421 | 1.7 | 87,652,907 | 208,202 | 0% | Yes — 3 boundaries |
| 10 | Phase 6 close | 134 | 0.9 | 31,390,192 | 234,255 | 0% | Yes — this session's own compaction boundary predates this conversation's own resumption |

**Reading this trend honestly:** there is no clean monotonic climb or fall — the highest per-turn
figure (Session 4, 297,643) sits on a *complete* file, meaning it isn't an artifact of missing
pre-boundary content; it reflects Session 4 genuinely carrying more context per turn (consistent with
that session closing an entire phase — MLV build, E1 export — in one sitting). The two lowest readings
(Sessions 9 and 10) are both short, complete, closing-phase-adjacent sessions. **Because 7 of 12 raw
files are floors, this table cannot be read as a clean session-hygiene trend line without first
correcting for the fact that a partial file's lower per-turn ratio may simply mean its pre-boundary
history is missing, not that its true context was smaller** — the same caution P25's own C8 had to
apply, and the same reason this document does not draw a trend conclusion from the table above beyond
naming what it can and can't show.

## 5. Comparison against P25's corrected baseline

| Metric | P25's baseline (corrected per C3 §6) | P26 (merged, this document) |
|---|---|---|
| Sessions | 8 | 10 (2-session overrun against the 8-session baseline; 3–4 against the contract's own 6-planned/7-hard-stop budget) |
| Browser-automation share | 13% (P25's own final, most-complete ledger figure — not the 19% P26's contract cites) | **2%**, per the merge tool — well inside the contract's own ≤5% target, though see C3 §4 for why this comparison's framing as a *cost* metric is itself the inherited, untested assumption this closure's own C6 addresses |
| First-pass validator errors | 26 | 0 (Report validated clean first pass — see C1 §0, C2 §1) |
| Components | 10/11 | 10/10 (1 substituted per pre-written kill criterion) |
| Active hours | not directly comparable (P25's C8 uses a different aggregation window) | 16.6 h over 16 sittings, floor (partial in 7 of 10 sessions) |
| Cache-read per turn | not directly comparable | 221,541 project-wide — "the split-session number" per the tool's own framing |

**The era-measurement exit criterion this project was specifically built to answer — does a
deployment-channel-first approach compress build time against P25 — cannot be answered from this
data.** Session count went *up* against the baseline (10 vs 8), but the primary channel the project
was built to test (`deploy_items.py`/fabric-cicd) was never reachable from any session's actual
tooling (C1 §5, C5 #1), so the session-count increase measures Phase-4 defect discovery cost (C1 §2
Pattern 3), not channel-choice cost. **Stated plainly: the era hypothesis was not tested by this
project, because its own precondition (a reachable deployment channel) was never met.** The one number
that *did* come in favorably against P25 — browser share, 2% vs. 13% — is not evidence for the era
hypothesis either, since this project's browser automation was scoped narrowly to approval-gated
portal probes throughout (Sessions 9–10), not reduced by the deployment-channel loop the hypothesis
was about.

## 6. Ledger row

Appended to `_ENGINE/reference/PROJECT_COST_LEDGER.md` via `capture_session_cost.py --merge ... --ledger`,
run this session (not hand-typed):

| Project | Sessions | Active h | Turns | Tool calls | Browser % | Cache read | Output | cr/turn |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 26 VeloTrack | 10 | 16.6 | 2,894 | 1,732 | 2% | 641,141,044 | 5,406,888 | 221,541 | ← **PARTIAL** (compaction) in sessions [2, 5, 6, 7, 8, 9, 10]; Phase-0 pre-Session-1 work has no snapshot at all; 3 subagent transcripts in Session 10 (1,199,173 cache-read / 3,101 output) are real spend not folded into the totals above |

**Status: INCOMPLETE**, per Skill 10's own instruction — 7 of 10 sessions are floors, one phase has
zero cost data, and this session's own subagent spend sits outside the tool's counted totals. Every
caveat above is the tool's own output, not a manual addition.
