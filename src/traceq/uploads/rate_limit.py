"""Postgres-backed shared sliding-window rate limiter for upload endpoints (ADR 0008, #555).

Executes in its own short transaction separate from ``audit_trail_chain_head`` so it never
violates the Audit Trail leaf-lock invariant and works consistently across horizontally scaled
API instances without external brokers.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from traceq.db import transaction

log = logging.getLogger("traceq.uploads.rate_limit")

_CHECK_SQL = text(
    "SELECT public.check_upload_rate_limit("
    "CAST(:issuer AS text), "
    "CAST(:subject AS text), "
    "CAST(:limit AS integer), "
    "CAST(:window_seconds AS double precision), "
    "CAST(:now AS timestamptz), "
    "CAST(:cleanup_after_seconds AS double precision), "
    "CAST(:cleanup_batch AS integer)"
    ")"
)


def _to_utc_datetime(raw: float | datetime) -> datetime:
    if isinstance(raw, datetime):
        if raw.tzinfo is None:
            return raw.replace(tzinfo=UTC)
        return raw.astimezone(UTC)
    return datetime.fromtimestamp(float(raw), tz=UTC)


class PostgresRateLimiter:
    """Shared sliding-window rate limiter backed by ``public.check_upload_rate_limit``."""

    def __init__(
        self,
        db: Engine,
        limit: int,
        window_seconds: float,
        *,
        clock: Callable[[], float | datetime] | None = None,
        cleanup_after_seconds: float = 3600.0,
        cleanup_batch: int = 100,
    ) -> None:
        if isinstance(limit, bool) or limit < 1:
            raise ValueError(f"limit must be >= 1, not {limit!r}")
        if not math.isfinite(window_seconds) or window_seconds <= 0:
            raise ValueError(f"window_seconds must be finite and > 0, not {window_seconds!r}")
        if not math.isfinite(cleanup_after_seconds) or cleanup_after_seconds < 0:
            raise ValueError(
                f"cleanup_after_seconds must be finite and >= 0, not {cleanup_after_seconds!r}"
            )
        if isinstance(cleanup_batch, bool) or cleanup_batch < 0:
            raise ValueError(f"cleanup_batch must be >= 0, not {cleanup_batch!r}")
        self._db = db
        self._limit = limit
        self._window_seconds = float(window_seconds)
        self._clock = clock
        self._cleanup_after_seconds = float(cleanup_after_seconds)
        self._cleanup_batch = cleanup_batch

    def _resolve_now(self) -> datetime | None:
        if self._clock is None:
            return None
        return _to_utc_datetime(self._clock())

    def check(self, *, issuer: str, subject: str) -> int | None:
        """Returns ``None`` if allowed (recording the hit), or ``Retry-After`` seconds (>= 1)."""
        now = self._resolve_now()
        with transaction(self._db) as session:
            retry_after = session.execute(
                _CHECK_SQL,
                {
                    "issuer": issuer,
                    "subject": subject,
                    "limit": self._limit,
                    "window_seconds": self._window_seconds,
                    "now": now,
                    "cleanup_after_seconds": self._cleanup_after_seconds,
                    "cleanup_batch": self._cleanup_batch,
                },
            ).scalar_one()
        return None if retry_after is None else int(retry_after)


def enforce_rate_limit(
    limiter: PostgresRateLimiter | None,
    *,
    issuer: str,
    subject: str,
) -> None:
    """Enforces ``limiter`` for ``(issuer, subject)``; fails closed with HTTP 503 on DB error."""
    if limiter is None:
        return
    try:
        retry_after = limiter.check(issuer=issuer, subject=subject)
    except SQLAlchemyError as exc:
        log.exception("upload rate limiter database check failed")
        raise HTTPException(
            503,
            "upload rate limiter is temporarily unavailable; try again later",
        ) from exc
    if retry_after is not None:
        raise HTTPException(
            429,
            "too many upload requests; try again later",
            headers={"Retry-After": str(retry_after)},
        )
