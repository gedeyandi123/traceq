"""The upload queue and its live-spend ledger, in Postgres (migration 0021).

``accept`` is the one place a job is created. In one transaction it takes the lock of the
Equipment, reserves the budget with a single conditional UPDATE (so concurrent uploads can
never reserve past the ceiling: Postgres re-checks the condition on the row the first
committed), queues the job under the revision number the caller read under that lock
(``next_rev``: after every upload that did not fail and every registered draft revision of the
Equipment, so two uploads that did not fail never share one; a failed one's number may be
given again) and adds the job and its Audit Trail entry. Nothing is dispatched
before the reservation holds.

Lock hierarchy invariant (ADR 0007 Phase 3): ``public.audit_trail_chain_head`` is always the
leaf lock in every transaction. Acquire all domain/advisory locks and complete all ``upload_jobs``
and ``upload_budget`` writes before calling ``audit.append(...)``.
"""

from __future__ import annotations

import os
import re
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy import RowMapping, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from traceq import audit
from traceq.db.locks import lock_equipment as _shared_lock_equipment

_WORKER_LOCK_NS = 0x7552
WORKER_LOCK = (_WORKER_LOCK_NS, 0)
"""The session lock one worker holds while it processes a job: workers are serialised. A
namespace of its own (audit C14): in the namespace of revision numbers it would be the lock of
any Equipment whose hash is its key. The transaction locks use namespaces 1 to 6."""
_USER_LOCK_NS = 0x7553
"""The advisory-lock namespace of per-user upload caps (key: issuer + NUL + subject)."""
_SHA = re.compile(r"^[0-9a-f]{64}$")
WORKER_ACTOR = audit.Actor(
    subject="system:upload-worker", issuer="traceq", name="traceq upload worker"
)
"""Who the Audit Trail names for the end of a job: the worker is a system actor, not the
uploader (who is named by the entry of the upload itself)."""
REAP_AFTER = timedelta(minutes=10)
"""How long a job must have been ``queued`` before a server without uploads fails it: a server
with uploads on polls every second, so a younger job is not unserved, only not taken yet."""
LIST_LIMIT = 200
STATUSES = ("queued", "running", "succeeded", "failed")


class BudgetRefused(Exception):
    """The live budget does not cover what the upload may cost."""


class UserJobLimitReached(Exception):
    """The uploader already has the maximum number of open upload jobs."""


class NotRunning(RuntimeError):
    """The job the worker ends is no longer running: it was cancelled meanwhile."""


class UnknownJob(LookupError):
    """No upload job has this id."""


class NotJobOwner(PermissionError):
    """The upload job belongs to a different user."""


class NotCancellable(Exception):
    """The job is already over (``succeeded`` or ``failed``): there is nothing to cancel."""


@dataclass(frozen=True)
class Job:
    id: int
    at: datetime
    equipment: str
    rev: int
    sha256: str
    size_bytes: int
    pages: int
    status: str
    reserved_usd: Decimal
    cost_usd: Decimal | None
    run_id: str | None
    message: str | None
    started_at: datetime | None
    finished_at: datetime | None
    actor: audit.Actor
    elapsed_seconds: float = field(default=0.0, compare=False)
    """Seconds from ``started_at`` to the moment the database answered with this row, on the
    database's own clock (0 for a job that has not started): a deadline is counted from it, so
    the clock of the server running the worker never enters the sum."""
    job_kind: str = "draft_upload"


_COLUMNS = (
    "id, at, equipment, rev, job_kind, sha256, size_bytes, pages, status, reserved_usd, cost_usd,"
    " run_id, message, started_at, finished_at, subject, issuer, name,"
    " COALESCE(EXTRACT(EPOCH FROM (clock_timestamp() - started_at)), 0) AS elapsed_seconds"
)


def _job(m: RowMapping) -> Job:
    return Job(
        id=int(m["id"]),
        at=m["at"],
        equipment=str(m["equipment"]),
        rev=int(m["rev"]),
        sha256=str(m["sha256"]),
        size_bytes=int(m["size_bytes"]),
        pages=int(m["pages"]),
        status=str(m["status"]),
        reserved_usd=Decimal(m["reserved_usd"]),
        cost_usd=None if m["cost_usd"] is None else Decimal(m["cost_usd"]),
        run_id=m["run_id"],
        message=m["message"],
        started_at=m["started_at"],
        finished_at=m["finished_at"],
        actor=audit.actor_of_row(m),
        elapsed_seconds=float(m["elapsed_seconds"]),
        job_kind=str(m.get("job_kind") or "draft_upload"),
    )


def usd(value: float | Decimal) -> Decimal:
    """A money amount as the ledger stores it: six decimals."""
    return Decimal(str(value)).quantize(Decimal("0.000001"))


# --- Files ------------------------------------------------------------------------------


def blob_path(directory: Path, sha256: str, suffix: str = ".pdf") -> Path:
    """Where the bytes with this hash are kept: named by the hash alone."""
    if not _SHA.match(sha256):
        raise ValueError("not a SHA-256")
    ext = suffix if suffix.startswith(".") else f".{suffix}"
    return directory / f"{sha256}{ext}"


def find_blob(directory: Path, sha256: str) -> Path | None:
    """Locates a stored blob by SHA-256 across supported extensions (``.pdf``, ``.xlsx``)."""
    if not _SHA.match(sha256):
        return None
    for ext in (".pdf", ".xlsx"):
        candidate = directory / f"{sha256}{ext}"
        if candidate.is_file():
            return candidate
    return None


def save_blob(directory: Path, sha256: str, data: bytes, *, suffix: str = ".pdf") -> Path:
    """Stores ``data`` under its hash, atomically; the same bytes again change nothing."""
    path = blob_path(directory, sha256, suffix=suffix)
    if path.is_file():
        return path
    directory.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, suffix=".part")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return path


# --- Queue ------------------------------------------------------------------------------


class DuplicateUpload(Exception):
    """These bytes were already uploaded for the Equipment."""


def lock_equipment(session: Session, equipment: str) -> None:
    """Takes the Equipment's shared lock (``EQUIPMENT_LOCK_NS``) until the transaction ends:
    the revision number a caller reads next is then the one ``accept`` assigns, and imports
    registering a run for the same Equipment are serialised with uploads."""
    _shared_lock_equipment(session, equipment)


def lock_user(session: Session, actor: audit.Actor) -> None:
    """Takes the uploader's per-user advisory lock until the transaction ends, serialising
    cross-equipment cap checks for ``(actor.subject, actor.issuer)``. Must be acquired after
    ``lock_equipment`` to keep a fixed lock order."""
    session.execute(
        text("SELECT pg_advisory_xact_lock(:ns, hashtext(:key))"),
        {"ns": _USER_LOCK_NS, "key": f"{len(actor.issuer)}:{actor.issuer}:{actor.subject}"},
    )


def already_uploaded(session: Session, equipment: str, sha256: str) -> bool:
    """Whether a queued, running or finished draft upload of the Equipment holds these bytes. A
    failed one does not count: its message tells the uploader to upload it again."""
    return (
        session.execute(
            text(
                "SELECT 1 FROM upload_jobs WHERE equipment = :equipment"
                " AND job_kind = 'draft_upload' AND sha256 = :sha"
                " AND status <> 'failed' LIMIT 1"
            ),
            {"equipment": equipment, "sha": sha256},
        ).first()
        is not None
    )


def next_rev(session: Session, equipment: str, registered: int | None) -> int:
    """The revision the next draft upload of the Equipment gets: after every draft upload so far
    that did not fail and after ``registered``, the highest revision of the draft that imported
    runs registered (the review rounds' ``document_versions``), whichever way it arrived.

    A failed upload registered no revision, so when it holds the highest number that number
    is given again (audit C1): replay recordings exist only for the revision the bytes were
    given, so a retry under the next number could never replay. A failed job whose run was
    imported by hand counts through ``registered``."""
    queued = session.execute(
        text(
            "SELECT MAX(rev) FROM upload_jobs WHERE equipment = :equipment"
            " AND job_kind = 'draft_upload' AND status <> 'failed'"
        ),
        {"equipment": equipment},
    ).scalar_one()
    known = [r for r in (queued, registered) if r is not None]
    return max(known) + 1 if known else 0


def next_analysis_rev(session: Session, equipment: str) -> int:
    """The monotonic sequence number for the Equipment's next ``vault_analysis`` job."""
    latest = session.execute(
        text(
            "SELECT MAX(rev) FROM upload_jobs WHERE equipment = :equipment"
            " AND job_kind = 'vault_analysis' AND status <> 'failed'"
        ),
        {"equipment": equipment},
    ).scalar_one()
    return 0 if latest is None else int(latest) + 1


def accept(
    session: Session,
    actor: audit.Actor,
    *,
    equipment: str,
    rev: int,
    sha256: str,
    size_bytes: int,
    pages: int,
    estimate: Decimal,
    ceiling: Decimal,
    job_kind: str = "draft_upload",
    max_open_jobs_per_user: int | None = None,
    max_reserved_usd_per_user: Decimal | None = None,
) -> Job:
    """Reserves ``estimate`` of the ``ceiling`` and queues the job as revision ``rev`` (from
    ``next_rev``, read under ``lock_equipment``), in the caller's transaction.
    ``UserJobLimitReached`` when the uploader already has ``max_open_jobs_per_user`` open jobs
    (``queued`` or ``running``); ``BudgetRefused`` when the per-user reserved cap or global
    ``reserved + spent + estimate <= ceiling`` would be exceeded: the transaction then holds
    nothing."""
    lock_equipment(session, equipment)
    if max_open_jobs_per_user is not None or max_reserved_usd_per_user is not None:
        lock_user(session, actor)
        row = (
            session.execute(
                text(
                    "SELECT COUNT(*) AS open_count,"
                    " COALESCE(SUM(reserved_usd), 0) AS open_reserved"
                    " FROM upload_jobs"
                    " WHERE subject = :subject AND issuer = :issuer"
                    " AND status IN ('queued', 'running')"
                ),
                {"subject": actor.subject, "issuer": actor.issuer},
            )
            .mappings()
            .one()
        )
        if max_open_jobs_per_user is not None and int(row["open_count"]) >= max_open_jobs_per_user:
            raise UserJobLimitReached(
                f"you already have {max_open_jobs_per_user} open upload job(s);"
                " wait for one to finish"
            )
        if (
            max_reserved_usd_per_user is not None
            and estimate > 0
            and Decimal(row["open_reserved"]) + estimate > max_reserved_usd_per_user
        ):
            raise BudgetRefused(
                f"your per-user reserved budget of USD {max_reserved_usd_per_user}"
                f" does not cover this upload (USD {estimate})"
            )
    reserved = session.execute(
        text(
            "UPDATE upload_budget SET reserved_usd = reserved_usd + :e"
            " WHERE id = 1 AND reserved_usd + spent_usd + :e <= :ceiling RETURNING reserved_usd"
        ),
        {"e": estimate, "ceiling": ceiling},
    ).first()
    if reserved is None:
        raise BudgetRefused(
            f"the live budget of USD {ceiling} does not cover this upload (USD {estimate})"
        )
    m = (
        session.execute(
            text(
                "INSERT INTO upload_jobs (equipment, rev, job_kind, sha256, size_bytes, pages,"
                " reserved_usd, subject, issuer, name)"
                " VALUES (:equipment, :rev, :job_kind, :sha, :size, :pages, :e,"
                " :subject, :issuer, :name)"
                f" RETURNING {_COLUMNS}"
            ),
            {
                "equipment": equipment,
                "rev": rev,
                "job_kind": job_kind,
                "sha": sha256,
                "size": size_bytes,
                "pages": pages,
                "e": estimate,
                "subject": actor.subject,
                "issuer": actor.issuer,
                "name": actor.name,
            },
        )
        .mappings()
        .one()
    )
    job = _job(m)
    action = "vault analysis queued" if job_kind == "vault_analysis" else "draft uploaded"
    audit.append(
        session,
        actor,
        action,
        "upload_job",
        str(job.id),
        new={
            "equipment": equipment,
            "rev": job.rev,
            "sha256": sha256,
            "size_bytes": size_bytes,
            "pages": pages,
            "reserved_usd": str(estimate),
            **({"job_kind": job_kind} if job_kind != "draft_upload" else {}),
        },
    )
    return job


def claim_next(session: Session) -> Job | None:
    """The oldest queued job, now running; ``None`` when the queue is empty."""
    m = (
        session.execute(
            text(
                "UPDATE upload_jobs SET status = 'running', started_at = clock_timestamp()"
                " WHERE id = (SELECT id FROM upload_jobs WHERE status = 'queued'"
                " ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED)"
                f" RETURNING {_COLUMNS}"
            )
        )
        .mappings()
        .first()
    )
    return None if m is None else _job(m)


def finish(
    session: Session,
    job: Job,
    *,
    run_id: str | None,
    cost: Decimal,
    message: str | None,
    interrupted: bool = False,
    audit_sink: Callable[[Callable[[], None]], None] | None = None,
) -> None:
    """A running job ends: ``succeeded`` when it produced ``run_id``, else ``failed``. Its
    reservation is released and what it spent is added to the ledger, in one transaction,
    with the Audit Trail entry of its end and charged cost (the worker is the actor)."""
    status = "succeeded" if run_id is not None else "failed"
    done = session.execute(
        text(
            "UPDATE upload_jobs SET status = :status, run_id = :run_id, cost_usd = :cost,"
            " message = :message, finished_at = clock_timestamp()"
            " WHERE id = :id AND status = 'running' RETURNING id"
        ),
        {
            "status": status,
            "run_id": run_id,
            "cost": cost,
            "message": message,
            "id": job.id,
        },
    ).first()
    if done is None:
        raise NotRunning(f"upload job {job.id} is not running")
    session.execute(
        text(
            "UPDATE upload_budget SET reserved_usd = reserved_usd - :reserved,"
            " spent_usd = spent_usd + :cost WHERE id = 1"
        ),
        {"reserved": job.reserved_usd, "cost": cost},
    )
    audit_prefix = "vault analysis" if job.job_kind == "vault_analysis" else "draft upload"

    def _emit_audit() -> None:
        audit.append(
            session,
            WORKER_ACTOR,
            f"{audit_prefix} interrupted" if interrupted else f"{audit_prefix} {status}",
            "upload_job",
            str(job.id),
            old={"status": "running"},
            new={
                "status": status,
                "equipment": job.equipment,
                "rev": job.rev,
                "job_kind": job.job_kind,
                "run_id": run_id,
                "cost_usd": str(cost),
                "reserved_usd": str(job.reserved_usd),
                "message": message,
            },
        )

    if audit_sink is not None:
        audit_sink(_emit_audit)
    else:
        _emit_audit()


_INTERRUPTED_MESSAGE = "the worker stopped before this upload finished; upload it again"
CANCELLED_MESSAGE = "this upload was cancelled; upload it again"
UNSERVED_MESSAGE = (
    "uploads are not turned on on this server, so nothing would ever run this one; upload it"
    " again where uploads are on"
)


def cancel(
    session: Session,
    job_id: int,
    actor: audit.Actor,
    *,
    message: str = CANCELLED_MESSAGE,
    queued_only: bool = False,
    operator: dict[str, str] | None = None,
) -> Job:
    """A ``queued`` or ``running`` job fails as cancelled and its reservation is released, with
    the Audit Trail entry of who cancelled it (``actor``: the person, or the system for the
    startup reaper), in the caller's transaction.

    A queued job never ran: it is charged nothing. A running one may already have sent live
    calls whose cost is not known, so (as ``interrupted`` does) it is charged its whole
    reservation (``queued_only``: a running job is refused, ``NotCancellable``, as a job over
    is). A worker still running the job finds it over when it ends
    (``NotRunning``) and imports nothing. ``UnknownJob`` and ``NotCancellable`` change
    nothing. ``operator``: what the caller knows of who ran it beyond ``actor`` (the database
    role and operating-system user of the command line), written to the entry as ``operator``."""
    m = (
        session.execute(
            text(f"SELECT {_COLUMNS} FROM upload_jobs WHERE id = :id FOR UPDATE"), {"id": job_id}
        )
        .mappings()
        .first()
    )
    if m is None:
        raise UnknownJob(f"no upload has the id {job_id}")
    job = _job(m)
    if job.status not in (("queued",) if queued_only else ("queued", "running")):
        raise NotCancellable(f"upload {job_id} is already over ({job.status})")
    cost = job.reserved_usd if job.status == "running" else usd(0)
    ended = _job(
        session.execute(
            text(
                "UPDATE upload_jobs SET status = 'failed', cost_usd = :cost, message = :message,"
                " finished_at = clock_timestamp() WHERE id = :id"
                f" RETURNING {_COLUMNS}"
            ),
            {"cost": cost, "message": message, "id": job_id},
        )
        .mappings()
        .one()
    )
    session.execute(
        text(
            "UPDATE upload_budget SET reserved_usd = reserved_usd - :reserved,"
            " spent_usd = spent_usd + :cost WHERE id = 1"
        ),
        {"reserved": job.reserved_usd, "cost": cost},
    )
    audit_prefix = "vault analysis" if job.job_kind == "vault_analysis" else "draft upload"
    audit.append(
        session,
        actor,
        f"{audit_prefix} cancelled",
        "upload_job",
        str(job_id),
        old={"status": job.status},
        new={
            "status": "failed",
            "equipment": job.equipment,
            "rev": job.rev,
            "job_kind": job.job_kind,
            "cost_usd": str(cost),
            "reserved_usd": str(job.reserved_usd),
            "message": message,
            **({} if operator is None else {"operator": operator}),
        },
    )
    return ended


def cancel_queued_job(session: Session, job_id: int, actor: audit.Actor) -> Job:
    """Cancels ``actor``'s own ``queued`` upload/analysis job via the ``SECURITY DEFINER``
    ``cancel_queued_upload`` function (migration 0029), callable by ``traceq_app``."""
    try:
        m = (
            session.execute(
                text(
                    "SELECT id, at, equipment, rev, job_kind, sha256, size_bytes, pages,"
                    " status, reserved_usd, cost_usd, run_id, message, started_at, finished_at,"
                    " subject, issuer, name, elapsed_seconds"
                    " FROM cancel_queued_upload(:job_id, :subject, :issuer, :name)"
                ),
                {
                    "job_id": job_id,
                    "subject": actor.subject,
                    "issuer": actor.issuer,
                    "name": actor.name,
                },
            )
            .mappings()
            .one()
        )
    except DBAPIError as e:
        sqlstate = getattr(e.orig, "sqlstate", None)
        primary = getattr(getattr(e.orig, "diag", None), "message_primary", None)
        if sqlstate == "P0002":
            raise UnknownJob(f"no upload has the id {job_id}") from e
        if sqlstate == "42501":
            raise NotJobOwner(f"upload {job_id} belongs to another user") from e
        if sqlstate == "22023":
            raise NotCancellable(
                str(primary) if primary else f"upload job {job_id} can no longer be cancelled"
            ) from e
        raise
    return _job(m)


def reap_queued(session: Session, *, older_than: timedelta = REAP_AFTER) -> list[Job]:
    """Fails the ``queued`` jobs older than ``older_than`` (``UNSERVED_MESSAGE``), for a server
    started with uploads off: nothing in it would run them, and a queued job holds back the
    signature of every Protocol of its Equipment.

    Runs through the ``reap_stale_queued_uploads`` ``SECURITY DEFINER`` function (migration
    0027) so ``traceq_app`` does not need ``UPDATE`` on ``upload_jobs``; the database function
    enforces ``older_than >= 10 minutes``, takes ``WORKER_LOCK``, and skips if a worker holds
    it."""
    rows = (
        session.execute(
            text(
                "SELECT id, at, equipment, rev, sha256, size_bytes, pages, status,"
                " reserved_usd, cost_usd, run_id, message, started_at, finished_at,"
                " subject, issuer, name, elapsed_seconds"
                " FROM reap_stale_queued_uploads(make_interval(secs => :age))"
            ),
            {"age": older_than.total_seconds()},
        )
        .mappings()
        .all()
    )
    return [_job(m) for m in rows]


def interrupted(session: Session) -> list[Job]:
    """Jobs still ``running`` while no worker holds the lock: a worker died. Each fails and
    releases its reservation, so the queue does not stay stuck; it is charged the whole
    reservation (as a failed live job is), since live calls may already have been billed.

    Preserves the leaf-lock invariant: locks and updates all ``upload_jobs`` rows and updates
    ``upload_budget`` before appending any ``audit_trail`` entries.
    """
    rows = (
        session.execute(
            text(
                f"SELECT {_COLUMNS} FROM upload_jobs WHERE status = 'running'"
                " ORDER BY id FOR UPDATE"
            )
        )
        .mappings()
        .all()
    )
    jobs = [_job(m) for m in rows]
    if not jobs:
        return []

    job_ids = [job.id for job in jobs]
    session.execute(
        text(
            "UPDATE upload_jobs SET status = 'failed', run_id = NULL, cost_usd = reserved_usd,"
            " message = :message, finished_at = clock_timestamp()"
            " WHERE id = ANY(:ids) AND status = 'running'"
        ),
        {"message": _INTERRUPTED_MESSAGE, "ids": job_ids},
    )
    total_reserved = sum((job.reserved_usd for job in jobs), Decimal(0))
    session.execute(
        text(
            "UPDATE upload_budget SET reserved_usd = reserved_usd - :reserved,"
            " spent_usd = spent_usd + :cost WHERE id = 1"
        ),
        {"reserved": total_reserved, "cost": total_reserved},
    )
    for job in jobs:
        audit_prefix = "vault analysis" if job.job_kind == "vault_analysis" else "draft upload"
        audit.append(
            session,
            WORKER_ACTOR,
            f"{audit_prefix} interrupted",
            "upload_job",
            str(job.id),
            old={"status": "running"},
            new={
                "status": "failed",
                "equipment": job.equipment,
                "rev": job.rev,
                "job_kind": job.job_kind,
                "run_id": None,
                "cost_usd": str(job.reserved_usd),
                "reserved_usd": str(job.reserved_usd),
                "message": _INTERRUPTED_MESSAGE,
            },
        )
    return jobs


def get(session: Session, job_id: int) -> Job | None:
    m = (
        session.execute(text(f"SELECT {_COLUMNS} FROM upload_jobs WHERE id = :id"), {"id": job_id})
        .mappings()
        .first()
    )
    return None if m is None else _job(m)


def has_open_job(session: Session, equipment: str) -> bool:
    """Whether ``equipment`` currently has a ``queued`` or ``running`` job in ``upload_jobs``."""
    return (
        session.execute(
            text(
                "SELECT 1 FROM upload_jobs WHERE equipment = :equipment"
                " AND status IN ('queued', 'running') LIMIT 1"
            ),
            {"equipment": equipment},
        ).first()
        is not None
    )


def for_equipment(
    session: Session,
    equipment: str,
    limit: int = LIST_LIMIT,
    *,
    job_kind: str | None = "draft_upload",
) -> list[Job]:
    """The Equipment's ``limit`` newest uploads of ``job_kind`` (or all kinds when ``None``),
    newest revision first (and the newest upload first among those sharing a revision)."""
    if job_kind is None:
        rows = (
            session.execute(
                text(
                    f"SELECT {_COLUMNS} FROM upload_jobs"
                    " WHERE equipment = :equipment"
                    " ORDER BY id DESC LIMIT :limit"
                ),
                {"equipment": equipment, "limit": limit},
            )
            .mappings()
            .all()
        )
    else:
        rows = (
            session.execute(
                text(
                    f"SELECT {_COLUMNS} FROM upload_jobs"
                    " WHERE equipment = :equipment AND job_kind = :job_kind"
                    " ORDER BY rev DESC, id DESC LIMIT :limit"
                ),
                {"equipment": equipment, "job_kind": job_kind, "limit": limit},
            )
            .mappings()
            .all()
        )
    return [_job(m) for m in rows]


def count_for_equipment(
    session: Session, equipment: str, *, job_kind: str | None = "draft_upload"
) -> int:
    """How many uploads of ``job_kind`` (or all kinds when ``None``) the Equipment has in all."""
    if job_kind is None:
        return int(
            session.execute(
                text("SELECT count(*) FROM upload_jobs WHERE equipment = :equipment"),
                {"equipment": equipment},
            ).scalar_one()
        )
    return int(
        session.execute(
            text(
                "SELECT count(*) FROM upload_jobs"
                " WHERE equipment = :equipment AND job_kind = :job_kind"
            ),
            {"equipment": equipment, "job_kind": job_kind},
        ).scalar_one()
    )


def budget(session: Session) -> tuple[Decimal, Decimal]:
    """``(reserved, spent)`` of the ledger."""
    m = (
        session.execute(text("SELECT reserved_usd, spent_usd FROM upload_budget WHERE id = 1"))
        .mappings()
        .one()
    )
    return Decimal(m["reserved_usd"]), Decimal(m["spent_usd"])
