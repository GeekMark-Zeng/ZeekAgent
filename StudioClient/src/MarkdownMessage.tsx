import {
  isValidElement,
  type ReactElement,
  useState,
  memo,
  useMemo,
} from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  highlightCode,
  languageLabels,
  normalizeLanguage,
} from "./code-format";
import { Glyph } from "./ui";
import { useTranslation } from "./i18n";
import { openExternal, downloadFile } from "./bridge/channel-client";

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
export const MarkdownMessage = memo(function MarkdownMessage({
  text,
  streaming = false,
}: {
  text: string;
  streaming?: boolean;
}) {
  return (
    <div
      className={`markdown-body ${streaming ? "is-streaming" : ""}`}
      translate="no"
    >
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        skipHtml
        components={markdownComponents}
      >
        {text}
      </ReactMarkdown>
      {streaming && <span className="stream-caret" aria-hidden="true" />}
    </div>
  );
});
