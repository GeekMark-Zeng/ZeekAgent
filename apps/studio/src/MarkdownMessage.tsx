import {
  isValidElement,
  type ReactElement,
  useState,
  memo,
  useMemo,
} from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import type { Nodes, PhrasingContent, Root, Text } from "mdast";
import type { VFile } from "vfile";
import {
  highlightCode,
  languageLabels,
  normalizeLanguage,
} from "./code-format";
import { Glyph } from "../../../packages/design-system/ui";
import { useTranslation } from "../../../packages/design-system/i18n";
import { openExternal, downloadFile } from "../../../packages/desktop-bridge/channel-client";

// CommonMark leaves a closing ** literal after punctuation in compact CJK labels.
const cjkLabel = new RegExp(
  "(?<!\\*)\\*\\*(?!\\s)([^*\\r\\n]+(?:[\u3001\u3002\uff01\uff0c\uff1a\uff1b\uff1f](?=\\*\\*[\\p{L}\\p{N}])" +
  "|[%\uff05](?=\\*\\*\\p{Script=Han})))\\*\\*", "gu",
);

function strongLabels(node: Text, source: string): PhrasingContent[] {
  const { value, position } = node;
  if (!value.includes("**") || !position) return [node];
  const raw = source.slice(position.start.offset, position.end.offset);
  const escaped = new Set<number>();
  if (raw !== value) {
    // Escapes are decoded in text nodes. Ignore ambiguous ranges such as character references.
    const decoded = raw.replace(/\\([\\*])/g, (_, char, offset) => {
      escaped.add(offset - escaped.size);
      return char;
    });
    if (decoded !== value) return [node];
  }
  const parts: PhrasingContent[] = [];
  let start = 0;
  for (const match of value.matchAll(cjkLabel)) {
    const from = match.index;
    const end = from + match[0].length;
    if (escaped.has(from) || escaped.has(from + 1) || escaped.has(end - 2) || escaped.has(end - 1)) continue;
    if (start < from) parts.push({ type: "text", value: value.slice(start, from) });
    parts.push({ type: "strong", children: [{ type: "text", value: match[1] }] });
    start = end;
  }
  if (!start) return [node];
  if (start < value.length) parts.push({ type: "text", value: value.slice(start) });
  return parts;
}

function remarkStrongLabels() {
  return (tree: Root, file: VFile) => {
    const source = String(file);
    if (!source.includes("**")) return;
    function visit(node: Nodes) {
      if (node.type === "paragraph" || node.type === "heading" || node.type === "tableCell") {
        node.children = node.children.flatMap(child => child.type === "text" ? strongLabels(child, source) : child);
      } else if ("children" in node) {
        node.children.forEach(visit);
      }
    }
    visit(tree);
  };
}

// Only restore literal paths if they account for every decoded escape in this text node.
// Code, links, HTML and Markdown escapes outside a path keep their normal semantics.
function preservePathSeparators(node: Nodes, source: string) {
  if (node.type === "text" && node.position) {
    const raw = source.slice(node.position.start.offset, node.position.end.offset);
    if (raw === node.value) return;
    const paths = /(?:[a-zA-Z]:\\|\\\\(?=[^\\/\s]+\\))[^\s<>:"|]*/g;
    const escapedAsciiPunctuation = /\\([!-/:-@[-`{-~])/g;
    const decoded = raw.replace(paths, path => path.replace(escapedAsciiPunctuation, "$1"));
    if (node.value === decoded) node.value = raw;
  } else if ("children" in node) {
    node.children.forEach(child => preservePathSeparators(child, source));
  }
}

function remarkUserInput() {
  return (tree: Root, file: VFile) => {
    const source = String(file);
    if (source.includes("\\")) preservePathSeparators(tree, source);
    // CommonMark trims plain paragraphs. Preserve whitespace in an unformatted instruction.
    const paragraph = tree.children[0];
    if (tree.children.length !== 1 || paragraph?.type !== "paragraph" || paragraph.children.length !== 1) return;
    const part = paragraph.children[0];
    if (part.type === "text" && part.value === source.trim()) part.value = source;
  };
}

const messagePlugins = [remarkGfm, remarkStrongLabels];
const inputPlugins = [...messagePlugins, remarkUserInput];

export const CodeBlock = memo(function CodeBlock({
  code,
  language = "plaintext",
}: {
  code: string;
  language?: string;
}) {
  const t = useTranslation();
  const [copied, setCopied] = useState(false);
  const normalized = normalizeLanguage(language);
  const highlighted = useMemo(
    () => highlightCode(code, normalized),
    [code, normalized],
  );
  return (
    <div className="code-block" translate="no">
      <div className="code-block-toolbar">
        <span>
          <Glyph name="code" size={14} />
          {t(languageLabels[normalized] || normalized)}
        </span>
        <button
          type="button"
          className="icon-button"
          aria-label={t(copied ? "Copied" : "Copy code")}
          data-tooltip={t(copied ? "Copied" : "Copy code")}
          aria-describedby="zeek-tooltip"
          onClick={async () => {
            try {
              await navigator.clipboard.writeText(code);
              setCopied(true);
              window.setTimeout(() => setCopied(false), 1800);
            } catch {
              setCopied(false);
            }
          }}
        >
          <Glyph name={copied ? "check" : "copy"} size={15} />
        </button>
      </div>
      <pre>
        <code
          className={`hljs language-${normalized}`}
          dangerouslySetInnerHTML={{ __html: highlighted }}
        />
      </pre>
    </div>
  );
});
const markdownComponents: Components = {
  pre: ({ children }) => {
    const child = isValidElement(children)
      ? (children as ReactElement<{
          className?: string;
          children?: string;
        }>)
      : null;
    const language =
      child?.props.className?.match(/language-([^ ]+)/)?.[1] || "plaintext";
    return (
      <CodeBlock
        language={language}
        code={String(child?.props.children ?? "").replace(/\n$/, "")}
      />
    );
  },
  a: ({ children, node: _node, ...props }) => (
    <a
      {...props}
      target="_blank"
      rel="noopener noreferrer"
      onClick={(event) => {
        event.preventDefault();
        const href = props.href || "";
        const artifact = href.match(/^\/api\/v1\/artifacts\/([^/]+)\/content$/);
        if (artifact)
          void downloadFile(decodeURIComponent(artifact[1]), "artifact").catch(
            () => {},
          );
        else if (/^https?:\/\//.test(href))
          void openExternal(href).catch(() => {});
      }}
    >
      {children}
    </a>
  ),
  table: ({ children, node: _node, ...props }) => (
    <div className="markdown-table-scroll">
      <table {...props}>{children}</table>
    </div>
  ),
  img: ({ alt }) => <span className="muted">{alt || "Image"}</span>,
};
const recordedComponents: Components = {
  ...markdownComponents,
  a: ({ children }) => <span className="markdown-link-label">{children}</span>,
};
export const MarkdownMessage = memo(function MarkdownMessage({
  text,
  streaming = false,
  inertLinks = false,
  userInput = false,
}: {
  text: string;
  streaming?: boolean;
  inertLinks?: boolean;
  userInput?: boolean;
}) {
  return (
    <div
      className={`markdown-body ${streaming ? "is-streaming" : ""}`}
      translate="no"
      data-user-input={userInput || undefined}
    >
      {/* Without a raw HTML plugin, react-markdown escapes markup in drafts and user messages as text. */}
      <ReactMarkdown
        remarkPlugins={userInput ? inputPlugins : messagePlugins}
        skipHtml={!userInput}
        components={inertLinks ? recordedComponents : markdownComponents}
      >
        {text}
      </ReactMarkdown>
      {streaming && <span className="stream-caret" aria-hidden="true" />}
    </div>
  );
});
