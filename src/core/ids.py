"""Deterministic ID generation for all entity types.

IDs are derived from content, not from a counter or a clock. Two consequences
that the pipeline depends on:

  1. Rerunning a stage on the same input produces the same IDs, so stages are
     idempotent (invariant #3).
  2. The same physical document ingested twice gets the same doc_id, so
     duplicates collapse instead of double-counting a client's money.
"""

from __future__ import annotations

import hashlib

_PREFIXES = {
    "doc": "d",
    "contract": "ct",
    "contract_line": "cl",
    "invoice": "inv",
    "invoice_line": "il",
    "match": "m",
    "exception": "x",
    "decision": "dec",
    "canonical": "ci",
    "alias": "al",
}

_WIDTH = 12


def make_id(kind: str, *parts: object) -> str:
    """Build a stable ID from a kind and any number of identifying parts.

    >>> make_id("contract_line", "ct_abc", 3, 17)
    'cl_9c8f00fdd6ff'
    """
    if kind not in _PREFIXES:
        raise KeyError(f"unknown id kind {kind!r}; known: {sorted(_PREFIXES)}")
    # Unit separator, so ("a","bc") and ("ab","c") never collide.
    payload = "\x1f".join(str(p) for p in parts)
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:_WIDTH]
    return f"{_PREFIXES[kind]}_{digest}"


def doc_id(sha256: str) -> str:
    """Document identity is its content hash. Same bytes, same ID, always."""
    return make_id("doc", sha256)


def contract_line_id(contract_id: str, page: int, line_no: int) -> str:
    return make_id("contract_line", contract_id, page, line_no)


def invoice_line_id(invoice_id: str, page: int, line_no: int) -> str:
    return make_id("invoice_line", invoice_id, page, line_no)


def match_id(inv_line_id: str, contract_line_id_: str | None) -> str:
    return make_id("match", inv_line_id, contract_line_id_ or "NONE")


def exception_id(inv_line_id: str, failure_mode: str) -> str:
    return make_id("exception", inv_line_id, failure_mode)


def alias_id(source_org: str, raw_code: str, pack_string: str) -> str:
    return make_id("alias", source_org, raw_code, pack_string)


def canonical_id(name: str, pack_config: str) -> str:
    return make_id("canonical", name, pack_config)
