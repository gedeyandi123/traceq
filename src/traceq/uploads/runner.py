"""What the worker runs for one uploaded draft: a Review Package run over that one revision.

The uploaded PDF becomes a one-document Review Package beside the corpus (``traceq.documents.
package``), and ``traceq.runs.run`` reads it exactly as ``traceq run --review-package`` does:
the Equipment stages replay from the recordings, never sent. The draft is read page by page
with a prompt that names its revision, so a recording belongs to the bytes *and* the revision
they are uploaded as (``has_draft_recording``); the same bytes uploaded again are refused, not
replayed. Only a revision with no recording goes to Mode Cloud, and only when a live adapter
is configured and the job holds a reservation (``max_usd`` is that reservation).

A job also has a deadline, counted from the moment it started (``Job.started_at``) and
covering the whole run, ingest included (``UploadSettings.job_deadline_seconds``): a run that
passes it fails the job, whatever it was waiting for. A failed run raises ``RunFailed``, which
carries what the worker needs to charge it: whether a batch was sent, and the cost of the live
calls that were answered.
"""

from __future__ import annotations

import hashlib
import json
import math
import shutil
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from traceq.ai import LLM, LLMError, PriceTable, Recorder
from traceq.ai.port import Request, Response
from traceq.documents import VERSIONS, CorpusDocument
from traceq.documents.cache import IngestCache
from traceq.documents.package import DATASET
from traceq.review.draft import DRAFT_STAGE_VERSION, draft_edition, draft_requests
from traceq.runs.run import INGEST_DIR, run
from traceq.uploads.store import Job

MAX_BUDGET_USD = 1000.0
"""The highest live-spend ceiling accepted: far above any dev budget, far below the range of
the ledger's ``numeric(12, 6)``."""


DEFAULT_JOB_DEADLINE_SECONDS = 2700.0
"""A job's time from ``started_at``: the live batch's own deadline (1800 s, ``traceq serve``)
and 15 minutes more for ingest, the run's other stages and the import."""

DEFAULT_MAX_OPEN_JOBS_PER_USER = 2
DEFAULT_MAX_RESERVED_USD_PER_USER = 0.25
DEFAULT_RATE_LIMIT_REQUESTS = 10
DEFAULT_RATE_LIMIT_WINDOW_SECONDS = 60.0


def _money(name: str, value: float, upper: float) -> None:
    if not math.isfinite(value) or value < 0 or value > upper:
        raise ValueError(f"{name} must be a finite amount from 0 to {upper:g} USD, not {value!r}")


@dataclass(frozen=True)
class UploadSettings:
    """Where uploads are accepted and how they are run.

    ``equipment``: the one Equipment uploads are accepted for (the scope of the routes).
    ``store``: where uploaded files (named by their hash) and each job's package are kept.
    ``corpus``, ``recordings``, ``package_recordings``, ``model``: as for ``traceq run``.
    ``budget_usd``: the ceiling of live spend over all uploads; 0 means replay only.
    ``live``: the adapter for bytes with no recording, used only when the ceiling allows.
    ``package_version``: the Review Package version, which selects the draft prompt.
    """

    equipment: str
    store: Path
    corpus: Path
    recordings: Path
    package_recordings: Path
    model: str
    budget_usd: float = 0.0
    live: Callable[[], LLM] | None = None
    package_version: str = "0.2.0"
    language: str = "id"
    max_bytes: int = 10 * 1024 * 1024
    max_pages: int = 40
    job_deadline_seconds: float = DEFAULT_JOB_DEADLINE_SECONDS
    """How long a job may take from ``started_at``, ingest and import included; it should be
    longer than the live adapter's own batch deadline, so that deadline fires first."""
    estimate_per_page_usd: float = 0.002
    """What a page with no recording may cost live, as a ceiling for the reservation (one
    recorded draft run cost about USD 0.0018 for the whole draft)."""
    max_open_jobs_per_user: int = DEFAULT_MAX_OPEN_JOBS_PER_USER
    max_reserved_usd_per_user: float = DEFAULT_MAX_RESERVED_USD_PER_USER
    rate_limit_requests: int = DEFAULT_RATE_LIMIT_REQUESTS
    rate_limit_window_seconds: float = DEFAULT_RATE_LIMIT_WINDOW_SECONDS

    def __post_init__(self) -> None:
        """Refuses a setting that would fail later as a 500 (or never refuse at all): a
        budget that is NaN, infinite, negative or beyond ``MAX_BUDGET_USD`` (the ledger
        stores ``numeric(12, 6)``), a per-page estimate likewise, a cap that is not positive."""
        _money("budget_usd", self.budget_usd, MAX_BUDGET_USD)
        _money("estimate_per_page_usd", self.estimate_per_page_usd, MAX_BUDGET_USD)
        _money("max_reserved_usd_per_user", self.max_reserved_usd_per_user, MAX_BUDGET_USD)
        if self.estimate_per_page_usd == 0:
            raise ValueError("estimate_per_page_usd must be above 0: it is what a live page holds")
        if not math.isfinite(self.job_deadline_seconds) or self.job_deadline_seconds <= 0:
            raise ValueError(
                "job_deadline_seconds must be a finite number above 0, not"
                f" {self.job_deadline_seconds!r}"
            )
        if not math.isfinite(self.rate_limit_window_seconds) or self.rate_limit_window_seconds <= 0:
            raise ValueError(
                "rate_limit_window_seconds must be a finite number above 0, not"
                f" {self.rate_limit_window_seconds!r}"
            )
        for name in ("max_bytes", "max_pages", "max_open_jobs_per_user", "rate_limit_requests"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{name} must be a positive whole number, not {value!r}")

    @property
    def blobs(self) -> Path:
        return self.store / "files"


@dataclass(frozen=True)
class RunResult:
    run_id: str
    live_cost_usd: float


class RunFailed(Exception):
    """A run that failed, with what the runner knows of its live spend.

    ``cause``: the error itself (the worker words the failure from it). ``batch_sent``: a
    live batch went out, so what it cost is not known (it may have been billed whole even if
    the run then failed): the job is charged its whole reservation. ``cost_usd``: the cost the
    run logged for the live calls that were answered, what a job that sent nothing is charged.
    A runner that raises anything else is charged the whole reservation, as nothing is known."""

    def __init__(
        self, cause: Exception, *, cost_usd: float = 0.0, batch_sent: bool = False
    ) -> None:
        super().__init__(str(cause))
        self.cause = cause
        self.cost_usd = cost_usd
        self.batch_sent = batch_sent


Runner = Callable[[Job, Path], RunResult]
"""``(job, path of the stored PDF)`` to the run it wrote; it raises ``RunFailed`` when the run
fails (any other error is charged as a run that sent a batch)."""


class _Metered:
    """The live adapter as the run sees it: it notes that a batch went out and what the answered
    ones cost, and refuses to send once the job has been given up on (its deadline passed),
    so a run abandoned in a thread cannot spend after its job failed.

    One lock covers the check of ``stop`` and the mark that a batch is going out, and ``stop``
    and the read of ``batch_sent`` take it too: a send is either marked before the job is given
    up on (and the job is charged for it) or refused after, never sent unmarked."""

    def __init__(self, live: LLM, prices: PriceTable) -> None:
        self._live = live
        self._prices = prices
        self._lock = threading.Lock()
        self._stopped = False
        self._batch_sent = False
        self._cost_usd = 0.0

    @property
    def model(self) -> str:
        return self._live.model

    @property
    def batch_sent(self) -> bool:
        with self._lock:
            return self._batch_sent

    @property
    def cost_usd(self) -> float:
        with self._lock:
            return self._cost_usd

    def stop(self) -> None:
        with self._lock:
            self._stopped = True

    def complete(self, requests: Sequence[Request]) -> list[Response]:
        with self._lock:
            if self._stopped:
                raise LLMError("the upload job passed its deadline; nothing more is sent")
            if requests:
                self._batch_sent = True
        answers = self._live.complete(requests)
        cost = self._prices.response_cost_usd(answers)
        with self._lock:
            self._cost_usd += cost
        return answers


def _live_recordings(settings: UploadSettings) -> Path:
    """Where live upload runs write their ingest cache and model recordings, keeping
    ``settings.package_recordings`` read-only (audit S3b, #437)."""
    return settings.store / "recordings"


def draft_doc_id(equipment: str) -> str:
    """The id every revision of an Equipment's uploaded draft carries, so that a later upload
    is a revision of the same document."""
    return "OQ-" + equipment.replace("-", "")


def has_draft_recording(settings: UploadSettings, sha256: str, rev: int) -> bool:
    """Whether the run of these bytes uploaded as revision ``rev`` finds every page of the
    draft recorded, so it replays with nothing sent: the recording keys are computed as the
    run computes them (draft stage version, the prompt of the package version, the document
    id, ``rev`` and the page text), from the ingest cache. ``False`` when the ingest is not
    cached (the page text is unknown) or one page is not recorded."""
    live = _live_recordings(settings)
    cache = IngestCache(None, reads=[live / INGEST_DIR, settings.package_recordings / INGEST_DIR])
    if (ingested := cache.get(sha256, VERSIONS["born_digital"])) is None:
        return False
    doc = CorpusDocument(
        doc_id=draft_doc_id(settings.equipment),
        rev=rev,
        type="oq_protocol",
        format="born_digital",
        language=settings.language,
        path=Path(),
        sha256=sha256,
    )
    recorder = Recorder(
        live,
        settings.model,
        DRAFT_STAGE_VERSION,
        reads=(settings.package_recordings, settings.recordings),
    )
    requests = draft_requests(doc, ingested.pages, draft_edition(settings.package_version))
    return all(recorder.is_recorded(r) for r in requests)


def write_package(settings: UploadSettings, job: Job, pdf: Path, dest: Path) -> Path:
    """A Review Package holding the one uploaded revision, at ``dest``."""
    corpus: dict[str, Any] = json.loads((settings.corpus / "manifest.json").read_text("utf-8"))
    version = str(corpus["version"])
    package = f"UPLOAD-{settings.equipment}"
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(pdf, dest / "draft.pdf")
    manifest = {
        "dataset": DATASET,
        "package": package,
        "version": settings.package_version,
        "label": "uploaded in the browser; dev only, synthetic data only",
        "equipment": settings.equipment,
        "corpus": {
            "release": f"corpus-v{version}",
            "version": version,
            "manifest_sha256": hashlib.sha256(
                (settings.corpus / "manifest.json").read_bytes()
            ).hexdigest(),
        },
        "documents": [
            {
                "path": "draft.pdf",
                "doc_id": draft_doc_id(settings.equipment),
                "rev": job.rev,
                "type": "oq_protocol",
                "status": "Draft",
                "language": settings.language,
                "format": "born_digital",
                "pages": job.pages,
                "bytes": job.size_bytes,
                "sha256": job.sha256,
            }
        ],
    }
    (dest / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return dest


def _remaining(settings: UploadSettings, job: Job) -> float:
    """Seconds of the job's deadline left: the deadline less the time since it started, as the
    database counted it when it handed the job over (``Job.elapsed_seconds``), so the clock of
    this server is never compared with the database's."""
    return settings.job_deadline_seconds - job.elapsed_seconds


class PackageRunner:
    """The production runner: a Review Package run over the job's revision, into ``runs``.

    The run is made in a thread the job waits for until its deadline (``_remaining``). A run
    that hangs, in ingest or anywhere else, cannot be stopped from outside: it is abandoned
    (a daemon thread; its live adapter is closed to further sends) and the job fails with
    ``TimeoutError``, so the queue goes on. The thread keeps running, though, and a draft read
    is heavy: ``wait_idle`` tells the worker whether one is still alive, so that it takes no
    next job over it."""

    def __init__(self, settings: UploadSettings, runs: Path) -> None:
        self._settings = settings
        self._runs = runs
        self._lock = threading.Lock()
        self._abandoned: list[threading.Thread] = []

    def wait_idle(self, timeout: float) -> bool:
        """Waits up to ``timeout`` seconds for the threads of timed-out jobs to end; whether
        none is left alive."""
        end = time.monotonic() + timeout
        with self._lock:
            threads = list(self._abandoned)
        for thread in threads:
            thread.join(max(0.0, end - time.monotonic()))
        with self._lock:
            self._abandoned = [t for t in self._abandoned if t.is_alive()]
            return not self._abandoned

    def __call__(self, job: Job, pdf: Path) -> RunResult:
        settings, runs = self._settings, self._runs
        meter: _Metered | None = None
        try:
            left = _remaining(settings, job)
            if left <= 0:
                raise TimeoutError("the upload job passed its deadline before its run started")
            live = (
                settings.live()
                if settings.live is not None and job.reserved_usd > 0 and settings.budget_usd > 0
                else None
            )
            meter = None if live is None else _Metered(live, PriceTable.load())
            outcome: list[RunResult | Exception] = []

            def work() -> RunResult:
                package = write_package(
                    settings, job, pdf, settings.store / "packages" / str(job.id)
                )
                out = run(
                    settings.corpus,
                    runs,
                    settings.recordings,
                    settings.model,
                    equipment=settings.equipment,
                    live=meter,
                    max_usd=float(job.reserved_usd),
                    review_package=package,
                    package_recordings=_live_recordings(settings),
                    package_recordings_reads=(settings.package_recordings,),
                    draft_rev=job.rev,
                )
                return RunResult(str(out.metadata["run_id"]), float(out.metadata["live_cost_usd"]))

            def target() -> None:
                try:
                    outcome.append(work())
                except Exception as e:  # handed to the job's own thread below
                    outcome.append(e)

            thread = threading.Thread(target=target, name=f"upload-run-{job.id}", daemon=True)
            thread.start()
            thread.join(left)
            if not outcome:
                with self._lock:
                    self._abandoned.append(thread)
                if meter is not None:
                    meter.stop()
                raise TimeoutError(
                    f"the upload job passed its deadline of {settings.job_deadline_seconds:g} s"
                )
            if isinstance(outcome[0], Exception):
                raise outcome[0]
            return outcome[0]
        except Exception as e:
            raise RunFailed(
                e,
                cost_usd=0.0 if meter is None else meter.cost_usd,
                batch_sent=meter is not None and meter.batch_sent,
            ) from e


def package_runner(settings: UploadSettings, runs: Path) -> PackageRunner:
    """The production runner (``PackageRunner``) for ``settings``, writing runs into ``runs``."""
    return PackageRunner(settings, runs)
