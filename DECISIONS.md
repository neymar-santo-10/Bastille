# DECISIONS.md

One line per decision, newest at the bottom. Append only.

Format: `YYYY-MM-DD — decision — reason`

---

## Pre-build decisions

2026-07-31 — Local execution only, no cloud hosting — no security review, no client data on my servers, no liability surface.

2026-07-31 — LLM API calls are the one exception to "local"; document contents leave the machine — must be disclosed in client engagement letters.

2026-07-31 — Python for the pipeline, HTML/CSS/JS for review queue and report. C++ dropped — nothing here is compute-bound, C++ adds build pain for no gain.

2026-07-31 — CSV storage until the data model settles; SQLite expected by M3 — schema is still moving, and CSV is inspectable by hand while debugging.

2026-07-31 — Storage sits behind a thin interface (`read_table`, `write_table`, `append_row`) — makes the CSV-to-SQLite swap a one-file change.

2026-07-31 — LLM extracts and matches; it never calculates — a hallucinated number in a client report is unrecoverable reputationally.

2026-07-31 — Eval harness, 100 hand-labeled lines, built before the extractor — cannot tune toward an undefined target.

2026-07-31 — One distributor format first, generalize later — narrow slice working end to end beats broad slice half-working.

2026-07-31 — Alias writeback is staged, requiring explicit commit, not immediate on approval — a bad bulk approval would permanently poison the core asset.

2026-07-31 — Report output is PDF for clients, HTML for internal inspection — PDF reads as more official to a director.

2026-07-31 — Ship three failure modes, not nine — nine buckets that can't be populated are dead weight.

2026-07-31 — Keep both run modes (corpus and audit) — corpus mode runs today on public bid tabs with no invoices, which unblocks the build while FOIL requests are pending.

2026-07-31 — No client-facing interface in Phase 1 — client receives a document, not a login; selling a finding skips procurement and security review.

2026-07-31 — Never use Notre Dame data, never sell to Notre Dame — removes the conflict of interest and weakens any employer IP claim.

---

## Build log

<!-- append one line per phase as it lands -->
2026-07-31 — Phase A landed: core/ schemas, ids, storage, provenance + cli skeleton — foundation for every stage.

2026-07-31 — IDs are content-derived (sha256 of identifying parts), not counters — makes stages idempotent and collapses duplicate document ingestion instead of double-counting a client's money.

2026-07-31 — stdlib csv, not pandas, in storage.py — pandas type inference turns item code "0040" into 40 and mangles price round trips; codes and prices must survive byte-for-byte.

2026-07-31 — Writes are atomic (temp file + os.replace) — a crash mid-write leaves the previous good table rather than a truncated one.

2026-07-31 — Phase C landed: normalize.py pack parsing and description canonicalization.

2026-07-31 — Catch weight and ambiguous packs resolve to "unknown", never to a guessed quantity — reporting a variance on a case you did not weigh hands the distributor a free rebuttal.

2026-07-31 — "1/2 GAL" is flagged ambiguous rather than resolved — pack notation says 2 gallons, plain English says half a gallon; guessing wrong invents a 4x variance.

2026-07-31 — CRITICAL_TOKENS gate: boneless/bone-in, cooked/raw, etc. block a match before scoring runs — this is the mistake class that fabricates an overcharge a distributor disproves in one email.

2026-07-31 — Phase E cascade landed: steps 1, 2, 4 implemented; step 3 (LLM adjudication) is an injected seam, defaulting to None — prompts cannot be tuned without real documents, and an untuned adjudicator would poison item_aliases.

2026-07-31 — Duplicate item codes across contract lines go to a human, never auto-resolved — which of two prices is "correct" is the exact question under audit.

2026-07-31 — Phase F math landed: reconcile.py uses Decimal throughout, quantized to cents — float gives 7.320000000000007 on the canonical case.

2026-07-31 — Totals exclude undercharges rather than netting them off — netting understates what is owed and invites an argument about scope.

2026-07-31 — Materiality floor: $0.02/unit and $1.00 extended — reporting pennies destroys credibility on the lines that matter.

2026-07-31 — Review queue sorts by dollar impact descending — the queue can be stopped at any point and the work done is the work that mattered.

2026-07-31 — Eval harness optimizes precision over recall — a recall miss costs money, a precision miss costs the referral network.

2026-07-31 — extract.py, report/render.py, llm/client.py deliberately NOT built — all three need real documents or a format decision first.

2026-07-31 — extract.py split into two paths: TABULAR (deterministic, this file) and NARRATIVE (LLM, not built) — public bid tabs are overwhelmingly CSV/XLSX, so corpus mode runs with zero API cost and zero hallucination surface.

2026-07-31 — Column mapping is fuzzy but reports itself; ambiguous or missing required columns refuse to extract rather than guessing — a silently mismapped price column would corrupt an entire engagement.

2026-07-31 — Header search scans the first 12 rows rather than assuming row 1 — bid tabs bury the header under a title block, and assuming row 1 silently yields zero lines from a good document.

2026-07-31 — Header normalization collapses number/num/nbr/no/# to one token — beats enumerating every prefix-suffix combination as an alias.

2026-07-31 — NEW FILE stages/corpus.py (architecture change, pending Jay's approval) — cross-institution markup and price benchmarking. Runs on contracts alone, no invoices, no client relationship. This is the M1 sellable artifact.

2026-07-31 — Added normalize.grouping_key(): order-insensitive, pack-stripped. Scoped to corpus grouping ONLY; normalize_description keeps word order because reviewers read that field.

2026-07-31 — grouping_key strips numbers only when attached to a unit — "80 20" in ground beef is a lean grade, and 80/20 against 90/10 is a real price difference.

2026-07-31 — Benchmark requires 3+ institutions per item before publishing a median — two data points produce a median that is just the average of whichever two schools were in the sample.

2026-07-31 — One institution buying an item twice contributes once, at its lower price — prevents a single buyer skewing the peer median.

2026-07-31 — Catch-weight lines are excluded from benchmarks entirely — no fixed quantity means no price per unit.

2026-12-01 — Added creators/index.html, a static sales page for BastilleFirm creator services served at bastillefirm.com/creators — the owner chose this path; it carries noindex and no link from index.html so searches for Bastille do not surface it.
