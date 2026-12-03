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
        ("rate_limit_requests", 10_001),
        ("max_reserved_usd_per_user", -0.01),
        ("max_reserved_usd_per_user", float("nan")),
        ("max_reserved_usd_per_user", float("inf")),
        ("rate_limit_window_seconds", 0.0),
        ("rate_limit_window_seconds", -1.0),
        ("rate_limit_window_seconds", 86_400.1),
        ("rate_limit_window_seconds", float("nan")),
        ("rate_limit_window_seconds", float("inf")),
    ],
)
def test_upload_settings_refuses_invalid_cap_or_rate_limit(
    tmp_path: Path, field: str, bad: Any
) -> None:
    with pytest.raises(ValueError):
        _base_settings(tmp_path, **{field: bad})


def test_upload_settings_accepts_rate_limit_upper_bounds(tmp_path: Path) -> None:
    s = _base_settings(tmp_path, rate_limit_requests=10_000, rate_limit_window_seconds=86_400.0)
    assert s.rate_limit_requests == 10_000
    assert s.rate_limit_window_seconds == 86_400.0


@pytest.mark.parametrize(
    "flag",
    [
        "--upload-max-open-jobs-per-user=0",
        "--upload-max-reserved-usd-per-user=-1",
        "--upload-rate-limit-requests=0",
        "--upload-rate-limit-requests=10001",
        "--upload-rate-limit-window-seconds=0",
        "--upload-rate-limit-window-seconds=86401",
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


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("max_bytes", 250 * 1024 * 1024 + 1),
        ("max_pages", 1001),
        ("max_pdf_bytes", 250 * 1024 * 1024 + 1),
        ("max_xlsx_bytes", 50 * 1024 * 1024 + 1),
        ("max_text_pages", 1001),
        ("max_scan_pages", 501),
        ("max_run_pages", 2001),
    ],
)
def test_upload_settings_refuses_upper_bound_exceeded_with_exact_field_name(
    tmp_path: Path, field: str, bad: int
) -> None:
    with pytest.raises(ValueError, match=field):
        _base_settings(tmp_path, **{field: bad})


def test_upload_settings_allows_max_run_pages_below_max_text_pages(tmp_path: Path) -> None:
    s = _base_settings(tmp_path, max_text_pages=100, max_run_pages=50)
    assert (s.max_text_pages, s.max_run_pages) == (100, 50)


@pytest.mark.parametrize(
    "flag",
    [
        "--upload-max-mb=0",
        "--upload-max-mb=251",
        "--upload-max-pages=0",
        "--upload-max-pages=1001",
        "--upload-vault-max-pdf-mb=0",
        "--upload-vault-max-pdf-mb=251",
        "--upload-vault-max-xlsx-mb=0",
        "--upload-vault-max-xlsx-mb=51",
        "--upload-vault-max-text-pages=0",
        "--upload-vault-max-text-pages=1001",
        "--upload-vault-max-scan-pages=0",
        "--upload-vault-max-scan-pages=501",
        "--upload-vault-max-run-pages=0",
        "--upload-vault-max-run-pages=2001",
        "--upload-worker-max-memory-mb=-1",
        "--upload-worker-max-memory-mb=65537",
        "--upload-worker-max-processes=-1",
        "--upload-worker-max-processes=1025",
        "--upload-worker-max-cpu-seconds=-1",
        "--upload-worker-max-cpu-seconds=86401",
        "--upload-worker-max-file-mb=-1",
        "--upload-worker-max-file-mb=4097",
        "--upload-worker-max-open-files=-1",
        "--upload-worker-max-open-files=65537",
        "--upload-worker-max-address-space-mb=-1",
        "--upload-worker-max-address-space-mb=65537",
        "--upload-worker-threads=-1",
        "--upload-worker-threads=65",
    ],
)
def test_serve_refuses_invalid_upload_and_worker_limit_flags(
    flag: str, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = cli.main(["serve", flag])
    assert rc == 2
    assert "traceq serve:" in capsys.readouterr().err


def test_serve_wires_all_upload_and_worker_limit_flags_and_defaults(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import uvicorn

    from traceq.app import api as app_api

    captured: list[UploadSettings | None] = []

    def fake_create_app(*_a: Any, uploads: UploadSettings | None = None, **_kw: Any) -> Any:
        captured.append(uploads)
        return object()

    monkeypatch.setattr(app_api, "create_app", fake_create_app)
    monkeypatch.setattr(uvicorn, "run", lambda *_a, **_kw: None)

    base_args = [
        "serve",
        "--issuer=https://issuer.example",
        "--database=postgresql://u:p@localhost/db",
        f"--uploads={tmp_path / 'up'}",
        f"--corpus={tmp_path / 'corpus'}",
        f"--package-recordings={tmp_path / 'prec'}",
    ]
    assert cli.main(base_args) == 0
    defaults = captured[-1]
    assert defaults is not None
    assert (
        defaults.max_bytes,
        defaults.max_pages,
        defaults.max_pdf_bytes,
        defaults.max_xlsx_bytes,
        defaults.max_text_pages,
        defaults.max_scan_pages,
        defaults.max_run_pages,
    ) == (
        10 * 1024 * 1024,
        40,
        25 * 1024 * 1024,
        10 * 1024 * 1024,
        100,
        40,
        150,
    )
    assert (
        defaults.worker_limits.max_memory_mb,
        defaults.worker_limits.max_processes,
        defaults.worker_limits.max_cpu_seconds,
        defaults.worker_limits.max_file_mb,
        defaults.worker_limits.max_open_files,
        defaults.worker_limits.max_address_space_mb,
        defaults.worker_limits.threads,
    ) == (4096, 32, 1800, 256, 1024, 0, 4)

    custom_args = [
        *base_args,
        "--upload-max-mb=25",
        "--upload-max-pages=200",
        "--upload-vault-max-pdf-mb=50",
        "--upload-vault-max-xlsx-mb=20",
        "--upload-vault-max-text-pages=300",
        "--upload-vault-max-scan-pages=80",
        "--upload-vault-max-run-pages=400",
        "--upload-worker-max-memory-mb=0",
        "--upload-worker-max-processes=0",
        "--upload-worker-max-cpu-seconds=0",
        "--upload-worker-max-file-mb=0",
        "--upload-worker-max-open-files=0",
        "--upload-worker-max-address-space-mb=2048",
        "--upload-worker-threads=0",
    ]
    assert cli.main(custom_args) == 0
    custom = captured[-1]
    assert custom is not None
    assert (
        custom.max_bytes,
        custom.max_pages,
        custom.max_pdf_bytes,
        custom.max_xlsx_bytes,
        custom.max_text_pages,
        custom.max_scan_pages,
        custom.max_run_pages,
    ) == (
        25 * 1024 * 1024,
        200,
        50 * 1024 * 1024,
        20 * 1024 * 1024,
        300,
        80,
        400,
    )
    assert (
        custom.worker_limits.max_memory_mb,
        custom.worker_limits.max_processes,
        custom.worker_limits.max_cpu_seconds,
        custom.worker_limits.max_file_mb,
        custom.worker_limits.max_open_files,
        custom.worker_limits.max_address_space_mb,
        custom.worker_limits.threads,
    ) == (0, 0, 0, 0, 0, 2048, 0)
