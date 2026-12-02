# ARCHITECTURE.md

The shape. Change this file before changing code, not after.

---

## Four invariants

These are the architecture. Everything else is preference.

1. **`reconcile.py` imports nothing from `llm/`.** All arithmetic is deterministic. Enforced by a test that fails the build if violated. Reason: a hallucinated multiplication in a client report ends the business.
2. **Raw documents are immutable and hashed.** Every derived row traces back to `doc_id`, `page`, `line_no` on both sides. If a claim can't be reconstructed from source, it does not go in the report.
3. **Stages are idempotent.** Rerunning any stage on the same input produces the same output and corrupts nothing.
4. **Human decisions append, never overwrite.** `review_decisions.csv` is the defense when a distributor challenges a number.

---

## File structure

```
audit/
├── PLAN.md
├── ARCHITECTURE.md
├── DECISIONS.md
├── requirements.txt
├── creators/
│   └── index.html              # BastilleFirm creator-services sales page; separate business, noindex, not linked from index.html
├── config/
│   ├── settings.yaml           # paths, models, thresholds
│   └── formats/
│       └── sysco.yaml          # per-distributor extraction hints
├── data/                       # gitignored
│   ├── raw/                    # untouched originals, never edited
│   ├── staging/                # per-engagement CSVs
│   └── master/                 # canonical_items, item_aliases
├── src/
│   ├── core/                   # storage, ids, provenance, schemas
│   ├── llm/                    # client, prompts, response schemas, cache
│   ├── stages/
│   │   ├── ingest.py
│   │   ├── extract.py
│   │   ├── normalize.py
│   │   ├── resolve.py
│   │   ├── reconcile.py
│   │   └── classify.py
│   ├── review/                 # queue build, decision apply
│   ├── report/                 # rendering
│   └── cli.py
├── evals/
│   ├── labeled/                # hand-checked ground truth
│   └── run_eval.py
├── tests/
└── output/
```

Stages are independent and rerunnable. `llm/` is isolated so swapping providers touches one file.

---

## Data model

### Master (durable, compounds across every engagement)

**`canonical_items.csv`**
`canonical_id, name, category, base_unit, pack_config`

**`item_aliases.csv`**
`alias_id, canonical_id, source_org, raw_code, raw_description, pack_string, confidence, created_by, created_at, engagement_id`

`item_aliases` is the asset. It is the only thing here a competitor cannot rebuild in a weekend. Every engagement grows it. Guard it accordingly.

### Staging (per engagement)

**`documents.csv`**
`doc_id, path, sha256, doc_type, source_org`

**`contracts.csv`**
`contract_id, doc_id, buyer, distributor, effective_from, effective_to, pricing_model, markup_type, markup_value`

**`contract_lines.csv`**
`line_id, contract_id, raw_code, raw_description, pack_string, unit_price, uom, page, line_no, extraction_confidence`

**`invoices.csv`**
`invoice_id, doc_id, contract_id, invoice_number, invoice_date`

**`invoice_lines.csv`**
`inv_line_id, invoice_id, raw_code, raw_description, pack_string, qty, unit_price, extended_price, page, line_no, extraction_confidence`

**`matches.csv`**
`match_id, inv_line_id, contract_line_id, canonical_id, method, confidence, status`

**`review_decisions.csv`**
`decision_id, match_id, decision, reviewer, decided_at, note`

**`exceptions.csv`**
`exception_id, inv_line_id, match_id, failure_mode, expected_price, actual_price, variance_unit, variance_extended, evidence_ref, confidence_tier`

---

## Matching cascade

Cost control. Do not send every line to a model.

1. Exact code match against `item_aliases` — free
2. Normalized description + pack match — free
3. Embedding search for top-k candidates, LLM adjudicates only those — costs money
4. No candidate — review queue

Engagement one runs mostly at step 3. Engagement twenty runs mostly at step 1. That is the compounding, and it is the whole economic thesis.

### Confidence routing

| Confidence | Action |
|---|---|
| > 0.95 | auto-accept |
| 0.70 – 0.95 | review queue |
| < 0.70 | manual search |

Placeholders. Reset after observing real distributions.

---

## Failure mode taxonomy

Ship with three. Add the rest only when actually observed.

**Active:**
- `MARKUP_DRIFT`
- `OFF_CONTRACT_SUBSTITUTION`
- `NO_CONTRACT_REFERENCE`

**Deferred:**
- `UNLOADED_DEVIATION`
- `LAPSED_DEVIATION`
- `COST_BASIS_INFLATION`
- `OUT_OF_SCOPE_SURCHARGE`
- `CATCH_WEIGHT_ERROR`
- `PACK_CHANGE_REISSUE`

Rebate pass-through is deliberately absent. Different data source, different math, Phase 2. Note that the largest documented recoveries in this industry are rebate cases, so revisit this ordering after M3.

---

## Review queue data contract

The UI reads this JSON and nothing else. Build the interface against this shape.

```json
{
  "match_id": "m_00412",
  "confidence": 0.83,
  "invoice_line": {
    "raw_code": "4451390",
    "raw_description": "CHICKEN THIGH BNLS SKNLS",
    "pack_string": "2/20 LB",
    "unit_price": 78.42,
    "source": {"doc_id": "d_09", "page": 3, "line_no": 17}
  },
  "candidates": [
    {
      "contract_line_id": "cl_1183",
      "raw_description": "CHKN THIGH B/S 40#",
      "unit_price": 71.10,
      "score": 0.83,
      "reasoning": "pack normalizes to same 40 lb total"
    }
  ],
  "suggested_action": "approve"
}
```

---

## Deliberately not built in Phase 1

Auth, user accounts, multi-tenancy, database server, hosting, public API, third-party integrations, client-facing UI.

The client receives a document, not a login. That is the commercial thesis: selling a finding skips procurement and security review, selling a login triggers both.

---

## Known architectural debt

- **CSV breaks down** around a few hundred thousand rows and has no referential integrity. Expect to want SQLite by M3. The storage interface exists so that swap touches one file.
- **Two run modes** double the surface area before either is validated. Accepted because corpus mode unblocks work today without invoices.
