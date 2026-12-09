from collections.abc import AsyncGenerator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from common.config import settings
from common.db.models import MULTILINGUAL_FTS_EXPRESSION, Base
from common.schemas.health import ComponentHealth, ComponentStatus

engine = create_async_engine(settings.database_url, echo=False, pool_pre_ping=True)
async_session_factory = async_sessionmaker(engine, expire_on_commit=False)


async def init_db() -> None:
    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(
            text(
                "ALTER TABLE topics ADD COLUMN IF NOT EXISTS lease_owner UUID, "
                "ADD COLUMN IF NOT EXISTS lease_until TIMESTAMPTZ, "
                "ADD COLUMN IF NOT EXISTS execution_data JSONB, "
                "ADD COLUMN IF NOT EXISTS execution_error TEXT"
            )
        )
        await conn.execute(text("ALTER TABLE topics ADD COLUMN IF NOT EXISTS year_from INTEGER"))
        await conn.execute(text("ALTER TABLE topics ADD COLUMN IF NOT EXISTS year_to INTEGER"))
        await conn.execute(
            text(
                "ALTER TABLE topics ADD COLUMN IF NOT EXISTS "
                'languages JSONB NOT NULL DEFAULT \'["ru", "en"]\'::jsonb'
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE topics ADD COLUMN IF NOT EXISTS "
                "publication_types JSONB NOT NULL DEFAULT '[]'::jsonb"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE topics ADD COLUMN IF NOT EXISTS "
                "found_raw_count INTEGER NOT NULL DEFAULT 0"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE topics ADD COLUMN IF NOT EXISTS "
                "ranking_weights JSONB NOT NULL DEFAULT "
                '\'{"novelty": 0.25, "verifiability": 0.25, '
                '"expected_effect": 0.25, "verification_cost": 0.25}\'::jsonb'
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE papers ADD COLUMN IF NOT EXISTS "
                "parse_status VARCHAR(32) NOT NULL DEFAULT 'pending'"
            )
        )
        await conn.execute(text("ALTER TABLE papers ADD COLUMN IF NOT EXISTS parse_error TEXT"))
        await conn.execute(
            text(
                "ALTER TABLE hypotheses ADD COLUMN IF NOT EXISTS "
                "addressed_gap_id UUID REFERENCES topic_gaps(id) ON DELETE SET NULL"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_hypotheses_addressed_gap_id "
                "ON hypotheses (addressed_gap_id)"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE hypotheses ADD COLUMN IF NOT EXISTS "
                "score_breakdown JSONB NOT NULL DEFAULT '{}'::jsonb"
            )
        )
        await conn.execute(text("ALTER TABLE chunks ALTER COLUMN section TYPE text"))
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_chunks_embedding_hnsw "
                "ON chunks USING hnsw (embedding vector_cosine_ops)"
            )
        )
        await conn.execute(
            text(
                "DO $$ "
                "BEGIN "
                "IF EXISTS ("
                "SELECT 1 FROM pg_indexes "
                "WHERE tablename = 'chunks' "
                "AND indexname = 'ix_chunks_content_tsvector_gin' "
                "AND indexdef NOT LIKE '%russian%'"
                ") THEN "
                "DROP INDEX ix_chunks_content_tsvector_gin; "
                "END IF; "
                "END $$;"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_chunks_content_tsvector_gin "
                f"ON chunks USING gin ({MULTILINGUAL_FTS_EXPRESSION})"
            )
        )


async def close_db() -> None:
    await engine.dispose()


async def check_db_health() -> tuple[ComponentHealth, ComponentHealth]:
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
            ext_res = await conn.execute(
                text("SELECT extname FROM pg_extension WHERE extname = 'vector'")
            )
            has_vector = ext_res.scalar_one_or_none() == "vector"

        pg_health = ComponentHealth(status=ComponentStatus.UP)
        vec_health = (
            ComponentHealth(status=ComponentStatus.UP)
            if has_vector
            else ComponentHealth(status=ComponentStatus.DOWN, detail="pgvector extension missing")
        )
        return pg_health, vec_health
    except Exception as exc:
        err = ComponentHealth(status=ComponentStatus.DOWN, detail=str(exc))
        return err, err


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_factory() as session:
        yield session
