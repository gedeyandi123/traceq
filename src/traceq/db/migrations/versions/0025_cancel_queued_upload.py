"""A queued upload may be cancelled (ticket #428, chain ``feat/upload-hardening``).

Migration 0021 let an upload job move only forward through ``queued -> running ->
succeeded | failed``. A job that no worker would ever pick up (the server runs without
``--uploads``, or the process died with the queue full) then stayed ``queued`` for good, and
while it did the Equipment's Protocols could not be submitted or approved. This one adds the
move ``queued -> failed``: a cancelled job, or one the startup reaper fails. Nothing else
changes: a finished job stays immutable (0022) and a job still never skips ``running`` to
``succeeded``.

Going down restores the trigger of 0021. A job already failed from ``queued`` stays as it is
(the trigger guards updates only).
"""

from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None

_BODY = """
    CREATE OR REPLACE FUNCTION upload_jobs_forward_only() RETURNS trigger LANGUAGE plpgsql AS $f$
    BEGIN
        IF (OLD.status, NEW.status) NOT IN (
            {moves}
        ) THEN
            RAISE EXCEPTION 'an upload job does not move from % to %', OLD.status, NEW.status;
        END IF;
        IF NEW.id <> OLD.id OR NEW.equipment <> OLD.equipment OR NEW.rev <> OLD.rev
           OR NEW.sha256 <> OLD.sha256 OR NEW.subject <> OLD.subject
           OR NEW.issuer <> OLD.issuer OR NEW.reserved_usd <> OLD.reserved_usd THEN
            RAISE EXCEPTION 'what an upload job holds does not change';
        END IF;
        RETURN NEW;
    END
    $f$
"""
_MOVES_0021 = """('queued', 'queued'), ('queued', 'running'), ('running', 'running'),
            ('running', 'succeeded'), ('running', 'failed'),
            ('succeeded', 'succeeded'), ('failed', 'failed')"""
_MOVES_0025 = _MOVES_0021.replace(
    "('queued', 'running'),", "('queued', 'running'), ('queued', 'failed'),"
)


def upgrade() -> None:
    op.execute(_BODY.format(moves=_MOVES_0025))


def downgrade() -> None:
    op.execute(_BODY.format(moves=_MOVES_0021))
