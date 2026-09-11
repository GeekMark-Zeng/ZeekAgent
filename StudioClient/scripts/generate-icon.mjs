import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { Lightning } from "@phosphor-icons/react";
import { mkdir, writeFile } from "node:fs/promises";
await mkdir(new URL("../src-tauri/icons/",import.meta.url),{recursive:true});
await writeFile(new URL("../src-tauri/icons/source.svg",import.meta.url),renderToStaticMarkup(createElement(Lightning,{size:512,weight:"fill",color:"#55b6f4"})));
