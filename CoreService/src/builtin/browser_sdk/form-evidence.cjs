// Record native field changes outside the page; page scripts cannot manufacture this ledger.
const assert = require("node:assert/strict");

function controlState(element) {
  function identify(target) {
    if (target.id) return "id:" + target.id;
    const parts = [];
    for (
      let node = target;
      node && node.nodeType === 1;
      node = node.parentElement
    ) {
      const index = node.parentElement
        ? [...node.parentElement.children].indexOf(node)
        : 0;
      parts.unshift(node.tagName.toLowerCase() + ":" + index);
    }
    return parts.join("/");
  }
  const type = (element.type || "").toLowerCase();
  let identity = identify(element);
  let value = element.isContentEditable ? element.innerText : element.value;
  if (type === "checkbox" || (type === "radio" && !element.name))
    value = element.checked;
  else if (type === "radio") {
    const container = element.form || document.body;
    identity = identify(container) + ":radio:" + element.name;
    value =
      [...container.querySelectorAll('input[type="radio"]')].find(
        (node) => node.name === element.name && node.checked,
      )?.value || "";
  } else if (element.tagName === "SELECT" && element.multiple) {
    value = [...element.selectedOptions].map((option) => option.value);
  }
  return {
    key: innerWidth + ":" + identity,
    type,
    editable:
      !element.readOnly &&
      !element.disabled &&
      !["hidden", "submit", "button", "reset", "image", "file"].includes(type),
    value,
  };
}

function equivalent(state, left, right) {
  if (Array.isArray(left) || Array.isArray(right))
    return JSON.stringify(left) === JSON.stringify(right);
  if (state.type === "number" && String(left) !== "" && String(right) !== "") {
    return Number.isFinite(Number(left)) && Number(left) === Number(right);
  }
  return left === right;
}

exports.nativeEdit = async function nativeEdit(locator, observations, action) {
  if (!observations.formEditBaseline) return action();
  const inspect = () =>
    locator
      .evaluate(controlState, undefined, { timeout: 250 })
      .catch(() => null);
  const before = await inspect();
  const result = await action();
  const after = await inspect();
  if (
    observations.formEditBaseline &&
    before &&
    after?.editable &&
    before.key === after.key &&
    !equivalent(after, before.value, after.value)
  ) {
    observations.formEdits ||= new Map();
    observations.formEdits.set(after.key, after);
  }
  return result;
};

async function formInventory(page, target) {
  const root = page.locator(target);
  await root.waitFor({ state: "visible" });
  assert.equal(
    await root.count(),
    1,
    "Form evidence requires one observed form container.",
  );
  const controls = root.locator(
    "input,select,textarea,[contenteditable='true']",
  );
  const inventory = new Map();
  const count = await controls.count();
  assert.ok(
    count <= 128,
    "Split form evidence for a container with more than 128 controls.",
  );
  for (let index = 0; index < count; index++) {
    const control = controls.nth(index);
    if (!(await control.isVisible())) continue;
    const state = await control.evaluate(controlState);
    if (!state.editable) continue;
    assert.ok(
      state.type === "radio" || !inventory.has(state.key),
      "Visible form fields have ambiguous identities.",
    );
    inventory.set(state.key, state);
  }
  assert.ok(
    inventory.size > 0,
    "The form has no visible enabled editable fields.",
  );
  return { root, inventory };
}

exports.beginFormEdit = async function beginFormEdit(page, args, observations) {
  const { inventory } = await formInventory(page, args.target);
  observations.formEditBaseline = inventory;
  observations.formEdits = new Map();
  return { editable_fields: [...inventory.values()] };
};

exports.verifyFormValues = async function verifyFormValues(
  page,
  args,
  observations,
) {
  const { root, inventory } = await formInventory(page, args.target);
  assert.ok(
    observations.formEditBaseline,
    "Begin form edit evidence before changing existing values.",
  );
  const covered = new Set();
  for (const field of args.fields) {
    const locator = root.locator(field.target);
    assert.equal(
      await locator.count(),
      1,
      "Form field selector must match exactly one control: " + field.target,
    );
    const state = await locator.evaluate(controlState);
    assert.ok(
      inventory.has(state.key),
      "Expected form field is not visible and editable: " + field.target,
    );
    assert.ok(
      !covered.has(state.key),
      "A form field cannot be counted twice: " + field.target,
    );
    const edited = observations.formEdits?.get(state.key);
    assert.ok(
      edited,
      "Form field lacks a changed native input in this viewport: " +
        field.target,
    );
    const baseline = observations.formEditBaseline.get(state.key);
    assert.ok(
      baseline && !equivalent(state, baseline.value, field.value),
      "Form field needs a value different from its edit baseline: " +
        field.target,
    );
    assert.ok(
      equivalent(state, edited.value, field.value),
      "Expected form value must match its actual changed native input: " +
        field.target,
    );
    assert.ok(
      equivalent(state, state.value, field.value),
      "Restored form value differs from the requested edit: " +
        field.target +
        "; actual=" +
        JSON.stringify(state.value) +
        "; expected=" +
        JSON.stringify(field.value),
    );
    covered.add(state.key);
  }
  assert.equal(
    covered.size,
    inventory.size,
    "Form evidence omitted visible editable fields: " +
      [...inventory.keys()].filter((key) => !covered.has(key)).join(", "),
  );
  return {
    verified_editable_fields: covered.size,
    viewport_width: await page.evaluate(() => innerWidth),
  };
};
