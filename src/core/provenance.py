"""Document hashing and source-line traceability.

Invariant #2: every derived row traces back to a document, a page, and a line
number. If a claim cannot be reconstructed from source, it does not go in the
report. This module is how that link is made and formatted.

The practical test: a distributor's controller emails asking where a $7.32
variance came from. `evidence_ref` on the exception has to answer that without
you opening a spreadsheet.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

_CHUNK = 1 << 20  # 1 MiB


def hash_file(path: str | Path) -> str:
    """SHA256 of a file, read in chunks so large scans do not load into RAM."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as fh:
        while chunk := fh.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True)
class SourceRef:
    """A pointer to one line on one page of one document."""

    doc_id: str
    page: int
    line_no: int

    def __str__(self) -> str:
        return f"{self.doc_id}:p{self.page}:L{self.line_no}"

    @classmethod
    def parse(cls, text: str) -> "SourceRef":
        doc, page, line = text.split(":")
        return cls(doc, int(page.lstrip("p")), int(line.lstrip("L")))


def evidence_ref(invoice_ref: SourceRef, contract_ref: SourceRef | None) -> str:
    """The citation string that lands on an exception row.

    Both sides of the comparison, in one field. A NO_CONTRACT_REFERENCE
    exception has no contract side, which is the point of that failure mode.
    """
    if contract_ref is None:
        return f"invoice={invoice_ref} contract=NONE"
    return f"invoice={invoice_ref} contract={contract_ref}"
