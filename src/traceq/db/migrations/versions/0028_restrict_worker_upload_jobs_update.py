"""Restrict traceq_worker UPDATE privilege on upload_jobs to worker-owned columns (A1-H1).

Follow-up to migration 0027: ``traceq_worker`` only ever updates ``status``, ``run_id``,
``cost_usd``, ``message``, ``started_at``, and ``finished_at`` (via ``claim_next`` and
``finish``). Revoking table-wide ``UPDATE`` and granting column-level ``UPDATE`` prevents a
compromised worker role from tampering with ``subject``, ``issuer``, ``name``, ``reserved_usd``,
``equipment``, ``rev``, ``sha256``, ``size_bytes``, or ``pages``.
"""

from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("REVOKE UPDATE ON upload_jobs FROM traceq_worker")
    op.execute(
        "GRANT UPDATE (status, run_id, cost_usd, message, started_at, finished_at)"
        " ON upload_jobs TO traceq_worker"
    )


def downgrade() -> None:
    op.execute("REVOKE UPDATE ON upload_jobs FROM traceq_worker")
    op.execute("GRANT UPDATE ON upload_jobs TO traceq_worker")
