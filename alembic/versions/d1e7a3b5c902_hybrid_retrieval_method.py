"""Record hybrid (full-text + semantic, rank-fused) retrieval as its own audited method.

Revision ID: d1e7a3b5c902
Revises: b8c2e4f61a35
"""

from alembic import op

revision = "d1e7a3b5c902"
down_revision = "b8c2e4f61a35"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("retrieval_method", "retrieval_event", type_="check")
    op.create_check_constraint("retrieval_method", "retrieval_event", "method IN ('exact','semantic','fulltext','hybrid')")


def downgrade() -> None:
    # Fails while hybrid retrievals exist, so their audit records are never rewritten.
    op.drop_constraint("retrieval_method", "retrieval_event", type_="check")
    op.create_check_constraint("retrieval_method", "retrieval_event", "method IN ('exact','semantic','fulltext')")
