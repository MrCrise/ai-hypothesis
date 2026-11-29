"""Add ingestion columns and chunk indexes

Revision ID: 001_ingestion_pipeline
Revises:
Create Date: 2026-11-19 03:55:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "001_ingestion_pipeline"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    # Add columns if not already present
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = inspector.get_table_names()

    if "papers" in tables:
        paper_cols = [c["name"] for c in inspector.get_columns("papers")]
        if "parse_status" not in paper_cols:
            op.add_column(
                "papers",
                sa.Column(
                    "parse_status", sa.String(length=32), nullable=False, server_default="pending"
                ),
            )
        if "parse_error" not in paper_cols:
            op.add_column("papers", sa.Column("parse_error", sa.Text(), nullable=True))

    if "chunks" in tables:
        chunk_cols = [c["name"] for c in inspector.get_columns("chunks")]
        if "section" in chunk_cols:
            op.alter_column(
                "chunks",
                "section",
                existing_type=sa.String(length=255),
                type_=sa.Text(),
                server_default="Без раздела",
                existing_nullable=False,
            )

        indices = [idx["name"] for idx in inspector.get_indexes("chunks")]
        if "ix_chunks_embedding_hnsw" not in indices:
            op.create_index(
                "ix_chunks_embedding_hnsw",
                "chunks",
                ["embedding"],
                postgresql_using="hnsw",
                postgresql_ops={"embedding": "vector_cosine_ops"},
            )
        if "ix_chunks_content_tsvector_gin" not in indices:
            op.execute(
                "CREATE INDEX IF NOT EXISTS ix_chunks_content_tsvector_gin ON chunks "
                "USING gin (to_tsvector('simple', content))"
            )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_chunks_content_tsvector_gin")
    op.drop_index("ix_chunks_embedding_hnsw", table_name="chunks", postgresql_using="hnsw")
    op.alter_column("chunks", "section", existing_type=sa.Text(), type_=sa.String(length=255))
    op.drop_column("papers", "parse_error")
    op.drop_column("papers", "parse_status")
