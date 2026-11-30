"""Isolated child entrypoint for running one uploaded Protocol Draft (ticket #482)."""

from __future__ import annotations

import json
import sys
import traceback
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

from traceq.ai import PriceTable
from traceq.audit import Actor
from traceq.runs.run import run
from traceq.uploads.runner import (
    Metered,
    UploadSettings,
    live_recordings,
    write_json_atomic,
    write_package,
)
from traceq.uploads.store import Job


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("usage: python -m traceq.uploads.job_runner SPEC_JSON", file=sys.stderr)
        return 2

    spec = cast(dict[str, Any], json.loads(Path(args[0]).read_text(encoding="utf-8")))
    job_raw = cast(dict[str, Any], spec["job"])
    s_raw = cast(dict[str, Any], spec["settings"])
    meter_path = Path(str(spec["meter_path"]))
    result_path = Path(str(spec["result_path"]))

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

    meter: Metered | None = None
    try:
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
            out = run(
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
            )
        else:
            out = run(
                corpus_dir,
                Path(str(spec["runs"])),
                live_recordings(settings),
                settings.model,
                equipment=job.equipment,
                live=meter,
                max_usd=float(job.reserved_usd),
                recordings_reads=(settings.recordings,),
            )
        write_json_atomic(
            result_path,
            {
                "ok": True,
                "run_id": str(out.metadata["run_id"]),
                "live_cost_usd": float(out.metadata["live_cost_usd"]),
            },
        )
        return 0
    except Exception as e:
        traceback.print_exc(file=sys.stderr)
        write_json_atomic(
            result_path,
            {
                "ok": False,
                "error_type": type(e).__name__,
                "error_message": str(e),
                "batch_sent": meter is not None and meter.batch_sent,
                "cost_usd": 0.0 if meter is None else meter.cost_usd,
            },
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
