from alembic import context
from sqlalchemy import text

import app.db_models  # noqa: F401
from app.core.db import SCHEMA, Base, engine

target_metadata = Base.metadata


def run() -> None:
    with engine.connect() as conn:
        conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}"))
        conn.commit()
        context.configure(connection=conn, target_metadata=target_metadata, include_schemas=True,
                          version_table_schema=SCHEMA, compare_type=True,
                          include_object=lambda obj, name, type_, reflected, compare_to:
                          (obj.schema == SCHEMA) if type_ == "table" else True)
        with context.begin_transaction():
            context.run_migrations()


run()
