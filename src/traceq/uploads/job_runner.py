"""Isolated child entrypoint for running one uploaded Protocol Draft (ticket #482)."""

from __future__ import annotations

import contextlib
import json
import os
import sys
import tempfile
import traceback
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

from traceq.uploads.os_limits import (
    WorkerResourceLimits,
    apply_posix_limits,
    classify_child_exception,
)

run: Any = None
"""Module-level hook for tests that monkeypatch ``job_runner.run``; populated lazily at runtime
after ``apply_posix_limits()`` has run."""


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    """Pure-stdlib atomic JSON writer so import-time failures still write ``result.json``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(payload))
        if sys.platform != "win32":
            os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def main(argv: Sequence[str] | None = None, *, apply_limits: bool = False) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("usage: python -m traceq.uploads.job_runner SPEC_JSON", file=sys.stderr)
        return 2

    spec = cast(dict[str, Any], json.loads(Path(args[0]).read_text(encoding="utf-8")))
    job_raw = cast(dict[str, Any], spec["job"])
    s_raw = cast(dict[str, Any], spec["settings"])
    meter_path = Path(str(spec["meter_path"]))
    result_path = Path(str(spec["result_path"]))

    if apply_limits:
        limits = WorkerResourceLimits.from_dict(cast(dict[str, Any] | None, spec.get("os_limits")))
        apply_posix_limits(limits)

    meter: Any = None
    try:
        from traceq.ai import PriceTable
        from traceq.audit import Actor
        from traceq.documents.xlsx import xlsx_max_uncompressed_bytes
        from traceq.runs.run import run as run_pipeline
        from traceq.uploads.runner import (
            DEFAULT_VAULT_MAX_XLSX_MB,
            Metered,
            UploadSettings,
            live_recordings,
            write_json_atomic,
            write_package,
        )
        from traceq.uploads.store import Job

        run_fn: Any = run if run is not None else run_pipeline

        max_xlsx_bytes = int(s_raw.get("max_xlsx_bytes", DEFAULT_VAULT_MAX_XLSX_MB * 1024 * 1024))
        settings = UploadSettings(
            equipment=None if s_raw.get("equipment") is None else str(s_raw["equipment"]),
            store=Path(str(s_raw["store"])),
            corpus=Path(str(s_raw["corpus"])),
            recordings=Path(str(s_raw["recordings"])),
            package_recordings=Path(str(s_raw["package_recordings"])),
            model=str(s_raw["model"]),
            budget_usd=float(s_raw["budget_usd"]),
            package_version=str(s_raw["package_version"]),
            language=str(s_raw["language"]),
            batch_deadline_seconds=float(s_raw["batch_deadline_seconds"]),
            max_xlsx_bytes=max_xlsx_bytes,
        )
        eff_xlsx_max_uncompressed = int(
            spec.get("xlsx_max_uncompressed_bytes", xlsx_max_uncompressed_bytes(max_xlsx_bytes))
        )
        job = Job(
            id=int(job_raw["id"]),
            at=datetime.now(UTC),
            equipment=str(job_raw.get("equipment") or settings.equipment or ""),
            job_kind=str(job_raw.get("job_kind") or "draft_upload"),
            rev=int(job_raw["rev"]),
            sha256=str(job_raw["sha256"]),
            size_bytes=int(job_raw["size_bytes"]),
            pages=int(job_raw["pages"]),
            status="running",
            reserved_usd=Decimal(str(job_raw["reserved_usd"])),
            cost_usd=None,
            run_id=None,
            message=None,
            started_at=None,
            finished_at=None,
            actor=Actor(subject="subprocess", issuer="traceq", name="subprocess"),
        )

        if bool(spec.get("live_enabled")):
            from traceq.ai.cloud import CloudLLM

            live = CloudLLM(settings.model, deadline_seconds=settings.batch_deadline_seconds)
            meter = Metered(
                live,
                PriceTable.load(),
                on_change=lambda bs, c: write_json_atomic(
                    meter_path, {"batch_sent": bs, "cost_usd": c}
                ),
            )

        corpus_dir = Path(str(spec.get("corpus_dir") or settings.corpus))
        pdf_raw = spec.get("pdf")
        if pdf_raw is not None:
            draft_meta = cast(dict[str, Any], spec.get("draft") or {})
            eff_draft_rev = int(draft_meta.get("rev", job.rev))
            package = write_package(
                settings,
                job,
                Path(str(pdf_raw)),
                Path(str(spec["package_dir"])),
                corpus_dir=corpus_dir,
                draft_rev=eff_draft_rev,
                draft_sha256=str(draft_meta.get("sha256", job.sha256)),
                draft_size_bytes=int(draft_meta.get("size_bytes", job.size_bytes)),
                draft_pages=int(draft_meta.get("pages", job.pages)),
            )
            out = run_fn(
                corpus_dir,
                Path(str(spec["runs"])),
                settings.recordings,
                settings.model,
                equipment=job.equipment,
                live=meter,
                max_usd=float(job.reserved_usd),
                review_package=package,
                package_recordings=live_recordings(settings),
                package_recordings_reads=(settings.package_recordings,),
                draft_rev=eff_draft_rev,
                allow_live_equipment_with_package=bool(
                    spec.get("allow_live_equipment_with_package", False)
                ),
                xlsx_max_uncompressed_bytes=eff_xlsx_max_uncompressed,
            )
        else:
            out = run_fn(
                corpus_dir,
                Path(str(spec["runs"])),
                live_recordings(settings),
                settings.model,
                equipment=job.equipment,
                live=meter,
                max_usd=float(job.reserved_usd),
                recordings_reads=(settings.recordings,),
                xlsx_max_uncompressed_bytes=eff_xlsx_max_uncompressed,
            )
        _write_json_atomic(
            result_path,
            {
                "ok": True,
                "run_id": str(out.metadata["run_id"]),
                "live_cost_usd": float(out.metadata["live_cost_usd"]),
            },
        )
        return 0
    except Exception as e:
        with contextlib.suppress(OSError):
            traceback.print_exc(file=sys.stderr)
        mapped = classify_child_exception(e)
        error_type = mapped[0] if mapped is not None else type(e).__name__
        error_message = mapped[1] if mapped is not None else str(e)
        _write_json_atomic(
            result_path,
            {
                "ok": False,
                "error_type": error_type,
                "error_message": error_message,
                "batch_sent": meter is not None and meter.batch_sent,
                "cost_usd": 0.0 if meter is None else meter.cost_usd,
            },
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main(apply_limits=True))
