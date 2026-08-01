# Labeling

Hand-checked ground truth. Everything in here is typed by a human reading the
original document. If a value was produced by the pipeline, it does not belong
in this directory.

100 lines is the target for the first pass. Pull them from at least three
different documents so the numbers are not measuring one PDF's quirks.

## contract_lines.csv

Copy `template_contract_lines.csv`. One row per line item, read off the page.

`line_id` is yours to assign and only has to be unique within the file.
`page` and `line_no` are how a disagreement gets settled later, so fill them.

## matches.csv

Copy `template_matches.csv`. One row per invoice line, plus the contract line
it should resolve to.

Leave `true_contract_line_id` EMPTY when a purchase has no contract
counterpart. Those rows are not throwaways: they measure whether the cascade
correctly declines to invent a match, which is the failure mode that damages
a client relationship.

## Running

    python evals/run_eval.py matching --labeled evals/labeled/matches.csv \
                                      --contract evals/labeled/contract_lines.csv

Record the number in DECISIONS.md before changing anything, so the next run
has something to beat.
