---
status: current
reviewed: 2026-12-29
---

# Run an isolated MCP server in a Linux image

[简体中文](mcp-container.zh-CN.md) · [Handbook](../README.md)

Use this path for a stdio server installed in a trusted Linux image. The [CoreService](core-service.md) profile must select the image. A workspace cannot enable the engine, change the engine endpoint or opt into host execution.

**Scope.** MCP services expose tools from a selected image. Workspace commands run against a snapshot with separate publication rules. Review the limits of live engine testing at the end of this page.

| Goal | Read |
| --- | --- |
| Check local support | [Inspect the engine and image](#check-the-engine-and-image) |
| Try a read-only call | [Test profile](#configure-a-test-profile) → [Review and verify](#review-and-verify) |
| Allow limited networking | [Optional network access](#optional-network-access) |
| Run development commands | [Workspace commands](#workspace-commands) → [Verification scope](#verification-scope) |

## Prepare the image

Provide an already running local Docker-compatible Linux Engine with API v1.43. The service uses `npipe:////./pipe/docker_engine` on Windows or `unix:///var/run/docker.sock` on Unix. It never starts the engine or pulls an image. The final image must contain the approved MCP program, have no declared volumes and support unprivileged execution with a read-only root filesystem.

The example builds the [Rust guard](../../adapters/containers/native/src/bin/zeekagent-mcp-guard.rs) inside a Linux build stage. Use the repository root as the build context. Substitute your own preloaded, trusted Linux images for both stage names. Choose a current Rust compiler and a runtime with matching architecture and compatible system libraries. The guard uses only the Rust standard library.

~~~dockerfile
FROM local-approved-rust-builder AS guard
WORKDIR /build
COPY adapters/containers/native/src/bin/zeekagent-mcp-guard.rs src/bin/
COPY adapters/containers/native/src/container/guard.rs adapters/containers/native/src/container/relay.rs adapters/containers/native/src/container/export.rs src/container/
RUN ["rustc", "--edition", "2024", "-O", "-Dwarnings", "src/bin/zeekagent-mcp-guard.rs", "-o", "/build/zeekagent-mcp-guard"]

FROM local-approved-mcp-runtime
COPY --from=guard --chmod=0555 /build/zeekagent-mcp-guard /usr/local/libexec/zeekagent-mcp-guard
LABEL org.zeekagent.mcp.guard="1"
~~~

For reviewed network access, add `LABEL org.zeekagent.mcp.proxy="1"` to the final stage. Build in your controlled image pipeline. Inspect the installed image with `docker image inspect --format '{{.Id}}' your-local-image`. Keep the full `sha256:` image ID with 64 lowercase hexadecimal digits. A tag or repository digest cannot select this image for the service.

## Check the engine and image

~~~powershell
npm run core:cli -- sandbox status
npm run core:cli -- sandbox prepare --image your-local-image
~~~

The second command checks the local image and prints a configuration fragment. Use `--command` for workspace commands and `--routed` for controlled forwarding. Only the explicit CLI option `--pull` requests a download from the selected registry. Verify the source and pin a tag or digest before using it. These commands do not change Studio settings.

## Configure a test profile

Merge the following into the user profile's `config.yaml`. Replace the sample ID with the installed image ID. Leave unrelated settings intact.

~~~yaml
settings:
  sandbox:
    enabled: true
    image: "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
~~~

Merge this entry into `mcp.json` in the same profile. Replace the executable with its absolute path in the image. Pass arguments separately. For a required credential, use an explicit reference such as `"env": {"API_TOKEN": "$PROJECT_TOKEN"}` and make the variable available to the service.

~~~json
{
  "schema_version": "1.0",
  "mcpServers": {
    "project-tools": {
      "enabled": true,
      "transport": "stdio",
      "execution_mode": "isolated",
      "command": "/usr/local/bin/project-mcp",
      "args": [],
      "env": {},
      "cwd": "/workspace",
      "workspace_access": "workspace_readonly",
      "network_targets": []
    }
  }
}
~~~

The service starts the guard and tool under different non-root identities. The default tool UID and GID are both 1000. The default limits are one CPU, 512 MiB of memory, 128 processes and 64 MiB of temporary space under `/tmp`. The guard populates `/workspace` from the session's verified base snapshot or an empty tree for a session with no workspace. A subdirectory selected by `cwd` must already exist in that snapshot. `workspace_full` permits writes to this temporary copy only when the session and effective agent allow them. Closing the connection discards those changes. The service never mounts the host workspace or engine socket.

## Review and verify

1. In an isolated session request a connection to `project-tools`. Inspect the startup approval for the image ID, snapshot, access level and exact network targets. No engine request should occur before approval.
2. Approve startup only for the intended session. Check that the connection becomes `ready`, inspect the discovered tools and enable only those you trust. An approved catalog can expose a tool name to another eligible session. That session needs its own startup review. Tool calls require separate authorization.
3. Close the connection and check for `disconnected`. A new connection gets a new environment ID. If ownership cannot be confirmed, inspect the `operation_result_unknown` diagnostic and the [recovery guide](recovery.md) before retrying. Never delete a container based on its name alone.

## Optional network access

The container uses `NetworkMode=none`. With the proxy label and explicit `network_targets`, the service supplies HTTP proxy variables for a loopback listener inside the image. The following example is the value of that field. Substitute the exact approved destination.

~~~json
[
  {
    "host": "api.example.invalid",
    "port": 443,
    "allow_private": false
  }
]
~~~

Proxy-aware HTTP and CONNECT clients can reach that host and port. The host verifies permission again and connects to a checked address. Private addresses require an explicit grant for that destination. Link-local addresses remain blocked.

The default `settings.sandbox.network_limits` allow 10 simultaneous connections, 64 MiB total across both directions and a 30-second idle timeout. A missing proxy capability, unavailable engine or missing image blocks startup. Review the job diagnostics before changing the profile.

## Workspace commands

The same approved base image can provide Linux commands on the Windows host. Install the programs in the image and add `LABEL org.zeekagent.command.guard="1"` alongside the MCP guard label. Each command gets a new, unprivileged copy. The workspace tool accepts a program and arguments or a literal `sh` or `bash` command. The minimal harness accepts only direct arguments and requires `target: "workspace"`. An isolated session has no automatic fallback to the host, a local validation process or an embedded browser.

| Point in time | What CoreService checks |
| --- | --- |
| Before launch | The main agent, effective write permission, workspace ownership, immutable image and input manifest must agree. Pending approvals cannot follow changed files. |
| During execution | The guard needs a live lease. Network destinations are checked separately, including the exact issued grant. A private target requires a one-time decision. |
| After exit | Only the guard can return a file snapshot. Up to 256 changed files of at most 4 MiB each can be published after rechecking the original input and authority. A nonzero exit remains a failed command even if files changed. |
| After interruption | A timeout, cancellation or output limit cannot publish files. Unconfirmed or partial effects stay pending reconciliation. Cleanup compares the database epoch, session, operation, image and environment labels. An operator note cannot stand in for removal or a successful exit. |

The program can use `/workspace` and temporary storage inside the image. Empty-directory-only edits and unsupported file types cannot be published. Keep the source and working copy available until interrupted changes have been checked.

## Verification scope

The implementation was tested with an in-memory Engine, synthetic workspaces, local loopback clients and a Linux-target Rust metadata check of the guard. The Linux binary was not linked or run, and the Dockerfile and real Engine behavior were not tested. Validate the complete path in a disposable profile on your target engine before using real data.
