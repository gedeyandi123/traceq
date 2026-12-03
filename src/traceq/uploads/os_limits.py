"""OS-level resource caps for isolated upload worker subprocesses (Slice 2, #556).

Pure Python stdlib / ``ctypes`` implementation with zero third-party or heavy ``traceq`` imports
so ``python -m traceq.uploads.job_runner`` can apply POSIX ``setrlimit`` caps before loading
Docling, PyTorch, or openpyxl.

Platform-specific branches use ``sys.platform == "win32"`` / ``sys.platform != "win32"`` so
``pyright --strict`` passes on both Windows and Linux CI with zero suppressions.
"""

from __future__ import annotations

import errno
import signal
import subprocess
import sys
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

DEFAULT_WORKER_MAX_MEMORY_MB = 4096
MAX_WORKER_MAX_MEMORY_MB = 65_536

DEFAULT_WORKER_MAX_PROCESSES = 32
MAX_WORKER_MAX_PROCESSES = 1024

DEFAULT_WORKER_MAX_CPU_SECONDS = 1800
MAX_WORKER_MAX_CPU_SECONDS = 86_400

DEFAULT_WORKER_MAX_FILE_MB = 256
MAX_WORKER_MAX_FILE_MB = 4096

DEFAULT_WORKER_MAX_OPEN_FILES = 1024
MAX_WORKER_MAX_OPEN_FILES = 65_536

DEFAULT_WORKER_MAX_ADDRESS_SPACE_MB = 0
MAX_WORKER_MAX_ADDRESS_SPACE_MB = 65_536

DEFAULT_WORKER_THREADS = 4
MAX_WORKER_THREADS = 64

_MB = 1024 * 1024
_JOB_TIME_TICKS_PER_SECOND = 10_000_000  # 100-ns FILETIME ticks
_DARWIN_NOFILE_FALLBACK = 10_240
_POSIX_CPU_GRACE_SECONDS = 5
_WINDOWS_ERROR_NOT_ENOUGH_QUOTA = 1816


class WorkerResourceLimitExceeded(RuntimeError):
    """Raised when an upload worker subprocess hits an OS-enforced memory, CPU, file, or
    descriptor resource cap."""


_LIMIT_BOUNDS: tuple[tuple[str, int], ...] = (
    ("max_memory_mb", MAX_WORKER_MAX_MEMORY_MB),
    ("max_processes", MAX_WORKER_MAX_PROCESSES),
    ("max_cpu_seconds", MAX_WORKER_MAX_CPU_SECONDS),
    ("max_file_mb", MAX_WORKER_MAX_FILE_MB),
    ("max_open_files", MAX_WORKER_MAX_OPEN_FILES),
    ("max_address_space_mb", MAX_WORKER_MAX_ADDRESS_SPACE_MB),
    ("threads", MAX_WORKER_THREADS),
)


@dataclass(frozen=True)
class WorkerResourceLimits:
    """OS-level resource limits applied to each upload worker subprocess (``0`` disables a cap)."""

    max_memory_mb: int = DEFAULT_WORKER_MAX_MEMORY_MB
    max_processes: int = DEFAULT_WORKER_MAX_PROCESSES
    max_cpu_seconds: int = DEFAULT_WORKER_MAX_CPU_SECONDS
    max_file_mb: int = DEFAULT_WORKER_MAX_FILE_MB
    max_open_files: int = DEFAULT_WORKER_MAX_OPEN_FILES
    max_address_space_mb: int = DEFAULT_WORKER_MAX_ADDRESS_SPACE_MB
    threads: int = DEFAULT_WORKER_THREADS

    def __post_init__(self) -> None:
        for name, upper in _LIMIT_BOUNDS:
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0 or value > upper:
                raise ValueError(f"{name} must be a whole number from 0 to {upper}, not {value!r}")

    def to_dict(self) -> dict[str, int]:
        return {
            "max_memory_mb": self.max_memory_mb,
            "max_processes": self.max_processes,
            "max_cpu_seconds": self.max_cpu_seconds,
            "max_file_mb": self.max_file_mb,
            "max_open_files": self.max_open_files,
            "max_address_space_mb": self.max_address_space_mb,
            "threads": self.threads,
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any] | None) -> WorkerResourceLimits:
        if raw is None:
            return cls()
        defaults = cls().to_dict()
        kwargs: dict[str, Any] = {}
        for name, default in defaults.items():
            val = raw.get(name, default)
            kwargs[name] = val
        return cls(**kwargs)

    def thread_env_overrides(self) -> dict[str, str]:
        """Thread-count env vars for BLAS/OpenMP/PyTorch (empty when ``threads == 0``)."""
        if self.threads <= 0:
            return {}
        val = str(self.threads)
        return {
            "OMP_NUM_THREADS": val,
            "OPENBLAS_NUM_THREADS": val,
            "MKL_NUM_THREADS": val,
            "TORCH_NUM_THREADS": val,
        }


def clamp_rlimit(
    desired_soft: int,
    desired_hard: int,
    current_soft: int,
    current_hard: int,
    *,
    rlim_infinity: int = -1,
) -> tuple[int, int]:
    """Clamps ``(desired_soft, desired_hard)`` so it never raises a finite ``current_hard`` and
    never produces ``soft > hard``. Handles ``RLIM_INFINITY == -1`` safely."""
    if current_soft == rlim_infinity or current_soft < 0:
        pass  # unused, kept explicit for readability
    hard_is_inf = current_hard == rlim_infinity or current_hard < 0

    if desired_hard == rlim_infinity or desired_hard < 0:
        new_hard = current_hard if not hard_is_inf else desired_hard
    elif hard_is_inf:
        new_hard = desired_hard
    else:
        new_hard = min(desired_hard, current_hard)

    new_hard_is_inf = new_hard == rlim_infinity or new_hard < 0
    if desired_soft == rlim_infinity or desired_soft < 0:
        new_soft = new_hard
    elif new_hard_is_inf:
        new_soft = desired_soft
    else:
        new_soft = min(desired_soft, new_hard)

    return new_soft, new_hard


def classify_child_exception(exc: BaseException) -> tuple[str, str] | None:
    """Maps child resource-exhaustion exceptions to ``WorkerResourceLimitExceeded`` metadata."""
    if isinstance(exc, WorkerResourceLimitExceeded):
        return ("WorkerResourceLimitExceeded", str(exc))
    if isinstance(exc, MemoryError):
        detail = str(exc).strip()
        msg = f"MemoryError: {detail}" if detail else "MemoryError: worker ran out of memory"
        return ("WorkerResourceLimitExceeded", msg)
    if isinstance(exc, OSError) and (
        exc.errno in (errno.EFBIG, errno.ENOMEM, errno.EMFILE)
        or getattr(exc, "winerror", None) == _WINDOWS_ERROR_NOT_ENOUGH_QUOTA
    ):
        return ("WorkerResourceLimitExceeded", f"OSError({exc.errno}): {exc}")
    return None


def classify_abnormal_exit(
    returncode: int | None,
    limits: WorkerResourceLimits,
    *,
    peak_memory_bytes: int | None = None,
    platform: str | None = None,
) -> WorkerResourceLimitExceeded | None:
    """Classifies an abnormal child exit without ``result.json`` when caused by OS resource caps.

    Never maps positive exit code ``137`` (reserved by crash/missing-result tests).
    """
    if returncode is None or returncode == 0 or returncode == 137:
        return None
    plat = sys.platform if platform is None else platform
    if plat == "win32":
        if returncode == _WINDOWS_ERROR_NOT_ENOUGH_QUOTA:
            return WorkerResourceLimitExceeded("Windows Job Object quota exceeded (exit code 1816)")
        if limits.max_memory_mb > 0 and peak_memory_bytes is not None:
            threshold = int(0.98 * limits.max_memory_mb * _MB)
            if peak_memory_bytes >= threshold:
                return WorkerResourceLimitExceeded(
                    f"Windows Job Object memory limit reached "
                    f"(peak {peak_memory_bytes} bytes, cap {limits.max_memory_mb} MB)"
                )
        return None

    if returncode < 0:
        sig = -returncode
        sigxcpu = getattr(signal, "SIGXCPU", 24)
        sigxfsz = getattr(signal, "SIGXFSZ", 25)
        if sig == sigxcpu:
            return WorkerResourceLimitExceeded(
                f"POSIX CPU time limit exceeded (signal SIGXCPU={sig})"
            )
        if sig == sigxfsz:
            return WorkerResourceLimitExceeded(
                f"POSIX file size limit exceeded (signal SIGXFSZ={sig})"
            )
    return None


class JobHandle(Protocol):
    """Platform-neutral handle for a child OS resource container."""

    def assign(self, proc: subprocess.Popen[Any]) -> bool: ...

    def peak_memory_bytes(self) -> int | None: ...

    def terminate(self, exit_code: int = 1) -> bool: ...

    def close(self) -> None: ...


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _JOB_OBJECT_LIMIT_WORKINGSET = 0x00000001
    _JOB_OBJECT_LIMIT_PROCESS_TIME = 0x00000002
    _JOB_OBJECT_LIMIT_JOB_TIME = 0x00000004
    _JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008
    _JOB_OBJECT_LIMIT_JOB_MEMORY = 0x00000200
    _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000

    _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS = 9
    _PROCESS_TERMINATE = 0x0001
    _PROCESS_SET_QUOTA = 0x0100

    class IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_uint64),
            ("WriteOperationCount", ctypes.c_uint64),
            ("OtherOperationCount", ctypes.c_uint64),
            ("ReadTransferCount", ctypes.c_uint64),
            ("WriteTransferCount", ctypes.c_uint64),
            ("OtherTransferCount", ctypes.c_uint64),
        ]

    class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", ctypes.c_uint32),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", ctypes.c_uint32),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", ctypes.c_uint32),
            ("SchedulingClass", ctypes.c_uint32),
        ]

    class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    def _load_kernel32() -> ctypes.WinDLL:
        dll = ctypes.WinDLL("kernel32", use_last_error=True)
        dll.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
        dll.CreateJobObjectW.restype = wintypes.HANDLE
        dll.SetInformationJobObject.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            wintypes.LPVOID,
            wintypes.DWORD,
        ]
        dll.SetInformationJobObject.restype = wintypes.BOOL
        dll.QueryInformationJobObject.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            wintypes.LPVOID,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        dll.QueryInformationJobObject.restype = wintypes.BOOL
        dll.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        dll.OpenProcess.restype = wintypes.HANDLE
        dll.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        dll.AssignProcessToJobObject.restype = wintypes.BOOL
        dll.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        dll.TerminateJobObject.restype = wintypes.BOOL
        dll.CloseHandle.argtypes = [wintypes.HANDLE]
        dll.CloseHandle.restype = wintypes.BOOL
        return dll

    _KERNEL32 = _load_kernel32()

    def _win_error(prefix: str) -> OSError:
        err = ctypes.get_last_error()
        return ctypes.WinError(err) if err else OSError(prefix)

    class WindowsJobObject:
        """Win32 Job Object enclosing one upload worker subprocess tree."""

        def __init__(self, limits: WorkerResourceLimits) -> None:
            self._lock = threading.Lock()
            handle: int = int(_KERNEL32.CreateJobObjectW(None, None) or 0)
            if not handle:
                raise _win_error("CreateJobObjectW failed")
            self._handle: int | None = handle
            try:
                info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
                flags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                if limits.max_memory_mb > 0:
                    flags |= _JOB_OBJECT_LIMIT_JOB_MEMORY
                    info.JobMemoryLimit = limits.max_memory_mb * _MB
                if limits.max_processes > 0:
                    flags |= _JOB_OBJECT_LIMIT_ACTIVE_PROCESS
                    info.BasicLimitInformation.ActiveProcessLimit = limits.max_processes
                if limits.max_cpu_seconds > 0:
                    flags |= _JOB_OBJECT_LIMIT_JOB_TIME
                    info.BasicLimitInformation.PerJobUserTimeLimit = (
                        limits.max_cpu_seconds * _JOB_TIME_TICKS_PER_SECOND
                    )
                info.BasicLimitInformation.LimitFlags = flags
                ok = bool(
                    _KERNEL32.SetInformationJobObject(
                        wintypes.HANDLE(handle),
                        _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS,
                        ctypes.byref(info),
                        ctypes.sizeof(info),
                    )
                )
                if not ok:
                    raise _win_error("SetInformationJobObject failed")
            except BaseException:
                self.close()
                raise

        def assign(self, proc: subprocess.Popen[Any]) -> bool:
            """Assigns ``proc`` via ``OpenProcess`` (never ``proc._handle``). Returns ``False`` on
            fast-exit, or raises ``OSError`` (fail-closed) if assigning a live process fails."""
            if proc.poll() is not None:
                return False
            proc_handle: int = int(
                _KERNEL32.OpenProcess(
                    _PROCESS_SET_QUOTA | _PROCESS_TERMINATE,
                    False,
                    proc.pid,
                )
                or 0
            )
            if not proc_handle:
                err = ctypes.get_last_error()
                if proc.poll() is not None:
                    return False
                raise ctypes.WinError(err) if err else OSError("OpenProcess failed")
            try:
                with self._lock:
                    job_handle = self._handle
                    if job_handle is None:
                        raise OSError("Job Object is already closed")
                    ok = bool(
                        _KERNEL32.AssignProcessToJobObject(
                            wintypes.HANDLE(job_handle),
                            wintypes.HANDLE(proc_handle),
                        )
                    )
                if not ok:
                    err = ctypes.get_last_error()
                    if proc.poll() is not None:
                        return False
                    raise (
                        ctypes.WinError(err) if err else OSError("AssignProcessToJobObject failed")
                    )
                return True
            finally:
                _KERNEL32.CloseHandle(wintypes.HANDLE(proc_handle))

        def peak_memory_bytes(self) -> int | None:
            with self._lock:
                job_handle = self._handle
                if job_handle is None:
                    return None
                info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
                returned = wintypes.DWORD(0)
                ok = bool(
                    _KERNEL32.QueryInformationJobObject(
                        wintypes.HANDLE(job_handle),
                        _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS,
                        ctypes.byref(info),
                        ctypes.sizeof(info),
                        ctypes.byref(returned),
                    )
                )
            if not ok:
                return None
            return int(info.PeakJobMemoryUsed)

        def terminate(self, exit_code: int = 1) -> bool:
            with self._lock:
                job_handle = self._handle
                if job_handle is None:
                    return False
                return bool(_KERNEL32.TerminateJobObject(wintypes.HANDLE(job_handle), exit_code))

        def close(self) -> None:
            with self._lock:
                job_handle = self._handle
                self._handle = None
            if job_handle is not None:
                _KERNEL32.CloseHandle(wintypes.HANDLE(job_handle))


def create_job_object(limits: WorkerResourceLimits) -> JobHandle | None:
    """Creates a Windows Job Object enforcing ``limits`` on ``win32``, or ``None`` on POSIX."""
    if sys.platform == "win32":
        return WindowsJobObject(limits)
    return None


def apply_posix_limits(limits: WorkerResourceLimits) -> None:
    """Applies POSIX ``resource.setrlimit`` caps before heavy imports. No-op on Win32."""
    if sys.platform != "win32":
        import resource

        def _set(res_id: int, desired_soft: int, desired_hard: int) -> None:
            cur_soft, cur_hard = resource.getrlimit(res_id)
            new_soft, new_hard = clamp_rlimit(
                desired_soft,
                desired_hard,
                cur_soft,
                cur_hard,
                rlim_infinity=resource.RLIM_INFINITY,
            )
            resource.setrlimit(res_id, (new_soft, new_hard))

        if limits.max_cpu_seconds > 0:
            _set(
                resource.RLIMIT_CPU,
                limits.max_cpu_seconds,
                limits.max_cpu_seconds + _POSIX_CPU_GRACE_SECONDS,
            )
        if limits.max_file_mb > 0:
            fsize = limits.max_file_mb * _MB
            _set(resource.RLIMIT_FSIZE, fsize, fsize)
        if limits.max_open_files > 0:
            try:
                _set(resource.RLIMIT_NOFILE, limits.max_open_files, limits.max_open_files)
            except (ValueError, OSError) as exc:
                if sys.platform != "darwin":
                    raise
                if isinstance(exc, OSError) and exc.errno not in (errno.EINVAL, errno.EPERM):
                    raise
                cur_soft, cur_hard = resource.getrlimit(resource.RLIMIT_NOFILE)
                inf = resource.RLIM_INFINITY
                soft_cap = (
                    min(limits.max_open_files, _DARWIN_NOFILE_FALLBACK)
                    if cur_soft == inf or cur_soft < 0
                    else min(limits.max_open_files, cur_soft)
                )
                new_soft, new_hard = clamp_rlimit(
                    soft_cap,
                    cur_hard,
                    cur_soft,
                    cur_hard,
                    rlim_infinity=inf,
                )
                resource.setrlimit(resource.RLIMIT_NOFILE, (new_soft, new_hard))
        if limits.max_address_space_mb > 0:
            as_bytes = limits.max_address_space_mb * _MB
            _set(resource.RLIMIT_AS, as_bytes, as_bytes)
