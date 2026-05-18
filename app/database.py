from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import settings


logger = logging.getLogger("admit_card_app")


class Base(DeclarativeBase):
    pass


engine_kwargs: dict[str, object] = {
    "echo": settings.debug,
    "future": True,
}

if settings.database_url.startswith("sqlite"):
    engine_kwargs["connect_args"] = {"check_same_thread": False}
else:
    engine_kwargs.update(
        {
            "pool_size": settings.db_pool_size,
            "max_overflow": settings.db_max_overflow,
            "pool_recycle": settings.db_pool_recycle_seconds,
            "pool_pre_ping": True,
        }
    )

engine = create_async_engine(settings.database_url, **engine_kwargs)
async_session_factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_factory() as session:
        yield session


async def init_db() -> None:
    from app import models  # noqa: F401

    last_error: Exception | None = None

    for attempt in range(1, settings.db_startup_max_attempts + 1):
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
                dialect_name = connection.dialect.name
                if dialect_name == "sqlite":
                    table_info = await connection.execute(text("PRAGMA table_info(candidates)"))
                    candidate_columns = {row[1] for row in table_info.fetchall()}
                else:
                    column_info = await connection.execute(
                        text(
                            """
                            SELECT column_name
                            FROM information_schema.columns
                            WHERE table_name = 'candidates'
                            """
                        )
                    )
                    candidate_columns = {row[0] for row in column_info.fetchall()}

                if "photo_path" not in candidate_columns:
                    await connection.execute(text("ALTER TABLE candidates ADD COLUMN photo_path VARCHAR(255)"))
                if "native_of_up" not in candidate_columns:
                    await connection.execute(
                        text("ALTER TABLE candidates ADD COLUMN native_of_up VARCHAR(3) DEFAULT 'Yes'")
                    )
            logger.info("Database initialization succeeded on attempt %s", attempt)
            return
        except Exception as exc:
            last_error = exc
            logger.warning(
                "Database initialization attempt %s/%s failed: %s",
                attempt,
                settings.db_startup_max_attempts,
                exc,
            )
            if attempt == settings.db_startup_max_attempts:
                break
            await asyncio.sleep(settings.db_startup_retry_delay_seconds)

    assert last_error is not None
    raise last_error


async def ping_database() -> None:
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))
