"""Fails the build if reconcile.py imports anything from llm/. Invariant #1.

Also covers the other three invariants from ARCHITECTURE.md. These are not
unit tests of behaviour; they are structural guards. If one of them fails,
something about the architecture drifted and the fix is a design decision, not
a patch.
"""

from __future__ import annotations

import ast
import os
import tempfile
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            # Relative imports have module=None at level>0 with names only.
            base = node.module or ""
            found.add(base)
            found.update(f"{base}.{a.name}".strip(".") for a in node.names)
    return found


# ---------------------------------------------------- invariant #1

def test_reconcile_never_imports_llm():
    """Arithmetic must be deterministic and defensible line by line."""
    names = _imports(SRC / "stages" / "reconcile.py")
    offenders = {n for n in names if "llm" in n.split(".")}
    assert not offenders, (
        f"reconcile.py imports {offenders}. Invariant #1: a model may decide "
        "which lines to compare, never what the difference is."
    )


def test_classify_never_imports_llm():
    names = _imports(SRC / "stages" / "classify.py")
    offenders = {n for n in names if "llm" in n.split(".")}
    assert not offenders, f"classify.py imports {offenders}"


def test_normalize_never_imports_llm():
    """Stage 3 is declared no-LLM in ARCHITECTURE.md."""
    names = _imports(SRC / "stages" / "normalize.py")
    offenders = {n for n in names if "llm" in n.split(".")}
    assert not offenders, f"normalize.py imports {offenders}"


def test_resolve_does_not_import_llm_directly():
    """resolve.py takes an injected adjudicator instead of importing the LLM
    layer, so the cascade can run and be tested with no API key."""
    names = _imports(SRC / "stages" / "resolve.py")
    offenders = {n for n in names if "llm" in n.split(".")}
    assert not offenders, f"resolve.py imports {offenders}"


# ---------------------------------------------------- invariant #3

def test_ids_are_deterministic():
    """Same input, same ID, every run. This is what makes stages idempotent."""
    from src.core import ids

    a = ids.contract_line_id("ct_x", 3, 17)
    b = ids.contract_line_id("ct_x", 3, 17)
    assert a == b
    assert a != ids.contract_line_id("ct_x", 3, 18)


def test_id_parts_do_not_collide():
    """('a','bc') and ('ab','c') must not produce the same ID."""
    from src.core import ids

    assert ids.make_id("match", "a", "bc") != ids.make_id("match", "ab", "c")


# ---------------------------------------------------- invariant #4

def test_review_decisions_append_only(tmp_path, monkeypatch):
    """A second decision on the same match adds a row; it never edits one."""
    monkeypatch.setenv("BASTILLE_DATA_ROOT", str(tmp_path))
    from src.core import storage
    from src.review import apply

    apply.record_decision("m_1", "approve", "jay", "eng_test")
    apply.record_decision("m_1", "reject", "jay", "eng_test", note="second look")

    rows = storage.read_table("review_decisions", "eng_test")
    assert len(rows) == 2, "earlier decisions must remain on the record"
    assert apply.latest_decisions("eng_test")["m_1"]["decision"] == "reject"


# ---------------------------------------------------- storage guarantees

def test_leading_zeros_survive_a_round_trip(tmp_path, monkeypatch):
    """Item code 0040 must not come back as the integer 40.

    This is why storage uses stdlib csv rather than pandas.
    """
    monkeypatch.setenv("BASTILLE_DATA_ROOT", str(tmp_path))
    from src.core import storage

    storage.write_table(
        "item_aliases",
        [
            {
                "alias_id": "al_1",
                "canonical_id": "ci_1",
                "source_org": "SYSCO",
                "raw_code": "0040",
                "raw_description": "TEST",
                "pack_string": "2/20 LB",
                "confidence": "1.000",
                "created_by": "jay",
                "created_at": "2026-07-31T00:00:00+00:00",
                "engagement_id": "eng_test",
            }
        ],
    )
    assert storage.read_table("item_aliases")[0]["raw_code"] == "0040"


def test_unknown_table_raises():
    from src.core import schemas

    with pytest.raises(KeyError):
        schemas.columns("invoice_line")  # singular typo


def test_commit_requires_explicit_confirmation(tmp_path, monkeypatch):
    """The one irreversible operation must not be reachable by accident."""
    monkeypatch.setenv("BASTILLE_DATA_ROOT", str(tmp_path))
    from src.review import apply

    with pytest.raises(PermissionError):
        apply.commit_aliases("eng_test")
