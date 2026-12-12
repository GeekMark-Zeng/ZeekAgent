import { expect, it } from "vitest";
import { measureDesktopLayout } from "./helpers/desktop-layout";

it.runIf(process.env.STUDIO_LIVE_RUNTIME === "1")(
  "settles and releases the popup after selecting an inspector tab in a separate native window",
  async () => {
    const result = await measureDesktopLayout("dock-menu");
    expect(result).toEqual({ selected: true, panelErrors: 0, overflowErrors: 0, released: true });
  },
  30000,
);
