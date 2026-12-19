// One action implementation is shared by native workers and the paired desktop host.
const { perform, snapshot, validateScripts } = require("./actions.cjs");
const { observe, readDocumentFocus, readViewport } = require("./observations.cjs");
const { controlDialogs } = require("./dialogs.cjs");
const { controlFileSelection } = require("./file-selection.cjs");

exports.runScenario = async function runScenario({
  page,
  scenario,
  output,
  checkpoint,
  entryUrl,
  download,
  upload,
  tap,
}) {
  const observations = observe(page, output);
  const dialogs = controlDialogs(page);
  const fileSelection = controlFileSelection(page);
  page.setDefaultTimeout(5000);
  page.setDefaultNavigationTimeout(15000);
  const fixedEntry =
    "https://preview.zeek.invalid/" +
    scenario.entry_path.split("/").map(encodeURIComponent).join("/");
  const calls = [
    {
      tool: "browser_navigate",
      requirement: "Open fixed page",
      arguments: {
        url: fixedEntry,
      },
    },
    ...scenario.calls,
  ];
  const steps = [];
  try {
    for (let index = 0; index < calls.length; index++) {
      const call = calls[index];
      await checkpoint("intent", { index, tool: call.tool });
      let step;
      try {
        if (index === 0) await validateScripts(page, scenario.calls);
        fileSelection.begin(call.tool);
        const result = await perform(
          page,
          call.tool,
          call.tool === "browser_navigate" &&
            call.arguments.url === fixedEntry &&
            entryUrl
            ? { ...call.arguments, url: entryUrl }
            : call.arguments,
          output,
          index,
          observations,
          dialogs,
          download,
          upload,
          fileSelection,
          tap,
        );
        await dialogs.settle(index === calls.length - 1);
        if (observations.error) throw new Error(observations.error);
        step = {
          tool: call.tool,
          requirement: call.requirement || "",
          status: "success",
          ...result,
        };
      } catch (error) {
        let text = error.message;
        if (call.tool === "browser_verify_expression") {
          const viewport = await readViewport(page).catch(() => null);
          if (viewport) {
            const [headline, ...details] = text.split("\n");
            text = [headline, `Observed geometry in CSS pixels: ${JSON.stringify(viewport)}`,
              ...details].join("\n");
          }
        }
        step = {
          tool: call.tool,
          requirement: call.requirement || "",
          status: "error",
          text: text.slice(0, 8000),
          files: [],
        };
        const focus = await readDocumentFocus(page);
        if (focus) step.document_focus = focus;
      }
      try {
        step.files.push(await snapshot(page, output, index));
      } catch (error) {
        step.snapshot_error = error.message.slice(0, 1000);
      }
      try {
        await dialogs.settle(index === calls.length - 1);
      } catch (error) {
        step.status = "error";
        step.text = error.message.slice(0, 8000);
      }
      const acknowledged = await checkpoint("step", { index, step });
      if (acknowledged?.assertion_error) {
        step.status = "error";
        step.text = acknowledged.assertion_error;
      }
      steps.push(step);
      if (step.status === "error") break;
    }
    return steps;
  } finally {
    fileSelection.dispose();
    await dialogs.dispose();
  }
};
