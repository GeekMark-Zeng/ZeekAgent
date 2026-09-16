---
name: zeek-data-migrations
description: Design or implement persistent schema changes, data migrations, backups, and rollback.
when_to_use: Design or implement persistent schema changes, data migrations, backups, and rollback.
metadata:
  revision: "zeek.skills/1"
---
# Persistent data changes

Inspect the current schema, migration history, data ownership, and deployed compatibility
requirements. Identify what can be changed transactionally and what has external side effects.
Do not infer production access or permission to apply a migration from a request to design it.

Define preconditions, source and target versions, invariants, and what happens if the process
stops at each boundary. Prefer the project's existing migration framework and locking pattern.
For destructive changes, describe how data is preserved or explicitly removed under the
authorized scope. Do not invent a rollback for an irreversible operation.

Use realistic representative records to verify upgrade, unchanged data, constraints and failure
behavior. Check rerun/idempotency where required. A newly empty database is not sufficient
evidence for migrating an existing one. Keep an independently verified backup and recovery
path for any live application; restoring a database does not undo files or remote effects.

Verify old/new reader compatibility where promised. Keep migration state and application
publication consistent. An unknown external effect requires reconciliation before retry.
Record exact commands and versions, actual results, interruption handling, and remaining
environment-specific acceptance. Do not apply changes to a user's production database as a test.

