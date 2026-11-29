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
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from traceq.ai import LLM, LLMError, MissingRecording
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
