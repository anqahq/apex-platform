"""Alembic environment configuration."""

import asyncio
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.engine import Connection as SyncConnection
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context

# Import your models' Base and all models so Alembic can detect them
from apex.models.base import Base
# Import all models so Alembic can detect them for autogenerate
from apex.models.user import Organization, OrganizationMember, User  # noqa: F401
from apex.models.knowledge import Document, KnowledgeBase  # noqa: F401
from apex.models.tool import AgentTool, Tool  # noqa: F401
from apex.models.agent import Agent  # noqa: F401
from apex.models.schedule import AgentSchedule  # noqa: F401
from apex.models.connection import Connection  # noqa: F401
from apex.models.evaluation import (  # noqa: F401
    EvaluationJudgeConfig,
    EvaluationRun,
    EvaluationScore,
    SavedConversation,
)
from apex.models.model_ref import ModelRef  # noqa: F401
from apex.models.job import Job  # noqa: F401
from apex.core.config import settings
from apex.core.db_url import to_asyncpg_url

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Set the SQLAlchemy URL from settings
# Migrations run on the same asyncpg driver as the app
config.set_main_option("sqlalchemy.url", to_asyncpg_url(settings.database_url))

# add your model's MetaData object here
# for 'autogenerate' support
target_metadata = Base.metadata

# other values from the config, defined by the needs of env.py,
# can be acquired:
# my_important_option = config.get_main_option("my_important_option")
# ... etc.


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: SyncConnection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Create an async Engine and run migrations through a sync callback.

    Retries with exponential backoff on transient connection errors.
    """
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    max_retries = 5
    retry_delay = 2

    try:
        for attempt in range(max_retries):
            try:
                async with connectable.connect() as connection:
                    await connection.run_sync(do_run_migrations)
                if attempt > 0:
                    print(f"Migration succeeded on attempt {attempt + 1}", flush=True)
                return
            except (OperationalError, OSError) as e:
                error_msg = str(e).split("\n")[0]
                if attempt >= max_retries - 1:
                    print(
                        f"Failed to connect to database after {max_retries} attempts: {error_msg}",
                        flush=True,
                    )
                    raise
                wait_time = retry_delay * (2**attempt)
                print(
                    f"Database connection failed (attempt {attempt + 1}/{max_retries}): {error_msg}",
                    flush=True,
                )
                print(f"Retrying in {wait_time} seconds...", flush=True)
                await asyncio.sleep(wait_time)
    finally:
        await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
