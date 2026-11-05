import { useEffect, useMemo, useState } from "react";
import { highlightFile } from "../../code-format";
import { useTranslation } from "../../i18n";

export function FileSourceView({ path, text }: { path: string; text: string }) {
  const t = useTranslation();
  const [result, setResult] = useState<{ path: string; text: string; html: string }>();
  const numbers = useMemo(
    () => text.split(/\r\n|\r|\n/).map((_, index) => index + 1).join("\n"),
    [text],
  );
  useEffect(() => {
    let active = true;
    void highlightFile(text, path)
      .then((html) => {
        if (active) setResult({ path, text, html });
      })
      .catch(() => {
        // Keep the source readable if a language chunk cannot load.
      });
    return () => {
      active = false;
    };
  }, [path, text]);
  const html = result?.path === path && result.text === text ? result.html : undefined;
  return (
    <div className="workspace-source-view" role="region" aria-label={t("File contents")} tabIndex={0} data-no-i18n>
      <pre className="workspace-source-numbers" aria-hidden="true">
        {numbers}
      </pre>
      <pre className="workspace-source-code">
        {html === undefined ? (
          <code>{text}</code>
        ) : (
          <code className="hljs" dangerouslySetInnerHTML={{ __html: html }} />
        )}
      </pre>
    </div>
  );
}
