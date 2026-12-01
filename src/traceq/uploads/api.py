"""The routes for uploading a Protocol Draft from the browser and following its run.

Upload and polling need the deciding role and an Equipment in the scope of the upload settings
(one Equipment). The body is the PDF itself (``Content-Type: application/pdf``), so there is
no file name to trust: it is counted while read against the size cap, checked for the PDF
signature and the page cap, hashed, and stored under its hash. The budget is reserved in the
same transaction that queues the job, and a refusal queues nothing. The worker
(``traceq.uploads.worker``) does the rest; a client polls ``getDraftUpload``.

Mode Cloud sends text to an external provider (ADR 0001): only synthetic data is allowed. The
upload page says so; so does ``DraftUploads.cloud_notice`` for any client.

No ``from __future__ import annotations``: FastAPI reads the annotations naming the
per-application dependency (``principal``), a local name, at definition time.
"""

import math
import threading
import time
from collections import deque
from collections.abc import Callable
from decimal import Decimal
from typing import Annotated, Literal, cast

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session

from traceq.audit import Actor
from traceq.db import transaction
from traceq.db.draft_revisions import latest_draft_revision
from traceq.db.locks import lock_equipment
from traceq.db.ranges import BIGINT_MAX
from traceq.db.vault_queries import (
    EQUIPMENT_TAG_RE,
    VAULT_DOCUMENTS,
    canonical_vault_manifest_sha256,
    has_blocking_protocol_for_new_run,
    resolve_known_equipment,
)
from traceq.identity import Principal
from traceq.uploads import checks, store
from traceq.uploads.runner import UploadSettings, draft_doc_id, has_draft_recording
from traceq.uploads.schemas import JobStatus, UploadJobView, UploadModel
from traceq.uploads.vault_api import create_vault_router

CLOUD_NOTICE = (
    "Mode Cloud sends the text of the document to an external model provider. Upload only"
    " synthetic data (ADR 0001): never a real plant document."
)


class DraftUploads(UploadModel):
    equipment: str
    max_bytes: int
    max_pages: int
    live_budget_usd: float
    live_remaining_usd: float
    cloud_notice: str
    jobs: list[UploadJobView]
    """The Equipment's newest uploads, newest revision first: at most ``LIST_LIMIT`` of them."""
    total: int
    """How many uploads the Equipment has in all."""
    truncated: bool
    """Whether ``jobs`` holds fewer than ``total``: the oldest uploads are not listed."""


def _view(j: store.Job) -> UploadJobView:
    return UploadJobView(
        id=j.id,
        equipment=j.equipment,
        job_kind=cast(Literal["draft_upload", "vault_analysis"], j.job_kind),
        rev=j.rev,
        sha256=j.sha256,
        size_bytes=j.size_bytes,
        pages=j.pages,
        status=cast(JobStatus, j.status),
        reserved_usd=float(j.reserved_usd),
        cost_usd=None if j.cost_usd is None else float(j.cost_usd),
        run_id=j.run_id,
        message=j.message,
        at=j.at,
        started_at=j.started_at,
        finished_at=j.finished_at,
        name=j.actor.name,
    )


class _RateLimiter:
    """Thread-safe, per-process sliding-window rate limiter keyed by ``(subject, issuer)``.

    Rejected requests are not recorded so retries do not extend a lockout. Expired buckets are
    swept across the map periodically (and on capacity) to bound memory growth.
    """

    def __init__(
        self,
        limit: int,
        window_seconds: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        max_buckets: int = 10_000,
    ) -> None:
        self._limit = limit
        self._window = window_seconds
        self._clock = clock
        self._max_buckets = max_buckets
        self._lock = threading.Lock()
        self._buckets: dict[tuple[str, str], deque[float]] = {}
        self._last_sweep = clock()

    def _sweep_locked(self, cutoff: float) -> None:
        empty: list[tuple[str, str]] = []
        for k, bucket in self._buckets.items():
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if not bucket:
                empty.append(k)
        for k in empty:
            del self._buckets[k]

    def check(self, key: tuple[str, str]) -> int | None:
        """Returns ``None`` if allowed (and records the request), or ``Retry-After`` seconds
        (at least 1) if the rate limit is exceeded."""
        now = self._clock()
        cutoff = now - self._window
        with self._lock:
            if now - self._last_sweep >= self._window or len(self._buckets) >= self._max_buckets:
                self._sweep_locked(cutoff)
                self._last_sweep = now
            bucket = self._buckets.get(key)
            if bucket is None:
                if len(self._buckets) >= self._max_buckets:
                    oldest_key = min(self._buckets, key=lambda k: self._buckets[k][-1])
                    del self._buckets[oldest_key]
                bucket = deque[float]()
                self._buckets[key] = bucket
            else:
                while bucket and bucket[0] <= cutoff:
                    bucket.popleft()
            if len(bucket) >= self._limit:
                return max(1, math.ceil(bucket[0] + self._window - now))
            bucket.append(now)
            return None


def create_router(
    db: Engine | None,
    principal: Callable[..., Principal],
    settings: UploadSettings | None,
    *,
    rate_limit_clock: Callable[[], float] = time.monotonic,
) -> APIRouter:
    """``settings``: none when uploads are not configured; the routes then answer 404."""
    router = APIRouter()
    limiter = (
        None
        if settings is None
        else _RateLimiter(
            settings.rate_limit_requests,
            settings.rate_limit_window_seconds,
            clock=rate_limit_clock,
        )
    )

    def database() -> Engine:
        if db is None:
            raise HTTPException(401, "no database is configured")
        return db

    def scoped(who: Principal, equipment: str | None) -> UploadSettings:
        if not who.may_decide:
            raise HTTPException(403, "uploading a draft needs the deciding role")
        if settings is None:
            raise HTTPException(404, "uploads are not enabled")
        if (
            equipment is not None
            and settings.equipment is not None
            and equipment.strip().upper() != settings.equipment.strip().upper()
        ):
            raise HTTPException(403, f"uploads are not enabled for {equipment}")
        return settings

    def resolve_equipment(session: Session, conf: UploadSettings, equipment: str) -> str:
        if conf.equipment is not None:
            return conf.equipment
        normalized = equipment.strip().upper()
        if not EQUIPMENT_TAG_RE.match(normalized):
            raise HTTPException(
                422,
                "Equipment tag must be 2-32 characters [A-Z0-9_-] starting with a letter or digit",
            )
        resolved = resolve_known_equipment(session, normalized)
        if resolved is None:
            raise HTTPException(404, f"Equipment {normalized} is not registered")
        return resolved[0]

    def reserve(
        conf: UploadSettings, actor: Actor, data: bytes, checked: checks.Checked, equipment: str
    ) -> store.Job:
        ceiling = store.usd(conf.budget_usd)
        # Content-addressed and idempotent; write before the DB transaction so disk I/O never
        # holds DB locks and the blob is guaranteed on disk before the worker sees the job.
        store.save_blob(conf.blobs, checked.sha256, data)
        with transaction(database()) as session:
            lock_equipment(session, equipment)
            if has_blocking_protocol_for_new_run(session, equipment):
                raise store.DuplicateUpload(
                    f"Equipment {equipment} has a submitted or approved Protocol; return it to"
                    " Draft before uploading a new Protocol Draft"
                )
            vault_rows = [
                dict(r)
                for r in session.execute(
                    select(VAULT_DOCUMENTS)
                    .where(VAULT_DOCUMENTS.c.equipment == equipment)
                    .order_by(VAULT_DOCUMENTS.c.doc_id, VAULT_DOCUMENTS.c.rev.desc())
                )
                .mappings()
                .all()
            ]
            if vault_rows:
                manifest_sha = canonical_vault_manifest_sha256(equipment, vault_rows)
                analyzed = (
                    session.execute(
                        text(
                            "SELECT 1 FROM upload_jobs"
                            " WHERE equipment = :equipment"
                            " AND job_kind = 'vault_analysis'"
                            " AND sha256 = :sha"
                            " AND status = 'succeeded'"
                            " LIMIT 1"
                        ),
                        {"equipment": equipment, "sha": manifest_sha},
                    ).first()
                    is not None
                )
                if not analyzed:
                    raise store.DuplicateUpload(
                        f"Equipment {equipment} has unanalyzed documents in its Reference Vault;"
                        " run Vault Analysis before uploading a Protocol Draft"
                    )
            if store.already_uploaded(session, equipment, checked.sha256):
                raise store.DuplicateUpload(
                    "these bytes were already uploaded for this Equipment; a revision needs"
                    " a changed file"
                )
            rev = store.next_rev(
                session,
                equipment,
                latest_draft_revision(session, equipment, draft_doc_id(equipment)),
            )
            replays = has_draft_recording(conf, checked.sha256, rev, equipment=equipment)
            if not replays and (conf.live is None or conf.budget_usd <= 0):
                raise store.BudgetRefused(
                    f"no model recording exists for these bytes as revision {rev}, and reading"
                    " them live is off (the live budget is 0)"
                )
            estimate = (
                Decimal(0) if replays else store.usd(checked.pages * conf.estimate_per_page_usd)
            )
            job = store.accept(
                session,
                actor,
                equipment=equipment,
                rev=rev,
                sha256=checked.sha256,
                size_bytes=checked.size_bytes,
                pages=checked.pages,
                estimate=estimate,
                ceiling=ceiling,
                max_open_jobs_per_user=conf.max_open_jobs_per_user,
                max_reserved_usd_per_user=store.usd(conf.max_reserved_usd_per_user),
            )
        return job

    @router.get("/equipment/{equipment}/drafts", operation_id="listDraftUploads")
    def list_uploads(equipment: str, who: Annotated[Principal, Depends(principal)]) -> DraftUploads:
        """The Equipment's uploaded drafts and the limits an upload must keep."""
        conf = scoped(who, equipment)
        with transaction(database()) as session:
            canonical_eq = resolve_equipment(session, conf, equipment)
            jobs = store.for_equipment(session, canonical_eq)
            total = store.count_for_equipment(session, canonical_eq)
            reserved, spent = store.budget(session)
        ceiling = store.usd(conf.budget_usd)
        return DraftUploads(
            equipment=canonical_eq,
            max_bytes=conf.max_bytes,
            max_pages=conf.max_pages,
            live_budget_usd=float(ceiling),
            live_remaining_usd=float(max(ceiling - reserved - spent, Decimal(0))),
            cloud_notice=CLOUD_NOTICE,
            jobs=[_view(j) for j in jobs],
            total=total,
            truncated=total > len(jobs),
        )

    @router.post(
        "/equipment/{equipment}/drafts",
        operation_id="uploadDraft",
        status_code=202,
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}},
            }
        },
    )
    async def upload(
        equipment: str, request: Request, who: Annotated[Principal, Depends(principal)]
    ) -> UploadJobView:
        """Queues a Protocol Draft PDF as the Equipment's next revision. The body is the PDF.
        Refused when it is not a PDF (415, 422), passes the size or page cap (413, 422), holds
        bytes already uploaded for the Equipment (409), or has no recording as the revision it
        would be and the live budget does not cover reading it live (402)."""
        conf = scoped(who, equipment)
        if limiter is not None:
            retry_after = limiter.check((who.subject, who.issuer))
            if retry_after is not None:
                raise HTTPException(
                    429,
                    "too many upload requests; try again later",
                    headers={"Retry-After": str(retry_after)},
                )
        if conf.equipment is not None:
            canonical_eq = conf.equipment
        else:
            with transaction(database()) as session:
                canonical_eq = resolve_equipment(session, conf, equipment)
        if (
            request.headers.get("content-type", "").split(";")[0].strip().lower()
            != "application/pdf"
        ):
            raise HTTPException(415, "send the PDF as the body, as application/pdf")
        declared = request.headers.get("content-length")
        if declared is not None and declared.isdigit() and int(declared) > conf.max_bytes:
            raise HTTPException(413, "the file passes the size cap")
        chunks: list[bytes] = []
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > conf.max_bytes:
                raise HTTPException(413, "the file passes the size cap")
            chunks.append(chunk)
        data = b"".join(chunks)
        actor = Actor(subject=who.subject, issuer=who.issuer, name=who.name)

        def accept() -> store.Job:
            checked = checks.check_pdf(data, max_bytes=conf.max_bytes, max_pages=conf.max_pages)
            return reserve(conf, actor, data, checked, canonical_eq)

        try:
            job = await run_in_threadpool(accept)
        except checks.TooLarge as e:
            raise HTTPException(413, str(e)) from e
        except checks.Refused as e:
            raise HTTPException(422, str(e)) from e
        except store.DuplicateUpload as e:
            raise HTTPException(409, str(e)) from e
        except store.UserJobLimitReached as e:
            raise HTTPException(429, str(e)) from e
        except store.BudgetRefused as e:
            raise HTTPException(402, str(e)) from e
        return _view(job)

    @router.get("/uploads/{job_id}", operation_id="getDraftUpload")
    def get_upload(
        job_id: Annotated[int, Path(ge=1, le=BIGINT_MAX)],
        who: Annotated[Principal, Depends(principal)],
    ) -> UploadJobView:
        """Where an upload or analysis job stands: ``queued``, ``running``, ``succeeded`` (with its
        run) or ``failed`` (with why)."""
        scoped(who, None)
        with transaction(database()) as session:
            job = store.get(session, job_id)
        if (
            job is None
            or settings is None
            or (settings.equipment is not None and job.equipment != settings.equipment)
        ):
            raise HTTPException(404, f"no upload {job_id}")
        return _view(job)

    @router.post("/uploads/{job_id}/cancel", operation_id="cancelUpload")
    def cancel_upload(
        job_id: Annotated[int, Path(ge=1, le=BIGINT_MAX)],
        who: Annotated[Principal, Depends(principal)],
    ) -> UploadJobView:
        """Cancels the caller's own ``queued`` upload or analysis job and releases its budget
        reservation."""
        scoped(who, None)
        actor = Actor(subject=who.subject, issuer=who.issuer, name=who.name)
        try:
            with transaction(database()) as session:
                if settings is not None and settings.equipment is not None:
                    existing = store.get(session, job_id)
                    if existing is not None and existing.equipment != settings.equipment:
                        raise store.UnknownJob(f"no upload has the id {job_id}")
                cancelled = store.cancel_queued_job(session, job_id, actor)
        except store.UnknownJob as e:
            raise HTTPException(404, str(e)) from e
        except store.NotJobOwner as e:
            raise HTTPException(403, str(e)) from e
        except store.NotCancellable as e:
            raise HTTPException(409, str(e)) from e
        return _view(cancelled)

    router.include_router(
        create_vault_router(
            db,
            principal,
            settings,
            rate_limiter=limiter,
            view_job=_view,
        )
    )

    return router
