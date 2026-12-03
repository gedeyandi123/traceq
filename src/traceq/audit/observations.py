"""Append-only principal role observations from verified JWTs (ADR 0007 Phase 3)."""

from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Engine,
    Integer,
    MetaData,
    RowMapping,
    Table,
    Text,
    insert,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Session

from traceq.audit.trail import Actor, actor_of_row
from traceq.db import transaction

logger = logging.getLogger(__name__)

# Matches the four roles defined in traceq.identity.tokens without importing a sibling layer.
TRACEQ_ROLES: frozenset[str] = frozenset(
    {
        "qualification-decider",
        "qualification-approver",
        "qualification-executor",
        "qualification-witness",
    }
)

PRINCIPAL_ROLE_OBSERVATIONS = Table(
    "principal_role_observations",
    MetaData(),
    Column("id", BigInteger, primary_key=True),
    Column("at", DateTime(timezone=True)),
    Column("subject", Text),
    Column("issuer", Text),
    Column("name", Text),
    Column("traceq_roles", ARRAY(Text)),
    Column("other_roles_count", Integer),
    Column("is_demo", Boolean),
)


@dataclass(frozen=True)
class RoleObservation:
    """One recorded snapshot of a verified principal's TraceQ role assignments."""

    id: int
    at: datetime
    actor: Actor
    traceq_roles: tuple[str, ...]
    other_roles_count: int
    is_demo: bool


def _observation(m: RowMapping) -> RoleObservation:
    raw_roles = m["traceq_roles"] or ()
    return RoleObservation(
        id=int(m["id"]),
        at=m["at"],
        actor=actor_of_row(m),
        traceq_roles=tuple(str(r) for r in raw_roles),
        other_roles_count=int(m["other_roles_count"]),
        is_demo=bool(m["is_demo"]),
    )


def split_roles(roles: Iterable[str]) -> tuple[tuple[str, ...], int]:
    """Separate canonical TraceQ roles from non-TraceQ IdP claims."""
    unique_roles = set(roles)
    traceq_roles = tuple(sorted(r for r in unique_roles if r in TRACEQ_ROLES))
    other_roles_count = sum(1 for r in unique_roles if r not in TRACEQ_ROLES)
    return traceq_roles, other_roles_count


def record_role_observation(
    session: Session,
    actor: Actor,
    roles: Iterable[str],
    *,
    is_demo: bool,
) -> RoleObservation:
    """Append one observation row to ``public.principal_role_observations``."""
    traceq_roles, other_roles_count = split_roles(roles)
    row = session.execute(
        insert(PRINCIPAL_ROLE_OBSERVATIONS)
        .values(
            subject=actor.subject,
            issuer=actor.issuer,
            name=actor.name,
            traceq_roles=list(traceq_roles),
            other_roles_count=other_roles_count,
            is_demo=is_demo,
        )
        .returning(*PRINCIPAL_ROLE_OBSERVATIONS.c)
    )
    return _observation(row.mappings().one())


@dataclass(frozen=True)
class _CachedSlot:
    name: str
    traceq_roles: tuple[str, ...]
    is_demo: bool
    expires_at: float


class RoleObservationRecorder:
    """Thread-safe, bounded-LRU deduplicating recorder for principal role observations.

    Cache is keyed strictly by ``(issuer, subject)`` -> latest ``(name, traceq_roles, is_demo,
    expires_at)`` so rapid ``A -> B -> A`` role transitions within the TTL are never dropped.
    """

    def __init__(
        self,
        db: Engine | None,
        *,
        max_entries: int = 10_000,
        ttl_seconds: float = 900.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be at least 1")
        if ttl_seconds < 0:
            raise ValueError("ttl_seconds must be non-negative")
        self._db = db
        self._max_entries = max_entries
        self._ttl_seconds = ttl_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._cache: OrderedDict[tuple[str, str], _CachedSlot] = OrderedDict()

    def observe(self, actor: Actor, roles: Iterable[str], *, is_demo: bool) -> bool:
        """Record an observation when missing, expired, or changed; returns True when persisted."""
        if self._db is None:
            return False

        role_list = tuple(roles)
        traceq_roles, _ = split_roles(role_list)
        key = (actor.issuer, actor.subject)
        fingerprint = (actor.name, traceq_roles, is_demo)

        with self._lock:
            now = self._clock()
            existing = self._cache.get(key)
            if (
                existing is not None
                and existing.expires_at > now
                and (existing.name, existing.traceq_roles, existing.is_demo) == fingerprint
            ):
                self._cache.move_to_end(key)
                return False

        try:
            with transaction(self._db) as session:
                record_role_observation(session, actor, role_list, is_demo=is_demo)
        except Exception:
            logger.warning(
                "Failed to persist principal role observation for subject=%s issuer=%s",
                actor.subject,
                actor.issuer,
                exc_info=True,
            )
            return False

        with self._lock:
            expires_at = self._clock() + self._ttl_seconds
            self._cache[key] = _CachedSlot(
                name=actor.name,
                traceq_roles=traceq_roles,
                is_demo=is_demo,
                expires_at=expires_at,
            )
            self._cache.move_to_end(key)
            while len(self._cache) > self._max_entries:
                self._cache.popitem(last=False)

        return True
