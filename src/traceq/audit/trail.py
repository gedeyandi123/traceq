"""Appending to and reading the Audit Trail."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    Integer,
    MetaData,
    RowMapping,
    Table,
    Text,
    insert,
    or_,
    select,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from traceq.audit.chain import GENESIS_PREV_HASH, HASH_SCHEME_VERSION_V1

type JsonValue = dict[str, Any] | list[Any] | str | int | float | bool | None

AUDIT_TRAIL = Table(
    "audit_trail",
    MetaData(),
    Column("id", BigInteger, primary_key=True),
    Column("at", DateTime(timezone=True)),
    Column("subject", Text),
    Column("issuer", Text),
    Column("name", Text),
    Column("action", Text),
    Column("record_type", Text),
    Column("record_id", Text),
    Column("old_value", JSONB(none_as_null=True)),
    Column("new_value", JSONB(none_as_null=True)),
    Column("reason", Text),
    Column("chain_seq", BigInteger),
    Column("prev_hash", Text),
    Column("entry_hash", Text),
    Column("hash_scheme_version", Integer),
)
_TABLE = AUDIT_TRAIL


@dataclass(frozen=True)
class Actor:
    """Who acted: the token's subject and issuer, and the name shown at the time."""

    subject: str
    issuer: str
    name: str


def actor_of_row(m: RowMapping) -> Actor:
    """The Actor a table row records in its ``subject``, ``issuer`` and ``name`` columns."""
    return Actor(subject=m["subject"], issuer=m["issuer"], name=m["name"])


@dataclass(frozen=True)
class Entry:
    id: int
    at: datetime
    actor: Actor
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


def _entry(m: RowMapping) -> Entry:
    return Entry(
        id=m["id"],
        at=m["at"],
        actor=actor_of_row(m),
        action=m["action"],
        record_type=m["record_type"],
        record_id=m["record_id"],
        old_value=m["old_value"],
        new_value=m["new_value"],
        reason=m["reason"],
        chain_seq=int(m["chain_seq"]),
        prev_hash=str(m["prev_hash"]),
        entry_hash=str(m["entry_hash"]),
        hash_scheme_version=int(m["hash_scheme_version"]),
    )


def append(
    session: Session,
    actor: Actor,
    action: str,
    record_type: str,
    record_id: str,
    *,
    old: JsonValue = None,
    new: JsonValue = None,
    reason: str | None = None,
) -> Entry:
    """Adds an entry in the session's transaction, so it commits with the change it records."""
    row = session.execute(
        insert(_TABLE)
        .values(
            subject=actor.subject,
            issuer=actor.issuer,
            name=actor.name,
            action=action,
            record_type=record_type,
            record_id=record_id,
            old_value=old,
            new_value=new,
            reason=reason,
        )
        .returning(*_TABLE.c)
    )
    return _entry(row.mappings().one())


def entries(session: Session) -> list[Entry]:
    """Every entry, oldest first."""
    rows = session.execute(select(_TABLE).order_by(_TABLE.c.id)).mappings()
    return [_entry(m) for m in rows]


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def query(
    session: Session,
    *,
    limit: int = 50,
    before_id: int | None = None,
    actor: str | None = None,
    action: str | None = None,
    record_type: str | None = None,
    record_id: str | None = None,
    from_at: datetime | None = None,
    to_at: datetime | None = None,
) -> tuple[list[Entry], bool]:
    """Read-only keyset-paginated audit trail query, newest first."""
    stmt = select(_TABLE)
    if before_id is not None:
        stmt = stmt.where(_TABLE.c.id < before_id)
    if actor is not None and (clean_actor := actor.strip()):
        pattern = f"%{_escape_like(clean_actor)}%"
        stmt = stmt.where(
            or_(
                _TABLE.c.subject.ilike(pattern, escape="\\"),
                _TABLE.c.name.ilike(pattern, escape="\\"),
            )
        )
    if action is not None and (clean_action := action.strip()):
        stmt = stmt.where(_TABLE.c.action == clean_action)
    if record_type is not None and (clean_type := record_type.strip()):
        stmt = stmt.where(_TABLE.c.record_type == clean_type)
    if record_id is not None and (clean_id := record_id.strip()):
        stmt = stmt.where(_TABLE.c.record_id == clean_id)
    if from_at is not None:
        stmt = stmt.where(_TABLE.c.at >= from_at)
    if to_at is not None:
        stmt = stmt.where(_TABLE.c.at <= to_at)

    stmt = stmt.order_by(_TABLE.c.id.desc()).limit(limit + 1)
    rows = [_entry(m) for m in session.execute(stmt).mappings()]
    has_more = len(rows) > limit
    return (rows[:limit], has_more)


def latest_chain_head(session: Session) -> tuple[int, int | None, datetime | None, str, int]:
    """Return ``(chain_seq, entry_id, entry_at, entry_hash, hash_scheme_version)`` in O(log N)."""
    row = (
        session.execute(
            select(
                AUDIT_TRAIL.c.chain_seq,
                AUDIT_TRAIL.c.id,
                AUDIT_TRAIL.c.at,
                AUDIT_TRAIL.c.entry_hash,
                AUDIT_TRAIL.c.hash_scheme_version,
            )
            .order_by(AUDIT_TRAIL.c.chain_seq.desc())
            .limit(1)
        )
        .mappings()
        .first()
    )
    if row is None:
        return (0, None, None, GENESIS_PREV_HASH, HASH_SCHEME_VERSION_V1)
    return (
        int(row["chain_seq"]),
        int(row["id"]),
        row["at"],
        str(row["entry_hash"]),
        int(row["hash_scheme_version"]),
    )
