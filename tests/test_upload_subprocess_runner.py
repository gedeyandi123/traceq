"""Subprocess isolation for upload jobs (#482): real child processes, no database."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from traceq.ai import BudgetExceeded, LLMError, MissingRecording
from traceq.audit import Actor
from traceq.documents import OcrUnavailable
from traceq.uploads import job_runner, subprocess_runner
from traceq.uploads.checks import sha256_of
from traceq.uploads.runner import RunFailed, SubprocessRunner, UploadSettings
from traceq.uploads.store import Job

DATA = b"%PDF-1.7 subprocess test"


def _settings(
    tmp_path: Path, *, deadline: float = 2.0, budget: float = 0.5, live: Any = None
) -> UploadSettings:
    corpus = tmp_path / "corpus"
    corpus.mkdir(exist_ok=True)
    (corpus / "manifest.json").write_text(json.dumps({"version": "1"}), encoding="utf-8")
    return UploadSettings(
        equipment="TP-201",
        store=tmp_path / "uploads",
        corpus=corpus,
        recordings=tmp_path / "recordings",
        package_recordings=tmp_path / "package-recordings",
        model="claude-haiku-5-5",
        budget_usd=budget,
        live=live,
        job_deadline_seconds=deadline,
    )


def _job(job_id: int = 1, reserved: str = "0.5") -> Job:
    return Job(
        id=job_id,
        at=datetime.now(UTC),
        equipment="TP-201",
        rev=0,
        sha256=sha256_of(DATA),
        size_bytes=len(DATA),
        pages=1,
        status="running",
        reserved_usd=Decimal(reserved),
        cost_usd=None,
        run_id=None,
        message=None,
        started_at=datetime.now(UTC),
        finished_at=None,
        actor=Actor(subject="s", issuer="i", name="Ayu"),
        elapsed_seconds=0.0,
    )


def _pdf(tmp_path: Path) -> Path:
    p = tmp_path / "draft.pdf"
    p.write_bytes(DATA)
    return p


def _pid_alive(pid: int) -> bool:
    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _py_cmd(code: str) -> list[str]:
    return [sys.executable, "-c", code]


def test_hanging_subprocess_is_killed_and_charges_nothing_before_batch(tmp_path: Path) -> None:
    pid_file = tmp_path / "child.pid"
    script = (
        "import json, os, pathlib, sys, time;"
        "spec = json.loads(pathlib.Path(sys.argv[1]).read_text());"
        f"pathlib.Path({str(pid_file)!r}).write_text(str(os.getpid()));"
        "time.sleep(60)"
    )
    settings = _settings(tmp_path, deadline=0.4)
    runner = SubprocessRunner(
        settings, tmp_path / "runs", command=_py_cmd(script), grace_seconds=1.0
    )
    with pytest.raises(RunFailed) as exc_info:
        runner(_job(), _pdf(tmp_path))
    assert isinstance(exc_info.value.cause, TimeoutError)
    assert exc_info.value.batch_sent is False
    assert exc_info.value.cost_usd == 0.0
    assert runner.wait_idle(0.0) is True
    pid = int(pid_file.read_text())
    assert not _pid_alive(pid)


def test_hanging_subprocess_after_batch_sent_charges_reservation(tmp_path: Path) -> None:
    script = (
        "import json, pathlib, sys, time;"
        "spec = json.loads(pathlib.Path(sys.argv[1]).read_text());"
        "pathlib.Path(spec['meter_path']).write_text("
        "json.dumps({'batch_sent': True, 'cost_usd': 0.0}));"
        "time.sleep(60)"
    )
    settings = _settings(tmp_path, deadline=0.4)
    runner = SubprocessRunner(
        settings, tmp_path / "runs", command=_py_cmd(script), grace_seconds=1.0
    )
    with pytest.raises(RunFailed) as exc_info:
        runner(_job(), _pdf(tmp_path))
    assert isinstance(exc_info.value.cause, TimeoutError)
    assert exc_info.value.batch_sent is True


def test_subprocess_crash_without_result_uses_meter_and_failsafe(tmp_path: Path) -> None:
    # Corrupt meter.json -> fail-safe batch_sent=True
    script = (
        "import json, pathlib, sys;"
        "spec = json.loads(pathlib.Path(sys.argv[1]).read_text());"
        "pathlib.Path(spec['meter_path']).write_text('{broken');"
        "sys.exit(137)"
    )
    settings = _settings(tmp_path, deadline=5.0)
    runner = SubprocessRunner(settings, tmp_path / "runs", command=_py_cmd(script))
    with pytest.raises(RunFailed) as exc_info:
        runner(_job(), _pdf(tmp_path))
    assert isinstance(exc_info.value.cause, RuntimeError)
    assert exc_info.value.batch_sent is True


@pytest.mark.parametrize(
    ("error_type", "expected_cls"),
    [
        ("MissingRecording", MissingRecording),
        ("BudgetExceeded", BudgetExceeded),
        ("OcrUnavailable", OcrUnavailable),
        ("LLMError", LLMError),
        ("ValueError", ValueError),
        ("FileNotFoundError", FileNotFoundError),
        ("TimeoutError", TimeoutError),
        ("CustomUnknownError", RuntimeError),
    ],
)
def test_subprocess_error_whitelist_reconstruction(
    tmp_path: Path, error_type: str, expected_cls: type[Exception]
) -> None:
    script = (
        "import json, pathlib, sys;"
        "spec = json.loads(pathlib.Path(sys.argv[1]).read_text());"
        "pathlib.Path(spec['result_path']).write_text(json.dumps({"
        f"'ok': False, 'error_type': {error_type!r}, 'error_message': 'detail',"
        "'batch_sent': False, 'cost_usd': 0.01}));"
        "sys.exit(1)"
    )
    runner = SubprocessRunner(
        _settings(tmp_path, deadline=5.0), tmp_path / "runs", command=_py_cmd(script)
    )
    with pytest.raises(RunFailed) as exc_info:
        runner(_job(), _pdf(tmp_path))
    assert type(exc_info.value.cause) is expected_cls
    assert exc_info.value.batch_sent is False
    assert exc_info.value.cost_usd == 0.01


def test_subprocess_env_allowlist_strips_server_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TRACEQ_DATABASE_URL", "postgresql://secret/db")
    monkeypatch.setenv("TRACEQ_PABRIK_API_KEY", "pabrik-secret")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "anthropic-secret")
    env_dump = tmp_path / "env.json"
    script = (
        "import json, os, pathlib, sys;"
        "spec = json.loads(pathlib.Path(sys.argv[1]).read_text());"
        f"pathlib.Path({str(env_dump)!r}).write_text(json.dumps(dict(os.environ)));"
        "pathlib.Path(spec['result_path']).write_text("
        "json.dumps({'ok': True, 'run_id': 'r1', 'live_cost_usd': 0.0}))"
    )
    # Replay-only (live=None, budget=0): ANTHROPIC_API_KEY must NOT be passed
    replay_runner = SubprocessRunner(
        _settings(tmp_path, deadline=5.0, budget=0.0, live=None),
        tmp_path / "runs",
        command=_py_cmd(script),
    )
    assert replay_runner(_job(1, "0"), _pdf(tmp_path)).run_id == "r1"
    seen_replay = json.loads(env_dump.read_text())
    assert "TRACEQ_DATABASE_URL" not in seen_replay
    assert "TRACEQ_PABRIK_API_KEY" not in seen_replay
    assert "ANTHROPIC_API_KEY" not in seen_replay

    # Live enabled: ANTHROPIC_API_KEY IS passed, DB/Pabrik secrets still stripped
    live_runner = SubprocessRunner(
        _settings(tmp_path, deadline=5.0, budget=1.0, live=lambda: None),
        tmp_path / "runs",
        command=_py_cmd(script),
    )
    assert live_runner(_job(2, "0.5"), _pdf(tmp_path)).run_id == "r1"
    seen_live = json.loads(env_dump.read_text())
    assert "TRACEQ_DATABASE_URL" not in seen_live
    assert "TRACEQ_PABRIK_API_KEY" not in seen_live
    assert seen_live.get("ANTHROPIC_API_KEY") == "anthropic-secret"


def test_close_terminates_active_subprocess_and_blocks_new_spawns(tmp_path: Path) -> None:
    started = tmp_path / "started"
    pid_file = tmp_path / "child.pid"
    script = (
        "import os, pathlib, time;"
        f"pathlib.Path({str(pid_file)!r}).write_text(str(os.getpid()));"
        f"pathlib.Path({str(started)!r}).write_text('1');"
        "time.sleep(60)"
    )
    runner = SubprocessRunner(
        _settings(tmp_path, deadline=30.0),
        tmp_path / "runs",
        command=_py_cmd(script),
        grace_seconds=1.0,
    )
    errors: list[BaseException] = []

    def go() -> None:
        try:
            runner(_job(), _pdf(tmp_path))
        except BaseException as e:
            errors.append(e)

    t = threading.Thread(target=go)
    t.start()
    deadline = time.monotonic() + 5.0
    while not started.is_file() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert started.is_file()
    runner.close()
    t.join(timeout=5.0)
    assert not t.is_alive()
    assert len(errors) == 1 and isinstance(errors[0], RunFailed)
    assert not _pid_alive(int(pid_file.read_text()))

    with pytest.raises(RunFailed, match="shutting down"):
        runner(_job(2), _pdf(tmp_path))


def test_job_runner_main_writes_result_on_success_and_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path, deadline=5.0)
    job_dir = settings.store / "packages" / "1"
    job_dir.mkdir(parents=True)
    spec_path = job_dir / "spec.json"
    meter_path = job_dir / "meter.json"
    result_path = job_dir / "result.json"
    spec = {
        "job": {
            "id": 1,
            "rev": 0,
            "sha256": sha256_of(DATA),
            "size_bytes": len(DATA),
            "pages": 1,
            "reserved_usd": 0.0,
        },
        "pdf": str(_pdf(tmp_path)),
        "runs": str(tmp_path / "runs"),
        "package_dir": str(job_dir),
        "meter_path": str(meter_path),
        "result_path": str(result_path),
        "live_enabled": False,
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
        },
    }
    spec_path.write_text(json.dumps(spec), encoding="utf-8")

    monkeypatch.setattr(
        job_runner,
        "run",
        lambda *_a, **_kw: SimpleNamespace(metadata={"run_id": "run-42", "live_cost_usd": 0.0}),
    )
    assert job_runner.main([str(spec_path)]) == 0
    assert json.loads(result_path.read_text()) == {
        "ok": True,
        "run_id": "run-42",
        "live_cost_usd": 0.0,
    }

    def boom(*_a: Any, **_kw: Any) -> Any:
        raise MissingRecording("missing p1")

    monkeypatch.setattr(job_runner, "run", boom)
    assert job_runner.main([str(spec_path)]) == 1
    res = json.loads(result_path.read_text())
    assert res["ok"] is False
    assert res["error_type"] == "MissingRecording"
    assert res["batch_sent"] is False
    assert isinstance(subprocess_runner(settings, tmp_path / "runs"), SubprocessRunner)


def test_subprocess_runner_cleans_up_package_dir_on_success_and_failure(tmp_path: Path) -> None:
    ok_script = (
        "import json, pathlib, sys;"
        "spec = json.loads(pathlib.Path(sys.argv[1]).read_text());"
        "pathlib.Path(spec['result_path']).write_text("
        "json.dumps({'ok': True, 'run_id': 'run-1', 'live_cost_usd': 0.0}))"
    )
    settings = _settings(tmp_path, deadline=5.0)
    runner_ok = SubprocessRunner(settings, tmp_path / "runs", command=_py_cmd(ok_script))
    res = runner_ok(_job(11), _pdf(tmp_path))
    assert res.run_id == "run-1"
    assert not (settings.store / "packages" / "11").exists()

    fail_script = "import sys; sys.exit(2)"
    runner_fail = SubprocessRunner(settings, tmp_path / "runs", command=_py_cmd(fail_script))
    with pytest.raises(RunFailed):
        runner_fail(_job(12), _pdf(tmp_path))
    assert not (settings.store / "packages" / "12").exists()


def test_package_runner_cleans_up_package_dir_on_success_and_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from traceq.uploads import runner as runner_mod

    settings = _settings(tmp_path, deadline=5.0)
    pkg_runner = runner_mod.package_runner(settings, tmp_path / "runs")

    def fake_write_package(_s: Any, _j: Any, _pdf: Path, target: Path) -> Path:
        target.mkdir(parents=True, exist_ok=True)
        (target / "manifest.json").write_text("{}", encoding="utf-8")
        return target

    monkeypatch.setattr(runner_mod, "write_package", fake_write_package)
    monkeypatch.setattr(
        runner_mod,
        "run",
        lambda *_a, **_kw: SimpleNamespace(metadata={"run_id": "run-99", "live_cost_usd": 0.0}),
    )
    res = pkg_runner(_job(21), _pdf(tmp_path))
    assert res.run_id == "run-99"
    assert not (settings.store / "packages" / "21").exists()

    def boom(*_a: Any, **_kw: Any) -> Any:
        raise MissingRecording("missing p1")

    monkeypatch.setattr(runner_mod, "run", boom)
    with pytest.raises(RunFailed):
        pkg_runner(_job(22), _pdf(tmp_path))
    assert not (settings.store / "packages" / "22").exists()
