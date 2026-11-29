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

import logging
import threading
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path

from sqlalchemy import Engine, text

from traceq.ai import BudgetExceeded, MissingRecording
from traceq.db import transaction
from traceq.documents import OcrUnavailable
from traceq.proposals.api import read_run_files
from traceq.proposals.store import import_run
from traceq.rounds import register_import
from traceq.runs.api import find_run
from traceq.uploads import store
from traceq.uploads.runner import RunFailed, Runner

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

    def _take(self) -> store.Job | None:
        with transaction(self._db) as session:
            # No other worker runs (we hold the lock): a running job was left by a dead one.
            store.interrupted(session)
            job = store.claim_next(session)
        if job is None:
            return None
        try:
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
        with transaction(self._db) as session:
            if run_id is not None:
                folder = find_run(self._runs, run_id)
                if folder is None:
                    raise FileNotFoundError(f"the run {run_id} is not in the runs folder")
                files = read_run_files(folder)
                imported = import_run(session, job.actor, files)
                if not imported.already_imported:
                    register_import(session, job.actor, imported, files)
            store.finish(session, job, run_id=run_id, cost=cost, message=message)

    def loop(self, stop: threading.Event, interval: float = 1.0) -> None:
        """Runs jobs until ``stop`` is set, resting ``interval`` seconds when there is none."""
        while not stop.is_set():
            try:
                if self.run_once() is not None:
                    continue
            except Exception:  # the database may be briefly away; the loop goes on
                log.exception("the upload worker could not reach its queue")
            stop.wait(interval)
