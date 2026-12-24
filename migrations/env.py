import os

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.database import Base, normalize_database_url
from app import models  # noqa: F401 — register all mapped tables

config = context.config
target_metadata = Base.metadata


def database_url() -> str:
    url = os.getenv("DATABASE_URL")
    if url:
        # ConfigParser treats percent signs as interpolation markers.
        return normalize_database_url(url).replace("%", "%%")
    return config.get_main_option("sqlalchemy.url")


def run_migrations_offline() -> None:
    url = database_url()
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True,
                      dialect_opts={"paramstyle": "named"}, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    section = config.get_section(config.config_ini_section, {})
    section["sqlalchemy.url"] = database_url()
    connectable = engine_from_config(section, prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()
    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
