"""Reference Document Vault and unified Vault Analysis routes (Slice 2, #510).

No ``from __future__ import annotations``: FastAPI reads the annotations naming the
per-application dependency (``principal``), a local name, at definition time.
"""

from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Literal, cast

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict
from sqlalchemy import Engine, insert, select, text
from sqlalchemy.orm import Session

from traceq import audit
from traceq.ai import Recorder
from traceq.audit import Actor
from traceq.db import transaction
from traceq.db.locks import lock_equipment
from traceq.db.vault_queries import (
    VAULT_DOC_ID_RE,
    VAULT_DOCUMENTS,
    EquipmentRecord,
    canonical_vault_manifest_sha256,
    has_blocking_protocol_for_new_run,
    resolve_known_equipment,
)
from traceq.documents import VERSIONS, CorpusDocument, IngestCache
from traceq.documents.scan import is_ocr_available
from traceq.identity import Principal
from traceq.runs.run import INGEST_DIR, PIPELINE_VERSION
from traceq.traceability.pipeline import segment_request
from traceq.uploads import checks, store
from traceq.uploads.rate_limit import PostgresRateLimiter, enforce_rate_limit
from traceq.uploads.runner import (
    UploadSettings,
    has_draft_recording,
    live_recordings,
)
from traceq.uploads.schemas import UploadJobView

CLOUD_NOTICE = (
    "Mode Cloud sends the text of the document to an external model provider. Upload only"
    " synthetic data (ADR 0001): never a real plant document."
)

VAULT_DOC_TYPES: frozenset[str] = frozenset(
    {
        "urs",
        "risk_assessment",
        "datasheet",
        "functional_spec",
        "dq_report",
        "material_certificate",
        "calibration_certificate",
        "fat",
        "sat",
        "iq_protocol",
        "oq_protocol",
        "vmp",
        "sop",
        "vendor_assessment",
        "other",
    }
)

VaultDocFormat = Literal["born_digital", "scan", "xlsx"]
VaultDocLanguage = Literal["id", "en"]
VaultDocScope = Literal["equipment", "site"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class VaultDocumentView(_Model):
    id: int
    equipment: str
    doc_id: str
    rev: int
    doc_type: str
    format: VaultDocFormat
    language: VaultDocLanguage
    scope: VaultDocScope
    sha256: str
    size_bytes: int
    pages: int
    at: datetime
    uploaded_by: str


class VaultDocumentGroup(_Model):
    doc_id: str
    doc_type: str
    language: VaultDocLanguage
    scope: VaultDocScope
    latest: VaultDocumentView
    revisions: list[VaultDocumentView]


class VaultView(_Model):
    equipment: str
    name: str | None = None
    category: str | None = None
    notes: str | None = None
    documents: list[VaultDocumentGroup]
    has_urs: bool
    active_pages: int
    protocol_locked: bool
    replays_at_zero_usd: bool
    estimated_live_usd: float
    live_budget_usd: float
    live_remaining_usd: float
    max_pdf_bytes: int
    max_xlsx_bytes: int
    max_text_pages: int
    max_scan_pages: int
    max_run_pages: int
    ocr_available: bool
    cloud_notice: str
    jobs: list[UploadJobView]


def _doc_view(row: dict[str, Any]) -> VaultDocumentView:
    return VaultDocumentView(
        id=int(row["id"]),
        equipment=str(row["equipment"]),
        doc_id=str(row["doc_id"]),
        rev=int(row["rev"]),
        doc_type=str(row["doc_type"]),
        format=cast(VaultDocFormat, str(row["format"])),
        language=cast(VaultDocLanguage, str(row["language"])),
        scope=cast(VaultDocScope, str(row["scope"])),
        sha256=str(row["sha256"]),
        size_bytes=int(row["size_bytes"]),
        pages=int(row["pages"]),
        at=row["at"],
        uploaded_by=str(row["name"]),
    )


def _group_documents(rows: list[dict[str, Any]]) -> list[VaultDocumentGroup]:
    by_id: dict[str, list[VaultDocumentView]] = {}
    for r in rows:
        v = _doc_view(r)
        by_id.setdefault(v.doc_id, []).append(v)
    groups: list[VaultDocumentGroup] = []
    for doc_id in sorted(by_id):
        revs = sorted(by_id[doc_id], key=lambda x: x.rev, reverse=True)
        latest = revs[0]
        groups.append(
            VaultDocumentGroup(
                doc_id=doc_id,
                doc_type=latest.doc_type,
                language=latest.language,
                scope=latest.scope,
                latest=latest,
                revisions=revs,
            )
        )
    return groups


def _vault_replays_at_zero_usd(
    session: Session,
    conf: UploadSettings,
    equipment: str,
    groups: list[VaultDocumentGroup],
    manifest_sha: str,
) -> bool:
    if not groups or not any(g.doc_type == "urs" for g in groups):
        return False
    live = live_recordings(conf)
    prerecorded_cache = IngestCache(
        None,
        reads=[
            conf.recordings / INGEST_DIR,
            conf.package_recordings / INGEST_DIR,
        ],
    )
    live_cache = IngestCache(None, reads=[live / INGEST_DIR])
    recorder = Recorder(
        live,
        conf.model,
        PIPELINE_VERSION,
        reads=(conf.recordings, conf.package_recordings),
    )
    used_live_cache = False
    for g in groups:
        d = g.latest
        ver = VERSIONS[d.format]
        ingested = prerecorded_cache.get(d.sha256, ver)
        if ingested is None:
            ingested = live_cache.get(d.sha256, ver)
            if ingested is None:
                return False
            used_live_cache = True
        if d.doc_type == "urs":
            cdoc = CorpusDocument(
                doc_id=d.doc_id,
                rev=d.rev,
                type=d.doc_type,
                format=d.format,
                language=d.language,
                path=Path(),
                sha256=d.sha256,
            )
            for page_num, page in enumerate(ingested.pages, 1):
                req = segment_request(cdoc, page_num, page.text)
                if not recorder.is_recorded(req):
                    return False

    if used_live_cache:
        has_succeeded_manifest = (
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
        if not has_succeeded_manifest:
            return False

    latest_draft = (
        session.execute(
            text(
                "SELECT rev, sha256 FROM upload_jobs"
                " WHERE equipment = :equipment"
                " AND job_kind = 'draft_upload'"
                " AND status = 'succeeded'"
                " ORDER BY rev DESC, id DESC LIMIT 1"
            ),
            {"equipment": equipment},
        )
        .mappings()
        .first()
    )
    if latest_draft is None:
        return True
    return has_draft_recording(
        conf, str(latest_draft["sha256"]), int(latest_draft["rev"]), equipment=equipment
    )


def build_vault_view(
    session: Session,
    conf: UploadSettings,
    canonical_eq: str,
    reg: EquipmentRecord | None,
    view_job: Callable[[store.Job], UploadJobView],
) -> VaultView:
    raw_rows = [
        dict(r)
        for r in session.execute(
            select(VAULT_DOCUMENTS)
            .where(VAULT_DOCUMENTS.c.equipment == canonical_eq)
            .order_by(VAULT_DOCUMENTS.c.doc_id, VAULT_DOCUMENTS.c.rev.desc())
        )
        .mappings()
        .all()
    ]
    groups = _group_documents(raw_rows)
    has_urs = any(g.doc_type == "urs" for g in groups)
    active_pages = sum(g.latest.pages for g in groups)
    protocol_locked = has_blocking_protocol_for_new_run(session, canonical_eq)
    manifest_sha = canonical_vault_manifest_sha256(canonical_eq, raw_rows)
    replays = _vault_replays_at_zero_usd(session, conf, canonical_eq, groups, manifest_sha)
    estimated = (
        0.0 if replays else float(store.usd(active_pages * conf.analysis_estimate_per_page_usd))
    )
    reserved, spent = store.budget(session)
    ceiling = store.usd(conf.budget_usd)
    jobs = store.for_equipment(session, canonical_eq, job_kind=None)
    return VaultView(
        equipment=canonical_eq,
        name=reg.name if reg is not None else None,
        category=reg.category if reg is not None else None,
        notes=reg.notes if reg is not None else None,
        documents=groups,
        has_urs=has_urs,
        active_pages=active_pages,
        protocol_locked=protocol_locked,
        replays_at_zero_usd=replays,
        estimated_live_usd=estimated,
        live_budget_usd=float(ceiling),
        live_remaining_usd=float(max(ceiling - reserved - spent, Decimal(0))),
        max_pdf_bytes=conf.max_pdf_bytes,
        max_xlsx_bytes=conf.max_xlsx_bytes,
        max_text_pages=conf.max_text_pages,
        max_scan_pages=conf.max_scan_pages,
        max_run_pages=conf.max_run_pages,
        ocr_available=is_ocr_available(),
        cloud_notice=CLOUD_NOTICE,
        jobs=[view_job(j) for j in jobs],
    )


def create_vault_router(
    db: Engine | None,
    principal: Callable[..., Any],
    settings: UploadSettings | None,
    *,
    rate_limiter: PostgresRateLimiter | None,
    view_job: Callable[[store.Job], UploadJobView],
) -> APIRouter:
    router = APIRouter()

    def database() -> Engine:
        if db is None:
            raise HTTPException(401, "no database is configured")
        return db

    def scoped(who: Principal, equipment: str, *, require_decider: bool) -> UploadSettings:
        if require_decider and not who.may_decide:
            raise HTTPException(403, "modifying the Reference Vault needs the deciding role")
        if settings is None:
            raise HTTPException(404, "uploads are not enabled")
        if (
            settings.equipment is not None
            and equipment.strip().upper() != settings.equipment.strip().upper()
        ):
            raise HTTPException(403, f"uploads are not enabled for {equipment}")
        return settings

    @router.get("/equipment/{equipment}/vault", operation_id="getEquipmentVault")
    def get_vault(equipment: str, who: Annotated[Principal, Depends(principal)]) -> VaultView:
        """Lists the Equipment's Reference Vault documents, caps, replay/budget status, and
        recent analysis/draft jobs."""
        conf = scoped(who, equipment, require_decider=False)
        with transaction(database()) as session:
            resolved = resolve_known_equipment(session, equipment)
            if resolved is None:
                raise HTTPException(404, f"Equipment {equipment} is not registered")
            canonical_eq, reg = resolved
            return build_vault_view(session, conf, canonical_eq, reg, view_job)

    @router.post(
        "/equipment/{equipment}/vault/documents",
        operation_id="uploadVaultDocument",
        status_code=201,
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {
                    "application/pdf": {"schema": {"type": "string", "format": "binary"}},
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {
                        "schema": {"type": "string", "format": "binary"}
                    },
                    "application/octet-stream": {"schema": {"type": "string", "format": "binary"}},
                },
            }
        },
    )
    async def upload_vault_document(
        equipment: str,
        request: Request,
        who: Annotated[Principal, Depends(principal)],
        doc_type: Annotated[str, Query()],
        language: Annotated[VaultDocLanguage, Query()],
        doc_id: Annotated[str | None, Query()] = None,
        rev: Annotated[int | None, Query(ge=0)] = None,
        force_ocr: Annotated[bool, Query()] = False,
        allow_additional_urs: Annotated[bool, Query()] = False,
    ) -> VaultDocumentView:
        """Uploads a PDF or XLSX reference document into the Equipment's Reference Vault."""
        conf = scoped(who, equipment, require_decider=True)
        await run_in_threadpool(
            enforce_rate_limit, rate_limiter, issuer=who.issuer, subject=who.subject
        )
        if doc_type not in VAULT_DOC_TYPES:
            raise HTTPException(422, f"unsupported doc_type {doc_type!r}")
        raw_ct = request.headers.get("content-type", "").split(";")[0].strip().lower()
        try:
            checks.check_not_docx(content_type=raw_ct)
        except checks.Refused as exc:
            raise HTTPException(415, str(exc)) from exc
        allowed_cts = {
            "application/pdf",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "application/octet-stream",
        }
        if raw_ct not in allowed_cts:
            raise HTTPException(415, "send a PDF or XLSX file as the request body")

        xlsx_ct = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        if raw_ct == "application/pdf":
            max_stream = conf.max_pdf_bytes
        elif raw_ct == xlsx_ct:
            max_stream = conf.max_xlsx_bytes
        else:
            max_stream = max(conf.max_pdf_bytes, conf.max_xlsx_bytes)
        declared = request.headers.get("content-length")
        if declared is not None and declared.isdigit() and int(declared) > max_stream:
            raise HTTPException(413, "the file passes the size cap")
        chunks: list[bytes] = []
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > max_stream:
                raise HTTPException(413, "the file passes the size cap")
            chunks.append(chunk)
        data = b"".join(chunks)
        actor = Actor(subject=who.subject, issuer=who.issuer, name=who.name)

        def _validate_and_store() -> VaultDocumentView:
            try:
                checks.check_not_docx(data)
            except checks.Refused as exc:
                raise HTTPException(422, str(exc)) from exc

            is_xlsx = raw_ct == xlsx_ct or (
                raw_ct == "application/octet-stream" and data.startswith(checks.ZIP_SIGNATURE)
            )
            try:
                if is_xlsx:
                    checked = checks.check_xlsx(data, max_bytes=conf.max_xlsx_bytes)
                    doc_format: VaultDocFormat = "xlsx"
                    suffix = ".xlsx"
                else:
                    if force_ocr:
                        checked = checks.check_pdf(
                            data,
                            max_bytes=conf.max_pdf_bytes,
                            max_pages=conf.max_scan_pages,
                            max_render_pixels=checks.SCAN_MAX_RENDER_PIXELS,
                        )
                        doc_format = "scan"
                    else:
                        max_pdf_pages = max(conf.max_text_pages, conf.max_scan_pages)
                        checked, doc_format = checks.check_pdf_and_kind(
                            data,
                            max_bytes=conf.max_pdf_bytes,
                            max_pages=max_pdf_pages,
                        )
                    if doc_format == "scan":
                        if not is_ocr_available():
                            raise HTTPException(
                                422,
                                "OCR is not available on this server; scanned PDFs cannot be"
                                " processed",
                            )
                        if checked.pages > conf.max_scan_pages:
                            raise HTTPException(
                                422,
                                f"the scanned PDF has {checked.pages} pages; the cap is"
                                f" {conf.max_scan_pages}",
                            )
                    elif checked.pages > conf.max_text_pages:
                        raise HTTPException(
                            422,
                            f"the PDF has {checked.pages} pages; the cap is {conf.max_text_pages}",
                        )
                    suffix = ".pdf"
            except checks.TooLarge as exc:
                raise HTTPException(413, str(exc)) from exc
            except checks.Refused as exc:
                raise HTTPException(422, str(exc)) from exc

            norm_doc_id: str | None = None
            if doc_id is not None:
                norm_doc_id = doc_id.strip().replace("/", "-").replace(" ", "-")
                if not VAULT_DOC_ID_RE.match(norm_doc_id):
                    raise HTTPException(
                        422,
                        "doc_id must be 1-64 characters [A-Za-z0-9._-] starting with a letter or"
                        " digit",
                    )

            scope: VaultDocScope = "site" if doc_type in ("vmp", "sop") else "equipment"
            with transaction(database()) as session:
                resolved = resolve_known_equipment(session, equipment)
                if resolved is None:
                    raise HTTPException(404, f"Equipment {equipment} is not registered")
                canonical_eq, _ = resolved
                lock_equipment(session, canonical_eq)

                if doc_type in ("urs", "vmp"):
                    existing_ids = [
                        str(r)
                        for r in session.execute(
                            select(VAULT_DOCUMENTS.c.doc_id)
                            .where(
                                VAULT_DOCUMENTS.c.equipment == canonical_eq,
                                VAULT_DOCUMENTS.c.doc_type == doc_type,
                            )
                            .distinct()
                            .order_by(VAULT_DOCUMENTS.c.doc_id)
                        )
                        .scalars()
                        .all()
                    ]
                    if existing_ids:
                        if norm_doc_id is None:
                            norm_doc_id = existing_ids[0]
                        elif norm_doc_id not in existing_ids and not allow_additional_urs:
                            raise HTTPException(
                                409,
                                f"Equipment {canonical_eq} already has {doc_type.upper()} document"
                                f" {existing_ids[0]}; upload a new revision of it or pass"
                                " allow_additional_urs=true",
                            )
                if norm_doc_id is None:
                    norm_doc_id = f"{doc_type.upper()}-{canonical_eq}"

                existing_revs = (
                    session.execute(
                        select(VAULT_DOCUMENTS.c.rev, VAULT_DOCUMENTS.c.sha256)
                        .where(
                            VAULT_DOCUMENTS.c.equipment == canonical_eq,
                            VAULT_DOCUMENTS.c.doc_id == norm_doc_id,
                        )
                        .order_by(VAULT_DOCUMENTS.c.rev.desc())
                    )
                    .mappings()
                    .all()
                )
                if existing_revs:
                    latest_rev = int(existing_revs[0]["rev"])
                    latest_sha = str(existing_revs[0]["sha256"])
                    if latest_sha == checked.sha256:
                        raise HTTPException(
                            409,
                            f"{norm_doc_id} rev {latest_rev} already holds these exact bytes",
                        )
                    expected_rev = latest_rev + 1
                    if rev is not None and rev != expected_rev:
                        raise HTTPException(
                            409,
                            f"{norm_doc_id} next revision must be {expected_rev}, not {rev}",
                        )
                    assigned_rev = expected_rev
                else:
                    assigned_rev = 0 if rev is None else rev

                store.save_blob(conf.blobs, checked.sha256, data, suffix=suffix)
                inserted = (
                    session.execute(
                        insert(VAULT_DOCUMENTS)
                        .values(
                            equipment=canonical_eq,
                            doc_id=norm_doc_id,
                            rev=assigned_rev,
                            doc_type=doc_type,
                            format=doc_format,
                            language=language,
                            scope=scope,
                            sha256=checked.sha256,
                            size_bytes=checked.size_bytes,
                            pages=checked.pages,
                            subject=actor.subject,
                            issuer=actor.issuer,
                            name=actor.name,
                        )
                        .returning(VAULT_DOCUMENTS)
                    )
                    .mappings()
                    .one()
                )
                audit.append(
                    session,
                    actor,
                    "vault document uploaded",
                    "vault_document",
                    f"{canonical_eq}/{norm_doc_id}/{assigned_rev}",
                    new={
                        "equipment": canonical_eq,
                        "doc_id": norm_doc_id,
                        "rev": assigned_rev,
                        "doc_type": doc_type,
                        "format": doc_format,
                        "language": language,
                        "scope": scope,
                        "sha256": checked.sha256,
                        "size_bytes": checked.size_bytes,
                        "pages": checked.pages,
                    },
                )
                return _doc_view(dict(inserted))

        return await run_in_threadpool(_validate_and_store)

    @router.post(
        "/equipment/{equipment}/vault/analyze",
        operation_id="analyzeVault",
        status_code=202,
    )
    def analyze_vault(
        equipment: str, who: Annotated[Principal, Depends(principal)]
    ) -> UploadJobView:
        """Queues a unified Vault Analysis job over the Equipment's Reference Vault."""
        conf = scoped(who, equipment, require_decider=True)
        enforce_rate_limit(rate_limiter, issuer=who.issuer, subject=who.subject)
        actor = Actor(subject=who.subject, issuer=who.issuer, name=who.name)
        ceiling = store.usd(conf.budget_usd)
        try:
            with transaction(database()) as session:
                resolved = resolve_known_equipment(session, equipment)
                if resolved is None:
                    raise HTTPException(404, f"Equipment {equipment} is not registered")
                canonical_eq, _ = resolved
                lock_equipment(session, canonical_eq)
                if has_blocking_protocol_for_new_run(session, canonical_eq):
                    raise HTTPException(
                        409,
                        f"Equipment {canonical_eq} has a submitted or approved Protocol; return it"
                        " to Draft before running a new analysis",
                    )
                if store.has_open_job(session, canonical_eq):
                    raise HTTPException(
                        409,
                        f"Equipment {canonical_eq} already has a queued or running job",
                    )
                raw_rows = [
                    dict(r)
                    for r in session.execute(
                        select(VAULT_DOCUMENTS)
                        .where(VAULT_DOCUMENTS.c.equipment == canonical_eq)
                        .order_by(VAULT_DOCUMENTS.c.doc_id, VAULT_DOCUMENTS.c.rev.desc())
                    )
                    .mappings()
                    .all()
                ]
                groups = _group_documents(raw_rows)
                if not any(g.doc_type == "urs" for g in groups):
                    raise HTTPException(
                        409,
                        f"Equipment {canonical_eq} has no URS in its Reference Vault; upload a URS"
                        " before running analysis",
                    )
                active_pages = sum(g.latest.pages for g in groups)
                if active_pages > conf.max_run_pages:
                    raise HTTPException(
                        422,
                        f"the Reference Vault has {active_pages} active pages; the run cap is"
                        f" {conf.max_run_pages}",
                    )
                manifest_sha = canonical_vault_manifest_sha256(canonical_eq, raw_rows)
                replays = _vault_replays_at_zero_usd(
                    session, conf, canonical_eq, groups, manifest_sha
                )
                if not replays and (conf.live is None or conf.budget_usd <= 0):
                    raise store.BudgetRefused(
                        "no model recording exists for this Reference Vault, and live analysis is"
                        " off (the live budget is 0)"
                    )
                estimate = (
                    Decimal(0)
                    if replays
                    else store.usd(active_pages * conf.analysis_estimate_per_page_usd)
                )
                total_bytes = sum(g.latest.size_bytes for g in groups)
                job = store.accept(
                    session,
                    actor,
                    equipment=canonical_eq,
                    rev=store.next_analysis_rev(session, canonical_eq),
                    sha256=manifest_sha,
                    size_bytes=total_bytes,
                    pages=active_pages,
                    estimate=estimate,
                    ceiling=ceiling,
                    job_kind="vault_analysis",
                    max_open_jobs_per_user=conf.max_open_jobs_per_user,
                    max_reserved_usd_per_user=store.usd(conf.max_reserved_usd_per_user),
                )
        except store.UserJobLimitReached as exc:
            raise HTTPException(429, str(exc)) from exc
        except store.BudgetRefused as exc:
            raise HTTPException(402, str(exc)) from exc
        return view_job(job)

    return router
