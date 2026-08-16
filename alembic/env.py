import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config
from sqlmodel import SQLModel

from src.database import DATABASE_URL

# Import model modules here so autogenerate can detect schema changes.
import src.models.sqlmodels.user  # noqa: F401

import src.models.sqlmodels.request_type  # noqa: F401
import src.models.sqlmodels.request_category  # noqa: F401
import src.models.sqlmodels.department  # noqa: F401
import src.models.sqlmodels.administrator  # noqa: F401
import src.models.sqlmodels.request  # noqa: F401
import src.models.sqlmodels.request_file  # noqa: F401
import src.models.sqlmodels.petition  # noqa: F401
import src.models.sqlmodels.department_staff  # noqa: F401
import src.models.sqlmodels.request_review_status_history  # noqa: F401
import src.models.sqlmodels.request_resolution_status_history  # noqa: F401
import src.models.sqlmodels.request_department_assignment_history  # noqa: F401

config = context.config

# Escape % so configparser interpolation does not break on URL-encoded chars
config.set_main_option("sqlalchemy.url", DATABASE_URL.replace("%", "%%"))

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = SQLModel.metadata


def run_migrations_offline() -> None:
    """Run migrations without a DB connection, emitting SQL to stdout."""
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Run migrations against the live database over the async engine."""
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
