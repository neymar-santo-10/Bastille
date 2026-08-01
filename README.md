# Bastille

Contract price compliance for institutional foodservice. Documents in,
exception report out: every invoice line where a client was charged more than
their contract says.

Read `ARCHITECTURE.md` before changing anything. Log every decision in
`DECISIONS.md`.

## Status

Phase A through E built and tested, minus the two stages that need real
documents:

| Module | State |
| --- | --- |
| `core/` schemas, ids, storage, provenance | done |
| `stages/ingest.py` | done |
| `stages/extract.py` | tabular path done (CSV/XLSX); PDF path needs real documents |
| `stages/corpus.py` | done — cross-institution benchmarking, the M1 artifact |
| `stages/normalize.py` | done, heavily tested |
| `stages/resolve.py` | cascade steps 1, 2, 4 done; step 3 adjudicator is a seam, off by default |
| `stages/reconcile.py` | done, Decimal throughout |
| `stages/classify.py` | done, three failure modes |
| `review/` queue and apply | done |
| `report/render.py` | **not built** — no deliverable format decided |
| `llm/cache.py` | done |
| `llm/client.py`, `llm/prompts.py` | **not built** |
| `evals/run_eval.py` | done |

## Corpus mode

Runs on public bid tabs alone. No invoices, no client, no permission beyond
what is already public. This is the first sellable artifact.

    python -m src.cli extract --engagement corp_westfield \
        --buyer "Westfield SD" --distributor Sysco \
        --markup-type per_case --markup-value 6.00 --dry-run ./westfield.csv

    # drop --dry-run once the column map looks right, repeat per institution

    python -m src.cli corpus --engagements corp_westfield corp_rivermont corp_coldbrook \
        --buyer "Rivermont College" --out output/benchmark.json

Output is a markup comparison (structural, usually obtainable even when line
pricing is redacted) and a per-item peer median. A price above the median is a
question, not a finding: volume, drop size, and service level all move it
legitimately.

## Setup

    python -m venv .venv && source .venv/bin/activate
    pip install -r requirements.txt
    pytest

## Running

Stages read CSV, write CSV, exit. Only `cli.py` chains them, which is what
makes any one rerunnable in isolation when something breaks mid-engagement.

    python -m src.cli ingest    --engagement eng_001 --org SYSCO --type contract ./docs
    python -m src.cli normalize --engagement eng_001
    python -m src.cli resolve   --engagement eng_001 --org SYSCO
    python -m src.cli queue     --engagement eng_001
    python -m src.cli decide    --engagement eng_001 --match m_x --decision approve
    python -m src.cli apply     --engagement eng_001
    python -m src.cli reconcile --engagement eng_001
    python -m src.cli status    --engagement eng_001

Alias writeback is two steps on purpose:

    python -m src.cli stage-aliases  --engagement eng_001 --org SYSCO
    # read the staged file
    python -m src.cli commit-aliases --engagement eng_001 --confirm

`item_aliases` is the asset that compounds across engagements. A careless bulk
approval writing straight through would poison it permanently, with no way to
tell later which entries were wrong.

## What the tests do and do not prove

`pytest` covers control flow, arithmetic, and the four invariants. It runs
against fabricated fixtures.

It says nothing about accuracy on real documents. That is what `evals/` is for,
and it needs hand-labeled lines from real price files. Any accuracy figure
produced before then is measuring invented data.

## Handling client data

`data/` and `output/` are gitignored and must stay that way. Git history is
permanent, so one committed invoice is a confidentiality breach that cannot be
undone by deleting the file.

`stages/extract.py` will send document text to an LLM API when it exists. That
leaves the machine, so disclose it in the engagement letter.
