import os
from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from api.main import app
from common.db.models import Base
from common.db.session import get_db_session
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


@pytest.fixture
async def sessions() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    url = os.getenv("CORPUS_SEARCH_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set CORPUS_SEARCH_TEST_DATABASE_URL for PostgreSQL/pgvector tests")
    admin = create_async_engine(url)
    schema = "test_topic_" + uuid4().hex
    async with admin.begin() as c:
        await c.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await c.execute(text(f"CREATE SCHEMA {schema}"))
    engine = create_async_engine(
        url, connect_args={"server_settings": {"search_path": f"{schema},public"}}
    )
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def db() -> AsyncIterator[AsyncSession]:
        async with factory() as session:
            yield session

    try:
        async with engine.begin() as c:
            await c.run_sync(Base.metadata.create_all, checkfirst=False)
        app.dependency_overrides[get_db_session] = db
        yield factory
    finally:
        app.dependency_overrides.pop(get_db_session, None)
        await engine.dispose()
        async with admin.begin() as c:
            await c.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        await admin.dispose()
