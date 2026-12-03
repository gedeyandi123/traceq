"""The read-only API over run folders (spec #29): what the UI shows, nothing it may not.

A run folder is read through a named list of files, ``SERVED``: ``run.json``,
``matrix.json``, ``findings.json``, ``completeness.json`` and, for a Review Package run,
``protocol_draft.json`` (served with its decisions by the database routes), and
``drafts.json`` (read only when a run is imported as Proposals). Nothing else in
it is ever opened, so a scorer report written beside them stays private. From ``run.json`` only the
summary fields and the dropped claims are served, never per-item scores. A cited page
opens from the released corpus, and only for a document the run read, with the bytes it
read.

There is no upload and no database: every route is a GET, and every route needs a
bearer token. The database routes over the same runs are in ``traceq.proposals``.

``create_router`` returns the routes; the ``app`` module composes them into the application
(``python -m traceq.app.api OUT`` writes the OpenAPI schema, ADR 0003).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import threading
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from traceq.documents import Corpus
from traceq.runs.completeness import COMPLETENESS_FILE
from traceq.runs.protocol_draft import DRAFT_FILE
from traceq.runs.schemas import (
    Completeness,
    DroppedClaim,
    Findings,
    Matrix,
    RunPackage,
    RunStageSummary,
    RunSummary,
)

RUN_FILE = "run.json"
MATRIX_FILE = "matrix.json"
FINDINGS_FILE = "findings.json"
DRAFTS_FILE = "drafts.json"
"""The drafted Test Steps of a run, read by the database routes on import."""
SERVED = (RUN_FILE, MATRIX_FILE, FINDINGS_FILE, COMPLETENESS_FILE, DRAFT_FILE, DRAFTS_FILE)
"""The only files of a run folder the API opens."""
_RUN_ID = re.compile(r"^[0-9A-Za-z][0-9A-Za-z_-]{0,63}$")
_MEDIA = {
    ".pdf": "application/pdf",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
ExtraDocumentResolver = Callable[[str, str, int, str], tuple[bytes, str] | None]
StageSummaryResolver = Callable[[str], RunStageSummary | None]


def _is_safe_filename(name: str) -> bool:
    return (
        bool(name)
        and name not in (".", "..")
        and not any(ch in name for ch in ('"', "\r", "\n", "\x00", "/", "\\", ";"))
        and all(32 <= ord(ch) != 127 for ch in name)
    )


def _safe_filename(raw: str, doc_id: str, rev: int) -> str:
    name = Path(raw.replace("\\", "/")).name
    if _is_safe_filename(name):
        return name
    fallback = f"{doc_id}_rev{rev}.pdf"
    return fallback if _is_safe_filename(fallback) else "document.pdf"


def _document_headers(filename: str, sha256: str) -> dict[str, str]:
    return {
        "Content-Disposition": f'inline; filename="{filename}"',
        "Content-Security-Policy": "frame-ancestors 'self'",
        "Cache-Control": "private, max-age=300",
        "ETag": f'"{sha256}"',
    }


def _etag_matches(header: str | None, etag: str) -> bool:
    """RFC 9110 weak comparison of an If-None-Match list with the current ETag."""
    if header is None:
        return False
    tags = [t.strip().removeprefix("W/") for t in header.split(",")]
    return "*" in tags or etag in tags


def _not_modified(headers: dict[str, str]) -> Response:
    return Response(
        status_code=304,
        headers={"ETag": headers["ETag"], "Cache-Control": headers["Cache-Control"]},
    )


def read_served(path: Path) -> Any:
    """A file of a run folder, only if it is one of ``SERVED``."""
    if path.name not in SERVED:
        raise ValueError(f"{path.name} is not a file the API serves")
    return json.loads(path.read_text(encoding="utf-8"))


def find_run(runs: Path, run_id: str) -> Path | None:
    """The folder of run ``run_id`` in ``runs``; ``None`` for an id that is not a run's."""
    path = runs / run_id
    return path if _RUN_ID.match(run_id) and (path / RUN_FILE).is_file() else None


def run_summary(path: Path) -> RunSummary:
    meta: dict[str, Any] = read_served(path / RUN_FILE)
    package: dict[str, Any] | None = meta.get("review_package")
    return RunSummary(
        run_id=str(meta["run_id"]),
        created=str(meta["created"]),
        equipment=str(meta["corpus"]["equipment"]),
        model=str(meta["model"]),
        mode=meta["mode"],
        pipeline_version=str(meta["pipeline_version"]),
        review_package=None
        if package is None
        else RunPackage(
            package=str(package["package"]),
            version=str(package["version"]),
            doc_id=str(package["document"]["doc_id"]),
            rev=int(package["document"]["rev"]),
        ),
    )


_RUN_SUMMARY_CACHE_MAX = 4096
type _RunSummaryCacheKey = tuple[str, int, int, int]
_run_summary_cache_lock = threading.Lock()
_run_summary_cache: OrderedDict[_RunSummaryCacheKey, RunSummary] = OrderedDict()


def scan_runs(runs: Path) -> list[RunSummary]:
    """Every run folder, newest first, with a bounded per-file stat/mtime cache."""
    runs_resolved = runs.resolve()
    runs_prefix = str(runs_resolved)
    if not runs_resolved.is_dir():
        with _run_summary_cache_lock:
            stale = [
                k
                for k in _run_summary_cache
                if os.path.dirname(os.path.dirname(k[0])) == runs_prefix
            ]
            for k in stale:
                del _run_summary_cache[k]
        return []

    found: list[RunSummary] = []
    live_keys: set[_RunSummaryCacheKey] = set()
    try:
        with os.scandir(runs_resolved) as entries:
            candidates = [
                Path(entry.path)
                for entry in entries
                if _RUN_ID.match(entry.name) and entry.is_dir()
            ]
    except OSError:
        return []

    for run_dir in candidates:
        run_json = run_dir / RUN_FILE
        try:
            st = run_json.stat()
        except OSError:
            continue
        if not stat.S_ISREG(st.st_mode):
            continue
        key: _RunSummaryCacheKey = (
            str(run_json),
            st.st_mtime_ns,
            st.st_size,
            st.st_ino,
        )
        with _run_summary_cache_lock:
            cached = _run_summary_cache.get(key)
            if cached is not None:
                _run_summary_cache.move_to_end(key)
        if cached is not None:
            live_keys.add(key)
            found.append(cached)
            continue
        try:
            summary = run_summary(run_dir)
        except FileNotFoundError:
            continue
        live_keys.add(key)
        with _run_summary_cache_lock:
            _run_summary_cache[key] = summary
            _run_summary_cache.move_to_end(key)
            while len(_run_summary_cache) > _RUN_SUMMARY_CACHE_MAX:
                _run_summary_cache.popitem(last=False)
        found.append(summary)

    with _run_summary_cache_lock:
        stale = [
            k
            for k in _run_summary_cache
            if os.path.dirname(os.path.dirname(k[0])) == runs_prefix and k not in live_keys
        ]
        for k in stale:
            del _run_summary_cache[k]

    return sorted(found, key=lambda r: r.created, reverse=True)


def create_router(
    runs: Path,
    corpus: Path | None = None,
    *,
    extra_document: ExtraDocumentResolver | None = None,
    stage_summary: StageSummaryResolver | None = None,
) -> APIRouter:
    """``runs``: the directory ``traceq run`` writes run folders into. ``corpus``: the
    released corpus the runs read, for opening a cited page (none: no document route).
    ``extra_document``: optional resolver ``(run_id, doc_id, rev, expected_sha256)`` for
    non-corpus documents such as a run's Protocol Draft.
    The router does not authenticate: ``traceq.app`` mounts it behind the principal, so no
    run is served to an anonymous caller."""
    router = APIRouter()

    def folder(run_id: str) -> Path:
        path = find_run(runs, run_id)
        if path is None:
            raise HTTPException(404, f"no run {run_id}")
        return path

    @router.get("/runs", operation_id="listRuns")
    def list_runs() -> list[RunSummary]:
        """Every run folder, newest first."""
        return scan_runs(runs)

    @router.get("/runs/{run_id}", operation_id="getRun")
    def get_run(run_id: str) -> RunSummary:
        summary = run_summary(folder(run_id))
        if stage_summary is None:
            return summary
        return summary.model_copy(update={"stage_summary": stage_summary(run_id)})

    @router.get("/runs/{run_id}/matrix", operation_id="getMatrix")
    def get_matrix(run_id: str) -> Matrix:
        """The traceability matrix: Coverage class and reason, and cited Evidence."""
        return Matrix.model_validate(read_served(folder(run_id) / MATRIX_FILE))

    @router.get("/runs/{run_id}/findings", operation_id="getFindings")
    def get_findings(run_id: str) -> Findings:
        """The Pre-review: Check Findings, AI Findings kept apart, and missing documents."""
        return Findings.model_validate(read_served(folder(run_id) / FINDINGS_FILE))

    @router.get("/runs/{run_id}/dropped", operation_id="getDropped")
    def get_dropped(run_id: str) -> list[DroppedClaim]:
        """The claims the citation check dropped, each with its subject and reason."""
        meta: dict[str, Any] = read_served(folder(run_id) / RUN_FILE)
        return [
            DroppedClaim(claim=str(d["claim"]), id=str(d["id"]), reason=str(d["reason"]))
            for d in meta.get("dropped", [])
        ]

    @router.get("/runs/{run_id}/completeness", operation_id="getCompleteness")
    def get_completeness(run_id: str) -> Completeness:
        """The URS completeness check; not found for a run written before it existed."""
        path = folder(run_id) / COMPLETENESS_FILE
        if not path.is_file():
            raise HTTPException(404, f"the completeness check did not run for {run_id}")
        return Completeness.model_validate(read_served(path))

    def _resolve_document(run_id: str, doc_id: str, rev: int) -> tuple[bytes, str, dict[str, str]]:
        meta: dict[str, Any] = read_served(folder(run_id) / RUN_FILE)
        read = {
            (str(d["doc_id"]), int(d["rev"])): str(d["sha256"]) for d in meta["corpus"]["documents"]
        }
        if (doc_id, rev) in read:
            expected_sha = read[(doc_id, rev)]
            if corpus is not None:
                try:
                    doc = Corpus.load(corpus, str(meta["corpus"]["equipment"])).find(doc_id, rev)
                except ValueError:
                    doc = None
                if doc is not None and doc.sha256 == expected_sha and doc.path.is_file():
                    data = doc.path.read_bytes()
                    if hashlib.sha256(data).hexdigest() != doc.sha256:
                        raise HTTPException(
                            404, f"{doc_id} rev {rev}: bytes do not match the manifest"
                        )
                    media = _MEDIA.get(doc.path.suffix.lower(), "application/octet-stream")
                    return data, media, _document_headers(doc.path.name, doc.sha256)
            if extra_document is not None:
                resolved = extra_document(run_id, doc_id, rev, expected_sha)
                if resolved is not None:
                    data, raw_name = resolved
                    if hashlib.sha256(data).hexdigest() != expected_sha:
                        raise HTTPException(
                            404, f"{doc_id} rev {rev}: bytes do not match the manifest"
                        )
                    safe_name = _safe_filename(raw_name, doc_id, rev)
                    media = _MEDIA.get(Path(safe_name).suffix.lower(), "application/octet-stream")
                    return data, media, _document_headers(safe_name, expected_sha)
            raise HTTPException(404, f"{doc_id} rev {rev} is not in the served corpus")

        package = meta.get("review_package")
        pkg_doc: Any = (
            cast(dict[str, Any], package).get("document") if isinstance(package, dict) else None
        )
        if extra_document is not None and isinstance(pkg_doc, dict):
            doc_entry = cast(dict[str, Any], pkg_doc)
            try:
                matches = (str(doc_entry["doc_id"]), int(doc_entry["rev"])) == (doc_id, rev)
                expected_sha = str(doc_entry["sha256"])
            except (KeyError, TypeError, ValueError):
                matches = False
                expected_sha = ""
            if matches:
                resolved = extra_document(run_id, doc_id, rev, expected_sha)
                if resolved is None:
                    raise HTTPException(404, f"{doc_id} rev {rev} is not available")
                data, raw_name = resolved
                if hashlib.sha256(data).hexdigest() != expected_sha:
                    raise HTTPException(404, f"{doc_id} rev {rev}: bytes do not match the manifest")
                safe_name = _safe_filename(raw_name, doc_id, rev)
                media = _MEDIA.get(Path(safe_name).suffix.lower(), "application/pdf")
                return data, media, _document_headers(safe_name, expected_sha)

        raise HTTPException(404, f"{doc_id} rev {rev} is not a document of this run")

    @router.get(
        "/runs/{run_id}/documents/{doc_id}/{rev}",
        operation_id="getDocument",
        response_class=Response,
        responses={200: {"content": {m: {} for m in _MEDIA.values()}}},
    )
    def get_document(
        run_id: str,
        doc_id: str,
        rev: int,
        request: Request,
    ) -> Response:
        """A document the run read, as released: a citation links here with ``#page=N``."""
        data, media, headers = _resolve_document(run_id, doc_id, rev)
        if _etag_matches(request.headers.get("if-none-match"), headers["ETag"]):
            return _not_modified(headers)
        return Response(data, media_type=media, headers=headers)

    @router.head(
        "/runs/{run_id}/documents/{doc_id}/{rev}",
        include_in_schema=False,
        response_class=Response,
    )
    def head_document(
        run_id: str,
        doc_id: str,
        rev: int,
        request: Request,
    ) -> Response:
        """Pre-check document availability and media type without transferring bytes.

        The bytes are still read and hashed against the manifest: the manifest sha alone does
        not prove the file on disk is the released one."""
        data, media, headers = _resolve_document(run_id, doc_id, rev)
        if _etag_matches(request.headers.get("if-none-match"), headers["ETag"]):
            return _not_modified(headers)
        return Response(
            b"",
            media_type=media,
            headers={**headers, "Content-Length": str(len(data))},
        )

    return router
