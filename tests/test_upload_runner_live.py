"""What the production upload runner reports of a failed live job, and its per-job deadline
(tickets #428 and #429, chain ``feat/upload-hardening``).

``run`` (the pipeline) is replaced by a stand-in, so nothing here reads a model or the
network: what is under test is what ``package_runner`` knows when a job fails (did a batch
go out, what did the live calls cost) and that the deadline counts from ``started_at`` and
covers the whole run, not only a batch call.
"""

from __future__ import annotations

import threading
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from traceq.ai import LLM, Budget, LLMError, MissingRecording, PriceTable, Recorder
from traceq.ai.port import Prompt, Request, Response
from traceq.audit import Actor
from traceq.uploads import UploadSettings, package_runner
from traceq.uploads import runner as runner_module
from traceq.uploads.checks import sha256_of
from traceq.uploads.runner import RunFailed
from traceq.uploads.store import Job

RECORDINGS = Path(__file__).resolve().parents[1] / "recordings"
DATA = b"%PDF-1.7 a stand-in; the run is replaced"
REQUEST = Request(Prompt("p", "system", {}, 100), "user", "a" * 64)


class FakeLive:
    """A live adapter that answers (and prices) like a batch, or fails like one."""

    model = "claude-haiku-5-5"

    def __init__(self, fail: Exception | None = None) -> None:
        self.fail = fail
        self.sent = 0

    def complete(self, requests: Any) -> list[Response]:
        self.sent += 1
        if self.fail is not None:
            raise self.fail
        return [Response("{}", self.model, 1_000_000, 0) for _ in requests]


def settings_of(tmp_path: Path, live: FakeLive, deadline: float = 60.0) -> UploadSettings:
    return UploadSettings(
        equipment="TP-201",
        store=tmp_path / "uploads",
        corpus=RECORDINGS / "corpus-0.1.1",
        recordings=RECORDINGS / "haiku-r10",
        package_recordings=tmp_path / "package-recordings",
        model="claude-haiku-5-5",
        budget_usd=1.0,
        live=lambda: live,
        job_deadline_seconds=deadline,
    )


def job_started(ago: float) -> Job:
    return Job(
        id=7,
        at=datetime.now(UTC),
        equipment="TP-201",
        rev=0,
        sha256=sha256_of(DATA),
        size_bytes=len(DATA),
        pages=1,
        status="running",
        reserved_usd=Decimal("0.5"),
        cost_usd=None,
        run_id=None,
        message=None,
        started_at=datetime.now(UTC) - timedelta(seconds=ago),
        finished_at=None,
        actor=Actor(subject="s", issuer="i", name="Ayu"),
        elapsed_seconds=ago,  # what the database counted since ``started_at``
    )


def pdf_file(tmp_path: Path) -> Path:
    path = tmp_path / "draft.pdf"
    path.write_bytes(DATA)
    return path


def fake_run(monkeypatch: pytest.MonkeyPatch, body: Any) -> None:
    """Replaces the pipeline: ``body(live)`` runs where ``run`` would."""

    def run(*_args: Any, live: LLM | None = None, **_kwargs: Any) -> Any:
        return body(live)

    monkeypatch.setattr(runner_module, "run", run)


def test_a_run_that_fails_before_any_batch_reports_nothing_sent_and_nothing_spent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    live = FakeLive()

    def body(_live: LLM | None) -> Any:
        raise MissingRecording("page 1 is not recorded")

    fake_run(monkeypatch, body)
    go = package_runner(settings_of(tmp_path, live), tmp_path / "runs")
    with pytest.raises(RunFailed) as failed:
        go(job_started(0), pdf_file(tmp_path))
    assert isinstance(failed.value.cause, MissingRecording)
    assert (failed.value.batch_sent, failed.value.cost_usd) == (False, 0.0)
    assert live.sent == 0


def test_a_failure_before_the_run_starts_is_reported_the_same_way(tmp_path: Path) -> None:
    """The package cannot be written (no such PDF): still a failed job with nothing sent."""
    go = package_runner(settings_of(tmp_path, FakeLive()), tmp_path / "runs")
    with pytest.raises(RunFailed) as failed:
        go(job_started(0), tmp_path / "missing.pdf")
    assert isinstance(failed.value.cause, FileNotFoundError)
    assert failed.value.batch_sent is False


def test_a_run_that_fails_after_its_batch_went_out_reports_it_sent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    live = FakeLive()

    def body(llm: LLM | None) -> Any:
        assert llm is not None
        llm.complete([REQUEST])  # a batch is sent, answered and priced
        raise ValueError("the converter failed on the answer")

    fake_run(monkeypatch, body)
    go = package_runner(settings_of(tmp_path, live), tmp_path / "runs")
    with pytest.raises(RunFailed) as failed:
        go(job_started(0), pdf_file(tmp_path))
    assert isinstance(failed.value.cause, ValueError)
    assert failed.value.batch_sent is True
    assert failed.value.cost_usd == pytest.approx(0.05)  # 1M tokens in at 0.10, half price


def test_a_batch_that_itself_fails_counts_as_sent_with_no_cost_logged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    live = FakeLive(fail=LLMError("batch passed its deadline and was cancelled"))

    def body(llm: LLM | None) -> Any:
        assert llm is not None
        return llm.complete([REQUEST])

    fake_run(monkeypatch, body)
    go = package_runner(settings_of(tmp_path, live), tmp_path / "runs")
    with pytest.raises(RunFailed) as failed:
        go(job_started(0), pdf_file(tmp_path))
    assert isinstance(failed.value.cause, LLMError)
    assert (failed.value.batch_sent, failed.value.cost_usd) == (True, 0.0)


def test_an_empty_call_is_not_a_batch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    live = FakeLive()

    def body(llm: LLM | None) -> Any:
        assert llm is not None
        llm.complete([])
        raise ValueError("after nothing was sent")

    fake_run(monkeypatch, body)
    go = package_runner(settings_of(tmp_path, live), tmp_path / "runs")
    with pytest.raises(RunFailed) as failed:
        go(job_started(0), pdf_file(tmp_path))
    assert failed.value.batch_sent is False


def test_a_run_that_ends_returns_its_run_and_live_cost(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_run(
        monkeypatch,
        lambda _l: SimpleNamespace(metadata={"run_id": "r-1", "live_cost_usd": 0.0018}),
    )
    go = package_runner(settings_of(tmp_path, FakeLive()), tmp_path / "runs")
    result = go(job_started(0), pdf_file(tmp_path))
    assert (result.run_id, result.live_cost_usd) == ("r-1", 0.0018)


def test_the_deadline_counts_from_started_at_and_covers_more_than_a_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run hangs before any batch (a PDF that stalls ingest): the job still ends once
    ``started_at`` + the deadline has passed, with nothing sent, and a late live call of the
    abandoned run is refused, so it cannot spend after the job failed."""
    live = FakeLive()
    release = threading.Event()
    late: list[Exception] = []

    def body(llm: LLM | None) -> Any:
        assert llm is not None
        release.wait(10)  # ingest that does not return
        try:
            llm.complete([REQUEST])
        except Exception as e:
            late.append(e)
        raise ValueError("too late")

    fake_run(monkeypatch, body)
    go = package_runner(settings_of(tmp_path, live, deadline=30.0), tmp_path / "runs")
    began = time.monotonic()
    # 29.7 s of the 30 s are already gone when the run starts: 0.3 s remain.
    with pytest.raises(RunFailed) as failed:
        go(job_started(29.7), pdf_file(tmp_path))
    assert time.monotonic() - began < 5
    assert isinstance(failed.value.cause, TimeoutError)
    assert (failed.value.batch_sent, failed.value.cost_usd) == (False, 0.0)

    release.set()
    deadline = time.monotonic() + 5
    while not late and time.monotonic() < deadline:
        time.sleep(0.01)
    assert late and isinstance(late[0], LLMError) and "deadline" in str(late[0])
    assert live.sent == 0


def test_a_job_whose_deadline_has_already_passed_does_not_start_its_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[bool] = []
    fake_run(monkeypatch, lambda _l: started.append(True))
    go = package_runner(settings_of(tmp_path, FakeLive(), deadline=30.0), tmp_path / "runs")
    with pytest.raises(RunFailed) as failed:
        go(job_started(31.0), pdf_file(tmp_path))
    assert isinstance(failed.value.cause, TimeoutError)
    assert not started


def test_a_run_that_hangs_after_a_batch_went_out_reports_it_sent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    live = FakeLive()
    release = threading.Event()

    def body(llm: LLM | None) -> Any:
        assert llm is not None
        llm.complete([REQUEST])
        release.wait(10)

    fake_run(monkeypatch, body)
    go = package_runner(settings_of(tmp_path, live, deadline=30.0), tmp_path / "runs")
    try:
        with pytest.raises(RunFailed) as failed:
            go(job_started(29.5), pdf_file(tmp_path))
    finally:
        release.set()
    assert isinstance(failed.value.cause, TimeoutError)
    assert failed.value.batch_sent is True


def test_the_deadline_is_counted_on_the_databases_clock_not_this_servers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``started_at`` is stamped by the database; this server's clock may be hours off. Only the
    seconds the database counted (``elapsed_seconds``) enter the sum."""
    fake_run(
        monkeypatch,
        lambda _l: SimpleNamespace(metadata={"run_id": "r-2", "live_cost_usd": 0.0}),
    )
    go = package_runner(settings_of(tmp_path, FakeLive(), deadline=30.0), tmp_path / "runs")
    skewed = replace(
        job_started(0), started_at=datetime.now(UTC) - timedelta(hours=5), elapsed_seconds=1.0
    )
    assert go(skewed, pdf_file(tmp_path)).run_id == "r-2"  # not "passed its deadline"
    over = replace(job_started(0), started_at=datetime.now(UTC), elapsed_seconds=31.0)
    with pytest.raises(RunFailed) as failed:
        go(over, pdf_file(tmp_path))
    assert isinstance(failed.value.cause, TimeoutError)


def test_a_timed_out_run_stays_alive_until_the_runner_says_it_is_idle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    release = threading.Event()
    fake_run(monkeypatch, lambda _l: release.wait(10))
    go = package_runner(settings_of(tmp_path, FakeLive(), deadline=30.0), tmp_path / "runs")
    assert go.wait_idle(0.0) is True  # nothing abandoned yet
    with pytest.raises(RunFailed):
        go(job_started(29.8), pdf_file(tmp_path))
    try:
        assert go.wait_idle(0.05) is False  # the abandoned run is still alive
    finally:
        release.set()
    assert go.wait_idle(5.0) is True
    assert go.wait_idle(0.0) is True


def test_a_send_is_marked_before_the_job_is_given_up_on_or_refused_after(
    tmp_path: Path,
) -> None:
    """``stop`` and the check that lets a batch out share one lock with the read of
    ``batch_sent``: once ``stop`` returned, a batch that goes out is one already marked."""
    for _ in range(200):
        live = FakeLive()
        meter = runner_module._Metered(live, PriceTable.load())
        go = threading.Event()

        def hammer(meter: runner_module._Metered = meter, go: threading.Event = go) -> None:
            go.wait()
            for _ in range(50):
                try:
                    meter.complete([REQUEST])
                except LLMError:
                    return

        threads = [threading.Thread(target=hammer) for _ in range(3)]
        for t in threads:
            t.start()
        go.set()
        meter.stop()
        marked = meter.batch_sent
        sent_at_stop = live.sent
        for t in threads:
            t.join()
        assert marked or live.sent == 0, "a batch went out that the job was not charged for"
        assert sent_at_stop <= live.sent
        with pytest.raises(LLMError):
            meter.complete([REQUEST])


def test_the_meters_cost_is_what_the_recorder_logs_as_live_cost(tmp_path: Path) -> None:
    """A failed job that sent nothing is charged ``meter.cost_usd``; a succeeded one, the run's
    ``live_cost_usd`` (the Recorder's ``Budget``). Fed the same answers, they are equal."""
    prices = PriceTable.load()

    class Varied:
        model = "claude-haiku-5-5"

        def __init__(self) -> None:
            self.batches = 0

        def complete(self, requests: Any) -> list[Response]:
            self.batches += 1
            return [
                Response("{}", self.model, 1_000 * (i + self.batches) + 7, 313 * (i + 1))
                for i, _ in enumerate(requests)
            ]

    meter = runner_module._Metered(Varied(), prices)
    budget = Budget(10.0, prices)
    recorder = Recorder(tmp_path / "rec", "claude-haiku-5-5", "v1", live=meter, budget=budget)
    for batch in range(3):
        recorder.complete(
            [
                Request(Prompt("p", "system", {}, 100), f"user {batch} {i}", "b" * 64)
                for i in range(batch + 1)
            ]
        )
    assert budget.spent_usd > 0
    assert meter.cost_usd == budget.spent_usd


def test_package_runner_writes_to_store_recordings_and_keeps_package_recordings_readonly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    live = FakeLive()
    settings = settings_of(tmp_path, live)
    settings.package_recordings.mkdir(parents=True, exist_ok=True)
    sentinel = settings.package_recordings / "committed.json"
    sentinel.write_text('{"committed": true}', encoding="utf-8")
    seen: dict[str, Any] = {}

    def run(*_args: Any, **kwargs: Any) -> Any:
        seen.update(kwargs)
        rec = kwargs["package_recordings"]
        (rec / "ingest").mkdir(parents=True, exist_ok=True)
        (rec / "ingest" / "new.json").write_text("{}", encoding="utf-8")
        (rec / "live-call.json").write_text("{}", encoding="utf-8")
        return SimpleNamespace(metadata={"run_id": "20261129T000000Z-abc123", "live_cost_usd": 0.0})

    monkeypatch.setattr(runner_module, "run", run)
    go = package_runner(settings, tmp_path / "runs")
    result = go(job_started(0), pdf_file(tmp_path))
    assert result.run_id == "20261129T000000Z-abc123"
    assert seen["package_recordings"] == settings.store / "recordings"
    assert seen["package_recordings_reads"] == (settings.package_recordings,)
    assert (settings.store / "recordings" / "live-call.json").is_file()
    assert sorted(p.name for p in settings.package_recordings.rglob("*") if p.is_file()) == [
        "committed.json"
    ]


def test_has_draft_recording_checks_both_live_and_package_recordings(tmp_path: Path) -> None:
    from traceq.documents import VERSIONS, CorpusDocument, IngestCache, Ingested, Page
    from traceq.review.draft import DRAFT_STAGE_VERSION, draft_edition, draft_requests
    from traceq.uploads.runner import draft_doc_id, has_draft_recording

    settings = settings_of(tmp_path, FakeLive())
    sha = sha256_of(DATA)
    texts = [Page(1, "page 1")]
    live_rec = settings.store / "recordings"
    IngestCache(live_rec / "ingest").put(
        Ingested(sha, VERSIONS["born_digital"], "test", tuple(texts), (0.0,), 0.0, None)
    )
    recorder = Recorder(live_rec, settings.model, DRAFT_STAGE_VERSION)
    doc = CorpusDocument(
        draft_doc_id(settings.equipment), 0, "oq_protocol", "born_digital", "id", Path(), sha
    )
    for req in draft_requests(doc, texts, draft_edition(settings.package_version)):
        (live_rec / f"{recorder.key(req)}.json").write_text("{}", encoding="utf-8")
    assert has_draft_recording(settings, sha, 0)
    assert not settings.package_recordings.exists()
