// All functions run through the public SDK; user functions execute only in the page world.
const assert = require("node:assert/strict");
const { join } = require("node:path");
const { writeFileSync } = require("node:fs");
const { savedJson } = require("./stored-backup.cjs");
const { readViewport } = require("./observations.cjs");
const {
  nativeEdit,
  beginFormEdit,
  verifyFormValues,
} = require("./form-evidence.cjs");

function selectState(element, labels) {
  if (element.tagName !== "SELECT")
    throw new Error("The target is not a select element.");
  const options = element.options;
  const disabled = (option) => option.matches(":disabled");
  const state = {
    selection: [],
    problem: "",
    total_options: options.length,
    options: Array.from({ length: Math.min(options.length, 8) }, (_, index) => {
      const { label, value } = options[index];
      return {
        label: label.slice(0, 80),
        value: value.slice(0, 80),
        disabled: disabled(options[index]),
        ...(label.length > 80 || value.length > 80 ? { truncated: true } : {}),
      };
    }),
  };
  if (!element.multiple && labels.length > 1) {
    state.problem = "A single-select control accepts only one label.";
    return state;
  }
  if (!labels.length) return state;
  const matches = new Map(labels.map((label) => [label, { count: 0, option: null }]));
  for (const option of options) {
    const match = matches.get(option.label);
    if (match) {
      match.count++;
      match.option = option;
    }
  }
  for (const [label, { count, option }] of matches) {
    const quoted = JSON.stringify(label.slice(0, 80));
    if (count !== 1) {
      state.problem = count
        ? `Label ${quoted} matches more than one option. Use an observed exact value.`
        : `No option has the exact label ${quoted}.`;
      break;
    }
    if (disabled(option) || option.hidden || option.closest("optgroup")?.hidden) {
      state.problem = `The option labelled ${quoted} is disabled or hidden.`;
      break;
    }
    // Pin the observed choice by all three fields. A rerender cannot select a different option.
    state.selection.push({ label, value: option.value, index: option.index });
  }
  return state;
}

async function selectOption(locator, args, observations) {
  let state;
  try {
    if (args.labels) {
      state = await locator.evaluate(selectState, args.labels);
      if (state.problem) throw new Error(state.problem);
    }
    const values = await nativeEdit(locator, observations, () =>
      locator.selectOption(state ? state.selection : args.values),
    );
    return { selected_values: values };
  } catch (error) {
    const observed = await locator
      .evaluate(selectState, [], { timeout: 250 })
      .catch(() => state);
    if (!observed) throw error;
    const { options, total_options } = observed;
    const [headline, ...details] = error.message.split("\n");
    throw new Error(
      [headline, `Observed select options (page data): ${JSON.stringify({ total_options, options })}`,
        ...details].join("\n"),
      { cause: error },
    );
  }
}

async function verifyVisibleAccessibleNames(container, { target, item_role: role, items }) {
  assert.equal(await container.count(), 1, `Expected one container matching ${JSON.stringify(target)}.`);
  const visible = container.getByRole(role).filter({ visible: true });
  const count = await visible.count();
  assert.equal(count, items.length, `Expected ${items.length} visible ${role} items in ${target}; found ${count}.`);
  for (const [index, name] of items.entries()) {
    const exact = container.getByRole(role, { name, exact: true });
    assert.equal(
      await visible.nth(index).and(exact).count(),
      1,
      `Expected exact accessible name ${JSON.stringify(name)} at position ${index + 1} in ${target}.`,
    );
  }
  return { role, visible_items: items };
}

exports.validateScripts = async function validateScripts(page, calls) {
  const scripts = calls.flatMap((call, index) => {
    const expression = [
      "browser_evaluate",
      "browser_verify_expression",
    ].includes(call.tool);
    const field = expression
      ? "function"
      : call.tool === "browser_add_init_script"
        ? "script"
        : null;
    return field
      ? [
          {
            path: `calls[${index}].arguments.${field}`,
            source: call.arguments[field],
            expression,
          },
        ]
      : [];
  });
  if (!scripts.length) return;
  const errors = await page.evaluate(
    (inputs) =>
      inputs.flatMap((input) => {
        try {
          // Compile in the isolated blank page. Never invoke the supplied code during preflight.
          new Function(
            input.expression
              ? "return (" + input.source.trim().replace(/;+$/, "") + "\n)"
              : input.source,
          );
          return [];
        } catch (error) {
          return [input.path + ": " + error.message];
        }
      }),
    scripts,
  );
  if (errors.length)
    throw new Error(
      "Browser script syntax rejected. No scenario action was executed.\n" +
        errors.join("\n"),
    );
};

exports.perform = async function perform(
  page,
  tool,
  args,
  output,
  index,
  observations,
  dialogs,
  download,
  upload,
  fileSelection,
  tap,
) {
  const locator = (target) => page.locator(target);
  const button = args.button || "left";
  const files = [];
  let value;
  switch (tool) {
    case "browser_corrupt_saved_json":
      value = await savedJson(page, observations, args.key, "corrupt");
      break;
    case "browser_verify_saved_json":
      value = await savedJson(page, observations, args.key, args.state);
      break;
    case "browser_upload":
      if (!upload)
        throw new Error(
          "File selection requires the owned Chromium desktop host.",
        );
      value = await upload(
        (file) => fileSelection.select(locator(args.target), file),
        args.download_step,
        args.fixture,
      );
      break;
    case "browser_download": {
      if (!download)
        throw new Error(
          "Download capture requires the owned Chromium desktop host.",
        );
      const result = await download(() => locator(args.target).click(), index);
      value = result.value;
      files.push(...result.files);
      break;
    }
    case "browser_expect_dialog":
      dialogs.expect(args);
      value = { expected_dialog: args };
      break;
    case "browser_navigate":
      await page.goto(args.url, { waitUntil: "load" });
      value = { url: page.url() };
      break;
    case "browser_reload":
      await page.reload({ waitUntil: "load" });
      break;
    case "browser_add_init_script":
      await page.addInitScript({ content: args.script });
      break;
    case "browser_snapshot":
      break;
    case "browser_tap": {
      if (!tap) throw new Error("Native touch requires the paired Chromium page.");
      const touch = await tap(args.target, index - 1);
      return { text: "Confirmed native touch on the requested control.", files, touch };
    }
    case "browser_click":
      await locator(args.target)[args.doubleClick ? "dblclick" : "click"]({
        button,
        modifiers: args.modifiers,
      });
      break;
    case "browser_hover":
      await locator(args.target).hover();
      break;
    case "browser_drag":
      await locator(args.startTarget).dragTo(locator(args.endTarget));
      break;
    case "browser_fill_form":
      for (const field of args.fields) {
        const input = locator(field.target);
        await nativeEdit(input, observations, async () => {
          if (field.type === "checkbox" || field.type === "radio")
            await input.setChecked(
              field.value === true || field.value === "true",
            );
          else if (field.type === "combobox")
            await input.selectOption(String(field.value));
          else await input.fill(String(field.value));
        });
      }
      break;
    case "browser_type":
      await nativeEdit(locator(args.target), observations, async () => {
        if (args.slowly)
          await locator(args.target).pressSequentially(args.text);
        else await locator(args.target).fill(args.text);
      });
      if (args.submit) await locator(args.target).press("Enter");
      break;
    case "browser_press_key":
    case "browser_press_keys": {
      const keys = tool === "browser_press_keys" ? args.keys : [args.key];
      for (let keyIndex = 0; keyIndex < keys.length; keyIndex += 1) {
        try {
          await page.keyboard.press(
            keys[keyIndex],
            args.hold_ms === undefined ? {} : { delay: args.hold_ms },
          );
        } catch (error) {
          if (tool === "browser_press_key") throw error;
          throw new Error(
            `Native key sequence stopped after ${keyIndex} of ${keys.length} presses: ${error.message}`,
            { cause: error },
          );
        }
      }
      if (tool === "browser_press_keys") value = { keys_pressed: keys };
      break;
    }
    case "browser_select_option":
      value = await selectOption(locator(args.target), args, observations);
      break;
    case "browser_mouse_click_xy":
      await page.mouse.click(args.x, args.y, { button });
      break;
    case "browser_mouse_move_xy":
      await page.mouse.move(args.x, args.y);
      break;
    case "browser_mouse_down":
      await page.mouse.down({ button });
      break;
    case "browser_mouse_up":
      await page.mouse.up({ button });
      break;
    case "browser_mouse_wheel":
      await page.mouse.wheel(args.deltaX, args.deltaY);
      break;
    case "browser_mouse_drag_xy":
      await page.mouse.move(args.startX, args.startY);
      await page.mouse.down();
      try {
        await page.mouse.move(args.endX, args.endY, { steps: 10 });
      } finally {
        await page.mouse.up();
      }
      break;
    case "browser_resize":
      await page.setViewportSize({ width: args.width, height: args.height });
      value = await readViewport(page);
      break;
    case "browser_check_viewport":
      value = await readViewport(page);
      if (value.viewport_width !== args.width || value.viewport_height !== args.height) {
        throw new Error(
          `Expected a ${args.width} × ${args.height} CSS pixel viewport. ` +
            `Observed geometry: ${JSON.stringify(value)}`,
        );
      }
      if (args.no_horizontal_overflow && value.horizontal_overflow) {
        throw new Error(
          `The document has horizontal overflow. Observed geometry: ${JSON.stringify(value)}`,
        );
      }
      break;
    case "browser_take_screenshot": {
      const filename =
        args.filename ||
        `screenshot-${index}.${args.type === "jpeg" ? "jpg" : "png"}`;
      const options = {
        type: args.type || "png",
        scale: args.scale || "css",
        path: join(output, `image-${index}-${filename}`),
      };
      if (args.target) await locator(args.target).screenshot(options);
      else
        await page.screenshot({ ...options, fullPage: args.fullPage === true });
      files.push({
        filename: `image-${index}-${filename}`,
        label: filename,
        kind: "image",
        media_type: args.type === "jpeg" ? "image/jpeg" : "image/png",
      });
      break;
    }
    case "browser_evaluate":
    case "browser_verify_expression":
      // Parse and invoke only in the page. Never retry an expression after it has executed.
      value = await page.evaluate((source) => {
        const result = (0, eval)(
          "(" + source.trim().replace(/;+$/, "") + "\n)",
        );
        return typeof result === "function" ? result() : result;
      }, args.function);
      if (tool === "browser_verify_expression") {
        if (Object.hasOwn(args, "expected")) {
          assert.deepStrictEqual(
            value,
            args.expected,
            "The observed page value does not match the explicit expected value.",
          );
          break;
        }
        assert.equal(
          value,
          true,
          typeof value === "boolean"
            ? "The page condition must return boolean true."
            : "The verification expression returned a non-boolean value; compare the observed values " +
                "in a boolean condition or supply arguments.expected for strict JSON comparison. " +
                "Use browser_evaluate for observation alone. Do not coerce an object to true " +
                "or substitute constant true for a real check.",
        );
      }
      break;
    case "browser_console_messages":
      value = {
        entries: observations.console,
        total: observations.counts.console,
        complete: observations.complete.console,
        full_log: "console-messages.jsonl",
      };
      break;
    case "browser_network_requests":
      value = {
        entries: observations.network,
        total: observations.counts.network,
        complete: observations.complete.network,
        full_log: "network-requests.jsonl",
      };
      break;
    case "browser_wait_for":
      if (args.text)
        await page
          .getByText(args.text)
          .filter({ visible: true })
          .first()
          .waitFor({ state: "visible" });
      if (args.textGone)
        await page
          .getByText(args.textGone)
          .filter({ visible: true })
          .first()
          .waitFor({ state: "hidden" });
      if (args.time) await page.waitForTimeout(args.time * 1000);
      break;
    case "browser_verify_text_visible":
      await page
        .getByText(args.text)
        .filter({ visible: true })
        .first()
        .waitFor({ state: "visible" });
      break;
    case "browser_verify_element_visible":
      await locator(args.target).waitFor({ state: "visible" });
      break;
    case "browser_verify_element_hidden":
      await locator(args.target).waitFor({ state: "hidden" });
      break;
    case "browser_verify_list_visible":
      if (args.item_role) {
        value = await verifyVisibleAccessibleNames(locator(args.target), args);
        break;
      }
      for (const text of args.items)
        await locator(args.target)
          .getByText(text)
          .filter({ visible: true })
          .first()
          .waitFor({ state: "visible" });
      break;
    case "browser_verify_value":
      assert.equal(await locator(args.target).inputValue(), args.value);
      break;
    case "browser_verify_form_values":
      value = await verifyFormValues(page, args, observations);
      break;
    case "browser_begin_form_edit":
      value = await beginFormEdit(page, args, observations);
      break;
    default:
      throw new Error("Unsupported browser action: " + tool);
  }
  let text =
    value === undefined ? "Executed " + tool : JSON.stringify(value, null, 2);
  if (Buffer.byteLength(text) > 16000) {
    const filename = `result-${index}.json`;
    writeFileSync(join(output, filename), text);
    files.push({ filename, kind: "text", media_type: "application/json" });
    text = text.slice(0, 12000) + "\n[Complete result retained in artifact.]";
  }
  return { text, files };
};

exports.snapshot = async function snapshot(page, output, index) {
  const tree = await page.locator("body").ariaSnapshot({ timeout: 5000 });
  const filename = `snapshot-${index}.yml`;
  writeFileSync(join(output, filename), tree);
  return { filename, kind: "snapshot", media_type: "text/plain" };
};
