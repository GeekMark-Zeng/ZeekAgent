// Reconstruct the two-workspace service and page check with a local model.
// Never use the original workspace for execution or modify the source archive.
import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { join, resolve } from "node:path";
import { parseArgs } from "node:util";
import { checkedDirectory, digest, readRegular } from "../archives/inputs.mjs";
import { controlled, results } from "../archives/lab.mjs";
import {
  answer,
  body,
  finished,
  install,
  modelName,
  names,
  note,
  objective,
  planned,
  planning,
  register,
  reviewing,
  row,
  schema,
  scope,
  tasks,
  tool,
  update,
  wait,
} from "../coordination/scenario.mjs";

const joint = "Save a record through the actual service and reopen it from the page.";
const purpose = "Signed release note";
const serviceFile = "ledger.py";
const checkFile = "test_ledger.py";
const mounted = "service.py";
const checkName = "test_ledger.TestService.test_reopen";
const apiFiles = [serviceFile, checkFile],
  webFiles = ["index.html", mounted, "adapter.js"];
const archived = {
  apiFiles,
  webFiles,
  checkName,
  checkFile,
  serviceFile,
  mounted,
  program: "python",
  argv: ["-m", "unittest", "-v", "test_ledger"],
};
const reference = {
  apiFiles: ["record.js", "record.test.js"],
  webFiles: ["index.html", "adapter.js"],
  serviceFile: "record.js",
  checkFile: "record.test.js",
  mounted: "adapter.js",
  program: "node",
  argv: ["--test", "record.test.js"],
  checkName: "reopen the named record",
};

const referenceFiles = {
  "record.js": Buffer.from("globalThis.recordNumber = row => row.record_id ?? row.id;"),
  "record.test.js": Buffer.from(
    [
      'const test = require("node:test"), assert = require("node:assert/strict");',
      'require("./record.js");',
      'test("reopen the named record", () => {',
      '  const records = new Map([[73, "Dock ledger 73"]]);',
      '  assert.equal(records.get(recordNumber({record_id: 73})), "Dock ledger 73");',
      "});",
    ].join("\n"),
  ),
};
const pins = {
  [serviceFile]: [
    "5c3436f4ff9d366bf9683581d2df4b858b4807fd72f6a10f9ae14353fea3b865",
    "bac6cff8bcd8cb93dfabbe61010efa287432745ec1412649055918bb2f46fa49",
  ],
  [checkFile]: [
    "f288804c67877c045bd26bbc61b8736801b1f288eaa7a05650d505759c1a6f63",
    "372a3fd30b6cd4e1a0d94acde7b27e5bc2246a459c834a70f591929569ffe68d",
  ],
};

export function serviceInputs(root) {
  checkedDirectory(root);
  return Object.fromEntries(
    apiFiles.map((name) => {
      const bytes = readRegular(root, name, 1024);
      assert.ok(pins[name].includes(digest(bytes)), "Unexpected archived digest for " + name);
      return [name, bytes];
    }),
  );
}

export const requests = (producer, recipient) => [
  'Run the local service check in "' + producer + '".',
  'Run the local page check in "' + recipient + '".',
  joint,
];

export function mount(handoff_id, useDefault, second) {
  return {
    entry_mode: "http",
    entry_path: "index.html",
    input_paths: webFiles,
    service: { handoff_id, entry_path: mounted, ...(useDefault ? {} : { mount: "/api" }) },
    calls: [
      { tool: "browser_click", arguments: { target: "#save" } },
      { tool: "browser_verify_text_visible", arguments: { text: "Saved" }, requirement: second },
      { tool: "browser_reload", arguments: {} },
      { tool: "browser_click", arguments: { target: "#reopen" } },
      { tool: "browser_verify_text_visible", arguments: { text: "Dock ledger 73" }, requirement: joint },
      { tool: "browser_take_screenshot", arguments: { type: "png", filename: "reopened.png" } },
    ],
  };
}

export function pageOnly(second) {
  return {
    entry_mode: "file",
    entry_path: "index.html",
    input_paths: reference.webFiles,
    calls: mount(null, false, second).calls,
  };
}

function report(config, requirements, process_id, labels) {
  const { apiFiles, webFiles, checkFile, checkName, serviceFile, mounted } = config;
  const service = requirements.length === 1;
  const paths = service ? apiFiles : webFiles;
  const references = service
    ? [{ test_path: checkFile, test_name: checkName }]
    : [{ browser_step: 1 }, { browser_step: 4 }];
  const common = { dependency_paths: paths, process_ids: [process_id] };
  return tool("submit_verification", {
    status: "passed",
    summary: "Checked creation and reopening through the declared entry.",
    findings: [],
    affected_paths: [service ? serviceFile : mounted],
    ...common,
    acceptance_items: requirements.map((requirement, i) => ({
      requirement,
      ...(labels ? { source_passage_ids: [labels.get(requirement)] } : {}),
      ...common,
      status: "passed",
      evidence_kind: "execution",
      evidence: "Saved a named record and reopened its assigned id.",
      scenario: {
        given: "A fresh isolated service.",
        when: "Create a record and load its assigned id.",
        then: "The new name is returned.",
        observed: "The same record name was returned.",
        oracle: "The value at the assigned id must match the submitted name.",
        assertions: [{ process_id, ...references[i] }],
      },
    })),
  });
}

function review(packet, first, second, config) {
  const { apiFiles, webFiles, checkName } = config;
  const assigned = new Map(packet.assigned.map((part) => [part.requirement, part.label]));
  for (const actual of packet.current_execution) {
    if (!actual.process_id) continue;
    if (
      assigned.size === 1 &&
      assigned.has(first) &&
      actual.tests.includes(checkName) &&
      apiFiles.every((name) => actual.inputs.includes(name))
    ) {
      return report(config, [first], actual.process_id, assigned);
    }
    if (
      assigned.size === 2 &&
      assigned.has(second) &&
      assigned.has(joint) &&
      [1, 4].every((step) => actual.browser_steps.includes(step)) &&
      webFiles.every((name) => actual.inputs.includes(name))
    ) {
      return report(config, [second, joint], actual.process_id, assigned);
    }
  }
  return tool("report_missing_evidence", { reason: "No execution proves the assigned record was reopened." });
}

export function handoffModel(producer, recipient, service, useDefault, config = archived, observed = {}) {
  const { serviceFile, mounted, program, argv, apiFiles } = config;
  const clauses = requests(producer, recipient),
    [first, second] = clauses;
  return (input) => {
    if (planning(input))
      return answer({
        summary: "Check an adopted service",
        proposals: [
          { outcome: "Publish service", workspace_reference: producer },
          { outcome: "Exercise the page", workspace_reference: recipient },
        ],
        dependencies: [{ upstream_index: 0, downstream_index: 1, required_result: purpose }],
        source_assignments: clauses.map((quote, i) => ({
          quote,
          owner_index: i === 0 ? 0 : 1,
          participant_indices: i === 2 ? [0, 1] : [i],
        })),
      });
    const selection = scope(input);
    if (selection) return selection;
    if (reviewing(input)) return review(body(input.messages[1]), first, second, config);
    const reports = results(input),
      last = reports.at(-1);
    if (JSON.stringify(input.messages).includes("Publish service")) {
      if (reports.length === 0) return tool("write_file", { path: serviceFile, content: service.toString("utf8") });
      if (reports.length === 1)
        return tool("run_validation", {
          program,
          argv,
          input_paths: apiFiles,
        });
      if (reports.length === 2 && last.exit_code === 0 && last.process_id)
        return report(config, [first], last.process_id);
      return answer("Service check completed.");
    }
    assert.ok(names(input).has("read_handoff"));
    if (!reports.length) return tool("list_handoffs", {});
    const grant = row(reports[0]).id;
    if (reports.length === 1) return tool("read_handoff", { handoff_id: grant });
    if (reports.length === 2) {
      assert.equal(last.next_offset, null);
      assert.ok(last.receipt_id && digest(last.text) === digest(service), "The complete adopted service was not read");
      return tool("write_file", { path: mounted, content: last.text });
    }
    if (reports.length === 3)
      return tool("run_browser", config === reference ? pageOnly(second) : mount(grant, useDefault, second));
    if (reports.length === 4 && last.exit_code === 0 && last.process_id) {
      observed.browser = last.process_id;
      return report(config, [second, joint], last.process_id);
    }
    return answer("The page check finished.");
  };
}

async function verifyJoint(client, context, source, destination) {
  const { path, epoch, goal, run } = context;
  const attempt = row(schema("HyperJointAttemptPage", await client.get(destination + "/joint-attempts")));
  assert.equal(attempt.source.producer_task_id, source.id);
  const check = attempt.check;
  assert.ok(check.value_confirmed);
  assert.equal(check.resource_confirmed, !context.wrong);
  assert.equal(check.requirement, joint);
  assert.equal(check.status, context.wrong ? "failed" : "passed");
  assert.ok(check.write.settled_step < check.read.started_step);
  assert.equal(goal.closure, context.wrong ? "open" : "completed");
  if (context.wrong) return;
  assert.equal(run.status, "succeeded", run.reason);
  const delivery = goal.completion;
  assert.equal(row({ items: delivery.joint_reports }).artifact_id, attempt.report_artifact_id);
  const outcomes = async () =>
    schema("HyperDeliveryOutcomePage", await client.get(path + "/deliveries/" + delivery.id + "/outcomes")).items;
  const accepted = (await outcomes()).filter((item) => item.state === "joint_verified");
  assert.equal(accepted.length, 1);
  assert.deepEqual(accepted[0].joint_check, check);
  const rule = row(await client.get(path + "/inputs")).file_handoffs[0];
  await update(client, path + "/file-handoffs/" + rule.id + "/withdraw", epoch, rule.version, {}, { status: 200 });
  assert.equal((await client.get(path)).closure, "open");
  const stale = await outcomes();
  assert.equal(stale.filter((item) => item.state === "local_verified").length, 1);
  assert.equal(stale.filter((item) => item.state === "evidence_stale").length, 2);
  assert.ok(stale.every((item) => !item.joint_check && !item.file_version));
}

async function exchange(files, { wrong = false, useDefault = false, config = archived } = {}) {
  const { serviceFile, checkFile, mounted } = config;
  const observed = {};
  let producer, recipient;
  return controlled(
    async (root) => {
      producer = join(root, "Producer");
      recipient = join(root, "Recipient");
      await mkdir(producer);
      await mkdir(recipient);
      const web = await readFile(join(import.meta.dirname, config === reference ? "ledger-local.html" : "ledger.html"));
      const module = wrong
        ? "globalThis.recordNumber = record => record.id ?? 'neighbor';"
        : "globalThis.recordNumber = record => record.record_id ?? record.id;";
      await writeFile(join(producer, checkFile), files[checkFile], { flag: "wx" });
      await writeFile(join(recipient, "local.md"), note, { flag: "wx" });
      await writeFile(join(recipient, "index.html"), web, { flag: "wx" });
      if (config === archived) await writeFile(join(recipient, "adapter.js"), module, { flag: "wx" });
      return handoffModel(producer, recipient, files[serviceFile], useDefault, config, observed);
    },
    async (client, { endpoint, check }) => {
      const source = await register(client, producer);
      const destination = await register(client, recipient);
      const grant = {
        producer_workspace_id: source.id,
        recipient_workspace_id: destination.id,
        path: serviceFile,
        required_result: purpose,
      };
      const epoch = await install(client, endpoint, true);
      const path = await objective(client, epoch, requests(producer, recipient).join("\n"), {
        file_handoffs: [grant],
        execution_settings: {
          model_ref: modelName,
          harness_mode: "standard",
          verification_strategy: "standard",
          permission_level: "workspace_full",
        },
      });
      const plan = await planned(client, path);
      assert.equal(plan.planning.status, "proposed");
      const queue = await wait(client, tasks + "?objective_id=" + plan.id, (p) => p.items.length === 2);
      const url = (id) => tasks + "/" + queue.items.find((task) => task.workspace_id === id).id;
      const first = await wait(client, url(source.id), (item) => item.run_id);
      const delivered = await finished(client, first.run_id);
      check();
      assert.equal(delivered.status, "succeeded", delivered.reason);
      const receiver = await wait(client, url(destination.id), (item) => item.run_id);
      const run = await finished(client, receiver.run_id, 40_000);
      check();
      const goal = schema("HyperObjectiveDetail", await client.get(path));
      for (const file of [join(producer, serviceFile), join(recipient, mounted)]) {
        assert.equal(digest(await readFile(file)), digest(files[serviceFile]), "Adopted bytes differ");
      }
      assert.equal(existsSync(join(producer, mounted)), false);
      if (config === reference) {
        const sink = url(destination.id);
        assert.equal(row(await client.get(sink + "/dependencies")).state, "read");
        assert.ok(observed.browser, "The synthetic page must really be opened and checked");
        assert.equal(schema("HyperJointAttemptPage", await client.get(sink + "/joint-attempts")).items.length, 0);
        assert.equal(goal.closure, "open");
        const rule = row(await client.get(path + "/inputs")).file_handoffs[0];
        await update(
          client,
          path + "/file-handoffs/" + rule.id + "/withdraw",
          epoch,
          rule.version,
          {},
          { status: 200 },
        );
        assert.ok(!row(await client.get(sink + "/dependencies")).handoff);
        return { source: "reference", handoff: "read and withdrawn", local_browser: true, joint: "unverified" };
      }
      await verifyJoint(client, { path, epoch, goal, run, wrong }, first, url(destination.id));
      return { mount: useDefault ? "default" : "explicit", neighbor: wrong, joint: wrong ? "rejected" : "verified" };
    },
    { browser: true },
  );
}

async function main() {
  const { values } = parseArgs({
    options: { archive: { type: "string" }, reference: { type: "boolean" }, help: { type: "boolean" } },
  });
  if (values.help) {
    console.log("node tests/compatibility/browser/handoff.mjs --archive DIR | --reference");
    console.log("Reference checks a local page that must never count as a service exchange.");
    console.log("Requires the original two approved service and unit fixture files. No model account is used.");
    return;
  }
  if (values.reference) {
    assert.ok(!values.archive, "Select a single replay source");
    console.log(JSON.stringify(await exchange(referenceFiles, { config: reference })));
    return;
  }
  const directory = values.archive ?? process.env.ZEEK_JOINT_FIXTURE;
  assert.ok(directory, "Select an approved service fixture with --archive DIR.");
  const path = resolve(directory),
    files = serviceInputs(path);
  for (const mode of [{}, { wrong: true }, { useDefault: true }]) {
    const { mount, neighbor, joint, local_requests } = await exchange(files, mode);
    serviceInputs(path);
    console.log(JSON.stringify({ mount, neighbor, joint, local_requests }));
  }
}
if (import.meta.main) await main();
