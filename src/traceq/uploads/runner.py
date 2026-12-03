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

import contextlib
import hashlib
import json
import logging
import math
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from traceq.ai import LLM, BudgetExceeded, LLMError, MissingRecording, PriceTable, Recorder
from traceq.ai.port import Request, Response
from traceq.documents import VERSIONS, CorpusDocument, OcrUnavailable
from traceq.documents.cache import IngestCache
from traceq.documents.package import DATASET
from traceq.documents.xlsx import xlsx_max_uncompressed_bytes
from traceq.review.draft import DRAFT_STAGE_VERSION, draft_edition, draft_requests
from traceq.runs.run import INGEST_DIR, run
from traceq.uploads.os_limits import (
    JobHandle,
    WorkerResourceLimitExceeded,
    WorkerResourceLimits,
    classify_abnormal_exit,
    create_job_object,
)
from traceq.uploads.store import Job

log = logging.getLogger("traceq.uploads")

MAX_BUDGET_USD = 1000.0
"""The highest live-spend ceiling accepted: far above any dev budget, far below the range of
the ledger's ``numeric(12, 6)``."""


DEFAULT_JOB_DEADLINE_SECONDS = 2700.0
"""A job's time from ``started_at``: the live batch's own deadline (1800 s, ``traceq serve``)
and 15 minutes more for ingest, the run's other stages and the import."""

DEFAULT_BATCH_DEADLINE_SECONDS = 1800.0
DEFAULT_MAX_OPEN_JOBS_PER_USER = 2
DEFAULT_MAX_RESERVED_USD_PER_USER = 0.25
DEFAULT_RATE_LIMIT_REQUESTS = 10
DEFAULT_RATE_LIMIT_WINDOW_SECONDS = 60.0
MAX_RATE_LIMIT_REQUESTS = 10_000
MAX_RATE_LIMIT_WINDOW_SECONDS = 86_400.0
DEFAULT_UPLOAD_MAX_MB = 10
MAX_UPLOAD_MAX_MB = 250
DEFAULT_UPLOAD_MAX_PAGES = 40
MAX_UPLOAD_MAX_PAGES = 1000
DEFAULT_VAULT_MAX_PDF_MB = 25
MAX_VAULT_MAX_PDF_MB = 250
DEFAULT_VAULT_MAX_XLSX_MB = 10
MAX_VAULT_MAX_XLSX_MB = 50
DEFAULT_VAULT_MAX_TEXT_PAGES = 100
MAX_VAULT_MAX_TEXT_PAGES = 1000
DEFAULT_VAULT_MAX_SCAN_PAGES = 40
MAX_VAULT_MAX_SCAN_PAGES = 500
DEFAULT_VAULT_MAX_RUN_PAGES = 150
MAX_VAULT_MAX_RUN_PAGES = 2000

_UPPER_INT_BOUNDS: tuple[tuple[str, int], ...] = (
    ("max_bytes", MAX_UPLOAD_MAX_MB * 1024 * 1024),
    ("max_pages", MAX_UPLOAD_MAX_PAGES),
    ("max_pdf_bytes", MAX_VAULT_MAX_PDF_MB * 1024 * 1024),
    ("max_xlsx_bytes", MAX_VAULT_MAX_XLSX_MB * 1024 * 1024),
    ("max_text_pages", MAX_VAULT_MAX_TEXT_PAGES),
    ("max_scan_pages", MAX_VAULT_MAX_SCAN_PAGES),
    ("max_run_pages", MAX_VAULT_MAX_RUN_PAGES),
    ("rate_limit_requests", MAX_RATE_LIMIT_REQUESTS),
)


def _money(name: str, value: float, upper: float) -> None:
    if not math.isfinite(value) or value < 0 or value > upper:
        raise ValueError(f"{name} must be a finite amount from 0 to {upper:g} USD, not {value!r}")


@dataclass(frozen=True)
class UploadSettings:
    """Where uploads are accepted and how they are run.

    ``equipment``: optional single Equipment uploads are restricted to; ``None`` allows all
    registered Equipment.
    ``store``: where uploaded files (named by their hash) and each job's package are kept.
    ``corpus``, ``recordings``, ``package_recordings``, ``model``: as for ``traceq run``.
    ``budget_usd``: the ceiling of live spend over all uploads; 0 means replay only.
    ``live``: the adapter for bytes with no recording, used only when the ceiling allows.
    ``package_version``: the Review Package version, which selects the draft prompt.
    """

    store: Path
    corpus: Path
    recordings: Path
    package_recordings: Path
    model: str
    equipment: str | None = None
    budget_usd: float = 0.0
    live: Callable[[], LLM] | None = None
    package_version: str = "0.2.0"
    language: str = "id"
    max_bytes: int = DEFAULT_UPLOAD_MAX_MB * 1024 * 1024
    max_pages: int = DEFAULT_UPLOAD_MAX_PAGES
    max_pdf_bytes: int = DEFAULT_VAULT_MAX_PDF_MB * 1024 * 1024
    max_xlsx_bytes: int = DEFAULT_VAULT_MAX_XLSX_MB * 1024 * 1024
    max_text_pages: int = DEFAULT_VAULT_MAX_TEXT_PAGES
    max_scan_pages: int = DEFAULT_VAULT_MAX_SCAN_PAGES
    max_run_pages: int = DEFAULT_VAULT_MAX_RUN_PAGES
    job_deadline_seconds: float = DEFAULT_JOB_DEADLINE_SECONDS
    """How long a job may take from ``started_at``, ingest and import included; it should be
    longer than the live adapter's own batch deadline, so that deadline fires first."""
    batch_deadline_seconds: float = DEFAULT_BATCH_DEADLINE_SECONDS
    estimate_per_page_usd: float = 0.002
    """What a page with no recording may cost live, as a ceiling for the reservation (one
    recorded draft run cost about USD 0.0018 for the whole draft)."""
    analysis_estimate_per_page_usd: float = 0.02
    max_open_jobs_per_user: int = DEFAULT_MAX_OPEN_JOBS_PER_USER
    max_reserved_usd_per_user: float = DEFAULT_MAX_RESERVED_USD_PER_USER
    rate_limit_requests: int = DEFAULT_RATE_LIMIT_REQUESTS
    rate_limit_window_seconds: float = DEFAULT_RATE_LIMIT_WINDOW_SECONDS
    worker_limits: WorkerResourceLimits = field(default_factory=WorkerResourceLimits)

    def __post_init__(self) -> None:
        """Refuses a setting that would fail later as a 500 (or never refuse at all): a
        budget that is NaN, infinite, negative or beyond ``MAX_BUDGET_USD`` (the ledger
        stores ``numeric(12, 6)``), a per-page estimate likewise, a cap that is not positive."""
        _money("budget_usd", self.budget_usd, MAX_BUDGET_USD)
        _money("estimate_per_page_usd", self.estimate_per_page_usd, MAX_BUDGET_USD)
        _money(
            "analysis_estimate_per_page_usd", self.analysis_estimate_per_page_usd, MAX_BUDGET_USD
        )
        _money("max_reserved_usd_per_user", self.max_reserved_usd_per_user, MAX_BUDGET_USD)
        if self.estimate_per_page_usd == 0:
            raise ValueError("estimate_per_page_usd must be above 0: it is what a live page holds")
        if self.analysis_estimate_per_page_usd == 0:
            raise ValueError(
                "analysis_estimate_per_page_usd must be above 0: it is what a live page holds"
            )
        if not math.isfinite(self.job_deadline_seconds) or self.job_deadline_seconds <= 0:
            raise ValueError(
                "job_deadline_seconds must be a finite number above 0, not"
                f" {self.job_deadline_seconds!r}"
            )
        if not math.isfinite(self.batch_deadline_seconds) or self.batch_deadline_seconds <= 0:
            raise ValueError(
                "batch_deadline_seconds must be a finite number above 0, not"
                f" {self.batch_deadline_seconds!r}"
            )
        if (
            not math.isfinite(self.rate_limit_window_seconds)
            or self.rate_limit_window_seconds <= 0
            or self.rate_limit_window_seconds > MAX_RATE_LIMIT_WINDOW_SECONDS
        ):
            raise ValueError(
                "rate_limit_window_seconds must be a finite number from > 0 to"
                f" {MAX_RATE_LIMIT_WINDOW_SECONDS:g}, not {self.rate_limit_window_seconds!r}"
            )
        for name in (
            "max_bytes",
            "max_pages",
            "max_pdf_bytes",
            "max_xlsx_bytes",
            "max_text_pages",
            "max_scan_pages",
            "max_run_pages",
            "max_open_jobs_per_user",
            "rate_limit_requests",
        ):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{name} must be a positive whole number, not {value!r}")
        for name, upper in _UPPER_INT_BOUNDS:
            value = getattr(self, name)
            if value > upper:
                raise ValueError(f"{name} must be at most {upper}, not {value!r}")
        if not isinstance(cast(object, self.worker_limits), WorkerResourceLimits):
            raise ValueError(
                f"worker_limits must be WorkerResourceLimits, not {self.worker_limits!r}"
            )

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


class Metered:
    """The live adapter as the run sees it: it notes that a batch went out and what the answered
    ones cost, and refuses to send once the job has been given up on (its deadline passed),
    so a run abandoned in a thread cannot spend after its job failed.

    One lock covers the check of ``stop`` and the mark that a batch is going out, and ``stop``
    and the read of ``batch_sent`` take it too: a send is either marked before the job is given
    up on (and the job is charged for it) or refused after, never sent unmarked."""

    def __init__(
        self,
        live: LLM,
        prices: PriceTable,
        *,
        on_change: Callable[[bool, float], None] | None = None,
    ) -> None:
        self._live = live
        self._prices = prices
        self._on_change = on_change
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
            send_marked = False
            if requests and not self._batch_sent:
                self._batch_sent = True
                send_marked = True
            cost_before = self._cost_usd
        if send_marked and self._on_change is not None:
            self._on_change(True, cost_before)
        answers = self._live.complete(requests)
        cost = self._prices.response_cost_usd(answers)
        with self._lock:
            self._cost_usd += cost
            batch_sent = self._batch_sent
            total_cost = self._cost_usd
        if self._on_change is not None:
            self._on_change(batch_sent, total_cost)
        return answers


_Metered = Metered


def live_recordings(settings: UploadSettings) -> Path:
    """Where live upload runs write their ingest cache and model recordings, keeping
    ``settings.package_recordings`` read-only (audit S3b, #437)."""
    return settings.store / "recordings"


def draft_doc_id(equipment: str | None) -> str:
    """The id every revision of an Equipment's uploaded draft carries, so that a later upload
    is a revision of the same document."""
    if equipment is None:
        raise ValueError("equipment is required for draft_doc_id")
    return "OQ-" + equipment.replace("-", "")


def has_draft_recording(
    settings: UploadSettings, sha256: str, rev: int, *, equipment: str | None = None
) -> bool:
    """Whether the run of these bytes uploaded as revision ``rev`` finds every page of the
    draft recorded, so it replays with nothing sent: the recording keys are computed as the
    run computes them (draft stage version, the prompt of the package version, the document
    id, ``rev`` and the page text), from the ingest cache. ``False`` when the ingest is not
    cached (the page text is unknown) or one page is not recorded."""
    eq = equipment or settings.equipment
    if eq is None:
        raise ValueError("equipment is required to check draft recording")
    live = live_recordings(settings)
    cache = IngestCache(None, reads=[live / INGEST_DIR, settings.package_recordings / INGEST_DIR])
    if (ingested := cache.get(sha256, VERSIONS["born_digital"])) is None:
        return False
    doc = CorpusDocument(
        doc_id=draft_doc_id(eq),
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


def write_package(
    settings: UploadSettings,
    job: Job,
    pdf: Path,
    dest: Path,
    *,
    corpus_dir: Path | None = None,
    draft_rev: int | None = None,
    draft_sha256: str | None = None,
    draft_size_bytes: int | None = None,
    draft_pages: int | None = None,
) -> Path:
    """A Review Package holding the one uploaded revision, at ``dest``."""
    eff_corpus = corpus_dir or settings.corpus
    eff_eq = job.equipment
    eff_rev = job.rev if draft_rev is None else draft_rev
    eff_sha = job.sha256 if draft_sha256 is None else draft_sha256
    eff_size = job.size_bytes if draft_size_bytes is None else draft_size_bytes
    eff_pages = job.pages if draft_pages is None else draft_pages
    corpus: dict[str, Any] = json.loads((eff_corpus / "manifest.json").read_text("utf-8"))
    version = str(corpus["version"])
    package = f"UPLOAD-{eff_eq}"
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(pdf, dest / "draft.pdf")
    manifest = {
        "dataset": DATASET,
        "package": package,
        "version": settings.package_version,
        "label": "uploaded in the browser; dev only, synthetic data only",
        "equipment": eff_eq,
        "corpus": {
            "release": f"corpus-v{version}",
            "version": version,
            "manifest_sha256": hashlib.sha256(
                (eff_corpus / "manifest.json").read_bytes()
            ).hexdigest(),
        },
        "documents": [
            {
                "path": "draft.pdf",
                "doc_id": draft_doc_id(eff_eq),
                "rev": eff_rev,
                "type": "oq_protocol",
                "status": "Draft",
                "language": settings.language,
                "format": "born_digital",
                "pages": eff_pages,
                "bytes": eff_size,
                "sha256": eff_sha,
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
        return self.run_job(job, pdf)

    def run_job(
        self,
        job: Job,
        pdf: Path | None,
        *,
        corpus_dir: Path | None = None,
        draft_rev: int | None = None,
        draft_sha256: str | None = None,
        draft_size_bytes: int | None = None,
        draft_pages: int | None = None,
    ) -> RunResult:
        settings, runs = self._settings, self._runs
        eff_corpus = corpus_dir or settings.corpus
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
                job_dir = settings.store / "packages" / str(job.id)
                try:
                    if pdf is not None:
                        eff_draft_rev = job.rev if draft_rev is None else draft_rev
                        if corpus_dir is None and draft_rev is None:
                            package = write_package(settings, job, pdf, job_dir)
                        else:
                            package = write_package(
                                settings,
                                job,
                                pdf,
                                job_dir,
                                corpus_dir=eff_corpus,
                                draft_rev=eff_draft_rev,
                                draft_sha256=draft_sha256,
                                draft_size_bytes=draft_size_bytes,
                                draft_pages=draft_pages,
                            )
                        run_kwargs: dict[str, Any] = {}
                        if job.job_kind == "vault_analysis":
                            run_kwargs["allow_live_equipment_with_package"] = True
                        out = run(
                            eff_corpus,
                            runs,
                            settings.recordings,
                            settings.model,
                            equipment=job.equipment,
                            live=meter,
                            max_usd=float(job.reserved_usd),
                            review_package=package,
                            package_recordings=live_recordings(settings),
                            package_recordings_reads=(settings.package_recordings,),
                            draft_rev=eff_draft_rev,
                            xlsx_max_uncompressed_bytes=xlsx_max_uncompressed_bytes(
                                settings.max_xlsx_bytes
                            ),
                            **run_kwargs,
                        )
                    else:
                        out = run(
                            eff_corpus,
                            runs,
                            live_recordings(settings),
                            settings.model,
                            equipment=job.equipment,
                            live=meter,
                            max_usd=float(job.reserved_usd),
                            recordings_reads=(settings.recordings,),
                            xlsx_max_uncompressed_bytes=xlsx_max_uncompressed_bytes(
                                settings.max_xlsx_bytes
                            ),
                        )
                    return RunResult(
                        str(out.metadata["run_id"]), float(out.metadata["live_cost_usd"])
                    )
                finally:
                    shutil.rmtree(job_dir, ignore_errors=True)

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
    """The in-process runner (``PackageRunner``) for ``settings``, writing runs into ``runs``."""
    return PackageRunner(settings, runs)


_ALLOWED_ENV_KEYS: tuple[str, ...] = (
    "PATH",
    "PATHEXT",
    "SYSTEMROOT",
    "COMSPEC",
    "WINDIR",
    "TEMP",
    "TMP",
    "TMPDIR",
    "HOME",
    "USERPROFILE",
    "HOMEDRIVE",
    "HOMEPATH",
    "LOCALAPPDATA",
    "APPDATA",
    "XDG_CACHE_HOME",
    "XDG_DATA_HOME",
    "HF_HOME",
    "HF_HUB_OFFLINE",
    "TRANSFORMERS_OFFLINE",
    "TORCH_HOME",
    "DOCLING_ARTIFACTS_PATH",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "REQUESTS_CA_BUNDLE",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "no_proxy",
    "PYTHONHOME",
    "PYTHONPATH",
    "PYTHONUTF8",
    "VIRTUAL_ENV",
    "LANG",
    "LC_ALL",
    "TZ",
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "TORCH_NUM_THREADS",
)

_ERROR_CLASSES: dict[str, type[Exception]] = {
    "MissingRecording": MissingRecording,
    "BudgetExceeded": BudgetExceeded,
    "OcrUnavailable": OcrUnavailable,
    "FileNotFoundError": FileNotFoundError,
    "ValueError": ValueError,
    "TimeoutError": TimeoutError,
    "LLMError": LLMError,
    "WorkerResourceLimitExceeded": WorkerResourceLimitExceeded,
    "MemoryError": WorkerResourceLimitExceeded,
}

_TAIL_BYTES = 16 * 1024


def write_json_atomic(path: Path, payload: dict[str, Any], *, private: bool = False) -> None:
    """Writes ``payload`` as JSON atomically (flush + fsync + os.replace)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if private and os.name != "nt":
        os.chmod(path.parent, 0o700)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, suffix=".part")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        if private and os.name != "nt":
            os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _child_env(live_enabled: bool, limits: WorkerResourceLimits | None = None) -> dict[str, str]:
    """Allowlisted environment for the isolated upload child process (no DB URLs or server
    secrets); ``ANTHROPIC_API_KEY`` is forwarded only when ``live_enabled`` is true."""
    env = {k: v for k in _ALLOWED_ENV_KEYS if (v := os.environ.get(k)) is not None}
    if live_enabled and (api_key := os.environ.get("ANTHROPIC_API_KEY")) is not None:
        env["ANTHROPIC_API_KEY"] = api_key
    if limits is not None:
        env.update(limits.thread_env_overrides())
    return env


def _terminate_process_tree(proc: subprocess.Popen[Any], grace_seconds: float = 5.0) -> bool:
    """Terminates ``proc`` and its descendants. Returns ``True`` if the process exited."""
    if proc.poll() is not None:
        return True
    if os.name == "nt":
        system_root = os.environ.get("SYSTEMROOT") or r"C:\Windows"
        taskkill = str(Path(system_root) / "System32" / "taskkill.exe")
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(
                [taskkill, "/F", "/T", "/PID", str(proc.pid)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=False,
            )
        if proc.poll() is None:
            with contextlib.suppress(OSError):
                proc.kill()
        try:
            proc.wait(timeout=grace_seconds)
            return True
        except subprocess.TimeoutExpired:
            return proc.poll() is not None

    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        return True
    except OSError:
        with contextlib.suppress(OSError):
            proc.terminate()
    try:
        proc.wait(timeout=grace_seconds)
        return True
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        return True
    except OSError:
        with contextlib.suppress(OSError):
            proc.kill()
    try:
        proc.wait(timeout=grace_seconds)
        return True
    except subprocess.TimeoutExpired:
        return proc.poll() is not None


def _read_meter(path: Path) -> tuple[bool, float]:
    """Reads ``meter.json``; fail-safe ``(True, 0.0)`` when missing or unreadable."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return True, 0.0
        data = cast(dict[str, Any], raw)
        batch_sent = bool(data["batch_sent"])
        cost_usd = float(data["cost_usd"])
        if not math.isfinite(cost_usd) or cost_usd < 0:
            return True, 0.0
        return batch_sent, cost_usd
    except (OSError, ValueError, KeyError, TypeError):
        return True, 0.0


def _read_tail(path: Path, limit: int = _TAIL_BYTES) -> str:
    try:
        size = path.stat().st_size
        with path.open("rb") as f:
            if size > limit:
                f.seek(size - limit)
            return f.read().decode("utf-8", errors="replace").strip()
    except OSError:
        return ""


def _reconstruct_error(error_type: str, message: str) -> Exception:
    cls = _ERROR_CLASSES.get(error_type)
    if cls is not None:
        return cls(message)
    return RuntimeError(f"{error_type}: {message}" if message else error_type)


class SubprocessRunner:
    """Production runner: executes each upload job in an isolated child process so timed-out
    runs can be killed and their RAM reclaimed."""

    def __init__(
        self,
        settings: UploadSettings,
        runs: Path,
        *,
        command: Sequence[str] | None = None,
        grace_seconds: float = 5.0,
    ) -> None:
        self._settings = settings
        self._runs = runs
        self._command = (
            list(command)
            if command is not None
            else [sys.executable, "-m", "traceq.uploads.job_runner"]
        )
        self._grace_seconds = grace_seconds
        self._lock = threading.Lock()
        self._closing = False
        self._active: subprocess.Popen[Any] | None = None
        self._active_job: JobHandle | None = None
        self._lingering: list[subprocess.Popen[Any]] = []

    def wait_idle(self, timeout: float) -> bool:
        """Waits up to ``timeout`` seconds for any lingering post-kill processes to exit."""
        end = time.monotonic() + timeout
        with self._lock:
            procs = list(self._lingering)
        for proc in procs:
            left = max(0.0, end - time.monotonic())
            with contextlib.suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=left)
        with self._lock:
            self._lingering = [p for p in self._lingering if p.poll() is None]
            return not self._lingering

    def close(self) -> None:
        """Terminates any active child subprocess on server shutdown."""
        with self._lock:
            self._closing = True
            active = self._active
            active_job = self._active_job
        if active_job is not None:
            with contextlib.suppress(OSError):
                active_job.terminate(1)
        if active is not None:
            exited = _terminate_process_tree(active, self._grace_seconds)
            if not exited:
                with self._lock:
                    self._lingering.append(active)

    def __call__(self, job: Job, pdf: Path) -> RunResult:
        return self.run_job(job, pdf)

    def run_job(
        self,
        job: Job,
        pdf: Path | None,
        *,
        corpus_dir: Path | None = None,
        draft_rev: int | None = None,
        draft_sha256: str | None = None,
        draft_size_bytes: int | None = None,
        draft_pages: int | None = None,
    ) -> RunResult:
        settings, runs = self._settings, self._runs
        eff_corpus = corpus_dir or settings.corpus
        left = _remaining(settings, job)
        if left <= 0:
            raise RunFailed(
                TimeoutError("the upload job passed its deadline before its run started"),
                cost_usd=0.0,
                batch_sent=False,
            )
        job_dir = settings.store / "packages" / str(job.id)
        try:
            job_dir.mkdir(parents=True, exist_ok=True)
            if os.name != "nt":
                os.chmod(job_dir, 0o700)
            meter_path = job_dir / "meter.json"
            result_path = job_dir / "result.json"
            spec_path = job_dir / "spec.json"
            output_log = job_dir / "output.log"
            result_path.unlink(missing_ok=True)
            write_json_atomic(meter_path, {"batch_sent": False, "cost_usd": 0.0})

            live_enabled = (
                settings.live is not None and job.reserved_usd > 0 and settings.budget_usd > 0
            )
            spec = {
                "job": {
                    "id": job.id,
                    "equipment": job.equipment,
                    "job_kind": job.job_kind,
                    "rev": job.rev,
                    "sha256": job.sha256,
                    "size_bytes": job.size_bytes,
                    "pages": job.pages,
                    "reserved_usd": float(job.reserved_usd),
                },
                "pdf": None if pdf is None else str(pdf),
                "corpus_dir": str(eff_corpus),
                "draft": (
                    None
                    if pdf is None
                    else {
                        "rev": job.rev if draft_rev is None else draft_rev,
                        "sha256": job.sha256 if draft_sha256 is None else draft_sha256,
                        "size_bytes": (
                            job.size_bytes if draft_size_bytes is None else draft_size_bytes
                        ),
                        "pages": job.pages if draft_pages is None else draft_pages,
                    }
                ),
                "allow_live_equipment_with_package": job.job_kind == "vault_analysis",
                "runs": str(runs),
                "package_dir": str(job_dir),
                "meter_path": str(meter_path),
                "result_path": str(result_path),
                "live_enabled": live_enabled,
                "os_limits": settings.worker_limits.to_dict(),
                "xlsx_max_uncompressed_bytes": xlsx_max_uncompressed_bytes(settings.max_xlsx_bytes),
                "settings": {
                    "equipment": settings.equipment,
                    "store": str(settings.store),
                    "corpus": str(settings.corpus),
                    "recordings": str(settings.recordings),
                    "package_recordings": str(settings.package_recordings),
                    "model": settings.model,
                    "budget_usd": settings.budget_usd,
                    "package_version": settings.package_version,
                    "language": settings.language,
                    "batch_deadline_seconds": settings.batch_deadline_seconds,
                    "max_xlsx_bytes": settings.max_xlsx_bytes,
                },
            }
            write_json_atomic(spec_path, spec, private=True)

            try:
                job_obj = create_job_object(settings.worker_limits)
            except OSError as exc:
                raise RunFailed(exc, cost_usd=0.0, batch_sent=False) from exc

            proc: subprocess.Popen[Any] | None = None
            try:
                with output_log.open("wb") as log_file, self._lock:
                    if self._closing:
                        raise RunFailed(
                            RuntimeError("upload runner is shutting down"),
                            cost_usd=0.0,
                            batch_sent=False,
                        )
                    popen_kwargs: dict[str, Any] = {
                        "stdin": subprocess.DEVNULL,
                        "stdout": log_file,
                        "stderr": subprocess.STDOUT,
                        "env": _child_env(live_enabled, settings.worker_limits),
                    }
                    if sys.platform == "win32":
                        popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
                    else:
                        popen_kwargs["start_new_session"] = True
                    spawned = subprocess.Popen([*self._command, str(spec_path)], **popen_kwargs)
                    proc = spawned
                    if job_obj is not None:
                        try:
                            job_obj.assign(spawned)
                        except Exception as exc:
                            _terminate_process_tree(spawned, self._grace_seconds)
                            raise RunFailed(exc, cost_usd=0.0, batch_sent=False) from exc
                        except BaseException:
                            _terminate_process_tree(spawned, self._grace_seconds)
                            raise
                    self._active = spawned
                    self._active_job = job_obj

                peak_mem: int | None = None
                try:
                    spawned.wait(timeout=left)
                except subprocess.TimeoutExpired as exc:
                    if job_obj is not None:
                        with contextlib.suppress(OSError):
                            job_obj.terminate(1)
                    exited = _terminate_process_tree(spawned, self._grace_seconds)
                    with self._lock:
                        if self._active is spawned:
                            self._active = None
                        if self._active_job is job_obj:
                            self._active_job = None
                        if not exited:
                            self._lingering.append(spawned)
                    tail = _read_tail(output_log)
                    if tail:
                        log.warning("upload job %s timed out; subprocess output:\n%s", job.id, tail)
                    batch_sent, cost_usd = _read_meter(meter_path)
                    raise RunFailed(
                        TimeoutError(
                            f"the upload job passed its deadline of"
                            f" {settings.job_deadline_seconds:g} s"
                        ),
                        cost_usd=cost_usd,
                        batch_sent=batch_sent,
                    ) from exc
                if job_obj is not None:
                    peak_mem = job_obj.peak_memory_bytes()
            finally:
                with self._lock:
                    if proc is not None and self._active is proc:
                        self._active = None
                    if job_obj is not None and self._active_job is job_obj:
                        self._active_job = None
                if job_obj is not None:
                    job_obj.close()

            try:
                raw_res = json.loads(result_path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                tail = _read_tail(output_log)
                if tail:
                    log.error(
                        "upload job %s exited (%s) without result.json; subprocess output:\n%s",
                        job.id,
                        spawned.returncode,
                        tail,
                    )
                batch_sent, cost_usd = _read_meter(meter_path)
                resource_exc = classify_abnormal_exit(
                    spawned.returncode,
                    settings.worker_limits,
                    peak_memory_bytes=peak_mem,
                )
                cause: Exception = (
                    resource_exc
                    if resource_exc is not None
                    else RuntimeError(f"upload subprocess exited with code {spawned.returncode}")
                )
                raise RunFailed(
                    cause,
                    cost_usd=cost_usd,
                    batch_sent=batch_sent,
                ) from exc

            if not isinstance(raw_res, dict):
                batch_sent, cost_usd = _read_meter(meter_path)
                raise RunFailed(
                    RuntimeError("upload subprocess wrote an invalid result"),
                    cost_usd=cost_usd,
                    batch_sent=batch_sent,
                )
            res = cast(dict[str, Any], raw_res)
            if res.get("ok") is True:
                return RunResult(str(res["run_id"]), float(res["live_cost_usd"]))

            tail = _read_tail(output_log)
            if tail:
                log.error("upload job %s failed in subprocess; output:\n%s", job.id, tail)
            cause = _reconstruct_error(
                str(res.get("error_type", "RuntimeError")),
                str(res.get("error_message", "")),
            )
            raise RunFailed(
                cause,
                cost_usd=float(res.get("cost_usd", 0.0)),
                batch_sent=bool(res.get("batch_sent", True)),
            )
        finally:
            shutil.rmtree(job_dir, ignore_errors=True)


def subprocess_runner(settings: UploadSettings, runs: Path) -> SubprocessRunner:
    """The production runner (``SubprocessRunner``) for ``settings``, writing runs into
    ``runs``."""
    return SubprocessRunner(settings, runs)
