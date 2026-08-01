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
