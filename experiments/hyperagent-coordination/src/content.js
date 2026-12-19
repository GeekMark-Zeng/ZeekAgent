import source from "../content.zh.md?raw";

const catalog = source.match(/```json\s*([\s\S]*?)\s*```/);
if (!catalog) throw new Error("The prototype copy catalog is missing.");
export const copy = JSON.parse(catalog[1]);
export const workspace = (id) => copy.workspaces[id];
