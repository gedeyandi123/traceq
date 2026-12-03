"""Pin search_path and pg_catalog.clock_timestamp() on stamp_database_clock and refuse_change.

Addresses security-audit finding on shared append-only trigger functions created in migration 0001
(used by ``principal_role_observations`` in 0030 and ``electronic_signatures`` in 0018).
"""

from alembic import op

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION public.stamp_database_clock()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = pg_catalog, public, pg_temp
        AS $f$
        BEGIN
            NEW.at := pg_catalog.clock_timestamp();
            RETURN NEW;
        END
        $f$
    """)
    op.execute("""
        CREATE OR REPLACE FUNCTION public.refuse_change()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = pg_catalog, public, pg_temp
        AS $f$
        BEGIN
            RAISE EXCEPTION 'TraceQ: % on % is refused, the table is append-only',
                TG_OP, TG_TABLE_NAME;
        END
        $f$
    """)


def downgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION public.stamp_database_clock()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $f$
        BEGIN
            NEW.at := clock_timestamp();
            RETURN NEW;
        END
        $f$
    """)
    op.execute("""
        CREATE OR REPLACE FUNCTION public.refuse_change()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $f$
        BEGIN
            RAISE EXCEPTION 'TraceQ: % on % is refused, the table is append-only',
                TG_OP, TG_TABLE_NAME;
        END
        $f$
    """)
