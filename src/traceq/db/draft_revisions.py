"""The revisions of a Protocol Draft, read from the two places that know them (ticket #430).

Which revision of the Protocol Draft is the latest, who registered it and who uploaded it is
answered from two tables owned by two modules: ``document_versions`` (``rounds``: the
documents the imported runs read) and ``upload_jobs`` (``uploads``: the browser upload queue).
``assembly`` needs both to refuse a signature on a Protocol pinned behind the latest draft, and
it sits beside ``rounds`` and below ``uploads`` (ADR 0008), so it can import neither. The reads
sit here, below all three, as the advisory locks of ``traceq.db.locks`` do: ``rounds``,
``uploads`` and ``assembly`` import them from here, so import-linter sees every dependency
instead of a raw SQL string hiding one.

Writers stay with the owners: ``rounds`` adds ``document_versions`` rows, ``uploads`` adds and
moves ``upload_jobs`` rows. This module only reads.

**One filter for "the Protocol Draft".** A row of ``document_versions`` is a revision of the
Protocol Draft when its ``source`` is ``review_package_draft``: the document a Review Package
run read as the draft. ``rounds`` writes ``doc_type = 'protocol_draft'`` together with that
source and no other row, so every such row also has the type; the reverse does not hold (a
corpus document could carry the type ``protocol_draft`` and source ``corpus``, and it is not
the draft the Protocol was started from). Filtering on the source alone is therefore the
precise one; ``assembly`` used the type and ``rounds`` the source before this.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    Integer,
    MetaData,
    Table,
    Text,
    func,
    select,
)
from sqlalchemy.orm import Session

_META = MetaData()
DOCUMENT_VERSIONS = Table(
    "document_versions",
    _META,
    Column("id", BigInteger, primary_key=True),
    Column("equipment", Text),
    Column("doc_id", Text),
    Column("rev", Integer),
    Column("doc_type", Text),
    Column("source", Text),
    Column("sha256", Text),
    Column("first_seen_run_id", Text),
    Column("at", DateTime(timezone=True)),
    Column("subject", Text),
    Column("issuer", Text),
    Column("name", Text),
)
"""The documents the Equipment's runs read; ``rounds`` writes it. ``subject``, ``issuer`` and
``name``: who registered the version, by the import that first read it (migration 0024); NULL
on a row registered before."""
UPLOAD_JOBS = Table(
    "upload_jobs",
    _META,
    Column("id", BigInteger, primary_key=True),
    Column("equipment", Text),
    Column("rev", Integer),
    Column("job_kind", Text),
    Column("sha256", Text),
    Column("status", Text),
    Column("subject", Text),
    Column("issuer", Text),
    Column("name", Text),
)
"""The upload queue; ``uploads`` writes it (``traceq.uploads.store``). Only what is read here."""

DRAFT_SOURCE = "review_package_draft"
"""The ``document_versions.source`` of the Protocol Draft a Review Package run read."""
DRAFT_JOB_KIND = "draft_upload"
"""The ``upload_jobs.job_kind`` of an uploaded Protocol Draft revision."""
OPEN_STATUSES = ("queued", "running")
"""The statuses of an upload that has not ended."""


@dataclass(frozen=True)
class Person:
    """Who did something, as the tables record it (``audit.Actor`` is above this module)."""

    subject: str
    issuer: str
    name: str


def latest_draft_revision(session: Session, equipment: str, doc_id: str) -> int | None:
    """The highest revision of the Protocol Draft ``doc_id`` that an imported run registered
    for the Equipment; ``None`` when none is registered."""
    latest = session.execute(
        select(func.max(DOCUMENT_VERSIONS.c.rev)).where(
            DOCUMENT_VERSIONS.c.equipment == equipment,
            DOCUMENT_VERSIONS.c.doc_id == doc_id,
            DOCUMENT_VERSIONS.c.source == DRAFT_SOURCE,
        )
    ).scalar_one()
    return None if latest is None else int(latest)


def open_upload_revision_above(session: Session, equipment: str, pinned: int) -> int | None:
    """The newest revision of a queued or running upload of the Equipment that is newer than
    ``pinned``: a revision on its way that no run has registered yet. ``None`` when there is
    none (a failed or finished upload does not count)."""
    newest = session.execute(
        select(func.max(UPLOAD_JOBS.c.rev)).where(
            UPLOAD_JOBS.c.equipment == equipment,
            UPLOAD_JOBS.c.job_kind == DRAFT_JOB_KIND,
            UPLOAD_JOBS.c.status.in_(OPEN_STATUSES),
            UPLOAD_JOBS.c.rev > pinned,
        )
    ).scalar_one()
    return None if newest is None else int(newest)


def uploaders_of_bytes(session: Session, equipment: str, sha256: str) -> list[Person]:
    """Who uploaded these bytes for the Equipment: every upload job holding the SHA-256,
    whatever its status or revision number, in a stable order."""
    rows = session.execute(
        select(UPLOAD_JOBS.c.subject, UPLOAD_JOBS.c.issuer, UPLOAD_JOBS.c.name)
        .where(
            UPLOAD_JOBS.c.equipment == equipment,
            UPLOAD_JOBS.c.job_kind == DRAFT_JOB_KIND,
            UPLOAD_JOBS.c.sha256 == sha256,
        )
        .distinct()
        .order_by(UPLOAD_JOBS.c.subject, UPLOAD_JOBS.c.issuer, UPLOAD_JOBS.c.name)
    ).all()
    return [Person(subject=r[0], issuer=r[1], name=r[2]) for r in rows]


def draft_registrant(
    session: Session, equipment: str, doc_id: str, rev: int, sha256: str
) -> Person | None:
    """Who first registered this revision of the Protocol Draft (the import that first read
    its bytes); ``None`` for a revision registered before registrants were recorded
    (migration 0024)."""
    row = session.execute(
        select(DOCUMENT_VERSIONS.c.subject, DOCUMENT_VERSIONS.c.issuer, DOCUMENT_VERSIONS.c.name)
        .where(
            DOCUMENT_VERSIONS.c.equipment == equipment,
            DOCUMENT_VERSIONS.c.doc_id == doc_id,
            DOCUMENT_VERSIONS.c.rev == rev,
            DOCUMENT_VERSIONS.c.sha256 == sha256,
            DOCUMENT_VERSIONS.c.source == DRAFT_SOURCE,
            DOCUMENT_VERSIONS.c.subject.is_not(None),
        )
        .order_by(DOCUMENT_VERSIONS.c.id)
        .limit(1)
    ).first()
    return None if row is None else Person(subject=row[0], issuer=row[1], name=row[2])
