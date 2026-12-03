"""Read-only Audit Trail HTTP API (`GET /audit`, `GET /audit/integrity`).

Does not import ``traceq.identity`` or ``traceq.reports`` (ADR 0008 sibling layer rule);
authentication is applied when mounted in ``traceq.app.api`` via
``dependencies=[Depends(principal)]``.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError

from traceq.audit.chain import verify_chain
from traceq.audit.trail import Entry, JsonValue, latest_chain_head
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
    chain_seq: int
    prev_hash: str
    entry_hash: str
    hash_scheme_version: int


class AuditChainHeadView(_Model):
    chain_seq: int
    entry_id: int | None
    entry_at: datetime | None
    entry_hash: str
    hash_scheme_version: int


class AuditTrailPage(_Model):
    items: list[AuditEntryView]
    has_more: bool
    next_before_id: int | None
    chain_head: AuditChainHeadView


class AuditIntegrityView(_Model):
    in_db_chain_valid: bool
    checked_rows: int
    head_chain_seq: int
    head_entry_hash: str
    first_broken_seq: int | None
    off_db_anchor_checked: bool = False


@dataclass
class _InflightSlot:
    event: threading.Event
    result: AuditIntegrityView | None = None
    error: BaseException | None = None


class _IntegrityVerifierCache:
    """Single-flight coalescing and short-TTL cache for in-DB chain verification."""

    def __init__(
        self,
        *,
        ttl_seconds: float = 10.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl_seconds = ttl_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._cached: AuditIntegrityView | None = None
        self._expires_at: float = 0.0
        self._inflight: _InflightSlot | None = None

    def get_or_compute(self, compute: Callable[[], AuditIntegrityView]) -> AuditIntegrityView:
        slot: _InflightSlot | None = None
        is_leader = False
        with self._lock:
            now = self._clock()
            if self._cached is not None and now < self._expires_at:
                return self._cached
            if self._inflight is not None:
                slot = self._inflight
            else:
                slot = _InflightSlot(event=threading.Event())
                self._inflight = slot
                is_leader = True

        if not is_leader:
            slot.event.wait()
            if slot.error is not None:
                raise slot.error
            assert slot.result is not None
            return slot.result

        try:
            result = compute()
        except BaseException as exc:
            with self._lock:
                slot.error = exc
                self._inflight = None
                slot.event.set()
            raise

        with self._lock:
            slot.result = result
            if self._ttl_seconds > 0:
                self._cached = result
                self._expires_at = self._clock() + self._ttl_seconds
            self._inflight = None
            slot.event.set()
        return result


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
        chain_seq=e.chain_seq,
        prev_hash=e.prev_hash,
        entry_hash=e.entry_hash,
        hash_scheme_version=e.hash_scheme_version,
    )


def _is_statement_timeout(exc: DBAPIError) -> bool:
    orig: Any = exc.orig
    if orig is None:
        return False
    code = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    return code == "57014"


def create_router(
    db: Engine | None,
    *,
    integrity_cache_ttl_seconds: float = 10.0,
    integrity_timeout_ms: int = 15_000,
    clock: Callable[[], float] = time.monotonic,
) -> APIRouter:
    router = APIRouter()
    integrity_cache = _IntegrityVerifierCache(
        ttl_seconds=integrity_cache_ttl_seconds,
        clock=clock,
    )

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
            head_seq, head_id, head_at, head_hash, head_scheme = latest_chain_head(session)

        items = [_entry_view(row) for row in rows]
        next_before_id = items[-1].id if has_more and items else None
        return AuditTrailPage(
            items=items,
            has_more=has_more,
            next_before_id=next_before_id,
            chain_head=AuditChainHeadView(
                chain_seq=head_seq,
                entry_id=head_id,
                entry_at=head_at,
                entry_hash=head_hash,
                hash_scheme_version=head_scheme,
            ),
        )

    @router.get("/audit/integrity", operation_id="verifyAuditIntegrity")
    def verify_audit_integrity() -> AuditIntegrityView:
        """Verify the in-DB audit_trail hash chain inside REPEATABLE READ READ ONLY."""
        engine_db = database()

        def _compute() -> AuditIntegrityView:
            try:
                with transaction(engine_db) as session:
                    res = verify_chain(
                        session,
                        batch_size=1000,
                        statement_timeout_ms=integrity_timeout_ms,
                    )
            except DBAPIError as exc:
                if _is_statement_timeout(exc):
                    raise HTTPException(
                        503,
                        "audit integrity check timed out; run traceq audit verify offline",
                    ) from exc
                raise
            return AuditIntegrityView(
                in_db_chain_valid=res.valid,
                checked_rows=res.checked_rows,
                head_chain_seq=res.head_chain_seq,
                head_entry_hash=res.head_entry_hash,
                first_broken_seq=res.first_broken_seq,
                off_db_anchor_checked=False,
            )

        return integrity_cache.get_or_compute(_compute)

    return router
