"""A bad manifest entry must not hide a later good entry for the same document."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from traceq.app.api import _resolve_package_document


def test_a_bad_entry_does_not_hide_a_later_valid_one(tmp_path: Path) -> None:
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    data = b"hello"
    (pkg / "good.pdf").write_bytes(data)
    sha = hashlib.sha256(data).hexdigest()
    base = {"doc_id": "D-1", "rev": 0, "sha256": sha}
    manifest = {
        "package": "pkg",
        "documents": [
            {**base, "path": str(tmp_path.resolve() / "abs.pdf")},
            {**base, "path": "missing.pdf"},
            {**base, "path": "pkg/good.pdf"},
        ],
    }
    (pkg / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert _resolve_package_document(pkg, "D-1", 0, sha) == (data, "good.pdf")
