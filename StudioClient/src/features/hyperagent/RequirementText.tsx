import { useState } from "react";
import { useTranslation } from "../../i18n";

const pairedQuotes = /\u201c([^\u201c\u201d\r\n]+)\u201d|\u2018([^\u2018\u2019\r\n]+)\u2019/gu;

function shortenQuotedPath(quoted: string, path: string) {
  if (path.length <= 60) return quoted;
  const parts = path.split(/[\\/]+/).filter(Boolean);
  if (parts.length <= 2) return quoted;
  return quoted[0] + "…/" + parts.slice(-2).join("/") + quoted.slice(1 + path.length);
}

export function compactRequirement(value: string) {
  return value.replace(/(["'])([A-Za-z]:[\\/][^"'\n]+|\\\\[^"'\n]+|\/[^"'\n]+)(?:\1|$)/g,
    (quoted, _quote, path: string) => shortenQuotedPath(quoted, path));
}

export function RequirementText({ value }: { value: string }) {
  const t = useTranslation();
  const [full, setFull] = useState(false);
  const compact = compactRequirement(value).replace(pairedQuotes, (quoted, double?: string, single?: string) => {
    const path = double ?? single ?? "";
    return /^(?:[A-Za-z]:[\\/]|\\\\|\/)/u.test(path) ? shortenQuotedPath(quoted, path) : quoted;
  });
  return <p className="hyper-requirement-text"><span data-no-i18n>{full ? value : compact}</span>
    {compact !== value && <button type="button" className="text-button" aria-expanded={full}
      onClick={() => setFull(!full)}>{t(full ? "Shorten paths" : "Show full paths")}</button>}
  </p>;
}
