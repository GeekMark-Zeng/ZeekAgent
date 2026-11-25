import { useState } from "react";
import { useTranslation } from "../../i18n";

export function compactRequirement(value: string) {
  return value.replace(/(["'])([A-Za-z]:[\\/][^"'\n]+|\\\\[^"'\n]+|\/[^"'\n]+)(?:\1|$)/g,
    (full, quote: string, path: string) => {
      const parts = path.split(/[\\/]+/).filter(Boolean);
      return path.length > 60 && parts.length > 2
        ? quote + "…/" + parts.slice(-2).join("/") + (full.endsWith(quote) ? quote : "") : full;
    });
}

export function RequirementText({ value }: { value: string }) {
  const t = useTranslation();
  const [full, setFull] = useState(false);
  const compact = compactRequirement(value);
  return <p className="hyper-requirement-text"><span data-no-i18n>{full ? value : compact}</span>
    {compact !== value && <button type="button" className="text-button" aria-expanded={full}
      onClick={() => setFull(!full)}>{t(full ? "Shorten paths" : "Show full paths")}</button>}
  </p>;
}
