import { createServer } from "node:http";
import { mkdtemp, mkdir, rm } from "node:fs/promises";
import { randomUUID } from "node:crypto";
import { join, resolve } from "node:path";
import { tmpdir } from "node:os";
import { setTimeout as sleep } from "node:timers/promises";
import { ServiceManager } from "../../../apps/desktop/service/manager";
import { DiagnosticLog } from "../../../apps/desktop/main/diagnostics";
import { CoreClient } from "../../../apps/desktop/transport/http";
import type { OperationId } from "../../../packages/client-sdk/generated/operation-types";
import {
  record,
  records,
  text,
  number,
  type RecordValue,
} from "../../../packages/client-core/records";

// Use the model's actual tool catalog and receipts. A named review cannot be
// completed by returning a canned chat answer without any observations.
type Inspection = { path: string; quote: string };

function inspectionCall(input: RecordValue, { path, quote }: Inspection) {
  const messages = records(input.messages);
  const offered = records(input.tools).map((tool) =>
    text(record(tool.function).name),
  );
  const action = (name: string, args: RecordValue) => ({
    index: 0,
    id: "call_" + name,
    type: "function",
    function: { name, arguments: JSON.stringify(args) },
  });
  const receipt = (name: string) =>
    messages.find(
      (message) =>
        message.role === "tool" && message.tool_call_id === "call_" + name,
    );
  if (receipt("submit_verification")) return;
  const source = receipt("read_file");
  if (!source && offered.includes("read_file")) {
    return action("read_file", { path, start_line: 1, max_lines: 1 });
  }
  if (!offered.includes("submit_verification") || !source) return;
  // The reviewer's identifiers belong to this assignment. Never infer one
  // from an earlier message, a tool description or a developer's report.
  const payload = (value: unknown) => {
    const raw = typeof value === "string" ? value : text(records(value)[0]?.text);
    return raw.startsWith("{") ? record(JSON.parse(raw)) : {};
  };
  const assigned = records(payload(messages[1]?.content).assigned);
  const criterion = assigned.length === 1 && text(assigned[0].criterion_id);
  const read = payload(source.content);
  if (criterion && read.path === path && text(read.text).includes(quote)) {
    return action("submit_verification", {
      observations: [
        {
          criterion_id: criterion,
          finding: quote,
          citations: [{ path, start_line: 1, quote }],
        },
      ],
    });
  }
}

async function modelFixture() {
  let inspection: Inspection | undefined;
  const requests: RecordValue[] = [];
  const server = createServer(async (req, res) => {
    let body = "";
    for await (const chunk of req) body += chunk.toString();
    const value = JSON.parse(body);
    requests.push(value);
    const title = JSON.stringify(value.messages).includes(
      "Generate a concise conversation title",
    );
    const intent = JSON.stringify(value.response_format ?? {}).includes(
      "IntentDecision",
    );
    const content = title
      ? '{"title":"Desktop session title"}'
      : intent
        ? JSON.stringify({
            intent: "question",
            complexity: "simple",
            estimated_files: 0,
            needs_verification: false,
            reason: "The fixture asks for a transport response.",
            task_constraint: {
              action: "keep",
              evidence: "",
              write_scope: null,
              release_ids: [],
              question: "",
            },
          })
        : "## Desktop transport\n\nA response from the local protocol fixture.\n\n```typescript\nconst verified = true;\n```\n";
    const common = {
      id: "chatcmpl-studio",
      created: 1789171200,
      model: "studio-model",
    };
    const tool =
      inspection && !title && !intent
        ? inspectionCall(value, inspection)
        : undefined;
    if (tool) {
      const delta = { role: "assistant", tool_calls: [tool] };
      const result = {
        ...common,
        object: "chat.completion.chunk",
        choices: [{ index: 0, delta, finish_reason: "tool_calls" }],
        usage: { prompt_tokens: 50, completion_tokens: 25, total_tokens: 75 },
      };
      res.writeHead(200, { "content-type": "text/event-stream" });
      res.end(`data: ${JSON.stringify(result)}\n\ndata: [DONE]\n\n`);
    } else if (value.stream) {
      res.writeHead(200, { "content-type": "text/event-stream" });
      for (const chunk of title || intent
        ? [content]
        : [content.slice(0, 24), content.slice(24, 55), content.slice(55)]) {
        res.write(
          `data: ${JSON.stringify({ ...common, object: "chat.completion.chunk", choices: [{ index: 0, delta: { role: "assistant", content: chunk }, finish_reason: null }] })}\n\n`,
        );
        await sleep(100);
      }
      res.end(
        `data: ${JSON.stringify({ ...common, object: "chat.completion.chunk", choices: [{ index: 0, delta: {}, finish_reason: "stop" }], usage: { prompt_tokens: 50, completion_tokens: 25, total_tokens: 75 } })}\n\ndata: [DONE]\n\n`,
      );
    } else {
      res.writeHead(200, { "content-type": "application/json" });
      res.end(
        JSON.stringify({
          ...common,
          object: "chat.completion",
          choices: [
            {
              index: 0,
              message: { role: "assistant", content },
              finish_reason: "stop",
            },
          ],
          usage: { prompt_tokens: 5, completion_tokens: 2, total_tokens: 7 },
        }),
      );
    }
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  return {
    requests,
    inspect: (source: Inspection) => {
      inspection = source;
    },
    endpoint: `http://127.0.0.1:${(server.address() as { port: number }).port}/v1`,
    close: () =>
      new Promise<void>((resolve) => {
        server.closeAllConnections();
        server.close(() => resolve());
      }),
  };
}

export async function coreFixture() {
  const root = await mkdtemp(join(tmpdir(), "studio-protocol-"));
  const model = await modelFixture();
  const paths = {
    runtime: resolve("desktop-resources/core-runtime"),
    dataDir: join(root, "data"),
    logPath: join(root, "core.log"),
    diagnosticPath: join(root, "desktop.log"),
    configPath: join(root, "connection.json"),
    userData: join(root, "browser"),
  };
  const log = new DiagnosticLog(paths.diagnosticPath);
  const manager = new ServiceManager(paths, log);
  const previous = {
    ZEEK_USER_HOME: process.env.ZEEK_USER_HOME,
    STUDIO_TEST_KEY: process.env.STUDIO_TEST_KEY,
  };
  process.env.ZEEK_USER_HOME = join(root, "isolated-home");
  process.env.STUDIO_TEST_KEY = "local-protocol-fixture";
  let endpoint: string;
  try {
    endpoint = (await manager.connect()).endpoint;
  } catch (error) {
    await manager.shutdown();
    await model.close();
    await rm(root, { recursive: true, force: true });
    throw error;
  } finally {
    for (const [key, value] of Object.entries(previous)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
  }
  const client = new CoreClient(endpoint!);
  async function call(
    operation: OperationId,
    body?: unknown,
    path: Record<string, string> = {},
    version?: number,
  ) {
    return record(
      (
        await client.request(
          {
            request_id: randomUUID(),
            operation,
            path,
            query: {},
            headers: version ? { "If-Match": `"${version}"` } : {},
            ...(body === undefined ? {} : { body }),
          },
          new AbortController().signal,
        )
      ).data,
    );
  }
  async function until(
    operation: OperationId,
    path: Record<string, string>,
    accept: (value: RecordValue) => boolean,
    timeout = 30000,
  ) {
    const deadline = Date.now() + timeout;
    let value: RecordValue = {};
    while (Date.now() < deadline) {
      value = await call(operation, undefined, path);
      if (accept(value)) return value;
      await sleep(100);
    }
    throw new Error(
      `The ${operation} fixture did not settle: ${JSON.stringify({ status: value.status, error: value.error })}`,
    );
  }
  const settled = (id: string) =>
    until("getRun", { run_id: id }, (value) =>
      [
        "succeeded",
        "failed",
        "cancelled",
        "waiting_input",
        "waiting_approval",
        "paused",
        "recovery_required",
      ].includes(text(value.status)),
    );
  async function configureModel() {
    const credential = await call("createCredential", {
      source: "env",
      kind: "provider_api_key",
      env_var: "STUDIO_TEST_KEY",
      write_scope: { scope: "user" },
    });
    const provider = await call("createProvider", {
      definition: {
        name: "Local desktop protocol fixture",
        protocol: "openai_chat",
        base_url: model.endpoint,
        credential_ref: credential.id,
        model_profiles: [
          {
            name: "studio-model",
            context_window_tokens: 32768,
            max_output_tokens: 2048,
            vision: false,
            tool_calling: true,
            structured_output: true,
            reasoning: false,
          },
        ],
      },
      write_scope: { scope: "user" },
      enabled: true,
    });
    const settings = await call("getServiceSettings");
    await call(
      "patchServiceSettings",
      {
        default_model_ref: `${provider.id}/studio-model`,
      },
      {},
      number(settings.version),
    );
  }
  async function startSession(
    message = "Return Markdown and a TypeScript example.",
    workspaceId?: string,
  ) {
    await mkdir(join(root, "project"), { recursive: true });
    const workspace = workspaceId
      ? { id: workspaceId }
      : await call("createWorkspace", {
          root_path: join(root, "project"),
          name: "Desktop protocol workspace",
        });
    return await call("createSessionFromMessage", {
      workspace_id: workspace.id,
      execution_mode: "trusted_local",
      input: { content_blocks: [{ type: "text", text: message }] },
    });
  }
  return {
    root,
    client,
    model,
    call,
    until,
    settled,
    configureModel,
    startSession,
    dispose: async () => {
      await manager.shutdown();
      await model.close();
      await log.flush();
      await rm(root, { recursive: true, force: true });
    },
  };
}
