import { expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { operations } from "../../packages/client-core/settings/schema-tools";
import {
  MenuGlyph,
  uniqueMenuIcons,
  type MenuIcon,
} from "../../apps/studio/src/features/shared/MenuGlyph";
import {
  operationIcon,
  operationIconPlans,
} from "../../apps/studio/src/features/shared/operation-icons";
import {
  menuControlIcons,
  mergePanelIcon,
} from "../../apps/studio/src/features/shared/menu-control-icons";
import { panelIcons, panelIds } from "../../apps/studio/src/features/docking/layout";

it("provides a reviewed icon for every API operation", () => {
  expect(Object.keys(operationIconPlans).sort()).toEqual(
    operations.map((operation) => operation.id).sort(),
  );
});

it("renders distinct graphics for different fixed menu functions", () => {
  const entries: [string, MenuIcon][] = [
    ...operations.map(
      (operation) =>
        [operation.id, operationIcon(operation.id)] as [string, MenuIcon],
    ),
    ...Object.entries(menuControlIcons),
    ...Object.entries(panelIcons).map(
      ([id, icon]) => [`panel:${id}`, icon] as [string, MenuIcon],
    ),
    ...([...panelIds, "verification"] as const).map(
      (id) => [`merge:${id}`, mergePanelIcon(id)] as [string, MenuIcon],
    ),
  ];
  const seen = new Map<string, string>();
  const collisions: string[] = [];
  for (const [id, icon] of entries) {
    const graphic = renderToStaticMarkup(<MenuGlyph icon={icon} />).replace(
      / data-menu-icon="[^"]*"/g,
      "",
    );
    if (seen.has(graphic)) collisions.push(`${seen.get(graphic)} = ${id}`);
    seen.set(graphic, id);
  }
  expect(collisions).toEqual([]);
});

it("leaves unknown and colliding icons blank instead of repeating a fallback", () => {
  expect(
    uniqueMenuIcons([
      { icon: "code" },
      { icon: "code" },
      { icon: "tree" },
      {},
      { icon: null },
    ]),
  ).toEqual([null, null, "tree", null, null]);
});
