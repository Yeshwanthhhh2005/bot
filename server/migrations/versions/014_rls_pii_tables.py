"""Enable RLS on the remaining PII-bearing tables.

The original ``schema.sql`` only put RLS on a subset of tenant tables; the
customer-data tables (``customers``, ``customer_memory``), the audit trail
(``audit_log``), and the agentic-cost ledger (``agentic_turns``,
``tool_egress_log``, ``pending_turns``) were left without policies.

Each policy includes the "bypass when unset" clause so legacy code paths
that haven't migrated to ``acquire_for_project()`` continue to work
unchanged. Once every tenant-scoped route uses ``acquire_for_project``,
a follow-up migration will drop the bypass clause and turn RLS into a
true defense-in-depth backstop.
"""
from __future__ import annotations

from typing import Union

from alembic import op

revision: str = "014"
down_revision: Union[str, None] = "013"
branch_labels = None
depends_on = None


_TABLES_WITH_PROJECT_ID = (
    "customers",
    "audit_log",
    "agentic_turns",
    "tool_egress_log",
    "pending_turns",
)


def _enable_rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
    op.execute(
        f"""
        DO $$
        BEGIN
            CREATE POLICY rls_{table}_project_isolation ON {table}
                USING (
                    project_id::text = current_setting('app.current_project_id', true)
                    OR current_setting('app.current_project_id', true) IS NULL
                    OR current_setting('app.current_project_id', true) = ''
                )
                WITH CHECK (
                    project_id::text = current_setting('app.current_project_id', true)
                    OR current_setting('app.current_project_id', true) IS NULL
                    OR current_setting('app.current_project_id', true) = ''
                );
        EXCEPTION WHEN duplicate_object THEN NULL;
        END $$;
        """
    )


def _disable_rls(table: str) -> None:
    op.execute(f"DROP POLICY IF EXISTS rls_{table}_project_isolation ON {table};")
    op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")


def upgrade() -> None:
    for tbl in _TABLES_WITH_PROJECT_ID:
        _enable_rls(tbl)

    # customer_memory has no project_id column — scope via the parent customer's
    # project. We use a sub-select rather than denormalising to keep the
    # column-set unchanged.
    op.execute("ALTER TABLE customer_memory ENABLE ROW LEVEL SECURITY;")
    op.execute(
        """
        DO $$
        BEGIN
            CREATE POLICY rls_customer_memory_project_isolation ON customer_memory
                USING (
                    customer_id IN (
                        SELECT id FROM customers
                        WHERE project_id::text = current_setting('app.current_project_id', true)
                    )
                    OR current_setting('app.current_project_id', true) IS NULL
                    OR current_setting('app.current_project_id', true) = ''
                )
                WITH CHECK (
                    customer_id IN (
                        SELECT id FROM customers
                        WHERE project_id::text = current_setting('app.current_project_id', true)
                    )
                    OR current_setting('app.current_project_id', true) IS NULL
                    OR current_setting('app.current_project_id', true) = ''
                );
        EXCEPTION WHEN duplicate_object THEN NULL;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS rls_customer_memory_project_isolation ON customer_memory;")
    op.execute("ALTER TABLE customer_memory DISABLE ROW LEVEL SECURITY;")
    for tbl in reversed(_TABLES_WITH_PROJECT_ID):
        _disable_rls(tbl)
