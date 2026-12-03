"""Entorno de Alembic: la URL sale de la configuración de la app (.env / DATABASE_URL)."""
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app import memory_models, models  # noqa: F401  (registra las tablas en Base.metadata)
from app.config import settings
from app.db import Base, normalizar_database_url

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

_url_mig = normalizar_database_url(settings.database_url)
config.set_main_option("sqlalchemy.url", _url_mig.replace("%", "%%"))
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(url=config.get_main_option("sqlalchemy.url"), target_metadata=target_metadata,
                      literal_binds=True, dialect_opts={"paramstyle": "named"}, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(config.get_section(config.config_ini_section, {}),
                                     prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
