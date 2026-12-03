"""Equipment Registry route: merges registered Equipment, disk runs, and DB lifecycle state.

All database reads are batched (constant query count regardless of Equipment or Deviation count).

No ``from __future__ import annotations``: FastAPI reads the annotations naming the
per-application dependency (``principal``), a local name, at definition time.
"""

from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, insert, or_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from traceq import audit
from traceq.assembly import lifecycle as assembly_lifecycle
from traceq.assembly.lifecycle import EVENTS as PROTOCOL_EVENTS
from traceq.assembly.lifecycle import PROTOCOLS
from traceq.db import transaction
from traceq.db.report_exports import REPORT_EXPORTS
from traceq.db.vault_queries import (
    EQUIPMENT,
    EQUIPMENT_EVENTS,
    EQUIPMENT_TAG_RE,
    VAULT_DOCUMENTS,
    get_registered_equipment,
    list_registered_equipment,
    resolve_known_equipment,
)
from traceq.execution import lifecycle as execution_lifecycle
from traceq.execution.lifecycle import EVENTS as EXECUTION_EVENTS
from traceq.execution.lifecycle import EXECUTIONS
from traceq.execution.results import DEVIATION_EVENTS, DEVIATIONS
from traceq.identity import Principal
from traceq.reports import QualificationReportSnapshot, TechnicalConclusion
from traceq.rounds.store import REVIEW_ROUND_EVENTS, REVIEW_ROUNDS, RoundStatus
from traceq.runs.api import RunSummary, scan_runs


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class LatestRoundSummary(_Model):
    id: int
    round_number: int
    run_id: str
    status: RoundStatus
    at: datetime


class LatestProtocolSummary(_Model):
    id: int
    run_id: str
    status: assembly_lifecycle.Status
    at: datetime


class LatestExecutionSummary(_Model):
    id: int
    protocol_id: int
    run_id: str
    status: execution_lifecycle.Status
    open_deviations: int
    at: datetime


class LatestQualificationReportSummary(_Model):
    id: int
    execution_id: int
    run_id: str
    revision_number: int
    technical_conclusion: TechnicalConclusion
    next_requalification_date: date | None
    pdf_sha256: str
    at: datetime


class EquipmentSummary(_Model):
    """One Equipment's merged registration, disk run, and DB lifecycle summary."""

    equipment: str
    name: str | None = None
    category: str | None = None
    notes: str | None = None
    vault_document_count: int = 0
    has_urs: bool = False
    run_count: int
    latest_run: RunSummary | None = None
    latest_round: LatestRoundSummary | None = None
    latest_protocol: LatestProtocolSummary | None = None
    latest_execution: LatestExecutionSummary | None = None
    latest_qualification_report: LatestQualificationReportSummary | None = None


class RegisterEquipmentRequest(_Model):
    tag: str
    name: str
    category: str | None = None
    notes: str | None = None


class UpdateEquipmentRequest(_Model):
    name: str
    category: str | None = None
    notes: str | None = None
    reason: str


def create_router(runs: Path, db: Engine | None, principal: Callable[..., Principal]) -> APIRouter:
    router = APIRouter()

    def database() -> Engine:
        if db is None:
            raise HTTPException(401, "no database is configured")
        return db

    @router.get("/equipment", operation_id="listEquipment")
    def list_equipment(
        who: Annotated[Principal, Depends(principal)],
    ) -> list[EquipmentSummary]:
        """Lists every Equipment known from registration, disk runs, or database records, with
        latest round, protocol, execution, and qualification report summaries."""
        disk_runs = scan_runs(runs)
        runs_by_eq: dict[str, list[RunSummary]] = {}
        for r in disk_runs:
            runs_by_eq.setdefault(r.equipment, []).append(r)

        latest_round_by_eq: dict[str, LatestRoundSummary] = {}
        latest_proto_by_eq: dict[str, LatestProtocolSummary] = {}
        latest_exec_by_eq: dict[str, LatestExecutionSummary] = {}
        latest_qual_by_eq: dict[str, LatestQualificationReportSummary] = {}
        vault_stats_by_eq: dict[str, tuple[int, bool]] = {}

        with transaction(database()) as session:
            # 0. Registered Equipment + latest metadata event (1 batched query)
            registered_by_eq = list_registered_equipment(session)

            # 0b. Vault document counts and URS presence per Equipment (1 batched query)
            for vr in (
                session.execute(
                    select(
                        VAULT_DOCUMENTS.c.equipment,
                        func.count(func.distinct(VAULT_DOCUMENTS.c.doc_id)).label("doc_count"),
                        func.bool_or(VAULT_DOCUMENTS.c.doc_type == "urs").label("has_urs"),
                    ).group_by(VAULT_DOCUMENTS.c.equipment)
                )
                .mappings()
                .all()
            ):
                vault_stats_by_eq[str(vr["equipment"])] = (
                    int(vr["doc_count"]),
                    bool(vr["has_urs"]),
                )

            # 1. Latest Review Round + latest event per Equipment (1 batched query)
            latest_round_ev = (
                select(
                    REVIEW_ROUND_EVENTS.c.round_id,
                    REVIEW_ROUND_EVENTS.c.event,
                    REVIEW_ROUND_EVENTS.c.at,
                )
                .ext(distinct_on(REVIEW_ROUND_EVENTS.c.round_id))
                .order_by(REVIEW_ROUND_EVENTS.c.round_id, REVIEW_ROUND_EVENTS.c.id.desc())
                .subquery()
            )
            round_rows = (
                session.execute(
                    select(
                        REVIEW_ROUNDS.c.id,
                        REVIEW_ROUNDS.c.equipment,
                        REVIEW_ROUNDS.c.round_number,
                        REVIEW_ROUNDS.c.run_id,
                        REVIEW_ROUNDS.c.at,
                        latest_round_ev.c.event.label("ev_event"),
                        latest_round_ev.c.at.label("ev_at"),
                    )
                    .select_from(
                        REVIEW_ROUNDS.outerjoin(
                            latest_round_ev, latest_round_ev.c.round_id == REVIEW_ROUNDS.c.id
                        )
                    )
                    .ext(distinct_on(REVIEW_ROUNDS.c.equipment))
                    .order_by(
                        REVIEW_ROUNDS.c.equipment,
                        REVIEW_ROUNDS.c.round_number.desc(),
                        REVIEW_ROUNDS.c.id.desc(),
                    )
                )
                .mappings()
                .all()
            )
            for rr in round_rows:
                eq = str(rr["equipment"])
                status: RoundStatus = "open"
                ev_at: datetime = rr["at"]
                if rr["ev_event"] is not None:
                    ev_kind = str(rr["ev_event"])
                    if ev_kind == "returned_for_revision":
                        status = "returned_for_revision"
                    elif ev_kind == "ready_for_protocol":
                        status = "ready_for_protocol"
                    ev_at = rr["ev_at"]
                latest_round_by_eq[eq] = LatestRoundSummary(
                    id=int(rr["id"]),
                    round_number=int(rr["round_number"]),
                    run_id=str(rr["run_id"]),
                    status=status,
                    at=ev_at,
                )

            # 2. Protocols + latest event (1 batched query)
            latest_proto_ev = (
                select(
                    PROTOCOL_EVENTS.c.protocol_id,
                    PROTOCOL_EVENTS.c.event,
                    PROTOCOL_EVENTS.c.at,
                )
                .ext(distinct_on(PROTOCOL_EVENTS.c.protocol_id))
                .order_by(PROTOCOL_EVENTS.c.protocol_id, PROTOCOL_EVENTS.c.id.desc())
                .subquery()
            )
            proto_rows = (
                session.execute(
                    select(
                        PROTOCOLS.c.id,
                        PROTOCOLS.c.equipment,
                        PROTOCOLS.c.run_id,
                        latest_proto_ev.c.event.label("ev_event"),
                        latest_proto_ev.c.at.label("ev_at"),
                    )
                    .select_from(
                        PROTOCOLS.outerjoin(
                            latest_proto_ev, latest_proto_ev.c.protocol_id == PROTOCOLS.c.id
                        )
                    )
                    .order_by(PROTOCOLS.c.id.desc())
                )
                .mappings()
                .all()
            )
            proto_meta_by_id: dict[int, tuple[str, str]] = {}
            for pr in proto_rows:
                pid = int(pr["id"])
                eq = str(pr["equipment"])
                run_id = str(pr["run_id"])
                proto_meta_by_id[pid] = (eq, run_id)
                if eq in latest_proto_by_eq or pr["ev_event"] is None:
                    continue
                p_status = assembly_lifecycle.STATUS_AFTER[pr["ev_event"]]
                latest_proto_by_eq[eq] = LatestProtocolSummary(
                    id=pid,
                    run_id=run_id,
                    status=p_status,
                    at=pr["ev_at"],
                )

            # 3. Executions + latest event + open deviations (at most 2 batched queries)
            latest_exec_ev = (
                select(
                    EXECUTION_EVENTS.c.execution_id,
                    EXECUTION_EVENTS.c.event,
                    EXECUTION_EVENTS.c.at,
                )
                .ext(distinct_on(EXECUTION_EVENTS.c.execution_id))
                .order_by(EXECUTION_EVENTS.c.execution_id, EXECUTION_EVENTS.c.id.desc())
                .subquery()
            )
            exec_rows = (
                session.execute(
                    select(
                        EXECUTIONS.c.id,
                        EXECUTIONS.c.protocol_id,
                        latest_exec_ev.c.event.label("ev_event"),
                        latest_exec_ev.c.at.label("ev_at"),
                    )
                    .select_from(
                        EXECUTIONS.outerjoin(
                            latest_exec_ev, latest_exec_ev.c.execution_id == EXECUTIONS.c.id
                        )
                    )
                    .order_by(EXECUTIONS.c.id.desc())
                )
                .mappings()
                .all()
            )
            exec_meta_by_id: dict[int, tuple[str, int, str]] = {}
            pending_exec_by_eq: dict[
                str, tuple[int, int, str, execution_lifecycle.Status, datetime]
            ] = {}
            for er in exec_rows:
                eid = int(er["id"])
                pid = int(er["protocol_id"])
                if pid not in proto_meta_by_id:
                    continue
                eq, run_id = proto_meta_by_id[pid]
                exec_meta_by_id[eid] = (eq, pid, run_id)
                if eq in pending_exec_by_eq or er["ev_event"] is None:
                    continue
                e_status = execution_lifecycle.STATUS_AFTER[er["ev_event"]]
                pending_exec_by_eq[eq] = (eid, pid, run_id, e_status, er["ev_at"])

            open_devs_by_eid: dict[int, int] = {}
            if pending_exec_by_eq:
                target_eids = [v[0] for v in pending_exec_by_eq.values()]
                latest_dev_ev = (
                    select(
                        DEVIATIONS.c.execution_id,
                        DEVIATIONS.c.id.label("deviation_id"),
                        DEVIATION_EVENTS.c.event,
                    )
                    .select_from(
                        DEVIATIONS.outerjoin(
                            DEVIATION_EVENTS, DEVIATION_EVENTS.c.deviation_id == DEVIATIONS.c.id
                        )
                    )
                    .where(DEVIATIONS.c.execution_id.in_(target_eids))
                    .ext(distinct_on(DEVIATIONS.c.id))
                    .order_by(DEVIATIONS.c.id, DEVIATION_EVENTS.c.id.desc())
                    .subquery()
                )
                for row in session.execute(
                    select(
                        latest_dev_ev.c.execution_id,
                        func.count().label("open_count"),
                    )
                    .where(
                        or_(
                            latest_dev_ev.c.event.is_(None),
                            latest_dev_ev.c.event != "closed",
                        )
                    )
                    .group_by(latest_dev_ev.c.execution_id)
                ).mappings():
                    open_devs_by_eid[int(row["execution_id"])] = int(row["open_count"])

                for eq, (eid, pid, run_id, e_status, ev_at) in pending_exec_by_eq.items():
                    latest_exec_by_eq[eq] = LatestExecutionSummary(
                        id=eid,
                        protocol_id=pid,
                        run_id=run_id,
                        status=e_status,
                        open_deviations=open_devs_by_eid.get(eid, 0),
                        at=ev_at,
                    )

            # 4. Latest Qualification Report per Equipment (1 batched query)
            qual_rows = (
                session.execute(
                    select(
                        PROTOCOLS.c.equipment,
                        PROTOCOLS.c.run_id,
                        REPORT_EXPORTS.c.id,
                        REPORT_EXPORTS.c.execution_id,
                        REPORT_EXPORTS.c.snapshot_json,
                        REPORT_EXPORTS.c.pdf_sha256,
                        REPORT_EXPORTS.c.at,
                    )
                    .select_from(
                        REPORT_EXPORTS.join(
                            EXECUTIONS, EXECUTIONS.c.id == REPORT_EXPORTS.c.execution_id
                        ).join(PROTOCOLS, PROTOCOLS.c.id == EXECUTIONS.c.protocol_id)
                    )
                    .where(REPORT_EXPORTS.c.report_kind == "qualification")
                    .ext(distinct_on(PROTOCOLS.c.equipment))
                    .order_by(PROTOCOLS.c.equipment, REPORT_EXPORTS.c.id.desc())
                )
                .mappings()
                .all()
            )
            for qr in qual_rows:
                eq = str(qr["equipment"])
                snap = QualificationReportSnapshot.model_validate(qr["snapshot_json"])
                latest_qual_by_eq[eq] = LatestQualificationReportSummary(
                    id=int(qr["id"]),
                    execution_id=int(qr["execution_id"]),
                    run_id=str(qr["run_id"]),
                    revision_number=snap.revision_number,
                    technical_conclusion=snap.technical_conclusion,
                    next_requalification_date=snap.next_requalification_date,
                    pdf_sha256=str(qr["pdf_sha256"]),
                    at=qr["at"],
                )

        all_eq = sorted(
            set(registered_by_eq)
            | set(runs_by_eq)
            | set(latest_round_by_eq)
            | set(latest_proto_by_eq)
            | set(latest_exec_by_eq)
            | set(latest_qual_by_eq)
        )
        return [
            EquipmentSummary(
                equipment=eq,
                name=registered_by_eq[eq].name if eq in registered_by_eq else None,
                category=registered_by_eq[eq].category if eq in registered_by_eq else None,
                notes=registered_by_eq[eq].notes if eq in registered_by_eq else None,
                vault_document_count=vault_stats_by_eq.get(eq, (0, False))[0],
                has_urs=vault_stats_by_eq.get(eq, (0, False))[1],
                run_count=len(runs_by_eq.get(eq, ())),
                latest_run=runs_by_eq[eq][0] if runs_by_eq.get(eq) else None,
                latest_round=latest_round_by_eq.get(eq),
                latest_protocol=latest_proto_by_eq.get(eq),
                latest_execution=latest_exec_by_eq.get(eq),
                latest_qualification_report=latest_qual_by_eq.get(eq),
            )
            for eq in all_eq
        ]

    @router.post("/equipment", operation_id="registerEquipment", status_code=201)
    def register_equipment(
        body: RegisterEquipmentRequest,
        who: Annotated[Principal, Depends(principal)],
    ) -> EquipmentSummary:
        """Registers a new Equipment with its initial metadata and Audit Trail entry."""
        if not who.may_decide:
            raise HTTPException(403, "registering Equipment needs the deciding role")
        tag = body.tag.strip().upper().replace("/", "-")
        if not EQUIPMENT_TAG_RE.match(tag):
            raise HTTPException(
                422,
                "Equipment tag must be 2-32 characters [A-Z0-9_-] starting with a letter or digit",
            )
        name = body.name.strip()
        if not name:
            raise HTTPException(422, "Equipment name must not be blank")
        category = body.category.strip() if body.category and body.category.strip() else None
        notes = body.notes.strip() if body.notes and body.notes.strip() else None
        actor = audit.Actor(subject=who.subject, issuer=who.issuer, name=who.name)
        try:
            with transaction(database()) as session:
                if get_registered_equipment(session, tag) is not None:
                    raise HTTPException(409, f"Equipment {tag} is already registered")
                eq_id = int(
                    session.execute(
                        insert(EQUIPMENT)
                        .values(
                            tag=tag,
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
                        name=name,
                        category=category,
                        notes=notes,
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
                    tag,
                    new={"equipment": tag, "name": name, "category": category, "notes": notes},
                )
        except IntegrityError as exc:
            raise HTTPException(409, f"Equipment {tag} is already registered") from exc
        return EquipmentSummary(
            equipment=tag,
            name=name,
            category=category,
            notes=notes,
            vault_document_count=0,
            has_urs=False,
            run_count=0,
        )

    @router.patch("/equipment/{equipment}", operation_id="updateEquipment")
    def update_equipment(
        equipment: str,
        body: UpdateEquipmentRequest,
        who: Annotated[Principal, Depends(principal)],
    ) -> EquipmentSummary:
        """Appends an updated metadata event with a mandatory Reason for Change."""
        if not who.may_decide:
            raise HTTPException(403, "updating Equipment needs the deciding role")
        name = body.name.strip()
        if not name:
            raise HTTPException(422, "Equipment name must not be blank")
        reason = body.reason.strip()
        if not reason:
            raise HTTPException(422, "reason for change must not be blank")
        category = body.category.strip() if body.category and body.category.strip() else None
        notes = body.notes.strip() if body.notes and body.notes.strip() else None
        actor = audit.Actor(subject=who.subject, issuer=who.issuer, name=who.name)
        with transaction(database()) as session:
            existing = get_registered_equipment(session, equipment)
            if existing is None:
                known = resolve_known_equipment(session, equipment)
                if known is None:
                    raise HTTPException(404, f"Equipment {equipment} is not registered")
                canonical_tag = known[0]
                eq_id = int(
                    session.execute(
                        insert(EQUIPMENT)
                        .values(
                            tag=canonical_tag,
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
                        name=canonical_tag,
                        category=None,
                        notes=None,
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
                    canonical_tag,
                    new={"equipment": canonical_tag, "name": canonical_tag},
                )
                existing = get_registered_equipment(session, canonical_tag)
                assert existing is not None
            session.execute(
                insert(EQUIPMENT_EVENTS).values(
                    equipment_id=existing.id,
                    name=name,
                    category=category,
                    notes=notes,
                    reason=reason,
                    subject=actor.subject,
                    issuer=actor.issuer,
                    actor_name=actor.name,
                )
            )
            audit.append(
                session,
                actor,
                "equipment updated",
                "equipment",
                existing.tag,
                old={
                    "name": existing.name,
                    "category": existing.category,
                    "notes": existing.notes,
                },
                new={"name": name, "category": category, "notes": notes},
                reason=reason,
            )
            vr = (
                session.execute(
                    select(
                        func.count(func.distinct(VAULT_DOCUMENTS.c.doc_id)).label("doc_count"),
                        func.bool_or(VAULT_DOCUMENTS.c.doc_type == "urs").label("has_urs"),
                    ).where(VAULT_DOCUMENTS.c.equipment == existing.tag)
                )
                .mappings()
                .one()
            )
            doc_count = int(vr["doc_count"] or 0)
            has_urs = bool(vr["has_urs"])
        disk_runs = [r for r in scan_runs(runs) if r.equipment == existing.tag]
        return EquipmentSummary(
            equipment=existing.tag,
            name=name,
            category=category,
            notes=notes,
            vault_document_count=doc_count,
            has_urs=has_urs,
            run_count=len(disk_runs),
            latest_run=disk_runs[0] if disk_runs else None,
        )

    return router
