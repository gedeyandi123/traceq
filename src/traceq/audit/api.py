"""Read-only Audit Trail HTTP API (`GET /audit`).

Does not import ``traceq.identity`` (ADR 0008 sibling layer rule); authentication is
applied when mounted in ``traceq.app.api`` via ``dependencies=[Depends(principal)]``.
"""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy.engine import Engine

from traceq.audit.trail import Entry, JsonValue
from traceq.audit.trail import query as query_trail
from traceq.db import transaction
from traceq.db.ranges import BIGINT_MAX


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AuditActorView(_Model):
    subject: str
    issuer: str
    name: str


class AuditEntryView(_Model):
    id: int
    at: datetime
    actor: AuditActorView
    action: str
    record_type: str
    record_id: str
    old_value: JsonValue
    new_value: JsonValue
    reason: str | None


class AuditTrailPage(_Model):
    items: list[AuditEntryView]
    has_more: bool
    next_before_id: int | None


def _normalize_dt(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _entry_view(e: Entry) -> AuditEntryView:
    return AuditEntryView(
        id=e.id,
        at=e.at,
        actor=AuditActorView(
            subject=e.actor.subject,
            issuer=e.actor.issuer,
            name=e.actor.name,
        ),
        action=e.action,
        record_type=e.record_type,
        record_id=e.record_id,
        old_value=e.old_value,
        new_value=e.new_value,
        reason=e.reason,
    )


def create_router(db: Engine | None) -> APIRouter:
    router = APIRouter()

    def database() -> Engine:
        if db is None:
            raise HTTPException(401, "authentication required")
        return db

    @router.get("/audit", operation_id="listAuditTrail")
    def list_audit_trail(
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        before_id: Annotated[int | None, Query(ge=1, le=BIGINT_MAX)] = None,
        actor: Annotated[str | None, Query(max_length=200)] = None,
        action: Annotated[str | None, Query(max_length=200)] = None,
        record_type: Annotated[str | None, Query(max_length=100)] = None,
        record_id: Annotated[str | None, Query(max_length=200)] = None,
        from_at: datetime | None = None,
        to_at: datetime | None = None,
    ) -> AuditTrailPage:
        """Read-only, keyset-paginated listing of the append-only audit trail."""
        norm_from = _normalize_dt(from_at)
        norm_to = _normalize_dt(to_at)
        if norm_from is not None and norm_to is not None and norm_from > norm_to:
            raise HTTPException(422, "from_at must not be after to_at")

        with transaction(database()) as session:
            rows, has_more = query_trail(
                session,
                limit=limit,
                before_id=before_id,
                actor=actor,
                action=action,
                record_type=record_type,
                record_id=record_id,
                from_at=norm_from,
                to_at=norm_to,
            )

        items = [_entry_view(row) for row in rows]
        next_before_id = items[-1].id if has_more and items else None
        return AuditTrailPage(items=items, has_more=has_more, next_before_id=next_before_id)

    return router
