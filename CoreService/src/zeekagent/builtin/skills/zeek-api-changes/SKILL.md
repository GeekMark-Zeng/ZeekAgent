---
name: zeek-api-changes
description: Change public APIs, request/response schemas, protocol adapters, or dependency integrations.
when_to_use: Change public APIs, request/response schemas, protocol adapters, or dependency integrations.
metadata:
  revision: "zeek.skills/1"
---
# Public contracts and integration changes

Identify existing callers, documented contracts, supported versions, and compatibility promises.
Inspect the installed or officially documented dependency interface before relying on an
unfamiliar or version-sensitive API. Prefer supported library facilities over a custom protocol.

Before editing, enumerate the changed observable behavior: method/path, required fields,
nullable versus omitted values, defaults, enum members, errors, streaming order, pagination,
idempotency, and version preconditions. Focus on the dimensions affected by this change.

Implement matching request validation, response projection, and failure behavior. Preserve
authorization and cancellation boundaries. Do not silently discard unsupported parameters or
claim unsupported capabilities. Do not retry an external mutation with an unknown outcome.

Update human-facing API documentation, machine schemas, examples, and the relevant client
contract tests together. Record breaking changes and migration steps, including enum additions
that may break strict clients. Keep old inputs compatible where promised and verify the
affected success and error cases with independent expectations.

For dependency upgrades, inspect the actual version change, lock dependencies reproducibly,
and exercise the integration boundary. Do not combine an unrelated migration or broad rewrite.
Publication, deployment, and external messages still require existing user authorization.

