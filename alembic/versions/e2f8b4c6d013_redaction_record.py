"""Record which kinds of secrets and personal data were redacted before storage (ADR 0029).

Revision ID: e2f8b4c6d013
Revises: d1e7a3b5c902
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "e2f8b4c6d013"
down_revision = "d1e7a3b5c902"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Kinds and counts only, never the removed values. Existing rows predate redaction.
    for table in ("event", "claim"):
        op.add_column(table, sa.Column("redactions", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")))


def downgrade() -> None:
    for table in ("claim", "event"):
        op.drop_column(table, "redactions")
