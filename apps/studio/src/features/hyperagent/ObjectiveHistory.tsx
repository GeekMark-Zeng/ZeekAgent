import { Fragment, useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { usePreferences } from "../../preferences";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { text } from "../../../../../packages/client-core/records";
import { Glyph, IconButton } from "../../../../../packages/design-system/ui";
import { Pager } from "./CoordinationPage";
import { QueryError } from "./QueryError";
import { objectiveStatus } from "./objective-status";

export function ObjectiveHistory({ panelId, selected, select, close, conversation }: {
  panelId: string;
  selected: string;
  conversation?: string;
  select: (id: string, title: string) => void;
  close: () => void;
}) {
  const t = useTranslation();
  const { preferences } = usePreferences();
  const { api } = useClient();
  const [trail, setTrail] = useState<string[]>([]);
  const cursor = trail.at(-1);
  const options = {
    query: { limit: 30, ...(conversation && { conversation_id: conversation }), ...(cursor && { cursor }) },
  };
  const key = api.key("listHyperObjectives", options);
  const page = useQuery("listHyperObjectives", options);
  useEffect(() => () => api.evict("listHyperObjectives", options), [api, key]);
  const next = text(page.row.next_cursor);
  const list = useRef<HTMLDivElement>(null);
  const focusedPage = useRef("");
  useEffect(() => {
    if (!page.loaded || focusedPage.current === key || !list.current) return;
    const current = list.current.querySelector<HTMLButtonElement>("button[aria-current]");
    const target = current || list.current.querySelector<HTMLButtonElement>("button");
    if (!target) return;
    focusedPage.current = key;
    target.focus();
  }, [key, page.loaded, page.rows]);

  function navigate(event: KeyboardEvent<HTMLDivElement>) {
    const keys = ["ArrowDown", "ArrowUp", "Home", "End"];
    if (!keys.includes(event.key) || !(event.target instanceof HTMLButtonElement)) return;
    const rows = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>("button.hyper-history-row"));
    const index = rows.indexOf(event.target);
    if (index < 0) return;
    event.preventDefault();
    let destination = index;
    if (event.key === "ArrowDown") destination = Math.min(index + 1, rows.length - 1);
    if (event.key === "ArrowUp") destination = Math.max(index - 1, 0);
    if (event.key === "Home") destination = 0;
    if (event.key === "End") destination = rows.length - 1;
    rows[destination].focus();
  }

  const language = preferences.language;
  const { day, clock, timestamp } = useMemo(() => ({
    day: new Intl.DateTimeFormat(language, { dateStyle: "long" }),
    clock: new Intl.DateTimeFormat(language, { timeStyle: "short" }),
    timestamp: new Intl.DateTimeFormat(language, { dateStyle: "medium", timeStyle: "short" }),
  }), [language]);
  let previousDay = "";
  return (
    <section id={panelId} className="hyper-history" aria-label={t("Objective history")}>
      <header>
        <Glyph name="history" size={17} />
        <h2>{t("Objective history")}</h2>
        <IconButton icon="close" label="Close history" onClick={close} />
      </header>
      <div className="hyper-history-list" key={key} ref={list} onKeyDown={navigate}>
        {page.error ? <QueryError message={page.error.message} retry={page.reload} />
          : !page.loaded ? <p className="hyper-muted" role="status">{t("Loading…")}</p>
          : !page.rows.length && <p className="hyper-muted">{t("No objectives yet.")}</p>}
        {page.rows.map(row => {
          const id = text(row.id);
          const title = text(row.title);
          const instant = text(row.created_at);
          const created = new Date(instant);
          const dated = Number.isFinite(created.getTime());
          const group = dated ? day.format(created) : "";
          const showDay = group && group !== previousDay;
          previousDay = group;
          const status = objectiveStatus(row, "history");
          const label = t(status.label);
          const fullDate = dated ? t("Created {date}").replace("{date}", timestamp.format(created)) : "";
          const statusId = `${panelId}-${id}-state`;
          const dateId = `${panelId}-${id}-date`;
          return <Fragment key={id}>
            {showDay && <h3 className="hyper-history-day">{group}</h3>}
            <button className="hyper-history-row" type="button" aria-label={title}
              aria-describedby={[label && statusId, dated && dateId].filter(Boolean).join(" ") || undefined}
              aria-current={id === selected || undefined} onClick={() => select(id, title)}>
              <span className="hyper-history-symbol" data-tone={status.tone}>
                <Glyph name={status.icon} size={17} />
              </span>
              <span className="hyper-history-copy">
                <strong title={title}>{title}</strong>
                {label && <small id={statusId}>{label}</small>}
              </span>
              {dated && <time dateTime={instant} title={fullDate}>
                <span aria-hidden="true">{clock.format(created)}</span>
                <span className="sr-only" id={dateId}>{fullDate}</span>
              </time>}
              {id === selected && <Glyph name="check" size={15} />}
            </button>
          </Fragment>;
        })}
      </div>
      <Pager page={{
        number: trail.length + 1,
        previous: trail.length ? () => setTrail(trail.slice(0, -1)) : undefined,
        next: next && !trail.includes(next) ? () => setTrail([...trail, next]) : undefined,
      }} />
    </section>
  );
}
