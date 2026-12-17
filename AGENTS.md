# Repository workflow

- Commit each completed, verified logical change automatically, including documentation changes, unless the user explicitly requests otherwise. Record relevant verification in the completion report. Do not leave completed work uncommitted.
- Continue on the current branch. Creating or switching branches requires the user's explicit prior authorization; automatic commits do not authorize either operation.
- Keep commits scoped to the authorized work. A request to commit does not authorize pushing to a remote.
- Source code and code comments must be in English. Chinese is permitted in documentation. Code files must not exceed 1,500 lines.
- For a bug fix, first reproduce the failure with a meaningful test. Run affected tests during development; avoid repeating a full suite for the same batch. Documentation-only changes need no tests.

## Database revision changes

- When changing the database revision or framework compatibility, include the existing local Studio development database (`%LOCALAPPDATA%\dev.zeekagent.studio\core-dev`) in the same task by default. Do not wait for a separate user request. Keep migrations out of client startup.
- Follow [Studio development](Docs/guides/studio-development.md). Verify the migration with an isolated test database, safely stop the development service, refresh the bundled runtime and upgrade the existing database offline with that runtime. Never replace it with an empty database. If it is already current, verify it without rewriting it.
- Before declaring completion, verify the target revision, data integrity and existing workspaces, sessions and checkpoints in Studio. Report any blocker. After verification, remove obsolete migration copies from this development directory once no recovery or rollback depends on them. Preserve user backups, unrelated profiles and any copy whose purpose or continued need is uncertain.
