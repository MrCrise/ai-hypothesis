"""Initial full database schema and multilingual chunk indexes.

Revision ID: 001_ingestion_pipeline
Revises:
Create Date: 2026-11-19 03:55:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op
from common.db.models import MULTILINGUAL_FTS_EXPRESSION
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "001_ingestion_pipeline"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DEFAULT_RANKING_WEIGHTS_SQL = (
    '\'{"novelty": 0.25, "verifiability": 0.25, '
    '"expected_effect": 0.25, "verification_cost": 0.25}\'::jsonb'
)


def _create_all_tables(existing_tables: set[str], inspector: sa.Inspector | None) -> None:
    if "users" not in existing_tables:
        op.create_table(
            "users",
            sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
            sa.Column("username", sa.String(length=128), nullable=False),
            sa.Column("password_hash", sa.String(length=256), nullable=False),
            sa.Column("role", sa.String(length=32), nullable=False, server_default="researcher"),
            sa.Column(
                "can_view_internal",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            ),
        )
        op.create_index("ix_users_username", "users", ["username"], unique=True)

    if "topics" not in existing_tables:
        op.create_table(
            "topics",
            sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
            sa.Column("query", sa.Text(), nullable=False),
            sa.Column("stage", sa.String(length=64), nullable=False, server_default="planning"),
            sa.Column(
                "search_plan",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'{}'::jsonb"),
            ),
            sa.Column("year_from", sa.Integer(), nullable=True),
            sa.Column("year_to", sa.Integer(), nullable=True),
            sa.Column(
                "languages",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text('\'["ru", "en"]\'::jsonb'),
            ),
            sa.Column(
                "publication_types",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'[]'::jsonb"),
            ),
            sa.Column(
                "found_raw_count",
                sa.Integer(),
                nullable=False,
                server_default=sa.text("0"),
            ),
            sa.Column(
                "ranking_weights",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text(DEFAULT_RANKING_WEIGHTS_SQL),
            ),
            sa.Column(
                "snapshot_frozen",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            ),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
        )
    elif inspector is not None:
        topic_cols = {c["name"] for c in inspector.get_columns("topics")}
        if "year_from" not in topic_cols:
            op.add_column("topics", sa.Column("year_from", sa.Integer(), nullable=True))
        if "year_to" not in topic_cols:
            op.add_column("topics", sa.Column("year_to", sa.Integer(), nullable=True))
        if "languages" not in topic_cols:
            op.add_column(
                "topics",
                sa.Column(
                    "languages",
                    postgresql.JSONB(astext_type=sa.Text()),
                    nullable=False,
                    server_default=sa.text('\'["ru", "en"]\'::jsonb'),
                ),
            )
        if "publication_types" not in topic_cols:
            op.add_column(
                "topics",
                sa.Column(
                    "publication_types",
                    postgresql.JSONB(astext_type=sa.Text()),
                    nullable=False,
                    server_default=sa.text("'[]'::jsonb"),
                ),
            )
        if "found_raw_count" not in topic_cols:
            op.add_column(
                "topics",
                sa.Column(
                    "found_raw_count",
                    sa.Integer(),
                    nullable=False,
                    server_default=sa.text("0"),
                ),
            )
        if "ranking_weights" not in topic_cols:
            op.add_column(
                "topics",
                sa.Column(
                    "ranking_weights",
                    postgresql.JSONB(astext_type=sa.Text()),
                    nullable=False,
                    server_default=sa.text(DEFAULT_RANKING_WEIGHTS_SQL),
                ),
            )

    if "papers" not in existing_tables:
        op.create_table(
            "papers",
            sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
            sa.Column("doi", sa.String(length=255), nullable=True),
            sa.Column("title", sa.Text(), nullable=False),
            sa.Column(
                "authors",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'[]'::jsonb"),
            ),
            sa.Column("year", sa.Integer(), nullable=True),
            sa.Column("source", sa.String(length=128), nullable=False),
            sa.Column("abstract", sa.Text(), nullable=True),
            sa.Column("access_status", sa.String(length=32), nullable=False),
            sa.Column("s3_key", sa.String(length=512), nullable=True),
            sa.Column("parsed_structure", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
            sa.Column(
                "parse_status",
                sa.String(length=32),
                nullable=False,
                server_default="pending",
            ),
            sa.Column("parse_error", sa.Text(), nullable=True),
        )
        op.create_index("ix_papers_doi", "papers", ["doi"], unique=True)
    elif inspector is not None:
        paper_cols = {c["name"] for c in inspector.get_columns("papers")}
        if "parse_status" not in paper_cols:
            op.add_column(
                "papers",
                sa.Column(
                    "parse_status",
                    sa.String(length=32),
                    nullable=False,
                    server_default="pending",
                ),
            )
        if "parse_error" not in paper_cols:
            op.add_column("papers", sa.Column("parse_error", sa.Text(), nullable=True))

    if "topic_papers" not in existing_tables:
        op.create_table(
            "topic_papers",
            sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
            sa.Column(
                "topic_id",
                sa.Uuid(),
                sa.ForeignKey("topics.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "paper_id",
                sa.Uuid(),
                sa.ForeignKey("papers.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("is_relevant", sa.Boolean(), nullable=True),
            sa.Column("relevance_reason", sa.Text(), nullable=True),
            sa.Column(
                "manual_override",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            ),
            sa.UniqueConstraint("topic_id", "paper_id", name="uq_topic_paper"),
        )
        op.create_index("ix_topic_papers_topic_id", "topic_papers", ["topic_id"])
        op.create_index("ix_topic_papers_paper_id", "topic_papers", ["paper_id"])

    if "chunks" not in existing_tables:
        op.create_table(
            "chunks",
            sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
            sa.Column(
                "paper_id",
                sa.Uuid(),
                sa.ForeignKey("papers.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("section", sa.Text(), nullable=False, server_default="Без раздела"),
            sa.Column("page", sa.Integer(), nullable=True),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("embedding", Vector(1024), nullable=False),
        )
        op.create_index("ix_chunks_paper_id", "chunks", ["paper_id"])
        op.create_index(
            "ix_chunks_embedding_hnsw",
            "chunks",
            ["embedding"],
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        )
        op.execute(
            "CREATE INDEX IF NOT EXISTS ix_chunks_content_tsvector_gin "
            f"ON chunks USING gin ({MULTILINGUAL_FTS_EXPRESSION})"
        )
    elif inspector is not None:
        chunk_cols = {c["name"] for c in inspector.get_columns("chunks")}
        if "section" in chunk_cols:
            op.alter_column(
                "chunks",
                "section",
                type_=sa.Text(),
                server_default="Без раздела",
                existing_nullable=False,
            )

        indices = {idx["name"] for idx in inspector.get_indexes("chunks")}
        if "ix_chunks_embedding_hnsw" not in indices:
            op.create_index(
                "ix_chunks_embedding_hnsw",
                "chunks",
                ["embedding"],
                postgresql_using="hnsw",
                postgresql_ops={"embedding": "vector_cosine_ops"},
            )
        op.execute("DROP INDEX IF EXISTS ix_chunks_content_tsvector_gin")
        op.execute(
            "CREATE INDEX ix_chunks_content_tsvector_gin "
            f"ON chunks USING gin ({MULTILINGUAL_FTS_EXPRESSION})"
        )

    if "topic_overviews" not in existing_tables:
        op.create_table(
            "topic_overviews",
            sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
            sa.Column(
                "topic_id",
                sa.Uuid(),
                sa.ForeignKey("topics.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("summary", sa.Text(), nullable=True),
            sa.Column(
                "subtopics",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'[]'::jsonb"),
            ),
            sa.Column(
                "established_findings",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'[]'::jsonb"),
            ),
            sa.Column(
                "contradictions",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'[]'::jsonb"),
            ),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
        )
        op.create_index("ix_topic_overviews_topic_id", "topic_overviews", ["topic_id"], unique=True)

    if "topic_gaps" not in existing_tables:
        op.create_table(
            "topic_gaps",
            sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
            sa.Column(
                "topic_id",
                sa.Uuid(),
                sa.ForeignKey("topics.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("gap_type", sa.String(length=64), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column(
                "evidence_chunk_ids",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'[]'::jsonb"),
            ),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
        )
        op.create_index("ix_topic_gaps_topic_id", "topic_gaps", ["topic_id"])

    if "hypotheses" not in existing_tables:
        op.create_table(
            "hypotheses",
            sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
            sa.Column(
                "topic_id",
                sa.Uuid(),
                sa.ForeignKey("topics.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "addressed_gap_id",
                sa.Uuid(),
                sa.ForeignKey("topic_gaps.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
            sa.Column("rank_score", sa.Float(), nullable=False, server_default=sa.text("0.0")),
            sa.Column(
                "score_breakdown",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'{}'::jsonb"),
            ),
            sa.Column(
                "expert_rejected",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            ),
            sa.Column("expert_comment", sa.Text(), nullable=True),
        )
        op.create_index("ix_hypotheses_topic_id", "hypotheses", ["topic_id"])
        op.create_index("ix_hypotheses_addressed_gap_id", "hypotheses", ["addressed_gap_id"])
    elif inspector is not None:
        hyp_cols = {c["name"] for c in inspector.get_columns("hypotheses")}
        if "addressed_gap_id" not in hyp_cols:
            op.add_column(
                "hypotheses",
                sa.Column(
                    "addressed_gap_id",
                    sa.Uuid(),
                    sa.ForeignKey("topic_gaps.id", ondelete="SET NULL"),
                    nullable=True,
                ),
            )
            op.create_index("ix_hypotheses_addressed_gap_id", "hypotheses", ["addressed_gap_id"])
        if "score_breakdown" not in hyp_cols:
            op.add_column(
                "hypotheses",
                sa.Column(
                    "score_breakdown",
                    postgresql.JSONB(astext_type=sa.Text()),
                    nullable=False,
                    server_default=sa.text("'{}'::jsonb"),
                ),
            )

    if "audit_logs" not in existing_tables:
        op.create_table(
            "audit_logs",
            sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
            sa.Column(
                "topic_id",
                sa.Uuid(),
                sa.ForeignKey("topics.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("stage", sa.String(length=64), nullable=False),
            sa.Column("model_version", sa.String(length=128), nullable=False),
            sa.Column("prompt_version", sa.String(length=128), nullable=False),
            sa.Column(
                "details",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'{}'::jsonb"),
            ),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
        )
        op.create_index("ix_audit_logs_topic_id", "audit_logs", ["topic_id"])


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    if context.is_offline_mode():
        _create_all_tables(set(), None)
        return

    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_tables = set(inspector.get_table_names())
    _create_all_tables(existing_tables, inspector)


def downgrade() -> None:
    op.drop_index("ix_audit_logs_topic_id", table_name="audit_logs")
    op.drop_table("audit_logs")

    op.drop_index("ix_hypotheses_addressed_gap_id", table_name="hypotheses")
    op.drop_index("ix_hypotheses_topic_id", table_name="hypotheses")
    op.drop_table("hypotheses")

    op.drop_index("ix_topic_gaps_topic_id", table_name="topic_gaps")
    op.drop_table("topic_gaps")

    op.drop_index("ix_topic_overviews_topic_id", table_name="topic_overviews")
    op.drop_table("topic_overviews")

    op.execute("DROP INDEX IF EXISTS ix_chunks_content_tsvector_gin")
    op.drop_index("ix_chunks_embedding_hnsw", table_name="chunks", postgresql_using="hnsw")
    op.drop_index("ix_chunks_paper_id", table_name="chunks")
    op.drop_table("chunks")

    op.drop_index("ix_topic_papers_paper_id", table_name="topic_papers")
    op.drop_index("ix_topic_papers_topic_id", table_name="topic_papers")
    op.drop_table("topic_papers")

    op.drop_index("ix_papers_doi", table_name="papers")
    op.drop_table("papers")

    op.drop_table("topics")

    op.drop_index("ix_users_username", table_name="users")
    op.drop_table("users")
