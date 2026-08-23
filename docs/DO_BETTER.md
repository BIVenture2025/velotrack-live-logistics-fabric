# C5 — What to Do Better Next Project

Per Skill 10's rule: diagnose before prescribing. Every item below traces to a specific session and a
specific piece of evidence already cited in C1–C3, not a vibe.

---

## What I (the build process) did wrong, specifically

1. **Session 9 asserted a platform-gate cause for OperationsAgent's untested behavior without testing
   it first.** `05_IQ/OperationsAgent_5Questions.md`'s original text: *"Copilot and AI features are
   currently not supported on trial capacity"* — cited to a Microsoft doc — extended by category
   resemblance to a specific item (OperationsAgent's live chat layer) nobody had tried. This is caught
   and named honestly in the project's own record, but it was caught **because the user pushed back
   and asked for a probe**, not because the build process caught its own inference before writing it
   down. See "What the user did right," below.

2. **Session 4's own earned rule was broken twice in the same session it was earned.** The rule —
   "code that has never executed anywhere meets a fake of the interface it touches before it meets the
   tenant" — was stated explicitly in that session's own handover, immediately after two wrong
   odometer models had already shipped as confident claims. Earning a rule from a mistake and then
   repeating the mistake before applying the rule is a process gap, not a one-off.

3. **A model-routing deviation (Session 3: kickoff said Sonnet, session ran on Opus) went unrecorded
   until session close.** Harmless in outcome — no evidence a wrong model produced a wrong result —
   but the discipline gap (not noting a routing deviation at the moment it happens) is exactly the
   kind of small thing that becomes a real cost-analysis confound once cost figures start getting
   compared across sessions on different models, which this project's own C8 has to caveat around.

4. **Workspace items were not counted against `OUTCOME_CONTRACT.md` §3's component list every
   session** — this is P25's own already-dual-written lesson #2, inherited by this project at its
   start, and not followed (see C3 §5). It did not cause a missed component here the way it did for
   P25, but it is a real, avoidable gap against a lesson this project had access to on day one.

5. **The real-tenant `leak_auc`/model AUC figures were flagged as "not yet retrieved" at Session 8
   close and never retrieved at all** — carried unresolved through Session 9 and into this closure.
   The job that printed them (`20fc414f-592a-4364-b9aa-a2501e39d0c3`) has been sitting in the
   Monitoring Hub the whole time; nobody spent the small amount of effort to pull it before declaring
   the ML component delivered.

6. **The browser-share-as-cost-comparison framing in `OUTCOME_CONTRACT.md` §8 was inherited from P25
   without checking whether P25's own closure had already tested and refuted it as a cost metric** —
   P25's C6 explicitly recommended relabeling it a safety/reviewability budget, not a cost budget, and
   that recommendation was dual-written into the engine before P26 started. P26's own contract still
   uses it as a cost-comparison number. See C3 §4 and this document's own C6.

## What the user did that cost time, named specifically and directly

**The tooling gap between `az`/`fab` (set up and working on the user's actual Windows shell in an
earlier session) and `device_bash`'s sandboxed Linux VM (a separate environment that never had those
tools, and has no network egress to reach Microsoft identity endpoints even if it did) was never
closed across the entire project.** Every session that tried the primary deployment channel
(`deploy_items.py`/fabric-cicd) re-discovered some version of "the tooling isn't reachable from here" —
`device_bash` failing to start (Session 1), then a "bridge disconnected" variant (Session 2), then
confirmed absent entirely (Session 4) — without anyone stepping back to ask whether the two
environments (the user's own Windows shell, where `fab 1.7.0` was proven working in a prior session,
versus the cloud sandbox's `device_bash` VM) were ever going to be the same reachable surface. This
session finally settled it definitively with a direct `curl` test showing the cloud sandbox's own
network egress independently blocks the same Microsoft endpoints — a five-minute check that could
have been run at Session 1 and would have told the whole project, from day one, that its own stated
central measurement (does the deployment-channel era compress build time against P25?) was never
going to be testable through that specific channel from this specific execution environment. That is
squarely the project's own `OUTCOME_CONTRACT.md` §1 headline claim, and the tooling question that
would have settled whether it was even measurable sat unresolved for eight sessions.

## What the user did that was right

1. **Pushed back on the OperationsAgent inference and asked for an actual test, rather than accepting
   the platform-gate explanation.** This single decision (Session 9) is the reason this closure isn't
   carrying a false "disproven-if-anyone-had-checked" claim forward — it directly produced the correct,
   tested, layered explanation now in C1 §6 and C6.
2. **Extended Session 7's hard stop specifically to land the notebook fix**, rather than leaving a
   confirmed crash unresolved across a session boundary — the crash was a real, tenant-specific defect
   (an MLV COALESCE gap) that needed the same context to diagnose cleanly, and splitting it across a
   session boundary would likely have cost more in re-orientation than the extension itself cost.
3. **Scoped the Session 10 OperationsAgent portal work narrowly and with an explicit escape hatch**
   ("if it turns out to need more than a few clicks, stop and take the amendment path") — and the
   session actually honored that scope, stopping at 3 identical `Generate playbook` failures rather
   than continuing to probe a live item speculatively. This is the discipline P25's own C5 lesson #9
   ("portal changes made this session," named and dated) exists to support, and it worked as intended
   here.

---

## The changes, ranked by expected value

| # | Change | Evidence | Cost to adopt | Where it lands |
|--:|---|---|---|---|
| 1 | **Settle whether a stated primary tool/channel is reachable from the actual execution environment in the FIRST session that needs it, with a direct test — not a retry-and-hope pattern across multiple sessions** | `az`/`fab`/`deploy_items.py` unreachability was re-discovered 3 times (Sessions 1, 2, 4) before being definitively confirmed at Session 10 via a direct `curl` test that could have run at Session 1 | One `curl`/reachability check, ~5 minutes | `SKILL_FABRIC_PLATFORM.md` Phase 0 gates — add an explicit "prove the channel reaches the tenant from THIS session's actual tools, not from a prior session's device shell" gate item |
| 2 | **Count workspace items against the contract's component table every session, not just at closure** | P25's own already-dual-written lesson #2, not followed here (C3 §5) | 30 seconds/session | Skill 8's spec-reconciliation gate, extend to Fabric-platform sessions generally |
| 3 | **Before extending a category-resemblance inference from one measured item to a related-but-different item, name it as an inference and flag it for a test, don't write it as a finding** | Session 9's OperationsAgent claim (C1 §6, C6); this is the same failure shape `CORE_RULES_ESSENTIAL.md` §5 already warns about for documentation conflicts, shown here to apply to a project's own prior measurements too | One sentence — "X behaves like Y because they're in the same family" gets a footnote flagging it as untested | `CORE_RULES_ESSENTIAL.md` §5, extend its scope explicitly to same-project prior measurements, not only external docs |
| 4 | **Retire the browser-share-as-cost-comparison framing project-wide, per P25's own already-dual-written C6 recommendation** | Not adopted in P26's own contract despite being available from day one (C3 §4, §5) | Edit two documents (`CLAUDE.md`, and any future Type-D `OUTCOME_CONTRACT.md` template) | `CLAUDE.md` Standing Rules, `SKILL_FABRIC_PLATFORM.md` outcome-contract template |
| 5 | **Retrieve any "not yet retrieved, low priority" figure before closure, not after** — a small number of these accumulate into permanent gaps if nobody owns closing them before the project ends | The tenant's real `leak_auc`/model AUC, flagged "low priority" at Session 8, never retrieved by Session 10 | One Monitoring Hub query | Session-close checklist — add "resolve every carried-forward 'low priority, pull if it becomes load-bearing' item, or explicitly declare it permanently unretrieved" |
| 6 | **Record a model-routing deviation at the moment it happens, in the same message, not retroactively at session close** | Session 3 (C1 §1) | One sentence, in the moment | `CORE_RULES_ESSENTIAL.md`, session-open checklist |
| 7 | **When capturing a mid-session cost snapshot, label it explicitly as a checkpoint of a growing session (not a complete session), so a later merge doesn't need a fresh agent to reverse-engineer which of two same-session files supersedes the other** | `session-05-start.json`/`session-05.json` and `session-09.json`/`session-09b.json` pairs both needed explicit reconciliation this session to avoid double-counting (see C8 §2) — the files themselves don't say "this supersedes an earlier capture of the same session," it had to be inferred from matching transcript paths and `window.first` timestamps | One field: `supersedes_capture: <filename>` or similar, written by `capture_session_cost.py` itself when it detects a matching transcript path already has a snapshot | `capture_session_cost.py` |

**Items 3, 4, and 7 are candidates for the same-session dual-write** (see this closure's engine-level
lessons section) — item 3 sharpens an existing rule's scope, item 4 is a documentation fix already
overdue from P25, and item 7 is a mechanically detectable tool change with an obvious control (does
the tool correctly flag a matching prior transcript path).
