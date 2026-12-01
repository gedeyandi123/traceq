"""Shared Pydantic response schemas for browser uploads and Vault analysis jobs."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

JobStatus = Literal["queued", "running", "succeeded", "failed"]


class UploadModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class UploadJobView(UploadModel):
    id: int
    equipment: str
    job_kind: Literal["draft_upload", "vault_analysis"] = "draft_upload"
    rev: int
    """The draft revision number the upload was given, assigned under a lock per Equipment."""
    sha256: str
    size_bytes: int
    pages: int
    status: JobStatus
    reserved_usd: float
    """The live budget held for it; 0 when this revision of its bytes is recorded and it
    replays."""
    cost_usd: float | None
    run_id: str | None
    """The run it produced, once ``succeeded``."""
    message: str | None
    """Why it ``failed``."""
    at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    name: str
    """Who uploaded it, as shown at the time."""
