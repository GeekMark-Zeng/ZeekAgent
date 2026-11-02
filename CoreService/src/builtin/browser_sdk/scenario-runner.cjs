// One action implementation is shared by native workers and the paired desktop host.
const { perform, snapshot } = require("./actions.cjs");
const { observe, readDocumentFocus } = require("./observations.cjs");

exports.runScenario = async function runScenario({
  page,
  scenario,
  output,
  checkpoint,
}) {
  const observations = observe(page, output);
  page.setDefaultTimeout(5000);
  page.setDefaultNavigationTimeout(15000);
  const calls = [
    {
      tool: "browser_navigate",
      requirement: "Open fixed page",
      arguments: {
        url:
          "https://preview.zeek.invalid/" +
          scenario.entry_path.split("/").map(encodeURIComponent).join("/"),
      },
    },
    ...scenario.calls,
  ];
  const steps = [];
  for (let index = 0; index < calls.length; index++) {
    const call = calls[index];
    await checkpoint("intent", { index, tool: call.tool });
    let step;
    try {
      const result = await perform(
        page,
        call.tool,
        call.arguments,
        output,
        index,
        observations,
      );
      if (observations.error) throw new Error(observations.error);
      step = {
        tool: call.tool,
        requirement: call.requirement || "",
        status: "success",
        ...result,
      };
    } catch (error) {
      step = {
        tool: call.tool,
        requirement: call.requirement || "",
        status: "error",
        text: error.message.slice(0, 8000),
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
    await checkpoint("step", { index, step });
    steps.push(step);
    if (step.status === "error") break;
  }
  return steps;
};
