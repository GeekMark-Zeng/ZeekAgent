import type { ServiceEvent } from "../bridge/protocol";
import { record, records, text, number, type RecordValue } from "./records";
import { mergeRunInputs } from "./run-inputs";
import { reasoningDisplayData } from "./reasoning-timing";

function displayMessage(message: RecordValue) {
  const blocks = records(message.content_blocks);
  return blocks.some((block) => block.type === "reasoning")
    ? {
        ...message,
        content_blocks: blocks.map((block) =>
          block.type === "reasoning"
            ? { ...block, text: null, data: reasoningDisplayData(block.data) }
            : block,
        ),
      }
    : message;
}
const executing = (status: unknown) =>
  status === "running" || status === "cancelling";
export interface RunView {
  loaded: boolean;
  run: RecordValue;
  messages: RecordValue[];
  approvals: RecordValue[];
  questions: RecordValue[];
  inputs: RecordValue[];
  invocations: RecordValue[];
  events: ServiceEvent[];
  activeTools: ServiceEvent[];
  cursor: string;
  revision: number;
}
export class RunProjection {
  private view: RunView = {
    loaded: false,
    run: {},
    messages: [],
    approvals: [],
    questions: [],
    inputs: [],
    invocations: [],
    events: [],
    activeTools: [],
    cursor: "",
    revision: 0,
  };
  private listeners = new Set<() => void>();
  private sequence = 0;
  private deltas = new Map<string, number>();
  private notification: ReturnType<typeof setTimeout> | undefined;
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };
  snapshot = () => this.view;
  dispose() {
    clearTimeout(this.notification);
    this.notification = undefined;
  }
  replaceRun(run: RecordValue) {
    if (
      run.id === this.view.run.id &&
      number(run.version) >= number(this.view.run.version)
    )
      this.publish({
        run,
        ...(!executing(run.status) ||
        run.generation !== this.view.run.generation
          ? { activeTools: [] }
          : {}),
      });
  }
  private notify = () => {
    this.dispose();
    for (const listener of this.listeners) listener();
  };
  private publish(patch: Partial<RunView>, deferred = false) {
    this.view = { ...this.view, ...patch, revision: this.view.revision + 1 };
    if (!deferred) this.notify();
    else if (!this.notification)
      this.notification = setTimeout(this.notify, 50);
  }
  restore(snapshot: RecordValue) {
    this.sequence = number(snapshot.snapshot_version);
    this.deltas.clear();
    this.publish({
      loaded: true,
      run: record(snapshot.run),
      messages: records(snapshot.messages).map(displayMessage),
      approvals: records(snapshot.approvals),
      questions: records(snapshot.questions),
      inputs: records(snapshot.inputs),
      invocations: records(snapshot.invocations),
      cursor: text(snapshot.snapshot_cursor),
      events: [],
      activeTools: [],
    });
  }
  replaceMessage(message: RecordValue) {
    message = displayMessage(message);
    const existing = this.view.messages.find((m) => m.id === message.id);
    if (existing && number(existing.version) > number(message.version)) return;
    this.publish({
      messages: existing
        ? this.view.messages.map((m) => (m.id === message.id ? message : m))
        : [...this.view.messages, message],
    });
  }
  replaceCollection(
    key: "approvals" | "questions" | "inputs" | "invocations",
    rows: RecordValue[],
  ) {
    if (key === "inputs") {
      this.publish({ inputs: mergeRunInputs(this.view.inputs, rows) });
      return;
    }
    const merged = new Map(this.view[key].map((row) => [text(row.id), row]));
    for (const row of rows) {
      const existing = merged.get(text(row.id));
      if (!existing || number(row.version) >= number(existing.version))
        merged.set(text(row.id), row);
    }
    this.publish({
      [key]: [...merged.values()],
      ...(key === "invocations"
        ? {
            activeTools: this.view.activeTools.filter((event) => {
              const invocation = merged.get(text(event.invocation_id));
              return !invocation || executing(invocation.status);
            }),
          }
        : {}),
    });
  }
  apply(event: ServiceEvent, cursor: string): boolean {
    if (event.run_id !== this.view.run.id || event.sequence <= this.sequence)
      return false;
    this.sequence = event.sequence;
    const payload = event.payload;
    const heartbeat =
      event.type === "run.status" &&
      payload.status === this.view.run.status &&
      (event.generation ?? this.view.run.generation) ===
        this.view.run.generation;
    const patch: Partial<RunView> = {
      cursor,
      // Token fragments belong to messages. Heartbeats still update the run and
      // cursor, but must not displace meaningful output from the bounded log.
      events:
        event.type.endsWith(".delta") || heartbeat
          ? this.view.events
          : [...this.view.events, event].slice(-1000),
    };
    if (event.type === "tool.execution") {
      const remaining = this.view.activeTools.filter(
        (item) =>
          item.generation !== event.generation ||
          item.invocation_id !== event.invocation_id ||
          item.payload.tool_call_id !== payload.tool_call_id,
      );
      patch.activeTools =
        payload.status === "running"
          ? [
              ...remaining,
              {
                ...event,
                payload: {
                  tool_call_id: payload.tool_call_id,
                  tool_name: payload.tool_name,
                  status: payload.status,
                },
              },
            ]
          : remaining;
    }
    if (event.type === "run.finished" || event.type === "recovery.required")
      patch.activeTools = [];
    if (event.type === "attempt.finished")
      patch.activeTools = this.view.activeTools.filter(
        (tool) => tool.attempt_id !== (payload.attempt_id || event.attempt_id),
      );
    if (
      event.type === "subagent.event" &&
      payload.kind === "invocation" &&
      !executing(payload.status)
    )
      patch.activeTools = this.view.activeTools.filter(
        (tool) =>
          tool.invocation_id !== payload.invocation_id ||
          tool.generation !== event.generation,
      );
    if (
      ["message.delta", "reasoning.delta", "tool_call.delta"].includes(
        event.type,
      )
    ) {
      const messageId = text(payload.message_id);
      const blockId = text(payload.block_id);
      if (!messageId || !blockId) {
        this.publish(patch);
        return true;
      }
      const key = `${messageId}:${event.attempt_id || ""}:${blockId}`;
      const index = number(payload.delta_index, -1);
      if (index < 0 || index <= (this.deltas.get(key) ?? -1)) {
        this.publish(patch);
        return true;
      }
      this.deltas.set(key, index);
      const existing = this.view.messages.find(
        (message) => message.id === messageId,
      );
      if (
        existing &&
        ((existing.attempt_id && existing.attempt_id !== event.attempt_id) ||
          ["completed", "failed", "superseded"].includes(text(existing.status)))
      ) {
        this.publish(patch);
        return true;
      }
      const message = existing || {
        id: messageId,
        session_id: event.session_id,
        turn_id: event.turn_id,
        attempt_id: event.attempt_id,
        invocation_id: event.invocation_id,
        role: "assistant",
        status: "streaming",
        created_at: event.timestamp,
        content_blocks: [],
      };
      const blocks = records(message.content_blocks);
      const previous = blocks.find((block) => block.block_id === blockId);
      const isReasoning = event.type === "reasoning.delta";
      const timingData = isReasoning
        ? reasoningDisplayData({ reasoning_timing: payload.reasoning_timing })
        : null;
      if (isReasoning && previous?.type === "reasoning" && !timingData) {
        this.publish(patch, true);
        return true;
      }
      const isTool = event.type === "tool_call.delta";
      const block = {
        ...previous,
        block_id: blockId,
        type: isTool
          ? "tool_call"
          : event.type === "reasoning.delta"
            ? "reasoning"
            : "text",
        text:
          event.type === "reasoning.delta"
            ? null
            : (isTool && payload.arguments_reset ? "" : text(previous?.text)) +
              text(isTool ? payload.arguments_delta : payload.text),
        ...(isReasoning ? { data: timingData } : {}),
        ...(isTool
          ? {
              tool_name: payload.tool_name,
              tool_call_id: payload.tool_call_id,
              data: null,
            }
          : {}),
      };
      const updated = {
        ...message,
        content_blocks: previous
          ? blocks.map((item) => (item.block_id === blockId ? block : item))
          : [...blocks, block],
      };
      patch.messages = existing
        ? this.view.messages.map((item) =>
            item.id === messageId ? updated : item,
          )
        : [...this.view.messages, updated];
    }
    if (event.type === "message.failed")
      patch.messages = this.view.messages.map((message) =>
        message.id === payload.message_id
          ? { ...message, status: "failed" }
          : message,
      );
    if (["run.status", "run.created", "run.finished"].includes(event.type))
      patch.run = {
        ...this.view.run,
        ...payload,
        generation: event.generation ?? this.view.run.generation,
      };
    if (
      patch.run &&
      (!executing(patch.run.status) ||
        patch.run.generation !== this.view.run.generation)
    )
      patch.activeTools = [];
    if (event.type === "recovery.required")
      patch.run = { ...this.view.run, status: "recovery_required" };
    if (event.type === "phase.change") {
      const phases = records(this.view.run.phases);
      const same = (p: RecordValue) =>
        p.phase === payload.phase &&
        p.iteration === payload.iteration &&
        p.generation === payload.generation;
      patch.run = {
        ...this.view.run,
        phases: phases.some(same)
          ? phases.map((p) => (same(p) ? { ...p, ...payload } : p))
          : [...phases, payload],
      };
    }
    if (event.type === "input.request")
      patch.questions = [
        ...this.view.questions.filter((q) => q.id !== payload.question_id),
        {
          ...payload,
          id: payload.question_id,
          status: "pending",
          generation: event.generation,
        },
      ];
    if (
      ["input.accepted", "input.applied", "input.rejected"].includes(event.type)
    ) {
      const previous = this.view.inputs.find(
        (input) => input.id === payload.input_id,
      );
      const input = { ...previous, ...payload, id: payload.input_id };
      patch.inputs = mergeRunInputs(this.view.inputs, [input]);
      if (typeof payload.applied_generation === "number")
        patch.run = {
          ...this.view.run,
          generation: payload.applied_generation,
        };
    }
    this.publish(patch, event.type.endsWith(".delta"));
    return true;
  }
}
