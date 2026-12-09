import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from provena.persistence.models import Base

config = context.config
if config.config_file_name:
    fileConfig(config.config_file_name)
config.set_main_option("sqlalchemy.url", os.environ.get("DATABASE_URL", config.get_main_option("sqlalchemy.url")))
target_metadata = Base.metadata


def include_object(obj, name, type_, reflected, compare_to):
    # Partial HNSW expression indexes (migration f3a9c5d7e124) cannot be declared on the
    # model, so autogenerate must not propose dropping them.
    return not (type_ == "index" and reflected and name and name.startswith("ix_claim_embedding_hnsw_"))


def run_migrations_offline():
    context.configure(url=config.get_main_option("sqlalchemy.url"), target_metadata=target_metadata, literal_binds=True, include_object=include_object)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    connectable = engine_from_config(config.get_section(config.config_ini_section), prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, include_object=include_object)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
