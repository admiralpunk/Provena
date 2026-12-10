"""Restore approximate nearest-neighbour search with one HNSW index per common dimension.

f6c42d8e0a73 made the embedding column dimensionless so different models can coexist,
which dropped the HNSW index: pgvector can only index a fixed dimension. Partial
expression indexes restore it for the common sizes; other sizes still work exactly,
without an index. On a table with many embeddings the build takes minutes (on a 4-core laptop,
200,000 384-dimension rows took 9.5 minutes with maintenance_work_mem=64MB and
1m47s with 512MB); it does not block writes.

Revision ID: f3a9c5d7e124
Revises: e2f8b4c6d013
"""

from alembic import op

revision = "f3a9c5d7e124"
down_revision = "e2f8b4c6d013"
branch_labels = None
depends_on = None

# Keep in sync with provena.web.app.INDEXED_DIMENSIONS.
DIMENSIONS = (384, 768, 1024, 1536)


def upgrade() -> None:
    # CONCURRENTLY keeps claim_embedding writable while the index builds, which takes
    # minutes on large tables. It cannot run inside a transaction.
    with op.get_context().autocommit_block():
        for dims in DIMENSIONS:
            op.execute(
                f"CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_claim_embedding_hnsw_{dims} ON claim_embedding "
                f"USING hnsw ((embedding::vector({dims})) vector_cosine_ops) WHERE dimensions = {dims}"
            )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        for dims in DIMENSIONS:
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS ix_claim_embedding_hnsw_{dims}")
