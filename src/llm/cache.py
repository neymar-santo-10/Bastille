"""Response cache keyed on hash(prompt + document + model).

Extraction gets rerun hundreds of times while prompts are tuned. Without a
cache every rerun is paid for again and iteration slows to the speed of the
API. With one, only genuinely new work costs anything.

The key includes the model name, so switching models invalidates cleanly
rather than silently serving answers from the old one.

Cached responses live in data/ and are therefore gitignored. They contain
verbatim client document text.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Callable


class ResponseCache:
    def __init__(self, root: str | Path | None = None) -> None:
        if root is None:
            base = os.environ.get("BASTILLE_DATA_ROOT")
            root = (
                Path(base) if base else Path(__file__).resolve().parents[2]
            ) / "data" / "llm_cache"
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.hits = 0
        self.misses = 0

    def key(self, model: str, prompt: str, payload: str = "") -> str:
        digest = hashlib.sha256()
        for part in (model, prompt, payload):
            digest.update(part.encode("utf-8"))
            digest.update(b"\x1f")
        return digest.hexdigest()

    def _path(self, key: str) -> Path:
        # Two-level fanout keeps any one directory from filling with files.
        return self.root / key[:2] / f"{key}.json"

    def get(self, key: str) -> Any | None:
        path = self._path(key)
        if not path.exists():
            self.misses += 1
            return None
        self.hits += 1
        return json.loads(path.read_text(encoding="utf-8"))["response"]

    def put(self, key: str, response: Any, meta: dict | None = None) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"response": response, "meta": meta or {}}, indent=2),
            encoding="utf-8",
        )

    def fetch(
        self, model: str, prompt: str, payload: str, call: Callable[[], Any]
    ) -> Any:
        """Return a cached response, or run `call` and cache what it returns."""
        k = self.key(model, prompt, payload)
        cached = self.get(k)
        if cached is not None:
            return cached
        response = call()
        self.put(k, response, meta={"model": model})
        return response

    @property
    def stats(self) -> dict[str, int]:
        return {"hits": self.hits, "misses": self.misses}
