# Repository workflow

- Commit each completed, verified logical change automatically, including documentation changes, unless the user explicitly requests otherwise. Record relevant verification in the completion report. Do not leave completed work uncommitted.
- Continue on the current branch. Creating or switching branches requires the user's explicit prior authorization; automatic commits do not authorize either operation.
- Keep commits scoped to the authorized work. A request to commit does not authorize pushing to a remote.
- Source code and code comments must be in English. Chinese is permitted in documentation. Code files must not exceed 1,500 lines.
- For a bug fix, first reproduce the failure with a meaningful test. Run affected tests during development; avoid repeating a full suite for the same batch. Documentation-only changes need no tests.
