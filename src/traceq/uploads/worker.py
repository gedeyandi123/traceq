"""The one worker that takes uploads from the database queue.

Serialised: a Postgres session lock is held while a job runs, so two workers (also in two
processes) never run at once and a heavy draft read never overlaps another. A job runs in
order of upload; its run is imported as Proposals and opens its Review Round in the same
transaction that marks it ``succeeded``, so a job is never done without its round. A failed
job keeps its message and releases its reservation. What a failed job is charged comes from
its ``RunFailed``: the whole reservation when a live batch was sent (what it cost is not
known), else the cost its run logged (nothing, for a run that sent nothing); a failure that is
not a ``RunFailed`` is charged the whole reservation. A job cancelled while it runs is over
already: what the worker ends is dropped (``store.NotRunning``).

A run that passes its deadline is abandoned in a thread that cannot be stopped. The worker
claims no next job while such a thread is alive: it waits for it (``abandoned_wait`` seconds
each time it looks for work) and, if it is still alive, leaves the queue paused and says so in
the log, so that two heavy draft reads never overlap.
"""

from __future__ import annotations

import json
import logging
import shutil
import tempfile
import threading
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

from sqlalchemy import Engine, select, text

from traceq.ai import BudgetExceeded, MissingRecording
from traceq.db import transaction
from traceq.db.locks import lock_equipment
from traceq.db.vault_queries import VAULT_DOCUMENTS
from traceq.documents import OcrUnavailable
from traceq.proposals.api import read_run_files
from traceq.proposals.store import import_run
from traceq.rounds import register_import
from traceq.runs.api import find_run
from traceq.uploads import store
from traceq.uploads.os_limits import WorkerResourceLimitExceeded
from traceq.uploads.runner import RunFailed, Runner, RunResult

log = logging.getLogger("traceq.uploads")
FAILURE_MESSAGES: dict[type[Exception], str] = {
    MissingRecording: (
        "a page of this draft is not recorded (no model recording for this revision) and"
        " reading it live is off; the server log has the detail"
    ),
    BudgetExceeded: "reading this draft live would pass the live budget; the run stopped",
    OcrUnavailable: "a page of this draft needs OCR, which this server does not have",
    FileNotFoundError: "a file the run needs is missing; the server log has the detail",
    ValueError: "the run could not read this draft; the server log has the detail",
    TimeoutError: (
        "reading this draft took longer than the server allows for one upload; it was stopped"
    ),
    WorkerResourceLimitExceeded: (
        "reading this draft exceeded the server's worker resource limit; it was stopped"
    ),
}
"""What the page shows of a failure, one fixed text per kind: the error's own text may hold a
server path or a validation dump, so it goes to the log only (audit S5)."""


def _message(e: Exception) -> str:
    """What the page shows of a failure: the fixed text of its kind, else only the kind's name
    (the rest goes to the log)."""
    for kind, words in FAILURE_MESSAGES.items():
        if isinstance(e, kind):
            return words
    return f"the run failed ({type(e).__name__}); the server log has the detail"


def _charge(job: store.Job, e: Exception) -> tuple[Exception, Decimal]:
    """The error to word the failure from, and what the failed job is charged."""
    if isinstance(e, RunFailed):
        cost = job.reserved_usd if e.batch_sent else min(store.usd(e.cost_usd), job.reserved_usd)
        return e.cause, cost
    return e, job.reserved_usd


ABANDONED_WAIT_SECONDS = 5.0
"""How long the worker waits, each time it looks for work, for the thread of a timed-out job."""


class Worker:
    """``idle(timeout)``: waits up to ``timeout`` seconds until the runner has no abandoned run
    still alive and says whether that holds (``PackageRunner.wait_idle``); a runner that
    abandons nothing needs none."""

    def __init__(
        self,
        db: Engine,
        runner: Runner,
        blobs: Path,
        runs: Path,
        *,
        idle: Callable[[float], bool] | None = None,
        abandoned_wait: float = ABANDONED_WAIT_SECONDS,
    ) -> None:
        self._db = db
        self._runner = runner
        self._blobs = blobs
        self._runs = runs
        self._idle = idle
        self._abandoned_wait = abandoned_wait
        self._paused = False

    def _runner_is_idle(self) -> bool:
        """Whether no abandoned run is alive; the pause is logged when it begins and when it
        ends, not on every look."""
        if self._idle is None or self._idle(self._abandoned_wait):
            if self._paused:
                log.info("the abandoned upload run has ended; the upload queue goes on")
                self._paused = False
            return True
        if not self._paused:
            log.warning(
                "an abandoned upload run is still alive; no next upload is taken until it ends"
            )
            self._paused = True
        return False

    def run_once(self) -> store.Job | None:
        """Takes the oldest queued job and runs it to its end; ``None`` when the queue is
        empty, another worker holds the lock, or an abandoned run is still alive."""
        if not self._runner_is_idle():
            return None
        with self._db.connect() as lock:
            held = lock.execute(
                text("SELECT pg_try_advisory_lock(:a, :b)"),
                {"a": store.WORKER_LOCK[0], "b": store.WORKER_LOCK[1]},
            ).scalar_one()
            lock.commit()
            if not held:
                return None
            try:
                return self._take()
            finally:
                lock.execute(
                    text("SELECT pg_advisory_unlock(:a, :b)"),
                    {"a": store.WORKER_LOCK[0], "b": store.WORKER_LOCK[1]},
                )
                lock.commit()

    def _materialize_vault_corpus(
        self, vault_rows: list[dict[str, Any]], equipment: str, dest: Path
    ) -> Path:
        docs_entries: list[dict[str, Any]] = []
        eq_dir = dest / equipment
        eq_dir.mkdir(parents=True, exist_ok=True)
        for row in vault_rows:
            sha = str(row["sha256"])
            fmt = str(row["format"])
            ext = ".xlsx" if fmt == "xlsx" else ".pdf"
            blob = store.find_blob(self._blobs, sha)
            if blob is None:
                raise FileNotFoundError(
                    f"vault blob {sha} for {row['doc_id']} rev {row['rev']} is missing"
                )
            filename = f"{int(row['id'])}_{sha[:12]}{ext}"
            rel_path = f"{equipment}/{filename}"
            shutil.copyfile(blob, eq_dir / filename)
            entry: dict[str, Any] = {
                "path": rel_path,
                "equipment": equipment,
                "doc_id": str(row["doc_id"]),
                "rev": int(row["rev"]),
                "type": str(row["doc_type"]),
                "language": str(row["language"]),
                "format": fmt,
                "bytes": int(row["size_bytes"]),
                "sha256": sha,
            }
            if fmt == "xlsx":
                entry["sheets"] = int(row["pages"])
            else:
                entry["pages"] = int(row["pages"])
            docs_entries.append(entry)
        manifest = {
            "version": "0.2.0",
            "equipment": [equipment],
            "documents": docs_entries,
        }
        (dest / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return dest

    def _take(self) -> store.Job | None:
        with transaction(self._db) as session:
            # No other worker runs (we hold the lock): a running job was left by a dead one.
            store.interrupted(session)
            job = store.claim_next(session)
            if job is not None:
                vault_rows = [
                    dict(r)
                    for r in session.execute(
                        select(VAULT_DOCUMENTS)
                        .where(VAULT_DOCUMENTS.c.equipment == job.equipment)
                        .order_by(VAULT_DOCUMENTS.c.doc_id, VAULT_DOCUMENTS.c.rev)
                    )
                    .mappings()
                    .all()
                ]
                latest_draft_row = None
                if job.job_kind == "vault_analysis":
                    latest_draft_row = (
                        session.execute(
                            text(
                                "SELECT rev, sha256, size_bytes, pages FROM upload_jobs"
                                " WHERE equipment = :equipment"
                                " AND job_kind = 'draft_upload'"
                                " AND status = 'succeeded'"
                                " ORDER BY rev DESC, id DESC LIMIT 1"
                            ),
                            {"equipment": job.equipment},
                        )
                        .mappings()
                        .first()
                    )
            else:
                vault_rows = []
                latest_draft_row = None
        if job is None:
            return None
        try:
            run_job_fn = getattr(self._runner, "run_job", None)
            result: RunResult
            if (vault_rows or job.job_kind == "vault_analysis") and callable(run_job_fn):
                run_job = cast(Callable[..., RunResult], run_job_fn)
                with tempfile.TemporaryDirectory(prefix=f"traceq-vault-{job.id}-") as tmp:
                    corpus_dir = self._materialize_vault_corpus(
                        vault_rows, job.equipment, Path(tmp)
                    )
                    if job.job_kind == "vault_analysis":
                        if latest_draft_row is not None:
                            draft_sha = str(latest_draft_row["sha256"])
                            draft_blob = store.find_blob(self._blobs, draft_sha)
                            if draft_blob is not None:
                                result = run_job(
                                    job,
                                    draft_blob,
                                    corpus_dir=corpus_dir,
                                    draft_rev=int(latest_draft_row["rev"]),
                                    draft_sha256=draft_sha,
                                    draft_size_bytes=int(latest_draft_row["size_bytes"]),
                                    draft_pages=int(latest_draft_row["pages"]),
                                )
                            else:
                                result = run_job(job, None, corpus_dir=corpus_dir)
                        else:
                            result = run_job(job, None, corpus_dir=corpus_dir)
                    else:
                        result = run_job(
                            job, store.blob_path(self._blobs, job.sha256), corpus_dir=corpus_dir
                        )
            else:
                result = self._runner(job, store.blob_path(self._blobs, job.sha256))
        except Exception as e:  # a failed run must not stop the worker
            log.exception("upload job %s failed", job.id)
            cause, cost = _charge(job, e)
            self._end(job, run_id=None, cost=cost, message=_message(cause))
            return self._reload(job.id)
        try:
            self._end(
                job,
                run_id=result.run_id,
                cost=store.usd(result.live_cost_usd),
                message=None,
            )
        except Exception as e:
            log.exception("upload job %s could not be imported", job.id)
            self._end(
                job,
                run_id=None,
                cost=store.usd(result.live_cost_usd),
                message=_message(e),
            )
        return self._reload(job.id)

    def _reload(self, job_id: int) -> store.Job | None:
        with transaction(self._db) as session:
            return store.get(session, job_id)

    def _end(
        self, job: store.Job, *, run_id: str | None, cost: Decimal, message: str | None
    ) -> None:
        """Ends the job, unless it was cancelled while it ran: then it is over already, charged
        as the cancellation did, and what the run made is not imported."""
        try:
            self._finish(job, run_id=run_id, cost=cost, message=message)
        except store.NotRunning:
            log.warning("upload job %s was cancelled while it ran; its run is dropped", job.id)

    def _finish(
        self, job: store.Job, *, run_id: str | None, cost: Decimal, message: str | None
    ) -> None:
        files = None
        if run_id is not None:
            folder = find_run(self._runs, run_id)
            if folder is None:
                raise FileNotFoundError(f"the run {run_id} is not in the runs folder")
            files = read_run_files(folder)
        pending_audits: list[Callable[[], None]] = []
        with transaction(self._db) as session:
            lock_equipment(session, job.equipment)
            if files is not None:
                imported = import_run(session, job.actor, files, audit_sink=pending_audits.append)
                if not imported.already_imported:
                    register_import(
                        session, job.actor, imported, files, audit_sink=pending_audits.append
                    )
            store.finish(
                session,
                job,
                run_id=run_id,
                cost=cost,
                message=message,
                audit_sink=pending_audits.append,
            )
            for emit in pending_audits:
                emit()

    def loop(self, stop: threading.Event, interval: float = 1.0) -> None:
        """Runs jobs until ``stop`` is set, resting ``interval`` seconds when there is none."""
        while not stop.is_set():
            try:
                if self.run_once() is not None:
                    continue
            except Exception:  # the database may be briefly away; the loop goes on
                log.exception("the upload worker could not reach its queue")
            stop.wait(interval)
