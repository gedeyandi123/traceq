"""The composed API application: the routers of the modules, in one FastAPI app.

Two states (spec #105). With default settings it trusts no issuer and has no database: the
read-only run-folder API, and every database route answers 401. With a trusted issuer and a
database both configured, the database routes work; it refuses to start with only one.

``python -m traceq.app.api OUT`` writes the OpenAPI schema the TypeScript client is
generated from (ADR 0003).
"""

from __future__ import annotations

import json
import logging
import math
import sys
import threading
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, cast

from fastapi import Depends, FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import URL, make_url

from traceq.app.demo_presets import create_demo_presets_router
from traceq.assembly import written
from traceq.assembly.api import create_router as assembly_router
from traceq.audit.api import create_router as audit_router
from traceq.db import engine, transaction
from traceq.execution.api import create_router as execution_router
from traceq.identity import IdentitySettings, Verifier
from traceq.identity.http import authenticate, require_fresh_auth
from traceq.proposals.api import create_router as proposals_router
from traceq.registry import create_router as registry_router
from traceq.rounds import create_router as rounds_router
from traceq.rounds import register_import as register_round_import
from traceq.runs.api import create_router as runs_router
from traceq.uploads import UploadSettings, Worker, subprocess_runner
from traceq.uploads import create_router as uploads_router
from traceq.uploads.store import find_blob, reap_queued

log = logging.getLogger("traceq.app")


def _resolve_package_document(
    review_package: Path, doc_id: str, rev: int, expected_sha256: str
) -> tuple[bytes, str] | None:
    manifest_path = review_package / "manifest.json"
    if not manifest_path.is_file():
        return None
    try:
        manifest: dict[str, Any] = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    package_name = str(manifest.get("package", ""))
    entries = manifest.get("documents", [])
    if not isinstance(entries, list):
        return None
    root_resolved = review_package.resolve()
    for raw_entry in cast(list[Any], entries):
        if not isinstance(raw_entry, dict):
            continue
        entry = cast(dict[str, Any], raw_entry)
        try:
            entry_match = (
                str(entry["doc_id"]) == doc_id
                and int(entry["rev"]) == rev
                and str(entry["sha256"]) == expected_sha256
            )
            raw_rel = str(entry["path"])
        except (KeyError, TypeError, ValueError):
            continue
        if not entry_match:
            continue
        rel = Path(raw_rel)
        if rel.is_absolute():
            continue
        parts = rel.parts
        candidate = (
            review_package.joinpath(*parts[1:])
            if len(parts) > 1 and parts[0] == package_name
            else review_package / rel
        )
        resolved = candidate.resolve()
        if not resolved.is_relative_to(root_resolved) or not resolved.is_file():
            continue
        return resolved.read_bytes(), resolved.name
    return None


def create_app(
    runs: Path,
    corpus: Path | None = None,
    *,
    identity: IdentitySettings | None = None,
    database: URL | str | None = None,
    worker_database: URL | str | None = None,
    uploads: UploadSettings | None = None,
    run_worker: bool = False,
    review_package: Path | None = None,
    demo_preset_equipment: str | None = None,
) -> FastAPI:
    """``runs``: the directory ``traceq run`` writes run folders into. ``corpus``: the
    released corpus the runs read, for opening a cited page (none: no document route).
    ``identity``: the trusted issuer; ``database``: the database, connected as the
    application role. Both or neither. ``uploads``: where drafts may be uploaded (needs the
    database); ``run_worker``: also run the one upload worker in this process (needs
    ``worker_database``, connected as the worker role). With a database
    and no ``uploads``, the start of the app fails the ``queued`` uploads that have waited over
    ``store.REAP_AFTER`` (ten minutes), while no worker holds the worker lock, and releases their
    reservation: nothing here would ever run them, and each holds back the signature of the
    Protocols of its Equipment (ticket #428). Do not run such a server beside one with uploads
    on a single database.
    ``review_package``: released Review Package directory for serving its Protocol Draft."""
    if (identity is None) != (database is None):
        raise ValueError("configure both a trusted issuer and a database, or neither")
    if uploads is not None and database is None:
        raise ValueError("uploads need the trusted issuer and the database")
    if run_worker and uploads is None:
        raise ValueError("a worker needs the upload settings")
    if run_worker and worker_database is None:
        raise ValueError("a worker needs worker_database")

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        if uploads is None and db is not None:
            try:
                with transaction(db) as session:
                    reaped = reap_queued(session)
                if reaped:
                    log.warning(
                        "uploads are off: failed %d queued upload(s) that no worker would run",
                        len(reaped),
                    )
            except Exception:  # a database that is away must not stop the server from starting
                log.exception("could not fail the queued uploads at start")
        if not run_worker or uploads is None or db is None or worker_db is None:
            yield
            return
        stop = threading.Event()
        runner = subprocess_runner(uploads, runs)
        worker = Worker(worker_db, runner, uploads.blobs, runs, idle=runner.wait_idle)
        thread = threading.Thread(
            target=worker.loop, args=(stop,), name="upload-worker", daemon=True
        )
        thread.start()
        try:
            yield
        finally:
            stop.set()
            runner.close()
            thread.join(timeout=5)

    app = FastAPI(
        lifespan=lifespan,
        title="TraceQ",
        version="0.1.0",
        summary="Run folders read-only; Proposals in the database, behind a token.",
    )
    verifier = None if identity is None else Verifier(identity)
    db = None if database is None else engine(make_url(database))
    worker_db = None if worker_database is None else engine(make_url(worker_database))
    principal = authenticate(verifier)
    fresh_auth = require_fresh_auth(verifier)

    def _extra_document(
        _run_id: str, doc_id: str, rev: int, expected_sha256: str
    ) -> tuple[bytes, str] | None:
        if uploads is not None:
            path = find_blob(uploads.blobs, expected_sha256)
            if path is not None and path.is_file():
                return path.read_bytes(), f"{doc_id}_rev{rev}{path.suffix}"
        if review_package is not None:
            return _resolve_package_document(review_package, doc_id, rev, expected_sha256)
        return None

    extra_document = _extra_document if uploads is not None or review_package is not None else None
    app.include_router(
        runs_router(runs, corpus, extra_document=extra_document),
        dependencies=[Depends(principal)],
    )
    app.include_router(
        proposals_router(
            runs,
            db,
            principal,
            before_accepting=written.guard_accepting,
            after_import=register_round_import,
        )
    )
    app.include_router(assembly_router(runs, db, principal, fresh_auth=fresh_auth))
    app.include_router(execution_router(db, principal, fresh_auth=fresh_auth))
    app.include_router(rounds_router(runs, db, principal))
    app.include_router(registry_router(runs, db, principal))
    app.include_router(uploads_router(db, principal, uploads))
    app.include_router(
        create_demo_presets_router(
            db,
            principal,
            corpus=corpus,
            uploads=uploads,
            review_package=review_package,
            preset_equipment=demo_preset_equipment,
        )
    )
    app.include_router(audit_router(db), dependencies=[Depends(principal)])

    @app.exception_handler(RequestValidationError)
    async def _validation_error_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        def _sanitize(obj: Any) -> Any:
            if isinstance(obj, float) and not math.isfinite(obj):
                return str(obj)
            if isinstance(obj, dict):
                d = cast(dict[str, Any], obj)
                return {k: _sanitize(v) for k, v in d.items()}
            if isinstance(obj, list | tuple):
                seq = cast(list[Any] | tuple[Any, ...], obj)
                return [_sanitize(v) for v in seq]
            return obj

        return JSONResponse(
            status_code=422,
            content={"detail": jsonable_encoder(_sanitize(exc.errors()))},
        )

    return app


def openapi_schema() -> dict[str, Any]:
    """The OpenAPI schema; it does not depend on which folders are served."""
    return create_app(Path("runs")).openapi()


def write_openapi(out: Path) -> None:
    text = json.dumps(openapi_schema(), ensure_ascii=False, indent=2) + "\n"
    out.write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    write_openapi(Path(sys.argv[1]))
