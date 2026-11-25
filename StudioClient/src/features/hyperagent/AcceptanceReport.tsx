import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { MarkdownMessage } from "../../MarkdownMessage";
import { downloadFile, request, saveVerificationMarkdown } from "../../bridge/channel-client";
import { useTranslation } from "../../i18n";
import { useClient } from "../../state/client-context";
import { number, record } from "../../state/records";
import { Button, Glyph, IconButton } from "../../ui";
import { useModalFocus } from "../shared/use-modal-focus";
import { acceptanceMarkdown, type ReportSource } from "./acceptance-markdown";
import { BrowserReportLink } from "./BrowserReportLink";

export function OriginalReportFile({ artifact, process }: { artifact: string; process: string }) {
  const t = useTranslation();
  const { notice } = useClient();
  return <button type="button" className="text-button" onClick={() =>
    void downloadFile(artifact, `verification-${process}.json`).catch(error => {
      if (error.code !== "client_cancelled") notice(String(error.message || error));
    })}><Glyph name="download" size={13} />{t("Download original JSON")}</button>;
}

export function ReportReader({ source, close }: { source: ReportSource; close: () => void }) {
  const t = useTranslation();
  const { notice } = useClient();
  const ref = useRef<HTMLElement>(null);
  const [markdown, setMarkdown] = useState("");
  const [revision, setRevision] = useState(0);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [page, setPage] = useState(0);
  const sections = useMemo(() => markdown.split(/\n(?=## )/u), [markdown]);
  const pageSize = 24;
  const pages = Math.max(1, Math.ceil((sections.length - 1) / pageSize));
  const visible = pages === 1 ? markdown : [sections[0], ...sections.slice(1 + page * pageSize,
    1 + (page + 1) * pageSize)].join("\n");
  const body = useRef<HTMLDivElement>(null);
  useEffect(() => { if (body.current) body.current.scrollTop = 0; }, [page]);
  useModalFocus(ref, close);
  useEffect(() => {
    const controller = new AbortController();
    setError(""); setMarkdown(""); setPage(0);
    async function load() {
      let captured = source;
      if (attempt && source.kind === "progress") {
        const fresh = await request("getHyperObjective", { path: { objective_id: source.goal },
          query: { plan_view: "summary" }, signal: controller.signal });
        const objective = record(fresh.data);
        if (objective.id !== source.goal) throw Error("Source unavailable");
        captured = { ...source, objective };
      }
      const value = await acceptanceMarkdown(captured, t, controller.signal);
      if (!controller.signal.aborted) {
        setMarkdown(value);
        setRevision(number(captured.kind === "delivery" ? captured.receipt.requirements_revision
          : captured.kind === "progress" ? captured.objective.requirements_revision : captured.task.input_revision));
      }
    }
    void load().catch(cause => {
      if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : String(cause));
    });
    return () => controller.abort();
  }, [source, t, attempt]);
  const title = t(source.kind === "progress" ? "Progress report" : "Acceptance report");
  async function save() {
    if (!markdown || saving) return;
    setSaving(true);
    try { await saveVerificationMarkdown(markdown, revision); }
    catch (cause) {
      if (!(cause && typeof cause === "object" && "code" in cause && cause.code === "client_cancelled"))
        notice(cause instanceof Error ? cause.message : String(cause));
    } finally { setSaving(false); }
  }
  return createPortal(<div className="modal-backdrop" onClick={event => {
    if (event.target === event.currentTarget) close();
  }}>
    <section ref={ref} role="dialog" aria-modal="true" aria-label={title} className="modal hyper-report-reader">
      <header><span><Glyph name="file" size={17} />Markdown</span>
        <IconButton label="Close dialog" icon="close" onClick={close} /></header>
      <div className="hyper-report-page" ref={body}>
        {error ? <div role="alert"><p>{t(error)}</p><Button onClick={() => setAttempt(attempt + 1)}>Retry</Button></div>
          : markdown ? <MarkdownMessage text={visible} /> : <p role="status">{t("Loading…")}</p>}
      </div>
      <footer>{source.kind === "joint" && <BrowserReportLink task={source.task} report={source.attempt} />}
        {pages > 1 && <div className="hyper-report-pager">
        <IconButton icon="back" label="Previous page" disabled={!page} onClick={() => setPage(page - 1)} />
        <span>{page + 1} / {pages}</span>
        <IconButton icon="right" label="Next page" disabled={page + 1 >= pages} onClick={() => setPage(page + 1)} />
      </div>}
        <Button icon="download" iconOnly={false} primary disabled={!markdown || saving} onClick={() => void save()}>
        {t("Download Markdown")}
      </Button></footer>
    </section>
  </div>, document.querySelector(".app") ?? document.body);
}

export function AcceptanceReport({ source }: { source: ReportSource }) {
  const t = useTranslation();
  const [opened, setOpened] = useState<ReportSource | null>(null);
  return <>
    <button type="button" className="text-button hyper-open-report" aria-haspopup="dialog"
      onClick={() => setOpened(source)}>
      <Glyph name="file" size={15} />{t(source.kind === "progress" ? "View progress report" : "View acceptance report")}
      <Glyph name="right" size={12} />
    </button>
    {opened && <ReportReader source={opened} close={() => setOpened(null)} />}
  </>;
}
