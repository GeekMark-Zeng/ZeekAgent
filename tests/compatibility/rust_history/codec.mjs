// Rebuild the approved serialization subset from inert, sanitized reference
// rows. This independent writer is used only in offline compatibility tests.
import { createHash } from "node:crypto";
import { deflateSync } from "node:zlib";

const one = (n) => Buffer.of(n);
const digest = (data) => createHash("sha256").update(data).digest();
const join = Buffer.concat;
function number(code, bytes, n) {
  const data = Buffer.alloc(1 + bytes);
  data[0] = code;
  if (bytes === 8) {
    if (n < 0) data.writeBigInt64BE(BigInt(n), 1);
    else data.writeBigUInt64BE(BigInt(n), 1);
  } else if (n < 0) data.writeIntBE(n, 1, bytes);
  else data.writeUIntBE(n, 1, bytes);
  return data;
}

function size(n, base, fixed, limit = 0) {
  if (n < limit) return one(fixed + n);
  if (base < 0xdc && n < 256) return number(base, 1, n);
  const short = base >= 0xdc ? base : base + 1;
  return n < 65536 ? number(short, 2, n) : number(short + 1, 4, n);
}

const extensions = new Map([
  ["Send", [1, "langgraph.types"]],
  ["Interrupt", [2, "langgraph.types"]],
  ["Overwrite", [2, "langgraph.types"]],
  ["AIMessage", [5, "langchain_core.messages.ai"]],
  ["HumanMessage", [5, "langchain_core.messages.human"]],
  ["ToolMessage", [5, "langchain_core.messages.tool"]],
  ["SystemMessage", [5, "langchain_core.messages.system"]],
  ["RemoveMessage", [5, "langchain_core.messages.modifier"]],
]);
function pack(value) {
  if (value === null) return one(0xc0);
  if (typeof value === "boolean") return one(value ? 0xc3 : 0xc2);
  if (typeof value === "number") {
    if (!Number.isSafeInteger(value)) {
      const data = Buffer.alloc(9);
      data[0] = 0xcb;
      data.writeDoubleBE(value, 1);
      return data;
    }
    if (value >= -32 && value <= 127) return one(value);
    const signed = value < 0;
    const limit = signed ? -value - 1 : value;
    const slot = [1, 2, 4, 8].findIndex((n) => limit < 2 ** (8 * n - Number(signed)));
    return number((signed ? 0xd0 : 0xcc) + slot, 2 ** slot, value);
  }
  if (typeof value === "string") {
    const data = Buffer.from(value);
    return join([size(data.length, 0xd9, 0xa0, 32), data]);
  }
  if (Buffer.isBuffer(value)) return join([size(value.length, 0xc4), value]);
  if (Array.isArray(value)) return join([size(value.length, 0xdc, 0x90, 16), ...value.map(pack)]);
  const name = value["$zeek.legacy"];
  if (name === "Bytes") return pack(Buffer.from(value.data, "base64"));
  if (name) {
    const [code, owner] = extensions.get(name);
    const body = pack([owner, name, value.data, ...(code === 5 ? ["model_validate_json"] : [])]);
    const where = [1, 2, 4, 8, 16].indexOf(body.length);
    return join([where === -1 ? size(body.length, 0xc7) : one(0xd4 + where), one(code), body]);
  }
  const fields = Object.entries(value);
  return join([size(fields.length, 0xde, 0x80, 16), ...fields.flatMap(([k, v]) => [pack(k), pack(v)])]);
}

export function checkpointRows(data) {
  const tables = { checkpoints: [], writes: [] };
  const chunks = new Map();
  const payloads = new Map();
  const parts = [];
  for (const record of data.graph) {
    const { encoding, value } = record.payload;
    const raw =
      encoding === "msgpack"
        ? pack(value)
        : encoding === "null"
          ? Buffer.alloc(0)
          : Buffer.from(value.data, "base64");
    let body = raw;
    let type = encoding;
    if (data.version > 10 && raw.length >= 2048) {
      const id = digest(join([Buffer.from(encoding), one(0), raw]));
      const key = id.toString("hex");
      if (!payloads.has(key)) {
        const pieces = [];
        const used = new Set();
        for (let offset = 0; offset < raw.length; offset += 65536) {
          const chunk = raw.subarray(offset, offset + 65536);
          const hash = digest(chunk);
          const label = hash.toString("hex");
          pieces.push(hash);
          if (used.has(label)) continue;
          used.add(label);
          if (!chunks.has(label)) {
            const compressed = deflateSync(chunk);
            const smaller = compressed.length < chunk.length;
            chunks.set(label, {
              digest: hash,
              size: chunk.length,
              codec: smaller ? "zlib" : "raw",
              content: smaller ? compressed : chunk,
              refs: 0,
            });
          }
          chunks.get(label).refs++;
          parts.push({ payload: id, chunk: hash });
        }
        payloads.set(key, { digest: id, manifest: pack([encoding, raw.length, pieces]), refs: 0 });
      }
      payloads.get(key).refs++;
      body = id;
      type = "zeek-checkpoint/1";
    }
    if (record.kind === "checkpoint") {
      tables.checkpoints.push({
        ...record.key,
        parent_checkpoint_id: record.parent_id,
        type,
        checkpoint: body,
        metadata: Buffer.from(JSON.stringify(record.metadata)),
      });
    } else {
      tables.writes.push({
        ...record.key,
        ...(data.taskPath ? { task_path: record.task_path } : {}),
        task_id: record.task_id,
        idx: record.index,
        channel: record.channel,
        type,
        value: body,
      });
    }
  }
  if (data.version > 10) {
    tables.zeek_checkpoint_payloads = [...payloads.values()];
    tables.zeek_checkpoint_chunks = [...chunks.values()];
    tables.zeek_checkpoint_parts = parts;
  }
  return tables;
}
