"""Shared SQLAlchemy table metadata for ``public.report_exports`` (ADR 0008)."""

from __future__ import annotations

from sqlalchemy import BigInteger, Column, DateTime, MetaData, Table, Text
from sqlalchemy.dialects.postgresql import JSONB

_META = MetaData()

REPORT_EXPORTS = Table(
    "report_exports",
    _META,
    Column("id", BigInteger, primary_key=True),
    Column("round_id", BigInteger),
    Column("execution_id", BigInteger),
    Column("report_kind", Text),
    Column("at", DateTime(timezone=True)),
    Column("subject", Text),
    Column("issuer", Text),
    Column("name", Text),
    Column("snapshot_json", JSONB),
    Column("snapshot_hash", Text),
    Column("pdf_sha256", Text),
    Column("template_version", Text),
    Column("typst_version", Text),
)
