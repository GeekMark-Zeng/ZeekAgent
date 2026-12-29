import catalog from "./catalog.zh-CN.json" with { type: "json" };

export const copy = catalog;
export const workspace = (id) => copy.workspaces[id];
