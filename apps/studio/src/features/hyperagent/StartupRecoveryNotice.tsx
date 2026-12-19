import { useEffect, useRef, useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { number, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";

export function StartupRecoveryNotice({ progress }: { progress: RecordValue }) {
  const { api } = useClient();
  const t = useTranslation();
  const phase = text(progress.phase);
  const total = number(progress.total),
    remaining = number(progress.remaining),
    manual = number(progress.needs_review);
  const checking = phase === "checking";
  const [recentlyChecking, setRecentlyChecking] = useState(checking);
  const previous = useRef(remaining);
  useEffect(() => {
    if (previous.current !== remaining) {
      previous.current = remaining;
      api.refresh("listHyperTasks");
      api.refresh("getHyperTask");
    }
  }, [api, remaining]);
  useEffect(() => {
    if (!checking) return;
    setRecentlyChecking(true);
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const refresh = async () => {
      try {
        await api.read("getHyperAgent", {}, true);
      } catch {
        /* The connection view owns errors. */
      }
      if (active) timer = setTimeout(refresh, 1000);
    };
    timer = setTimeout(refresh, 1000);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [api, checking]);
  useEffect(() => {
    if (checking || !recentlyChecking) return;
    const timer = setTimeout(() => setRecentlyChecking(false), 4000);
    return () => clearTimeout(timer);
  }, [checking, recentlyChecking]);
  if (!total || (!checking && (!phase || (!manual && !recentlyChecking))))
    return null;
  return (
    <div
      className="hyper-startup"
      data-checking={checking}
      data-attention={!checking && manual > 0}
    >
      <Glyph
        name={checking ? "history" : manual ? "warning" : "success"}
        size={17}
      />
      <div className="hyper-startup-copy">
        <strong role="status">
          {t(
            checking
              ? "Checking tasks after restart"
              : "Startup checks complete",
          )}
        </strong>
        {checking ? (
          <span>{t("You can view or stop tasks.")}</span>
        ) : (
          manual > 0 && (
            <span>
              {t("{count} flagged for manual review at startup").replace(
                "{count}",
                String(manual),
              )}
            </span>
          )
        )}
      </div>
      {checking && (
        <div className="hyper-startup-meter">
          <span>
            {t("{count} remaining").replace("{count}", String(remaining))}
          </span>
          <progress
            aria-label={t("Startup checks")}
            aria-valuenow={total - remaining}
            aria-valuemax={total}
            max={total}
            value={total - remaining}
          />
        </div>
      )}
    </div>
  );
}
