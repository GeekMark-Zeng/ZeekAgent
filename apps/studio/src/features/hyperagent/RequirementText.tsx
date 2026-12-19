import { useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";

import { compactRequirement, shortenQuotedPath } from "../../../../../packages/client-core/hyperagent/requirement-text";

const pairedQuotes = /\u201c([^\u201c\u201d\r\n]+)\u201d|\u2018([^\u2018\u2019\r\n]+)\u2019/gu;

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
