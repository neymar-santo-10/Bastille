# PLAN.md

Phase 1 build plan. Companion docs: `ARCHITECTURE.md` (the shape), `DECISIONS.md` (the log).

---

## What Phase 1 is for

Two audiences, one artifact.

- **Me**, running a real audit end to end without doing it by hand.
- **A prospect**, seeing a report that makes them believe I found real money.

Everything below exists to produce a defensible exception report. Nothing else ships.

---

## Non-code blockers

These gate the build. Resolve in parallel, do not wait on them to start Phase A.

| Blocker | Status | Why it matters |
|---|---|---|
| Notre Dame IP policy, in writing | OPEN | Can kill the whole project. Nothing else matters if this is bad. |
| Notre Dame conflict of interest policy, in writing | OPEN | Governs whether the boss can make introductions at all. |
| Real contract documents | OPEN | Public bid tabs. Free, instant, no permission needed. |
| Real invoice data | OPEN | FOIL requests to public districts. Weeks of lead time, so send early. |
| Data-use clause for cross-client benchmarking | OPEN | Must be in engagement letter #1, drafted before the data exists. |

**Never use Notre Dame data. Never sell to Notre Dame.**

---

## Three rules that make this efficient

1. **Label before you build.** Hand-label the 100 lines before writing the extractor. You cannot tune toward a target you haven't defined, and you'll otherwise "improve" prompts by vibes.
2. **Cache every LLM response**, keyed on hash of (prompt + document content + model). Extraction gets rerun hundreds of times during iteration. Without a cache you pay every time and iterate slowly.
3. **Stages never call stages.** Each reads CSV, writes CSV, exits. Only `cli.py` orchestrates. This is what makes any stage rerunnable in isolation when something breaks.

---

## Two run modes

- **corpus mode** — contracts only. Builds the item graph, compares markup terms across institutions. Runs today on public data.
- **audit mode** — contracts plus invoices. Full reconciliation. Runs when FOIL responses land.

Corpus mode is a strict subset of audit mode. Same codebase, different entry point. Build corpus first so audit mode is an addition rather than a rewrite.

---

## Phases

### Phase A — skeleton, no LLM

Build: `core/schemas.py`, `core/ids.py`, `core/storage.py`, `core/provenance.py`, `cli.py`, `stages/ingest.py`.

Storage gets a thin interface (`read_table`, `write_table`, `append_row`) so the CSV-to-SQLite swap at M3 touches one file. ~30 lines for real option value.

**Done when:** drop a PDF in `data/raw/`, see a correct row in `documents.csv` with a SHA256 hash.

### Phase B — extraction, one distributor format

Order matters: label 100 lines by hand FIRST, then `evals/run_eval.py`, then `llm/`, then `stages/extract.py`.

**Done when:** extraction accuracy is a measured number and has stopped improving with prompt changes. You need the number, not a feeling.

**Risk:** this is where the project stalls. Extraction on scanned PDFs is genuinely hard and the accuracy number may come back bad enough to change the plan. Better to learn that in week two than month four.

### Phase C — normalize, no LLM

Pack string parsing is the whole job and it is nastier than it looks. `2/20 LB`, `40#`, `6/#10`, `12 CT`, `CW` must all resolve to a comparable base quantity. Pure functions, unit tested against every format actually observed.

**Done when:** test suite covers real pack strings, and catch-weight items are flagged rather than silently mangled.

### Phase D — item graph (M1 complete)

Build `canonical_items`, `item_aliases`, and matching cascade steps 1 and 2 only (exact code, normalized description). Both free, no LLM.

**Done when:** twenty public contracts in, one cross-institution markup comparison table out.

**This is a sellable artifact and the first pitch material.** Do not skip past it to get to the interesting part.

### Phase E — resolve and review (M2)

Embedding search for candidates, LLM adjudication on candidates only, confidence routing, review queue JSON export, decision apply, staged alias writeback.

**Done when:** you can review a queue, approve, commit, and watch the alias table grow.

### Phase F — reconcile, classify, report (M3)

Needs real invoices. Deterministic math. The import-guard test that fails the build if `reconcile.py` touches `llm/`. PDF report.

**Done when:** one engagement runs end to end and you would send the output to a stranger.

**Stop at M3.** No client accounts, no hosting, no integrations.

---

## Rough effort, part-time

| Phase | Sessions |
|---|---|
| A | 2–3 |
| B | 4–6 |
| C | 3–4 |
| D | 3–4 |
| E | 5–8 |
| F | 4–6 |

M1 (A through D) is roughly a month of evenings. Guesses, not estimates. Budget 1.5x if extraction goes badly.

---

## Cost discipline

- Develop against 5 documents, not 20.
- Cheap model for extraction, expensive model only for match adjudication.
- Log token spend per stage from day one. You need to know engagement cost before you can quote a fee.

---

## This week, in order

1. Pull twenty public bid tabs and awarded contracts. No code.
2. Fire fifteen FOIL requests for invoices to public districts. They arrive while you build.
3. Hand-label 100 contract lines from what you pulled.
4. Start Phase A.

Steps 1–3 are the unblock. Nothing in the build works without real documents.

Log one line in `DECISIONS.md` as each phase lands.

---

## Known risks

- **Extraction wall.** Phase B may not reach usable accuracy on scanned documents.
- **Pack normalization eats time.** Looks trivial, isn't.
- **Corpus mode is a decoy.** A nice markup table proves nothing about leakage. Don't let it substitute for the thing that actually needs validating.
- **The core hypothesis is unproven.** Whether small, never-audited operations leak at a high enough rate to support a fee is genuinely unknown. PRGX's published figure is ~$1M recoverable per $1B spend (0.1%). Their population is repeatedly-audited Fortune 1000 accounts, so ours should be higher, but "should be" is not a number. Only real invoices answer it.
- **Reputation fragility.** Market of ~1,000 people who all know each other. One wrong number ends it. Under-claim deliberately.
