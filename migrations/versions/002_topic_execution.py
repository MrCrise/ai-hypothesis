"""Durable ownership and stage checkpoints for topic execution."""

from alembic import op

revision = "002_topic_execution"
down_revision = "001_ingestion_pipeline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE topics ADD COLUMN IF NOT EXISTS lease_owner UUID, "
        "ADD COLUMN IF NOT EXISTS lease_until TIMESTAMPTZ, "
        "ADD COLUMN IF NOT EXISTS execution_data JSONB, "
        "ADD COLUMN IF NOT EXISTS execution_error TEXT"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE topics DROP COLUMN IF EXISTS execution_error, "
        "DROP COLUMN IF EXISTS execution_data, "
        "DROP COLUMN IF EXISTS lease_until, "
        "DROP COLUMN IF EXISTS lease_owner"
    )
