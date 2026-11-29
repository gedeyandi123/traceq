"""A new upload job is queued, and the ledger equals its jobs (ticket #430, audit C12/S7).

Migration 0022 left two things to the application role (the audit assumed a compromised one):

- It could ``INSERT`` an ``upload_jobs`` row already ``succeeded``, with any run and cost
  (only ``UPDATE`` had triggers). ``upload_jobs_insert_queued`` (BEFORE INSERT) now makes every
  new job ``queued`` with no run, cost, message or times, whatever the INSERT says.
- It could ``UPDATE`` ``upload_budget.reserved_usd`` to any value >= 0. The reserved amount is
  now the sum of ``reserved_usd`` of the open jobs (``queued`` and ``running``), checked by
  two deferred constraint triggers (one on each table) when the transaction commits: reserving
  adds the job and raises the ledger in one transaction, and so do ``finish``, ``cancel`` and
  the reaper, so each commit leaves them equal. The same two triggers check ``spent_usd``
against the finished jobs (``succeeded`` and ``failed``): it is the sum of their ``cost_usd``.
``finish`` and ``cancel`` charge a job and add the same amount to the ledger in one
transaction, so the equality has held since migration 0021 (``spent_usd`` also never goes
down, 0022).

Both functions pin ``search_path`` to ``pg_catalog, public, pg_temp`` and name their tables
``public.``: a role that could create a temporary table called ``upload_jobs`` or
``upload_budget`` would otherwise make the check read the lookalike instead.

``upload_jobs_open`` and ``upload_jobs_finished`` (partial indexes) serve the two sums.

Upgrading is refused, with nothing changed, while the ledger already differs from its jobs
(reserved from the open ones, spent from the finished ones): the difference is not for a
migration to settle silently. Downgrading drops the triggers, the functions and the indexes.
"""

from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None

_OPEN = "status IN ('queued', 'running')"
_FINISHED = "status IN ('succeeded', 'failed')"
_PATH = "SET search_path = pg_catalog, public, pg_temp"


def upgrade() -> None:
    op.execute(f"""
        DO $d$
        DECLARE
            held numeric;
            spent numeric;
            open_sum numeric;
            finished_sum numeric;
        BEGIN
            SELECT reserved_usd, spent_usd INTO held, spent
                FROM public.upload_budget WHERE id = 1;
            SELECT COALESCE(SUM(reserved_usd), 0) INTO open_sum
                FROM public.upload_jobs WHERE {_OPEN};
            SELECT COALESCE(SUM(cost_usd), 0) INTO finished_sum
                FROM public.upload_jobs WHERE {_FINISHED};
            IF held IS DISTINCT FROM open_sum THEN
                RAISE EXCEPTION 'the upload ledger holds % reserved but its open upload jobs'
                    ' hold %: settle it before migration 0026', held, open_sum;
            END IF;
            IF spent IS DISTINCT FROM finished_sum THEN
                RAISE EXCEPTION 'the upload ledger holds % spent but its finished upload jobs'
                    ' were charged %: settle it before migration 0026', spent, finished_sum;
            END IF;
        END
        $d$
    """)
    op.execute("""
        CREATE FUNCTION upload_jobs_insert_queued() RETURNS trigger LANGUAGE plpgsql
        SET search_path = pg_catalog, public, pg_temp AS $f$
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
        CREATE FUNCTION upload_ledger_equals_open_jobs() RETURNS trigger LANGUAGE plpgsql
        {_PATH} AS $f$
        DECLARE
            held numeric;
            spent numeric;
            open_sum numeric;
            finished_sum numeric;
        BEGIN
            SELECT reserved_usd, spent_usd INTO held, spent
                FROM public.upload_budget WHERE id = 1;
            SELECT COALESCE(SUM(reserved_usd), 0) INTO open_sum
                FROM public.upload_jobs WHERE {_OPEN};
            SELECT COALESCE(SUM(cost_usd), 0) INTO finished_sum
                FROM public.upload_jobs WHERE {_FINISHED};
            IF held IS DISTINCT FROM open_sum THEN
                RAISE EXCEPTION 'the upload ledger holds % reserved but its open upload jobs'
                    ' hold %', held, open_sum;
            END IF;
            IF spent IS DISTINCT FROM finished_sum THEN
                RAISE EXCEPTION 'the upload ledger holds % spent but its finished upload jobs'
                    ' were charged %', spent, finished_sum;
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
    op.execute(f"CREATE INDEX upload_jobs_finished ON upload_jobs (cost_usd) WHERE {_FINISHED}")


def downgrade() -> None:
    op.execute("DROP INDEX upload_jobs_finished")
    op.execute("DROP INDEX upload_jobs_open")
    op.execute("DROP TRIGGER upload_jobs_ledger_sum ON upload_jobs")
    op.execute("DROP TRIGGER upload_budget_ledger_sum ON upload_budget")
    op.execute("DROP FUNCTION upload_ledger_equals_open_jobs()")
    op.execute("DROP TRIGGER upload_jobs_insert_queued ON upload_jobs")
    op.execute("DROP FUNCTION upload_jobs_insert_queued()")
