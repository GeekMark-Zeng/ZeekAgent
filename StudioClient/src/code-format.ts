import hljs from "highlight.js/lib/common";

export const codeExamples: Record<string, string> = {
  typescript:
    "interface RunSnapshot {\n  snapshot_cursor: string;\n  questions: string[];\n}\n\nasync function reconnect(runId: string) {\n  const snapshot = await getSnapshot(runId);\n  return subscribe(snapshot.snapshot_cursor);\n}",
  python:
    "from dataclasses import dataclass\n\n@dataclass\nclass RunSnapshot:\n    cursor: str\n    questions: list[str]\n\nasync def reconnect(run_id: str):\n    snapshot = await get_snapshot(run_id)\n    return subscribe(snapshot.cursor)",
  javascript:
    'export async function reconnect(runId) {\n  const snapshot = await getSnapshot(runId);\n  if (!snapshot.cursor) throw new Error("Missing cursor");\n  return subscribe(snapshot.cursor);\n}',
  rust: "#[derive(Debug)]\nstruct Snapshot {\n    cursor: String,\n    sequence: u64,\n}\n\nfn is_new_event(event: &Snapshot, last: u64) -> bool {\n    event.sequence > last\n}",
  csharp:
    "public sealed record Snapshot(string Cursor, int Sequence);\n\npublic async Task<Snapshot> RestoreAsync(string runId)\n{\n    var snapshot = await client.GetSnapshotAsync(runId);\n    return snapshot with { Sequence = snapshot.Sequence + 1 };\n}",
  go: 'package main\n\nimport "fmt"\n\nfunc restore(cursor string) error {\n    if cursor == "" {\n        return fmt.Errorf("missing cursor")\n    }\n    return nil\n}',
  java: "public record Snapshot(String cursor, int sequence) {}\n\npublic Snapshot restore(String runId) {\n    var snapshot = client.getSnapshot(runId);\n    return new Snapshot(snapshot.cursor(), snapshot.sequence());\n}",
  sql: "SELECT session_id, status, updated_at\nFROM runs\nWHERE status = 'waiting_approval'\nORDER BY updated_at DESC\nLIMIT 20;",
  json: '{\n  "status": "completed",\n  "snapshot_cursor": "cursor_1042",\n  "questions": [],\n  "pending_approvals": 1\n}',
  yaml: "workflow:\n  name: review-and-deliver\n  nodes:\n    - id: review\n      type: agent\n      config:\n        model: openai/demo-model",
  bash: '# Run only the affected checks\npython -m pytest tests/api/test_events.py -q\nnpm run typecheck\nprintf "Verification complete\\n"',
  css: ".message {\n  color: var(--text);\n  font-family: var(--ui-font);\n  display: grid;\n  gap: 12px;\n}",
};
export const languageLabels: Record<string, string> = {
  typescript: "TypeScript",
  javascript: "JavaScript",
  python: "Python",
  rust: "Rust",
  csharp: "C#",
  go: "Go",
  java: "Java",
  sql: "SQL",
  json: "JSON",
  yaml: "YAML",
  bash: "Shell",
  css: "CSS",
  xml: "HTML",
  plaintext: "Plain text",
};
export function normalizeLanguage(language: string): string {
  const key = language.toLowerCase();
  const aliases: Record<string, string> = {
    ts: "typescript",
    tsx: "typescript",
    js: "javascript",
    jsx: "javascript",
    py: "python",
    "c#": "csharp",
    cs: "csharp",
    yml: "yaml",
    sh: "bash",
    shell: "bash",
    html: "xml",
    text: "plaintext",
    txt: "plaintext",
  };
  const normalized = aliases[key] || key;
  return hljs.getLanguage(normalized) ? normalized : "plaintext";
}
export function highlightCode(code: string, language = "plaintext"): string {
  return hljs.highlight(code, {
    language: normalizeLanguage(language),
    ignoreIllegals: true,
  }).value;
}

const fileLanguages: Record<string, string> = {
  ts: "typescript",
  tsx: "typescript",
  mts: "typescript",
  cts: "typescript",
  js: "javascript",
  jsx: "javascript",
  mjs: "javascript",
  cjs: "javascript",
  py: "python",
  pyw: "python",
  pyi: "python",
  c: "c",
  h: "c",
  cc: "cpp",
  cxx: "cpp",
  hpp: "cpp",
  hh: "cpp",
  hxx: "cpp",
  ino: "arduino",
  cs: "csharp",
  fs: "fsharp",
  fsx: "fsharp",
  vb: "vbnet",
  rs: "rust",
  kt: "kotlin",
  kts: "kotlin",
  dart: "dart",
  m: "objectivec",
  mm: "objectivec",
  rb: "ruby",
  rake: "ruby",
  gemspec: "ruby",
  pl: "perl",
  pm: "perl",
  ex: "elixir",
  exs: "elixir",
  erl: "erlang",
  hrl: "erlang",
  clj: "clojure",
  cljs: "clojure",
  cljc: "clojure",
  edn: "clojure",
  hs: "haskell",
  lhs: "haskell",
  ml: "ocaml",
  mli: "ocaml",
  jl: "julia",
  sh: "bash",
  zsh: "bash",
  bash: "bash",
  ps1: "powershell",
  psm1: "powershell",
  psd1: "powershell",
  bat: "dos",
  cmd: "dos",
  ahk: "autohotkey",
  au3: "autoit",
  html: "xml",
  htm: "xml",
  xhtml: "xml",
  svg: "xml",
  xaml: "xml",
  axaml: "xml",
  csproj: "xml",
  fsproj: "xml",
  vbproj: "xml",
  resx: "xml",
  props: "xml",
  targets: "xml",
  vue: "xml",
  svelte: "xml",
  phtml: "php",
  hbs: "handlebars",
  md: "markdown",
  mdx: "markdown",
  adoc: "asciidoc",
  tex: "latex",
  sty: "latex",
  toml: "ini",
  cfg: "ini",
  yml: "yaml",
  jsonc: "json",
  json5: "json",
  gql: "graphql",
  proto: "protobuf",
  cmake: "cmake",
  mk: "makefile",
  v: "verilog",
  sv: "verilog",
  svh: "verilog",
  vh: "verilog",
  vhd: "vhdl",
  glsl: "glsl",
  vert: "glsl",
  frag: "glsl",
  asm: "x86asm",
  wat: "wasm",
};
const namedFileLanguages: Record<string, string> = {
  makefile: "makefile",
  gnumakefile: "makefile",
  "cmakelists.txt": "cmake",
  gemfile: "ruby",
  rakefile: "ruby",
  jenkinsfile: "groovy",
  ".bashrc": "bash",
  ".bash_profile": "bash",
  ".zshrc": "bash",
  ".profile": "bash",
  ".gitconfig": "ini",
  ".editorconfig": "ini",
};

export function languageForPath(path: string): string {
  const name = path.replace(/\\/g, "/").split("/").at(-1)!.toLowerCase();
  if (/^(dockerfile|containerfile)(\.|$)/.test(name)) return "dockerfile";
  if (/^\.env(\.|$)/.test(name)) return "bash";
  const extension = name.split(".").at(-1)!;
  return (
    namedFileLanguages[name] ||
    fileLanguages[extension] ||
    normalizeLanguage(extension)
  );
}

export async function highlightFile(
  code: string,
  path: string,
): Promise<string> {
  const { default: highlighter } = await import("highlight.js");
  return highlighter.highlight(code, {
    language: languageForPath(path),
    ignoreIllegals: true,
  }).value;
}

export async function highlightFileLines(
  code: string,
  path: string,
): Promise<string[]> {
  const html = await highlightFile(code, path);
  const spans: string[] = [];
  return html.split("\n").map((line) => {
    const prefix = spans.join("");
    for (const match of line.matchAll(/<span\b[^>]*>|<\/span>/g)) {
      if (match[0] === "</span>") spans.pop();
      else spans.push(match[0]);
    }
    return prefix + line + "</span>".repeat(spans.length);
  });
}
