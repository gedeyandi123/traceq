"""Worker OS resource caps tests (Slice 2, #556): Win32 Job Objects, POSIX setrlimit, and
lazy job_runner startup."""

from __future__ import annotations

import ctypes
import json
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from traceq.audit import Actor
from traceq.uploads import job_runner, worker
from traceq.uploads.checks import sha256_of
from traceq.uploads.os_limits import (
    WorkerResourceLimitExceeded,
    WorkerResourceLimits,
    apply_posix_limits,
    clamp_rlimit,
    classify_abnormal_exit,
    classify_child_exception,
)
from traceq.uploads.runner import RunFailed, SubprocessRunner, UploadSettings, _child_env
from traceq.uploads.store import Job

DATA = b"%PDF-1.7 worker os limits test"


def _settings(
    tmp_path: Path,
    *,
    deadline: float = 5.0,
    worker_limits: WorkerResourceLimits | None = None,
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
        budget_usd=0.0,
        job_deadline_seconds=deadline,
        worker_limits=worker_limits or WorkerResourceLimits(),
    )


def _job(job_id: int = 1) -> Job:
    return Job(
        id=job_id,
        at=datetime.now(UTC),
        equipment="TP-201",
        rev=0,
        sha256=sha256_of(DATA),
        size_bytes=len(DATA),
        pages=1,
        status="running",
        reserved_usd=Decimal("0"),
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
    if sys.platform == "win32":
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == 259
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def test_worker_resource_limits_defaults_bounds_and_thread_env() -> None:
    d = WorkerResourceLimits()
    assert (d.max_memory_mb, d.max_processes, d.max_cpu_seconds) == (4096, 32, 1800)
    assert (d.max_file_mb, d.max_open_files, d.max_address_space_mb, d.threads) == (
        256,
        1024,
        0,
        4,
    )
    assert d.thread_env_overrides() == {
        "OMP_NUM_THREADS": "4",
        "OPENBLAS_NUM_THREADS": "4",
        "MKL_NUM_THREADS": "4",
        "TORCH_NUM_THREADS": "4",
    }

    unbounded = WorkerResourceLimits(
        max_memory_mb=0,
        max_processes=0,
        max_cpu_seconds=0,
        max_file_mb=0,
        max_open_files=0,
        max_address_space_mb=0,
        threads=0,
    )
    assert unbounded.thread_env_overrides() == {}
    assert WorkerResourceLimits.from_dict(unbounded.to_dict()) == unbounded
    assert WorkerResourceLimits.from_dict(None) == d

    for field, bad in (
        ("max_memory_mb", -1),
        ("max_memory_mb", 65_537),
        ("max_memory_mb", True),
        ("max_processes", 1025),
        ("max_cpu_seconds", 86_401),
        ("max_file_mb", 4097),
        ("max_open_files", 65_537),
        ("max_address_space_mb", 65_537),
        ("threads", 65),
    ):
        with pytest.raises(ValueError, match=field):
            WorkerResourceLimits(**{field: bad})


def test_clamp_rlimit_handles_rlim_infinity_and_lower_hard_cap() -> None:
    # RLIM_INFINITY == -1 on Linux: desired limit applies cleanly instead of min(-1, x) == -1
    assert clamp_rlimit(1800, 1805, -1, -1, rlim_infinity=-1) == (1800, 1805)
    # Lower existing hard cap clamps both hard and soft
    assert clamp_rlimit(1800, 1805, 500, 600, rlim_infinity=-1) == (600, 600)
    assert clamp_rlimit(100, 200, 500, 600, rlim_infinity=-1) == (100, 200)
    # Desired infinity respects finite current hard cap
    assert clamp_rlimit(-1, -1, 500, 600, rlim_infinity=-1) == (600, 600)


def test_classify_abnormal_exit_never_maps_exit_137() -> None:
    limits = WorkerResourceLimits(max_memory_mb=64)
    assert classify_abnormal_exit(137, limits, platform="linux") is None
    assert classify_abnormal_exit(137, limits, platform="win32") is None
    assert classify_abnormal_exit(1816, limits, platform="win32") is not None
    assert isinstance(
        classify_abnormal_exit(
            1, limits, peak_memory_bytes=int(0.99 * 64 * 1024 * 1024), platform="win32"
        ),
        WorkerResourceLimitExceeded,
    )
    sigxcpu = getattr(signal, "SIGXCPU", 24)
    sigxfsz = getattr(signal, "SIGXFSZ", 25)
    assert isinstance(
        classify_abnormal_exit(-sigxcpu, limits, platform="linux"), WorkerResourceLimitExceeded
    )
    assert isinstance(
        classify_abnormal_exit(-sigxfsz, limits, platform="linux"), WorkerResourceLimitExceeded
    )


def test_worker_failure_message_for_resource_limit_exceeded() -> None:
    msg = worker._message(WorkerResourceLimitExceeded("oom"))
    assert msg == "reading this draft exceeded the server's worker resource limit; it was stopped"


def test_child_env_applies_thread_caps_and_allows_inherit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OMP_NUM_THREADS", "16")
    capped = _child_env(False, WorkerResourceLimits(threads=4))
    assert capped["OMP_NUM_THREADS"] == "4"
    assert capped["OPENBLAS_NUM_THREADS"] == "4"
    assert capped["MKL_NUM_THREADS"] == "4"
    assert capped["TORCH_NUM_THREADS"] == "4"

    inherited = _child_env(False, WorkerResourceLimits(threads=0))
    assert inherited["OMP_NUM_THREADS"] == "16"
    assert "TORCH_NUM_THREADS" not in inherited


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Object test")
def test_windows_job_object_struct_sizeof_144_on_x64() -> None:
    if sys.platform != "win32":
        pytest.skip("Windows Job Object test")
    from traceq.uploads.os_limits import JOBOBJECT_EXTENDED_LIMIT_INFORMATION

    if ctypes.sizeof(ctypes.c_void_p) == 8:
        assert ctypes.sizeof(JOBOBJECT_EXTENDED_LIMIT_INFORMATION) == 144


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Object test")
def test_windows_job_object_enforces_memory_limit_on_child(tmp_path: Path) -> None:
    script = (
        "import json, pathlib, sys;"
        "spec = json.loads(pathlib.Path(sys.argv[1]).read_text());"
        "bufs = [];\n"
        "for _ in range(800):\n"
        "    bufs.append(bytearray(256 * 1024))\n"
        "pathlib.Path(spec['result_path']).write_text("
        "json.dumps({'ok': True, 'run_id': 'r1', 'live_cost_usd': 0.0}))"
    )
    settings = _settings(
        tmp_path,
        deadline=15.0,
        worker_limits=WorkerResourceLimits(max_memory_mb=32, max_processes=8, max_cpu_seconds=30),
    )
    runner = SubprocessRunner(settings, tmp_path / "runs", command=[sys.executable, "-c", script])
    with pytest.raises(RunFailed) as exc_info:
        runner(_job(), _pdf(tmp_path))
    assert isinstance(exc_info.value.cause, WorkerResourceLimitExceeded)
    assert exc_info.value.batch_sent is False


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Object test")
def test_windows_job_object_kills_process_tree_on_timeout_and_close(tmp_path: Path) -> None:
    grandchild_pid_file = tmp_path / "grandchild.pid"
    started = tmp_path / "started"
    # Spawn a grandchild python process that sleeps, then parent sleeps too.
    script = (
        "import pathlib, subprocess, sys, time;"
        f"gc = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']);"
        f"pathlib.Path({str(grandchild_pid_file)!r}).write_text(str(gc.pid));"
        f"pathlib.Path({str(started)!r}).write_text('1');"
        "time.sleep(60)"
    )
    # 1. Timeout kills both parent and grandchild
    settings_to = _settings(tmp_path, deadline=0.5)
    runner_to = SubprocessRunner(
        settings_to, tmp_path / "runs", command=[sys.executable, "-c", script], grace_seconds=1.0
    )
    with pytest.raises(RunFailed) as exc_info:
        runner_to(_job(1), _pdf(tmp_path))
    assert isinstance(exc_info.value.cause, TimeoutError)
    gc_pid = int(grandchild_pid_file.read_text())
    deadline = time.monotonic() + 3.0
    while _pid_alive(gc_pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not _pid_alive(gc_pid)

    # 2. close() kills both parent and grandchild
    grandchild_pid_file.unlink()
    started.unlink()
    runner_cl = SubprocessRunner(
        _settings(tmp_path, deadline=30.0),
        tmp_path / "runs",
        command=[sys.executable, "-c", script],
        grace_seconds=1.0,
    )
    errors: list[BaseException] = []

    def go() -> None:
        try:
            runner_cl(_job(2), _pdf(tmp_path))
        except BaseException as exc:
            errors.append(exc)

    t = threading.Thread(target=go)
    t.start()
    wait_until = time.monotonic() + 5.0
    while not started.is_file() and time.monotonic() < wait_until:
        time.sleep(0.02)
    assert started.is_file()
    gc_pid_close = int(grandchild_pid_file.read_text())
    runner_cl.close()
    t.join(timeout=5.0)
    assert len(errors) == 1 and isinstance(errors[0], RunFailed)
    deadline = time.monotonic() + 3.0
    while _pid_alive(gc_pid_close) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not _pid_alive(gc_pid_close)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Object test")
def test_windows_job_object_fast_exit_and_normal_exit_succeed(tmp_path: Path) -> None:
    fast_script = (
        "import json, pathlib, sys;"
        "spec = json.loads(pathlib.Path(sys.argv[1]).read_text());"
        "pathlib.Path(spec['result_path']).write_text("
        "json.dumps({'ok': True, 'run_id': 'fast-run', 'live_cost_usd': 0.0}))"
    )
    runner = SubprocessRunner(
        _settings(tmp_path, deadline=5.0),
        tmp_path / "runs",
        command=[sys.executable, "-c", fast_script],
    )
    assert runner(_job(10), _pdf(tmp_path)).run_id == "fast-run"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Object test")
def test_windows_job_object_assignment_failure_on_live_process_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from traceq.uploads import runner as runner_mod

    class _FailingJob:
        def assign(self, _proc: subprocess.Popen[Any]) -> bool:
            raise OSError("simulated assign failure")

        def peak_memory_bytes(self) -> int | None:
            return None

        def terminate(self, _exit_code: int = 1) -> bool:
            return True

        def close(self) -> None:
            return None

    monkeypatch.setattr(runner_mod, "create_job_object", lambda _limits: _FailingJob())
    runner = SubprocessRunner(
        _settings(tmp_path, deadline=5.0),
        tmp_path / "runs",
        command=[sys.executable, "-c", "import time; time.sleep(10)"],
    )
    with pytest.raises(RunFailed) as exc_info:
        runner(_job(11), _pdf(tmp_path))
    assert isinstance(exc_info.value.cause, OSError)
    assert exc_info.value.batch_sent is False


def test_job_runner_lazy_imports_avoid_heavy_deps_before_apply_posix_limits() -> None:
    code = (
        "import json, sys;"
        "import traceq.uploads.job_runner as jr;"
        "heavy = [m for m in ('torch', 'docling', 'openpyxl', 'sqlalchemy', 'fastapi') "
        "if m in sys.modules];"
        "print(json.dumps({'heavy': heavy, 'has_apply': callable(jr.apply_posix_limits)}))"
    )
    res = subprocess.run(
        [sys.executable, "-c", code],
        check=True,
        capture_output=True,
        text=True,
    )
    payload = json.loads(res.stdout)
    assert payload == {"heavy": [], "has_apply": True}


def test_uploads_package_lazy_exports_preserve_public_api() -> None:
    import traceq.uploads as uploads_pkg

    for name in uploads_pkg.__all__:
        assert hasattr(uploads_pkg, name)


def test_job_runner_apply_limits_default_false_and_maps_resource_exceptions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path)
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
        "os_limits": WorkerResourceLimits(max_cpu_seconds=120).to_dict(),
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

    applied: list[WorkerResourceLimits] = []
    seen_kwargs: dict[str, Any] = {}
    monkeypatch.setattr(job_runner, "apply_posix_limits", lambda lim: applied.append(lim))

    def fake_run(*_a: Any, **kw: Any) -> Any:
        seen_kwargs.update(kw)
        return SimpleNamespace(metadata={"run_id": "run-ok", "live_cost_usd": 0.0})

    monkeypatch.setattr(job_runner, "run", fake_run)

    assert job_runner.main([str(spec_path)]) == 0
    assert applied == []
    assert seen_kwargs["xlsx_max_uncompressed_bytes"] == 50 * 1024 * 1024

    spec["settings"]["max_xlsx_bytes"] = 30 * 1024 * 1024
    spec["xlsx_max_uncompressed_bytes"] = 150 * 1024 * 1024
    spec_path.write_text(json.dumps(spec), encoding="utf-8")

    assert job_runner.main([str(spec_path)], apply_limits=True) == 0
    assert len(applied) == 1 and applied[0].max_cpu_seconds == 120
    assert seen_kwargs["xlsx_max_uncompressed_bytes"] == 150 * 1024 * 1024

    # MemoryError & OSError(EFBIG/ENOMEM/EMFILE) -> WorkerResourceLimitExceeded (stderr safe)
    import errno

    for exc_factory in (
        lambda: MemoryError("oom"),
        lambda: OSError(errno.EFBIG, "File too large"),
        lambda: OSError(errno.ENOMEM, "Cannot allocate memory"),
        lambda: OSError(errno.EMFILE, "Too many open files"),
    ):

        def _boom(*_a: Any, _f: Any = exc_factory, **_kw: Any) -> Any:
            raise _f()

        monkeypatch.setattr(job_runner, "run", _boom)
        monkeypatch.setattr(
            job_runner.traceback,
            "print_exc",
            lambda **_kw: (_ for _ in ()).throw(OSError(errno.EFBIG, "stderr write failed")),
        )
        assert job_runner.main([str(spec_path)]) == 1
        res = json.loads(result_path.read_text(encoding="utf-8"))
        assert res["ok"] is False
        assert res["error_type"] == "WorkerResourceLimitExceeded"
        assert classify_child_exception(exc_factory()) is not None


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX setrlimit test")
def test_posix_setrlimit_fsize_and_cpu_and_hard_clamp(tmp_path: Path) -> None:
    if sys.platform == "win32":
        pytest.skip("POSIX setrlimit test")
    import resource

    # 1. RLIMIT_FSIZE triggered -> WorkerResourceLimitExceeded
    fsize_script = (
        "import json, pathlib, signal, sys;"
        "from traceq.uploads.os_limits import WorkerResourceLimits, apply_posix_limits;"
        "signal.signal(signal.SIGXFSZ, signal.SIG_DFL);"
        "spec = json.loads(pathlib.Path(sys.argv[1]).read_text());"
        "apply_posix_limits(WorkerResourceLimits("
        "max_file_mb=1, max_cpu_seconds=30, max_open_files=0, max_address_space_mb=0));"
        "f = (pathlib.Path(spec['package_dir']) / 'big.bin').open('wb');"
        "f.write(b'x' * (4 * 1024 * 1024));"
        "f.flush()"
    )
    runner_fs = SubprocessRunner(
        _settings(
            tmp_path,
            deadline=10.0,
            worker_limits=WorkerResourceLimits(max_file_mb=1, max_cpu_seconds=30),
        ),
        tmp_path / "runs",
        command=[sys.executable, "-c", fsize_script],
    )
    with pytest.raises(RunFailed) as exc_fs:
        runner_fs(_job(20), _pdf(tmp_path))
    assert isinstance(exc_fs.value.cause, WorkerResourceLimitExceeded)

    # 2. RLIMIT_CPU triggered -> WorkerResourceLimitExceeded
    cpu_script = (
        "from traceq.uploads.os_limits import WorkerResourceLimits, apply_posix_limits;"
        "apply_posix_limits(WorkerResourceLimits("
        "max_cpu_seconds=1, max_file_mb=0, max_open_files=0, max_address_space_mb=0));"
        "\nwhile True:\n"
        "    pass\n"
    )
    runner_cpu = SubprocessRunner(
        _settings(
            tmp_path,
            deadline=15.0,
            worker_limits=WorkerResourceLimits(max_cpu_seconds=1),
        ),
        tmp_path / "runs",
        command=[sys.executable, "-c", cpu_script],
    )
    with pytest.raises(RunFailed) as exc_cpu:
        runner_cpu(_job(21), _pdf(tmp_path))
    assert isinstance(exc_cpu.value.cause, WorkerResourceLimitExceeded)

    # 3. Clamping when hard limit is already lower than requested
    clamp_script = (
        "import resource;"
        "from traceq.uploads.os_limits import WorkerResourceLimits, apply_posix_limits;"
        "resource.setrlimit(resource.RLIMIT_CPU, (10, 10));"
        "apply_posix_limits(WorkerResourceLimits("
        "max_cpu_seconds=1800, max_file_mb=0, max_open_files=0, max_address_space_mb=0));"
        "assert resource.getrlimit(resource.RLIMIT_CPU) == (10, 10)"
    )
    subprocess.run([sys.executable, "-c", clamp_script], check=True)
    assert resource.RLIM_INFINITY == -1 or resource.RLIM_INFINITY > 0
    # Ensure apply_posix_limits is callable cleanly with 0s
    apply_posix_limits(
        WorkerResourceLimits(
            max_memory_mb=0,
            max_processes=0,
            max_cpu_seconds=0,
            max_file_mb=0,
            max_open_files=0,
            max_address_space_mb=0,
            threads=0,
        )
    )


def test_classify_child_exception_maps_windows_quota_error_1816() -> None:
    class QuotaOSError(OSError):
        winerror = 1816

    mapped = classify_child_exception(QuotaOSError(22, "ActiveProcessLimit reached"))
    assert mapped is not None
    assert mapped[0] == "WorkerResourceLimitExceeded"
    assert "1816" in mapped[1] or "quota" in mapped[1].lower() or "ActiveProcessLimit" in mapped[1]


def test_job_runner_maps_import_time_memory_error_after_apply_limits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import builtins

    settings = _settings(tmp_path)
    job_dir = settings.store / "packages" / "99"
    job_dir.mkdir(parents=True)
    spec_path = job_dir / "spec.json"
    meter_path = job_dir / "meter.json"
    result_path = job_dir / "result.json"
    spec = {
        "job": {
            "id": 99,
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
        "os_limits": WorkerResourceLimits(max_cpu_seconds=120).to_dict(),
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

    monkeypatch.setattr(job_runner, "apply_posix_limits", lambda _lim: None)
    real_import = builtins.__import__

    def failing_import(
        name: str,
        globals: Any = None,
        locals: Any = None,
        fromlist: Any = (),
        level: int = 0,
    ) -> Any:
        if name == "traceq.runs.run":
            raise MemoryError("RLIMIT_AS exhausted during import")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", failing_import)
    assert job_runner.main([str(spec_path)], apply_limits=True) == 1
    res = json.loads(result_path.read_text(encoding="utf-8"))
    assert res == {
        "ok": False,
        "error_type": "WorkerResourceLimitExceeded",
        "error_message": "MemoryError: RLIMIT_AS exhausted during import",
        "batch_sent": False,
        "cost_usd": 0.0,
    }
