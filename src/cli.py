"""CLI entry point. Only this file orchestrates stages.

Stages read CSV, write CSV, and exit. They never call each other. That is what
makes any one of them rerunnable in isolation when something breaks at 2am
three days into an engagement.

    python -m src.cli ingest    --engagement eng_001 --org SYSCO --type contract PATH
    python -m src.cli normalize --engagement eng_001
    python -m src.cli resolve   --engagement eng_001 --org SYSCO
    python -m src.cli queue     --engagement eng_001
    python -m src.cli decide    --engagement eng_001 --match m_x --decision approve
    python -m src.cli apply     --engagement eng_001
    python -m src.cli stage-aliases  --engagement eng_001 --org SYSCO
    python -m src.cli commit-aliases --engagement eng_001 --confirm
    python -m src.cli reconcile --engagement eng_001
    python -m src.cli status    --engagement eng_001
"""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal

from pathlib import Path

from .core import ids, provenance, schemas, storage
from .review import apply as review_apply
from .review import queue as review_queue
from .stages import classify, corpus, extract, ingest, normalize, reconcile, resolve


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bastille")
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name: str, help_: str) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=help_)
        p.add_argument("--engagement", required=True)
        return p

    p = add("ingest", "hash and record documents")
    p.add_argument("path")
    p.add_argument("--org", required=True)
    p.add_argument("--type", dest="doc_type", required=True,
                   choices=[schemas.DOC_CONTRACT, schemas.DOC_INVOICE, schemas.DOC_PRICE_FILE])

    p = add("extract", "pull contract lines from a tabular document")
    p.add_argument("path")
    p.add_argument("--buyer", required=True)
    p.add_argument("--distributor", required=True)
    p.add_argument("--markup-type", default="", choices=["", "per_case", "percent"])
    p.add_argument("--markup-value", default="")
    p.add_argument("--format", dest="fmt", default=None, help="config/formats/*.yaml")
    p.add_argument("--dry-run", action="store_true", help="show the column map, write nothing")

    add("normalize", "populate normalized descriptions and pack quantities")

    p = add("resolve", "run the matching cascade")
    p.add_argument("--org", required=True)

    add("queue", "write the review queue JSON")

    p = add("decide", "record one review decision")
    p.add_argument("--match", required=True)
    p.add_argument("--decision", required=True,
                   choices=[schemas.DECISION_APPROVE, schemas.DECISION_REJECT,
                            schemas.DECISION_NEW_ITEM, schemas.DECISION_SKIP])
    p.add_argument("--reviewer", default="jay")
    p.add_argument("--note", default="")

    add("apply", "fold decisions into match statuses")

    p = add("stage-aliases", "collect aliases from approved matches, no master write")
    p.add_argument("--org", required=True)

    p = add("commit-aliases", "promote staged aliases into the master item graph")
    p.add_argument("--confirm", action="store_true")

    add("reconcile", "compute variances and classify exceptions")
    add("status", "counts for the current engagement")

    # Corpus mode is cross-engagement by nature, so it does not take the
    # --engagement flag the others share.
    p = sub.add_parser("corpus", help="compare contract terms and prices across institutions")
    p.add_argument("--engagements", nargs="+", required=True)
    p.add_argument("--buyer", default=None, help="produce one institution's position")
    p.add_argument("--min-peers", type=int, default=corpus.MIN_PEERS)
    p.add_argument("--out", default=None, help="write JSON here instead of stdout")

    args = parser.parse_args(argv)
    return _dispatch(args)


def _dispatch(args) -> int:
    if args.command == "corpus":
        return _cmd_corpus(args)

    eng = args.engagement

    if args.command == "ingest":
        rows = ingest.ingest_path(args.path, eng, args.doc_type, args.org)
        print(f"{len(rows)} document(s) on record for {eng}")
        return 0

    if args.command == "extract":
        return _cmd_extract(args)

    if args.command == "normalize":
        return _cmd_normalize(eng)

    if args.command == "resolve":
        return _cmd_resolve(eng, args.org)

    if args.command == "queue":
        return _cmd_queue(eng)

    if args.command == "decide":
        row = review_apply.record_decision(
            args.match, args.decision, args.reviewer, eng, args.note
        )
        print(f"recorded {row['decision']} on {row['match_id']}")
        return 0

    if args.command == "apply":
        print(json.dumps(review_apply.apply_decisions(eng), indent=2))
        return 0

    if args.command == "stage-aliases":
        path = review_apply.stage_aliases(eng, args.org, reviewer="jay")
        staged = json.loads(path.read_text(encoding="utf-8"))
        print(f"{len(staged)} alias(es) staged at {path}")
        print("review the file, then: commit-aliases --confirm")
        return 0

    if args.command == "commit-aliases":
        try:
            count = review_apply.commit_aliases(eng, confirm=args.confirm)
        except PermissionError as exc:
            print(f"refused: {exc}", file=sys.stderr)
            return 1
        print(f"{count} alias(es) written to the master item graph")
        return 0

    if args.command == "reconcile":
        return _cmd_reconcile(eng)

    if args.command == "status":
        return _cmd_status(eng)

    parser_error = f"unhandled command {args.command!r}"
    raise SystemExit(parser_error)


def _cmd_extract(args) -> int:
    eng = args.engagement
    doc_id = ids.doc_id(provenance.hash_file(args.path))
    contract_id = extract.ensure_contract(
        eng, doc_id, args.buyer, args.distributor,
        pricing_model="cost_plus" if args.markup_type else "",
        markup_type=args.markup_type, markup_value=args.markup_value,
    )
    rows, colmap = extract.extract_contract_lines(args.path, contract_id, args.fmt)

    print(colmap.describe())
    if colmap.unmapped_headers:
        print(f"  ignored columns: {colmap.unmapped_headers}")

    if not colmap.usable:
        print("\nrefusing to extract: the column mapping is not unambiguous.", file=sys.stderr)
        print("write a hint file under config/formats/ and pass --format", file=sys.stderr)
        return 1

    print(f"\n{len(rows)} line(s) parsed")
    if args.dry_run:
        for row in rows[:5]:
            print(f"  {row['raw_code']:<12} {row['raw_description'][:38]:<38} "
                  f"{row['pack_string']:<10} {row['unit_price']}")
        if len(rows) > 5:
            print(f"  ... {len(rows) - 5} more")
        print("\ndry run, nothing written")
        return 0

    extract.write_contract_lines(rows, eng)
    print(f"written to {eng}")
    return 0


def _cmd_corpus(args) -> int:
    terms = corpus.collect_contracts(args.engagements)
    observations = corpus.collect_prices(args.engagements)
    prices = corpus.price_comparison(observations, min_peers=args.min_peers)

    payload: dict[str, object] = {
        "institutions": len({t.buyer for t in terms}),
        "contracts": len(terms),
        "priced_lines": len(observations),
        "markup_comparison": corpus.markup_comparison(terms),
        "price_comparison": prices,
    }
    if args.buyer:
        payload["buyer_position"] = corpus.summarize_for_buyer(prices, args.buyer)

    text = json.dumps(payload, indent=2, default=str)
    if args.out:
        path = Path(args.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        print(f"{len(prices)} comparable item(s) across {payload['institutions']} "
              f"institution(s) -> {path}")
    else:
        print(text)
    return 0


def _cmd_normalize(eng: str) -> int:
    touched = 0
    for table, id_col in (("contract_lines", "line_id"), ("invoice_lines", "inv_line_id")):
        rows = storage.read_table(table, eng)
        if not rows:
            continue
        for row in rows:
            row["norm_description"] = normalize.normalize_description(row.get("raw_description"))
            pack = normalize.parse_pack(row.get("pack_string"))
            row["norm_quantity"] = normalize._trim(pack.quantity) if pack.resolved else ""
            row["norm_unit"] = pack.unit or ""
            touched += 1
        storage.write_table(table, rows, eng)
    print(f"normalized {touched} line(s)")
    return 0


def _cmd_resolve(eng: str, org: str) -> int:
    contract_lines = storage.read_table("contract_lines", eng)
    invoice_lines = storage.read_table("invoice_lines", eng)
    if not contract_lines or not invoice_lines:
        print("nothing to resolve: need both contract_lines and invoice_lines", file=sys.stderr)
        return 1

    alias_index = resolve.build_alias_index(storage.read_table("item_aliases"))
    by_code, by_desc = resolve.build_contract_index(contract_lines)

    rows: list[dict[str, str]] = []
    tally = {schemas.MATCH_AUTO: 0, schemas.MATCH_PENDING: 0, schemas.MATCH_UNMATCHED: 0}
    for line in invoice_lines:
        cands, status = resolve.resolve_line(
            line, org, alias_index, by_code, by_desc, contract_lines, adjudicator=None
        )
        tally[status] = tally.get(status, 0) + 1
        if not cands:
            rows.append(resolve.make_match_row(line, None, status))
        for c in cands:
            rows.append(resolve.make_match_row(line, c, status))

    storage.upsert_rows("matches", rows, key="match_id", engagement=eng)
    total = len(invoice_lines)
    auto = tally[schemas.MATCH_AUTO]
    print(f"{total} invoice line(s): {auto} auto ({auto / total:.0%}), "
          f"{tally[schemas.MATCH_PENDING]} to review, {tally[schemas.MATCH_UNMATCHED]} unmatched")
    return 0


def _cmd_queue(eng: str) -> int:
    decided = frozenset(review_apply.latest_decisions(eng))
    items = review_queue.build(
        storage.read_table("matches", eng),
        storage.read_table("invoice_lines", eng),
        storage.read_table("contract_lines", eng),
        decided_match_ids=decided,
    )
    path = storage._root() / "output" / eng / "review_queue.json"
    review_queue.write(items, path)
    print(f"{len(items)} item(s) awaiting review -> {path}")
    return 0


def _cmd_reconcile(eng: str) -> int:
    matches = {
        m["inv_line_id"]: m
        for m in storage.read_table("matches", eng)
        if m.get("status") in (schemas.MATCH_AUTO, schemas.MATCH_APPROVED)
    }
    contract_lines = {r["line_id"]: r for r in storage.read_table("contract_lines", eng)}
    invoice_lines = storage.read_table("invoice_lines", eng)

    exceptions: list[dict[str, str]] = []
    for line in invoice_lines:
        match = matches.get(line["inv_line_id"])
        cl = contract_lines.get(match["contract_line_id"]) if match else None

        inv_pack = normalize.parse_pack(line.get("pack_string"))
        cl_pack = normalize.parse_pack(cl.get("pack_string")) if cl else normalize.parse_pack("")
        pack_matches = normalize.same_quantity(inv_pack, cl_pack)

        if cl is None:
            variance = reconcile.compare(line.get("unit_price"), None, line.get("qty"))
        elif pack_matches:
            variance = reconcile.compare(
                line.get("unit_price"), cl.get("unit_price"), line.get("qty")
            )
        else:
            variance = reconcile.compare_per_base_unit(
                line.get("unit_price"), inv_pack.quantity,
                cl.get("unit_price"), cl_pack.quantity, line.get("qty"),
            )

        mode = classify.classify(
            variance,
            matched=match is not None,
            method=match.get("method", "") if match else "",
            contract_price_exists=cl is not None and bool(cl.get("unit_price")),
            pack_matches=pack_matches,
        )
        if mode is None:
            continue

        exceptions.append(
            classify.make_exception_row(
                inv_line_id=line["inv_line_id"],
                match_id=match.get("match_id", "") if match else "",
                failure_mode=mode,
                variance=variance,
                invoice_ref=provenance.SourceRef(
                    line.get("invoice_id", ""), _int(line.get("page")), _int(line.get("line_no"))
                ),
                contract_ref=provenance.SourceRef(
                    cl.get("contract_id", ""), _int(cl.get("page")), _int(cl.get("line_no"))
                ) if cl else None,
                confidence=float(match.get("confidence") or 0) if match else 0.0,
            )
        )

    storage.upsert_rows("exceptions", exceptions, key="exception_id", engagement=eng)
    print(json.dumps(classify.summarize(exceptions), indent=2))
    return 0


def _cmd_status(eng: str) -> int:
    out: dict[str, object] = {}
    for table in ("documents", "contract_lines", "invoice_lines", "matches",
                  "review_decisions", "exceptions"):
        out[table] = len(storage.read_table(table, eng))
    out["item_aliases_master"] = len(storage.read_table("item_aliases"))
    exceptions = storage.read_table("exceptions", eng)
    if exceptions:
        out["summary"] = classify.summarize(exceptions)
    print(json.dumps(out, indent=2, default=str))
    return 0


def _int(value: object) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
