"""Transparent demo sample preset routes (Slice 2, #510).

Enabled strictly when ``demo_preset_equipment`` is configured; returns 404 otherwise.
Never hardcodes any Equipment tag.

No ``from __future__ import annotations``: FastAPI reads the annotations naming the
per-application dependency (``principal``), a local name, at definition time.
"""

import hashlib
import json
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Literal, cast

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import Engine, insert, select

from traceq import audit
from traceq.audit import Actor
from traceq.db import transaction
from traceq.db.draft_revisions import latest_draft_revision
from traceq.db.locks import lock_equipment
from traceq.db.vault_queries import (
    EQUIPMENT,
    EQUIPMENT_EVENTS,
    VAULT_DOCUMENTS,
    get_registered_equipment,
    has_blocking_protocol_for_new_run,
)
from traceq.identity import Principal
from traceq.uploads import checks, store
from traceq.uploads.api import UploadJobView
from traceq.uploads.runner import UploadSettings, draft_doc_id, has_draft_recording
from traceq.uploads.vault_api import VaultView, build_vault_view


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class DemoPresetsView(_Model):
    enabled: bool
    equipment: str
    corpus_document_count: int
    draft_revisions: list[int]


class DemoPresetDraftRequest(_Model):
    rev: int = 0


def _read_manifest(directory: Path) -> dict[str, Any]:
    manifest_path = directory / "manifest.json"
    if not manifest_path.is_file():
        raise HTTPException(404, f"manifest.json not found in {directory}")
    return cast(dict[str, Any], json.loads(manifest_path.read_text(encoding="utf-8")))


def _resolve_package_pdf(review_package: Path, doc_entry: dict[str, Any]) -> bytes:
    package_name = str(_read_manifest(review_package).get("package", ""))
    rel = Path(str(doc_entry["path"]))
    if rel.is_absolute():
        raise HTTPException(404, "invalid package document path")
    parts = rel.parts
    candidate = (
        review_package.joinpath(*parts[1:])
        if len(parts) > 1 and parts[0] == package_name
        else review_package / rel
    )
    resolved = candidate.resolve()
    if not resolved.is_relative_to(review_package.resolve()) or not resolved.is_file():
        raise HTTPException(404, "package draft PDF is missing")
    return resolved.read_bytes()


def _job_view(j: store.Job) -> UploadJobView:
    return UploadJobView(
        id=j.id,
        equipment=j.equipment,
        job_kind=cast(Literal["draft_upload", "vault_analysis"], j.job_kind),
        rev=j.rev,
        sha256=j.sha256,
        size_bytes=j.size_bytes,
        pages=j.pages,
        status=cast(Literal["queued", "running", "succeeded", "failed"], j.status),
        reserved_usd=float(j.reserved_usd),
        cost_usd=None if j.cost_usd is None else float(j.cost_usd),
        run_id=j.run_id,
        message=j.message,
        at=j.at,
        started_at=j.started_at,
        finished_at=j.finished_at,
        name=j.actor.name,
    )


def create_demo_presets_router(
    db: Engine | None,
    principal: Callable[..., Principal],
    *,
    corpus: Path | None,
    uploads: UploadSettings | None,
    review_package: Path | None,
    preset_equipment: str | None,
) -> APIRouter:
    router = APIRouter()

    def _require_enabled() -> tuple[Engine, Path, UploadSettings, str]:
        if db is None or corpus is None or uploads is None or preset_equipment is None:
            raise HTTPException(404, "demo presets are not enabled")
        return db, corpus, uploads, preset_equipment

    @router.get("/demo/presets", operation_id="getDemoPresets")
    def get_demo_presets(
        who: Annotated[Principal, Depends(principal)],
    ) -> DemoPresetsView:
        """Lists the configured demo corpus Equipment and available draft sample revisions."""
        _db, corpus_dir, _uploads, eq = _require_enabled()
        manifest = _read_manifest(corpus_dir)
        docs = [d for d in manifest.get("documents", []) if d.get("equipment") == eq]
        draft_revs: list[int] = []
        if review_package is not None and (review_package / "manifest.json").is_file():
            pkg = _read_manifest(review_package)
            draft_revs = sorted({int(d["rev"]) for d in pkg.get("documents", [])})
        return DemoPresetsView(
            enabled=True,
            equipment=eq,
            corpus_document_count=len(docs),
            draft_revisions=draft_revs,
        )

    @router.post("/demo/presets/{preset_equipment}/load-vault", operation_id="loadDemoPresetVault")
    def load_demo_preset_vault(
        preset_equipment: str,
        who: Annotated[Principal, Depends(principal)],
    ) -> VaultView:
        """Idempotently registers ``preset_equipment`` and loads its corpus documents into the
        Reference Vault attributed to the signed-in caller."""
        database, corpus_dir, conf, allowed_eq = _require_enabled()
        if not who.may_decide:
            raise HTTPException(403, "loading demo presets requires the deciding role")
        if preset_equipment != allowed_eq:
            raise HTTPException(404, f"no demo preset for {preset_equipment}")
        manifest = _read_manifest(corpus_dir)
        docs = [d for d in manifest.get("documents", []) if d.get("equipment") == allowed_eq]
        actor = Actor(subject=who.subject, issuer=who.issuer, name=who.name)
        with transaction(database) as session:
            lock_equipment(session, allowed_eq)
            reg = get_registered_equipment(session, allowed_eq)
            if reg is None:
                eq_id = int(
                    session.execute(
                        insert(EQUIPMENT)
                        .values(
                            tag=allowed_eq,
                            subject=actor.subject,
                            issuer=actor.issuer,
                            name=actor.name,
                        )
                        .returning(EQUIPMENT.c.id)
                    ).scalar_one()
                )
                session.execute(
                    insert(EQUIPMENT_EVENTS).values(
                        equipment_id=eq_id,
                        name=allowed_eq,
                        category=None,
                        notes="Loaded from demo sample corpus",
                        reason=None,
                        subject=actor.subject,
                        issuer=actor.issuer,
                        actor_name=actor.name,
                    )
                )
                audit.append(
                    session,
                    actor,
                    "equipment registered",
                    "equipment",
                    allowed_eq,
                    new={"equipment": allowed_eq, "name": allowed_eq},
                )
                reg = get_registered_equipment(session, allowed_eq)

            existing = {
                (str(r["doc_id"]), int(r["rev"]))
                for r in session.execute(
                    select(VAULT_DOCUMENTS.c.doc_id, VAULT_DOCUMENTS.c.rev).where(
                        VAULT_DOCUMENTS.c.equipment == allowed_eq
                    )
                )
                .mappings()
                .all()
            }
            for d in docs:
                doc_id = str(d["doc_id"])
                rev = int(d["rev"])
                if (doc_id, rev) in existing:
                    continue
                src_path = (corpus_dir / str(d["path"])).resolve()
                if not src_path.is_relative_to(corpus_dir.resolve()) or not src_path.is_file():
                    raise HTTPException(404, f"corpus file {d['path']} is missing")
                raw = src_path.read_bytes()
                sha = hashlib.sha256(raw).hexdigest()
                if sha != str(d["sha256"]):
                    raise HTTPException(422, f"corpus file {d['path']} SHA-256 mismatch")
                fmt = str(d["format"])
                ext = ".xlsx" if fmt == "xlsx" else ".pdf"
                store.save_blob(conf.blobs, sha, raw, suffix=ext)
                doc_type = str(d["type"])
                lang = str(d.get("language") or "id")
                scope = "site" if doc_type in ("vmp", "sop") else "equipment"
                pages = int(d.get("pages") or d.get("sheets") or 1)
                session.execute(
                    insert(VAULT_DOCUMENTS).values(
                        equipment=allowed_eq,
                        doc_id=doc_id,
                        rev=rev,
                        doc_type=doc_type,
                        format=fmt,
                        language=lang,
                        scope=scope,
                        sha256=sha,
                        size_bytes=len(raw),
                        pages=pages,
                        subject=actor.subject,
                        issuer=actor.issuer,
                        name=actor.name,
                    )
                )
                audit.append(
                    session,
                    actor,
                    "vault document uploaded",
                    "vault_document",
                    f"{allowed_eq}/{doc_id}/{rev}",
                    new={
                        "equipment": allowed_eq,
                        "doc_id": doc_id,
                        "rev": rev,
                        "doc_type": doc_type,
                        "format": fmt,
                        "language": lang,
                        "scope": scope,
                        "sha256": sha,
                        "size_bytes": len(raw),
                        "pages": pages,
                    },
                )
            return build_vault_view(session, conf, allowed_eq, reg, _job_view)

    @router.post(
        "/equipment/{equipment}/drafts/demo-preset",
        operation_id="uploadDemoPresetDraft",
        status_code=202,
    )
    def upload_demo_preset_draft(
        equipment: str,
        body: DemoPresetDraftRequest,
        who: Annotated[Principal, Depends(principal)],
    ) -> UploadJobView:
        """Queues the configured Review Package draft revision as a browser upload for
        ``equipment``."""
        database, _corpus_dir, conf, allowed_eq = _require_enabled()
        if review_package is None:
            raise HTTPException(404, "demo draft presets are not configured")
        if not who.may_decide:
            raise HTTPException(403, "uploading a draft needs the deciding role")
        if equipment != allowed_eq:
            raise HTTPException(404, f"no demo draft preset for {equipment}")
        pkg = _read_manifest(review_package)
        entry = next(
            (d for d in pkg.get("documents", []) if int(d["rev"]) == body.rev),
            None,
        )
        if entry is None:
            raise HTTPException(404, f"draft revision {body.rev} not found in demo preset")
        data = _resolve_package_pdf(review_package, cast(dict[str, Any], entry))
        checked = checks.check_pdf(data, max_bytes=conf.max_bytes, max_pages=conf.max_pages)
        store.save_blob(conf.blobs, checked.sha256, data)
        actor = Actor(subject=who.subject, issuer=who.issuer, name=who.name)
        ceiling = store.usd(conf.budget_usd)
        try:
            with transaction(database) as session:
                lock_equipment(session, equipment)
                if has_blocking_protocol_for_new_run(session, equipment):
                    raise HTTPException(
                        409,
                        f"Equipment {equipment} has a submitted or approved Protocol; return it to"
                        " Draft before uploading a new Protocol Draft",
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
        except store.DuplicateUpload as exc:
            raise HTTPException(409, str(exc)) from exc
        except store.UserJobLimitReached as exc:
            raise HTTPException(429, str(exc)) from exc
        except store.BudgetRefused as exc:
            raise HTTPException(402, str(exc)) from exc
        return _job_view(job)

    return router
