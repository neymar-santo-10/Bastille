"""Measure extraction accuracy and match precision against labeled ground truth.

Label first, then build. You cannot tune toward a target you have not defined,
and without a number every prompt change gets judged by feel.

Two things get measured, because they fail differently:

  extraction  did the right values come off the page?
  matching    was the right contract line chosen?

Matching reports precision and recall separately. They trade against each
other, and only one of them can end the business.

  precision   of the matches made, how many were correct
  recall      of the matches that existed, how many were found

A recall miss costs money: a real overcharge goes unclaimed. A precision miss
costs credibility: a fabricated overcharge lands in a report, the distributor
disproves it in one email, and the referral network hears about it. Optimize
precision. Accept recall loss.

Usage:
    python evals/run_eval.py extraction --labeled L.csv --predicted P.csv
    python evals/run_eval.py matching   --labeled L.csv --contract C.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.core import schemas  # noqa: E402
from src.stages import normalize, resolve  # noqa: E402

# Fields compared for extraction. A price that is close is simply wrong.
EXTRACTION_FIELDS = ("raw_code", "raw_description", "pack_string", "unit_price")


def load(path: str | Path) -> list[dict[str, str]]:
    with Path(path).open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def eval_extraction(labeled_path: str, predicted_path: str) -> dict:
    """Per-field accuracy, plus whole-line accuracy.

    Whole-line accuracy is the honest headline. Three of four fields correct
    still produces a wrong variance, so a line only counts if all of it is
    right.
    """
    truth = {r["line_id"]: r for r in load(labeled_path)}
    pred = {r["line_id"]: r for r in load(predicted_path)}

    per_field = {f: {"correct": 0, "total": 0} for f in EXTRACTION_FIELDS}
    whole_correct = 0
    missing = 0

    for line_id, expected in truth.items():
        actual = pred.get(line_id)
        if actual is None:
            missing += 1
            for f in EXTRACTION_FIELDS:
                per_field[f]["total"] += 1
            continue
        line_ok = True
        for f in EXTRACTION_FIELDS:
            per_field[f]["total"] += 1
            if _same(f, expected.get(f, ""), actual.get(f, "")):
                per_field[f]["correct"] += 1
            else:
                line_ok = False
        whole_correct += int(line_ok)

    return {
        "labeled_lines": len(truth),
        "not_extracted": missing,
        "spurious_lines": len(set(pred) - set(truth)),
        "whole_line_accuracy": _pct(whole_correct, len(truth)),
        "per_field": {f: _pct(v["correct"], v["total"]) for f, v in per_field.items()},
    }


def _same(field: str, expected: str, actual: str) -> bool:
    """Comparison rules differ by field.

    Descriptions compare on their normalized form, because a difference in
    abbreviation is not an extraction error. Prices and codes compare exactly.
    """
    e, a = (expected or "").strip(), (actual or "").strip()
    if field == "raw_description":
        return normalize.normalize_description(e) == normalize.normalize_description(a)
    if field == "pack_string":
        pe, pa = normalize.parse_pack(e), normalize.parse_pack(a)
        if pe.resolved and pa.resolved:
            return normalize.same_quantity(pe, pa)
        return e.upper() == a.upper()
    if field == "unit_price":
        return e.replace("$", "").replace(",", "") == a.replace("$", "").replace(",", "")
    return e.upper() == a.upper()


def eval_matching(labeled_path: str, contract_path: str, org: str = "SYSCO") -> dict:
    """Run the cascade over labeled invoice lines and score the result.

    The labeled file needs invoice line fields plus a `true_contract_line_id`
    column. Leave that column empty for lines with no contract counterpart;
    correctly returning nothing there is a success, not a miss.
    """
    labeled = load(labeled_path)
    contract_lines = load(contract_path)
    for row in contract_lines:
        row["norm_description"] = row.get("norm_description") or normalize.normalize_description(
            row.get("raw_description")
        )

    by_code, by_desc = resolve.build_contract_index(contract_lines)

    tp = fp = fn = tn = 0
    reviewed = 0
    auto_wrong: list[dict] = []

    for row in labeled:
        row["norm_description"] = normalize.normalize_description(row.get("raw_description"))
        expected = (row.get("true_contract_line_id") or "").strip()
        cands, status = resolve.resolve_line(
            row, org, {}, by_code, by_desc, contract_lines, adjudicator=None
        )
        got = cands[0].contract_line_id if cands else ""
        if status != schemas.MATCH_AUTO:
            reviewed += 1

        if expected and got == expected:
            tp += 1
        elif expected and not got:
            fn += 1
        elif expected and got != expected:
            fp += 1
            fn += 1
            if status == schemas.MATCH_AUTO:
                auto_wrong.append(
                    {"inv_line_id": row.get("inv_line_id"), "expected": expected, "got": got}
                )
        elif not expected and got:
            fp += 1
            if status == schemas.MATCH_AUTO:
                auto_wrong.append(
                    {"inv_line_id": row.get("inv_line_id"), "expected": "NONE", "got": got}
                )
        else:
            tn += 1

    return {
        "labeled_lines": len(labeled),
        "true_positives": tp,
        "false_positives": fp,
        "false_negatives": fn,
        "true_negatives": tn,
        "precision": _pct(tp, tp + fp),
        "recall": _pct(tp, tp + fn),
        "review_rate": f"{reviewed / max(len(labeled), 1):.1%}",
        "auto_accepted_but_wrong": auto_wrong,
        "note": "auto_accepted_but_wrong is the list that matters. Every entry is a "
        "number that would have reached a client report unreviewed.",
    }


def _pct(correct: int, total: int) -> str:
    if total == 0:
        return "n/a"
    return f"{correct / total:.1%} ({correct}/{total})"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="run_eval")
    sub = parser.add_subparsers(dest="mode", required=True)

    p = sub.add_parser("extraction")
    p.add_argument("--labeled", required=True)
    p.add_argument("--predicted", required=True)

    p = sub.add_parser("matching")
    p.add_argument("--labeled", required=True)
    p.add_argument("--contract", required=True)
    p.add_argument("--org", default="SYSCO")

    args = parser.parse_args(argv)
    if args.mode == "extraction":
        print(json.dumps(eval_extraction(args.labeled, args.predicted), indent=2))
    else:
        print(json.dumps(eval_matching(args.labeled, args.contract, args.org), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
