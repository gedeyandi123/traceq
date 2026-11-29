"""Safety of uploads before a live ceiling is set (#411): the flag, the runner's live adapter,
the batch deadline and the replay check. No database, no live call."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from traceq import audit
from traceq.ai.cloud import CloudLLM
from traceq.ai.port import LLMError, Prompt, Request
from traceq.app import cli
from traceq.uploads import UploadSettings, package_runner, runner
from traceq.uploads.store import Job


@pytest.mark.parametrize("value", ["nan", "inf", "-inf", "-0.01"])
def test_serve_refuses_a_budget_that_is_not_finite_and_not_negative(
    value: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["serve", f"--upload-budget-usd={value}"]) == 2
    assert "--upload-budget-usd" in capsys.readouterr().err


def _job(reserved: str) -> Job:
    return Job(
        id=1,
        at=datetime.now(UTC),
        equipment="TP-201",
        rev=0,
        sha256="a" * 64,
        size_bytes=3,
        pages=1,
        status="running",
        reserved_usd=Decimal(reserved),
        cost_usd=None,
        run_id=None,
        message=None,
        started_at=None,
        finished_at=None,
        actor=audit.Actor(subject="s", issuer="i", name="n"),
    )


@pytest.mark.parametrize(
    ("reserved", "budget", "expect_live"),
    [("0", 0.05, False), ("0.02", 0.05, True), ("0.02", 0.0, False)],
)
def test_package_runner_passes_a_live_adapter_only_for_a_reserved_job(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    reserved: str,
    budget: float,
    expect_live: bool,
) -> None:
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "manifest.json").write_text(json.dumps({"version": "1"}))
    pdf = tmp_path / "x.pdf"
    pdf.write_bytes(b"%PDF")
    seen: dict[str, Any] = {}

    def fake_run(*_a: Any, **kw: Any) -> Any:
        seen.update(kw)
        return SimpleNamespace(metadata={"run_id": "r", "live_cost_usd": 0.0})

    monkeypatch.setattr(runner, "run", fake_run)

    class Live:
        """The adapter the settings build; the runner hands the run a metering view of it."""

        model = "m"

        def __init__(self) -> None:
            self.asked: list[Any] = []

        def complete(self, requests: Any) -> list[Any]:
            self.asked.append(list(requests))
            return []

    sentinel = Live()
    settings = UploadSettings(
        equipment="TP-201",
        store=tmp_path / "store",
        corpus=corpus,
        recordings=tmp_path / "rec",
        package_recordings=tmp_path / "prec",
        model="m",
        budget_usd=budget,
        live=lambda: sentinel,
    )
    package_runner(settings, tmp_path / "runs")(_job(reserved), pdf)
    assert (seen["live"] is not None) is expect_live
    if expect_live:  # the run's adapter is the settings' adapter, seen through a meter
        assert seen["live"].model == "m"
        seen["live"].complete([])
        assert sentinel.asked == [[]]


# --- The batch deadline -----------------------------------------------------------------


class _Batches:
    def __init__(self) -> None:
        self.cancelled: list[str] = []
        self.polls = 0

    def create(self, **_kw: Any) -> Any:
        return SimpleNamespace(id="b1", processing_status="in_progress")

    def retrieve(self, _id: str) -> Any:
        self.polls += 1
        return SimpleNamespace(id="b1", processing_status="in_progress")

    def cancel(self, batch_id: str) -> Any:
        self.cancelled.append(batch_id)
        return SimpleNamespace(id=batch_id, processing_status="canceling")


def test_a_batch_past_its_deadline_is_cancelled_and_fails() -> None:
    batches = _Batches()
    client: Any = SimpleNamespace(messages=SimpleNamespace(batches=batches))
    llm = CloudLLM("m", client=client, poll_seconds=0.01, deadline_seconds=0.05)
    prompt = Prompt(name="p", system="s", schema={"type": "object"}, max_tokens=10)
    request = Request(prompt=prompt, user="u", doc_sha256="d")
    with pytest.raises(LLMError, match="deadline"):
        llm.complete([request])
    assert batches.cancelled == ["b1"] and batches.polls >= 1


def test_the_serve_adapter_has_a_deadline() -> None:
    assert 0 < cli.UPLOAD_BATCH_DEADLINE_SECONDS <= 3600


# --- Per-user caps & rate limiter (#479) --------------------------------------------------


def _base_settings(tmp_path: Path, **overrides: Any) -> UploadSettings:
    defaults: dict[str, Any] = {
        "equipment": "TP-201",
        "store": tmp_path / "store",
        "corpus": tmp_path / "corpus",
        "recordings": tmp_path / "rec",
        "package_recordings": tmp_path / "prec",
        "model": "m",
    }
    defaults.update(overrides)
    return UploadSettings(**defaults)


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("max_open_jobs_per_user", 0),
        ("max_open_jobs_per_user", -1),
        ("max_open_jobs_per_user", True),
        ("rate_limit_requests", 0),
        ("rate_limit_requests", -2),
        ("rate_limit_requests", False),
        ("max_reserved_usd_per_user", -0.01),
        ("max_reserved_usd_per_user", float("nan")),
        ("max_reserved_usd_per_user", float("inf")),
        ("rate_limit_window_seconds", 0.0),
        ("rate_limit_window_seconds", -1.0),
        ("rate_limit_window_seconds", float("nan")),
        ("rate_limit_window_seconds", float("inf")),
    ],
)
def test_upload_settings_refuses_invalid_cap_or_rate_limit(
    tmp_path: Path, field: str, bad: Any
) -> None:
    with pytest.raises(ValueError):
        _base_settings(tmp_path, **{field: bad})


@pytest.mark.parametrize(
    "flag",
    [
        "--upload-max-open-jobs-per-user=0",
        "--upload-max-reserved-usd-per-user=-1",
        "--upload-rate-limit-requests=0",
        "--upload-rate-limit-window-seconds=0",
    ],
)
def test_serve_refuses_invalid_upload_limit_flags(
    tmp_path: Path, flag: str, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = cli.main(
        [
            "serve",
            "--issuer=https://issuer.example",
            "--database=postgresql://u:p@localhost/db",
            f"--uploads={tmp_path / 'up'}",
            f"--corpus={tmp_path / 'corpus'}",
            "--upload-equipment=TP-201",
            f"--package-recordings={tmp_path / 'prec'}",
            flag,
        ]
    )
    assert rc == 2
    assert "traceq serve:" in capsys.readouterr().err


def test_rate_limiter_sliding_window_does_not_extend_lockout_and_sweeps() -> None:
    from traceq.uploads.api import _RateLimiter

    now = [100.0]
    limiter = _RateLimiter(2, 10.0, clock=lambda: now[0], max_buckets=3)
    alice = ("alice", "https://issuer")
    bob = ("bob", "https://issuer")

    assert limiter.check(alice) is None
    now[0] = 102.0
    assert limiter.check(alice) is None
    # Rejected at t=103 -> Retry-After = ceil(100 + 10 - 103) = 7; must not extend lockout
    now[0] = 103.0
    assert limiter.check(alice) == 7
    now[0] = 109.0
    assert limiter.check(alice) == 1
    assert limiter.check(bob) is None  # other user unaffected

    # Once t=100 expires (t=110.1), alice can send again (the rejected retries were not recorded)
    now[0] = 110.1
    assert limiter.check(alice) is None

    # Capacity eviction & sweep bound the bucket map
    for i in range(5):
        now[0] += 0.1
        assert limiter.check((f"u{i}", "https://issuer")) is None
    assert len(limiter._buckets) <= 3  # pyright: ignore[reportPrivateUsage]
