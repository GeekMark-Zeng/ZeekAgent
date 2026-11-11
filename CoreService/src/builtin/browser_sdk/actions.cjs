// All functions run through the public SDK; user functions execute only in the page world.
const assert = require("node:assert/strict");
const { join } = require("node:path");
const { writeFileSync } = require("node:fs");
const { savedJson } = require("./stored-backup.cjs");
const {
  nativeEdit,
  beginFormEdit,
  verifyFormValues,
} = require("./form-evidence.cjs");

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
      await nativeEdit(locator(args.target), observations, () =>
        locator(args.target).selectOption(args.values),
      );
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
