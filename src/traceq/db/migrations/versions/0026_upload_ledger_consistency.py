"""A new upload job is queued, and the ledger equals its open jobs (ticket #430, audit C12/S7).

Migration 0022 left two things to the application role (the audit assumed a compromised one):

- It could ``INSERT`` an ``upload_jobs`` row already ``succeeded``, with any run and cost
  (only ``UPDATE`` had triggers). ``upload_jobs_insert_queued`` (BEFORE INSERT) now makes every
  new job ``queued`` with no run, cost, message or times, whatever the INSERT says.
- It could ``UPDATE`` ``upload_budget.reserved_usd`` to any value >= 0. The reserved amount is
  now the sum of ``reserved_usd`` of the open jobs (``queued`` and ``running``), checked by
  two deferred constraint triggers (one on each table) when the transaction commits: reserving
  adds the job and raises the ledger in one transaction, and so do ``finish``, ``cancel`` and
  the reaper, so each commit leaves them equal. ``spent_usd`` keeps its own trigger (0022).

``upload_jobs_open`` (a partial index) serves the sum.

Upgrading is refused, with nothing changed, while the ledger already differs from its open
jobs: the difference is not for a migration to settle silently. Downgrading drops the
triggers, the function and the index.
"""

from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None

_OPEN = "status IN ('queued', 'running')"


def upgrade() -> None:
    op.execute(f"""
        DO $d$
        DECLARE
            held numeric;
            open_sum numeric;
        BEGIN
            SELECT reserved_usd INTO held FROM upload_budget WHERE id = 1;
            SELECT COALESCE(SUM(reserved_usd), 0) INTO open_sum
                FROM upload_jobs WHERE {_OPEN};
            IF held IS DISTINCT FROM open_sum THEN
                RAISE EXCEPTION 'the upload ledger holds % reserved but its open upload jobs'
                    ' hold %: settle it before migration 0026', held, open_sum;
            END IF;
        END
        $d$
    """)
    op.execute("""
        CREATE FUNCTION upload_jobs_insert_queued() RETURNS trigger LANGUAGE plpgsql AS $f$
        BEGIN
            NEW.status := 'queued';
            NEW.run_id := NULL;
            NEW.cost_usd := NULL;
            NEW.message := NULL;
            NEW.started_at := NULL;
            NEW.finished_at := NULL;
            RETURN NEW;
        END
        $f$
    """)
    op.execute("""
        CREATE TRIGGER upload_jobs_insert_queued BEFORE INSERT ON upload_jobs
        FOR EACH ROW EXECUTE FUNCTION upload_jobs_insert_queued()
    """)
    op.execute(f"""
        CREATE FUNCTION upload_ledger_equals_open_jobs() RETURNS trigger LANGUAGE plpgsql AS $f$
        DECLARE
            held numeric;
            open_sum numeric;
        BEGIN
            SELECT reserved_usd INTO held FROM upload_budget WHERE id = 1;
            SELECT COALESCE(SUM(reserved_usd), 0) INTO open_sum
                FROM upload_jobs WHERE {_OPEN};
            IF held IS DISTINCT FROM open_sum THEN
                RAISE EXCEPTION 'the upload ledger holds % reserved but its open upload jobs'
                    ' hold %', held, open_sum;
            END IF;
            RETURN NULL;
        END
        $f$
    """)
    op.execute("""
        CREATE CONSTRAINT TRIGGER upload_budget_ledger_sum
        AFTER INSERT OR UPDATE ON upload_budget
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION upload_ledger_equals_open_jobs()
    """)
    op.execute("""
        CREATE CONSTRAINT TRIGGER upload_jobs_ledger_sum
        AFTER INSERT OR UPDATE OR DELETE ON upload_jobs
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION upload_ledger_equals_open_jobs()
    """)
    op.execute(f"CREATE INDEX upload_jobs_open ON upload_jobs (reserved_usd) WHERE {_OPEN}")


def downgrade() -> None:
    op.execute("DROP INDEX upload_jobs_open")
    op.execute("DROP TRIGGER upload_jobs_ledger_sum ON upload_jobs")
    op.execute("DROP TRIGGER upload_budget_ledger_sum ON upload_budget")
    op.execute("DROP FUNCTION upload_ledger_equals_open_jobs()")
    op.execute("DROP TRIGGER upload_jobs_insert_queued ON upload_jobs")
    op.execute("DROP FUNCTION upload_jobs_insert_queued()")
