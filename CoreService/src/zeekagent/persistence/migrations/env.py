"""Run application migrations on the connection owned by the service."""

from alembic import context

from zeekagent.persistence.tables import metadata

connection = context.config.attributes["connection"]
context.configure(
    connection=connection,
    target_metadata=metadata,
    version_table="zeek_schema_version",
    transactional_ddl=True,
)
with context.begin_transaction():
    context.run_migrations()
