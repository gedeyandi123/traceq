"""Shared read queries and table metadata for Equipment Registry and Reference Vault (#509).

Sits inside ``traceq.db`` (below ``assembly``, ``rounds``, ``uploads``, and ``registry`` per
ADR 0008 / ``lint-imports``) so every upper layer shares one definition of:
- ``equipment``, ``equipment_events``, and ``vault_documents``
- Batched and single-Equipment metadata lookups
- ADR 0012 Separation-of-Duties authorship over Vault & corpus documents (excluding ``vmp``/``sop``)
- ADR 0012 Protocol lock checks (``submitted`` or ``approved`` Protocol blocks new runs)
- ADR 0012 Reference-run staleness checks (newer imported run or open job blocks signature)
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    Integer,
    MetaData,
    Table,
    Text,
    func,
    or_,
    select,
)
from sqlalchemy.dialects.postgresql import JSONB, distinct_on
from sqlalchemy.orm import Session

from traceq.db.draft_revisions import DOCUMENT_VERSIONS, OPEN_STATUSES, UPLOAD_JOBS, Person

EQUIPMENT_TAG_RE = re.compile(r"^[A-Z0-9][A-Z0-9_-]{1,31}$")
VAULT_DOC_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
GOVERNANCE_DOC_TYPES: frozenset[str] = frozenset({"vmp", "sop"})
BLOCKING_PROTOCOL_EVENTS: tuple[str, str] = ("submitted", "approved")

_META = MetaData()

EQUIPMENT = Table(
    "equipment",
    _META,
    Column("id", BigInteger, primary_key=True),
    Column("tag", Text),
    Column("at", DateTime(timezone=True)),
    Column("subject", Text),
    Column("issuer", Text),
    Column("name", Text),
)

EQUIPMENT_EVENTS = Table(
    "equipment_events",
    _META,
    Column("id", BigInteger, primary_key=True),
    Column("equipment_id", BigInteger),
    Column("name", Text),
    Column("category", Text),
    Column("notes", Text),
    Column("reason", Text),
    Column("at", DateTime(timezone=True)),
    Column("subject", Text),
    Column("issuer", Text),
    Column("actor_name", Text),
)

VAULT_DOCUMENTS = Table(
    "vault_documents",
    _META,
    Column("id", BigInteger, primary_key=True),
    Column("equipment", Text),
    Column("doc_id", Text),
    Column("rev", Integer),
    Column("doc_type", Text),
    Column("format", Text),
    Column("language", Text),
    Column("scope", Text),
    Column("sha256", Text),
    Column("size_bytes", Integer),
    Column("pages", Integer),
    Column("at", DateTime(timezone=True)),
    Column("subject", Text),
    Column("issuer", Text),
    Column("name", Text),
)

_IMPORTED_RUNS = Table(
    "imported_runs",
    _META,
    Column("run_id", Text, primary_key=True),
    Column("equipment", Text),
    Column("created", DateTime(timezone=True)),
    Column("documents", JSONB),
    Column("imported_at", DateTime(timezone=True)),
)

_REVIEW_ROUNDS = Table(
    "review_rounds",
    _META,
    Column("id", BigInteger, primary_key=True),
    Column("equipment", Text),
    Column("round_number", Integer),
    Column("run_id", Text),
)

_ASSEMBLED_PROTOCOLS = Table(
    "assembled_protocols",
    _META,
    Column("id", BigInteger, primary_key=True),
    Column("equipment", Text),
    Column("run_id", Text),
)

_PROTOCOL_EVENTS = Table(
    "protocol_events",
    _META,
    Column("id", BigInteger, primary_key=True),
    Column("protocol_id", BigInteger),
    Column("event", Text),
)


@dataclass(frozen=True)
class EquipmentRecord:
    """Registered Equipment with its latest ``equipment_events`` metadata."""

    id: int
    tag: str
    name: str
    category: str | None
    notes: str | None
    at: datetime
    updated_at: datetime
    subject: str
    issuer: str
    actor_name: str


@dataclass(frozen=True)
class RunStaleness:
    """Why a Protocol's run is stale relative to newer runs or open jobs on the Equipment."""

    newer_run_id: str | None = None
    open_job_id: int | None = None
    open_job_kind: str | None = None


def list_registered_equipment(session: Session) -> dict[str, EquipmentRecord]:
    """Returns all registered Equipment keyed by ``tag`` in one batched query."""
    latest_ev = (
        select(
            EQUIPMENT_EVENTS.c.equipment_id,
            EQUIPMENT_EVENTS.c.name.label("eq_name"),
            EQUIPMENT_EVENTS.c.category,
            EQUIPMENT_EVENTS.c.notes,
            EQUIPMENT_EVENTS.c.at.label("updated_at"),
            EQUIPMENT_EVENTS.c.subject.label("ev_subject"),
            EQUIPMENT_EVENTS.c.issuer.label("ev_issuer"),
            EQUIPMENT_EVENTS.c.actor_name,
        )
        .ext(distinct_on(EQUIPMENT_EVENTS.c.equipment_id))
        .order_by(EQUIPMENT_EVENTS.c.equipment_id, EQUIPMENT_EVENTS.c.id.desc())
        .subquery()
    )
    rows = (
        session.execute(
            select(
                EQUIPMENT.c.id,
                EQUIPMENT.c.tag,
                EQUIPMENT.c.at,
                EQUIPMENT.c.subject,
                EQUIPMENT.c.issuer,
                EQUIPMENT.c.name,
                latest_ev.c.eq_name,
                latest_ev.c.category,
                latest_ev.c.notes,
                latest_ev.c.updated_at,
                latest_ev.c.ev_subject,
                latest_ev.c.ev_issuer,
                latest_ev.c.actor_name,
            )
            .select_from(EQUIPMENT.outerjoin(latest_ev, latest_ev.c.equipment_id == EQUIPMENT.c.id))
            .order_by(EQUIPMENT.c.tag)
        )
        .mappings()
        .all()
    )
    out: dict[str, EquipmentRecord] = {}
    for r in rows:
        tag = str(r["tag"])
        out[tag] = EquipmentRecord(
            id=int(r["id"]),
            tag=tag,
            name=str(r["eq_name"]) if r["eq_name"] is not None else tag,
            category=r["category"],
            notes=r["notes"],
            at=r["at"],
            updated_at=r["updated_at"] if r["updated_at"] is not None else r["at"],
            subject=str(r["ev_subject"] if r["ev_subject"] is not None else r["subject"]),
            issuer=str(r["ev_issuer"] if r["ev_issuer"] is not None else r["issuer"]),
            actor_name=str(r["actor_name"] if r["actor_name"] is not None else r["name"]),
        )
    return out


def get_registered_equipment(session: Session, equipment: str) -> EquipmentRecord | None:
    """Returns one registered Equipment by ``tag`` (case-insensitive), or ``None``."""
    eq_row = (
        session.execute(
            select(EQUIPMENT).where(func.lower(EQUIPMENT.c.tag) == equipment.lower()).limit(1)
        )
        .mappings()
        .first()
    )
    if eq_row is None:
        return None
    eq_id = int(eq_row["id"])
    tag = str(eq_row["tag"])
    ev_row = (
        session.execute(
            select(EQUIPMENT_EVENTS)
            .where(EQUIPMENT_EVENTS.c.equipment_id == eq_id)
            .order_by(EQUIPMENT_EVENTS.c.id.desc())
            .limit(1)
        )
        .mappings()
        .first()
    )
    if ev_row is None:
        return EquipmentRecord(
            id=eq_id,
            tag=tag,
            name=tag,
            category=None,
            notes=None,
            at=eq_row["at"],
            updated_at=eq_row["at"],
            subject=str(eq_row["subject"]),
            issuer=str(eq_row["issuer"]),
            actor_name=str(eq_row["name"]),
        )
    return EquipmentRecord(
        id=eq_id,
        tag=tag,
        name=str(ev_row["name"]),
        category=ev_row["category"],
        notes=ev_row["notes"],
        at=eq_row["at"],
        updated_at=ev_row["at"],
        subject=str(ev_row["subject"]),
        issuer=str(ev_row["issuer"]),
        actor_name=str(ev_row["actor_name"]),
    )


def resolve_known_equipment(
    session: Session, equipment: str
) -> tuple[str, EquipmentRecord | None] | None:
    """Resolves a known Equipment tag (case-insensitive) from ``equipment``, ``imported_runs``,
    or ``vault_documents``."""
    reg = get_registered_equipment(session, equipment)
    if reg is not None:
        return reg.tag, reg
    has_run = session.execute(
        select(_IMPORTED_RUNS.c.equipment)
        .where(func.lower(_IMPORTED_RUNS.c.equipment) == equipment.lower())
        .limit(1)
    ).scalar_one_or_none()
    if has_run is not None:
        return str(has_run), None
    has_vault = session.execute(
        select(VAULT_DOCUMENTS.c.equipment)
        .where(func.lower(VAULT_DOCUMENTS.c.equipment) == equipment.lower())
        .limit(1)
    ).scalar_one_or_none()
    if has_vault is not None:
        return str(has_vault), None
    return None


def canonical_vault_manifest_sha256(equipment: str, rows: list[dict[str, Any]]) -> str:
    """Canonical SHA-256 over the full set of ``vault_documents`` rows for ``equipment``."""
    entries = [
        {
            "doc_id": str(r["doc_id"]),
            "rev": int(r["rev"]),
            "doc_type": str(r["doc_type"]),
            "format": str(r["format"]),
            "language": str(r["language"]),
            "scope": str(r["scope"]),
            "sha256": str(r["sha256"]),
        }
        for r in sorted(rows, key=lambda x: (str(x["doc_id"]), int(x["rev"])))
    ]
    payload = json.dumps({"equipment": equipment, "documents": entries}, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _dict_items(value: object) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [
        cast(dict[str, Any], item) for item in cast(list[object], value) if isinstance(item, dict)
    ]


def _is_governance_type(doc_type: str | None) -> bool:
    return doc_type is not None and doc_type.strip().lower() in GOVERNANCE_DOC_TYPES


def vault_and_corpus_authors_for_run(session: Session, equipment: str, run_id: str) -> list[Person]:
    """Returns distinct uploaders (``vault_documents``) and registrants (``document_versions``
    where ``source == 'corpus'``) of reference documents read by ``run_id`` for ``equipment``,
    excluding site-governance document types (``vmp``, ``sop``)."""
    run_row = (
        session.execute(
            select(_IMPORTED_RUNS.c.documents).where(
                _IMPORTED_RUNS.c.run_id == run_id,
                _IMPORTED_RUNS.c.equipment == equipment,
            )
        )
        .mappings()
        .first()
    )
    if run_row is None:
        return []

    run_doc_types: dict[tuple[str, int, str], str | None] = {}
    for item in _dict_items(run_row["documents"]):
        doc_id = item.get("doc_id")
        rev = item.get("rev")
        sha = item.get("sha256")
        if doc_id is None or rev is None or sha is None:
            continue
        raw_type = item.get("type") or item.get("doc_type")
        run_doc_types[(str(doc_id), int(rev), str(sha))] = (
            str(raw_type) if raw_type is not None else None
        )

    people: set[Person] = set()

    # Load Vault document rows first so their explicit doc_type also informs corpus rows whose
    # legacy run.json omitted "type".
    vault_rows = (
        session.execute(
            select(
                VAULT_DOCUMENTS.c.doc_id,
                VAULT_DOCUMENTS.c.rev,
                VAULT_DOCUMENTS.c.doc_type,
                VAULT_DOCUMENTS.c.sha256,
                VAULT_DOCUMENTS.c.subject,
                VAULT_DOCUMENTS.c.issuer,
                VAULT_DOCUMENTS.c.name,
            ).where(VAULT_DOCUMENTS.c.equipment == equipment)
        )
        .mappings()
        .all()
    )
    vault_doc_types: dict[tuple[str, int, str], str] = {
        (str(vd["doc_id"]), int(vd["rev"]), str(vd["sha256"])): str(vd["doc_type"])
        for vd in vault_rows
    }

    # 1. Corpus registrants in document_versions
    dv_rows = (
        session.execute(
            select(
                DOCUMENT_VERSIONS.c.doc_id,
                DOCUMENT_VERSIONS.c.rev,
                DOCUMENT_VERSIONS.c.doc_type,
                DOCUMENT_VERSIONS.c.sha256,
                DOCUMENT_VERSIONS.c.first_seen_run_id,
                DOCUMENT_VERSIONS.c.subject,
                DOCUMENT_VERSIONS.c.issuer,
                DOCUMENT_VERSIONS.c.name,
            ).where(
                DOCUMENT_VERSIONS.c.equipment == equipment,
                DOCUMENT_VERSIONS.c.source == "corpus",
            )
        )
        .mappings()
        .all()
    )
    for dv in dv_rows:
        key = (str(dv["doc_id"]), int(dv["rev"]), str(dv["sha256"]))
        if dv["first_seen_run_id"] != run_id and key not in run_doc_types:
            continue
        eff_type: str | None = (
            str(dv["doc_type"])
            if dv["doc_type"] is not None
            else (run_doc_types.get(key) or vault_doc_types.get(key))
        )
        run_doc_types.setdefault(key, eff_type)
        if _is_governance_type(eff_type):
            continue
        if dv["subject"] is not None and dv["issuer"] is not None and dv["name"] is not None:
            people.add(
                Person(
                    subject=str(dv["subject"]),
                    issuer=str(dv["issuer"]),
                    name=str(dv["name"]),
                )
            )

    # 2. Vault document uploaders in vault_documents
    for vd in vault_rows:
        key = (str(vd["doc_id"]), int(vd["rev"]), str(vd["sha256"]))
        if key not in run_doc_types:
            continue
        vd_type = str(vd["doc_type"])
        if _is_governance_type(vd_type) or _is_governance_type(run_doc_types.get(key)):
            continue
        people.add(
            Person(
                subject=str(vd["subject"]),
                issuer=str(vd["issuer"]),
                name=str(vd["name"]),
            )
        )

    return sorted(people, key=lambda p: (p.subject, p.issuer, p.name))


def has_blocking_protocol_for_new_run(session: Session, equipment: str) -> bool:
    """``True`` if any Protocol of ``equipment`` currently stands at ``submitted`` or
    ``approved`` (ADR 0012 Protocol lock)."""
    latest_ev = (
        select(
            _PROTOCOL_EVENTS.c.protocol_id,
            _PROTOCOL_EVENTS.c.event,
        )
        .select_from(
            _PROTOCOL_EVENTS.join(
                _ASSEMBLED_PROTOCOLS,
                _ASSEMBLED_PROTOCOLS.c.id == _PROTOCOL_EVENTS.c.protocol_id,
            )
        )
        .where(_ASSEMBLED_PROTOCOLS.c.equipment == equipment)
        .ext(distinct_on(_PROTOCOL_EVENTS.c.protocol_id))
        .order_by(_PROTOCOL_EVENTS.c.protocol_id, _PROTOCOL_EVENTS.c.id.desc())
        .subquery()
    )
    hit = session.execute(
        select(1)
        .select_from(latest_ev)
        .where(latest_ev.c.event.in_(BLOCKING_PROTOCOL_EVENTS))
        .limit(1)
    ).first()
    return hit is not None


def newer_run_or_open_job_for_equipment(
    session: Session, equipment: str, run_id: str
) -> RunStaleness | None:
    """Returns ``RunStaleness`` if a newer imported run than ``run_id`` or an open (``queued`` or
    ``running``) job in ``upload_jobs`` exists for ``equipment``; ``None`` otherwise."""
    open_job = (
        session.execute(
            select(UPLOAD_JOBS.c.id, UPLOAD_JOBS.c.job_kind)
            .where(
                UPLOAD_JOBS.c.equipment == equipment,
                UPLOAD_JOBS.c.status.in_(OPEN_STATUSES),
            )
            .order_by(UPLOAD_JOBS.c.id.desc())
            .limit(1)
        )
        .mappings()
        .first()
    )

    target = (
        session.execute(
            select(
                _IMPORTED_RUNS.c.run_id,
                _IMPORTED_RUNS.c.imported_at,
                _IMPORTED_RUNS.c.created,
                _REVIEW_ROUNDS.c.round_number,
            )
            .select_from(
                _IMPORTED_RUNS.outerjoin(
                    _REVIEW_ROUNDS, _REVIEW_ROUNDS.c.run_id == _IMPORTED_RUNS.c.run_id
                )
            )
            .where(
                _IMPORTED_RUNS.c.equipment == equipment,
                _IMPORTED_RUNS.c.run_id == run_id,
            )
            .limit(1)
        )
        .mappings()
        .first()
    )

    newer_run_id: str | None = None
    if target is not None:
        target_round = target["round_number"]
        if target_round is not None:
            newer = (
                session.execute(
                    select(_IMPORTED_RUNS.c.run_id)
                    .select_from(
                        _IMPORTED_RUNS.outerjoin(
                            _REVIEW_ROUNDS, _REVIEW_ROUNDS.c.run_id == _IMPORTED_RUNS.c.run_id
                        )
                    )
                    .where(
                        _IMPORTED_RUNS.c.equipment == equipment,
                        _IMPORTED_RUNS.c.run_id != run_id,
                        func.jsonb_array_length(_IMPORTED_RUNS.c.documents) > 0,
                        or_(
                            _REVIEW_ROUNDS.c.round_number > int(target_round),
                            _IMPORTED_RUNS.c.imported_at > target["imported_at"],
                        ),
                    )
                    .order_by(
                        _REVIEW_ROUNDS.c.round_number.desc().nulls_last(),
                        _IMPORTED_RUNS.c.imported_at.desc(),
                    )
                    .limit(1)
                )
                .scalars()
                .first()
            )
        else:
            newer = (
                session.execute(
                    select(_IMPORTED_RUNS.c.run_id)
                    .where(
                        _IMPORTED_RUNS.c.equipment == equipment,
                        _IMPORTED_RUNS.c.run_id != run_id,
                        func.jsonb_array_length(_IMPORTED_RUNS.c.documents) > 0,
                        or_(
                            _IMPORTED_RUNS.c.imported_at > target["imported_at"],
                            (
                                (_IMPORTED_RUNS.c.imported_at == target["imported_at"])
                                & (_IMPORTED_RUNS.c.created > target["created"])
                            ),
                        ),
                    )
                    .order_by(
                        _IMPORTED_RUNS.c.imported_at.desc(),
                        _IMPORTED_RUNS.c.created.desc(),
                    )
                    .limit(1)
                )
                .scalars()
                .first()
            )
        if newer is not None:
            newer_run_id = str(newer)

    if newer_run_id is None and open_job is None:
        return None
    return RunStaleness(
        newer_run_id=newer_run_id,
        open_job_id=None if open_job is None else int(open_job["id"]),
        open_job_kind=None if open_job is None else str(open_job["job_kind"]),
    )
