"""Browser upload of a Protocol Draft with a background worker (spec #375, S5; spec #342).

No Temporal: a database queue, one serialised worker, an atomic budget reservation, a
revision number assigned under a lock per Equipment, files stored under their hash.

Lazy PEP 562 ``__getattr__`` exports keep ``python -m traceq.uploads.job_runner`` free of heavy
imports until POSIX ``setrlimit`` caps have been applied.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from traceq.uploads.api import create_router as create_router
    from traceq.uploads.os_limits import (
        WorkerResourceLimitExceeded as WorkerResourceLimitExceeded,
    )
    from traceq.uploads.os_limits import WorkerResourceLimits as WorkerResourceLimits
    from traceq.uploads.runner import (
        Runner as Runner,
    )
    from traceq.uploads.runner import (
        RunResult as RunResult,
    )
    from traceq.uploads.runner import (
        SubprocessRunner as SubprocessRunner,
    )
    from traceq.uploads.runner import (
        UploadSettings as UploadSettings,
    )
    from traceq.uploads.runner import (
        package_runner as package_runner,
    )
    from traceq.uploads.runner import (
        subprocess_runner as subprocess_runner,
    )
    from traceq.uploads.worker import Worker as Worker

_EXPORTS: dict[str, tuple[str, str]] = {
    "RunResult": ("traceq.uploads.runner", "RunResult"),
    "Runner": ("traceq.uploads.runner", "Runner"),
    "SubprocessRunner": ("traceq.uploads.runner", "SubprocessRunner"),
    "UploadSettings": ("traceq.uploads.runner", "UploadSettings"),
    "Worker": ("traceq.uploads.worker", "Worker"),
    "WorkerResourceLimitExceeded": (
        "traceq.uploads.os_limits",
        "WorkerResourceLimitExceeded",
    ),
    "WorkerResourceLimits": ("traceq.uploads.os_limits", "WorkerResourceLimits"),
    "create_router": ("traceq.uploads.api", "create_router"),
    "package_runner": ("traceq.uploads.runner", "package_runner"),
    "subprocess_runner": ("traceq.uploads.runner", "subprocess_runner"),
}

__all__ = [
    "RunResult",
    "Runner",
    "SubprocessRunner",
    "UploadSettings",
    "Worker",
    "WorkerResourceLimitExceeded",
    "WorkerResourceLimits",
    "create_router",
    "package_runner",
    "subprocess_runner",
]


def __getattr__(name: str) -> Any:
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    value = getattr(import_module(module_name), attr_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted([*globals(), *_EXPORTS])
