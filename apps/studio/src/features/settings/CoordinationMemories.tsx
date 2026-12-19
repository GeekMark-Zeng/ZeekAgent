import { useId, useRef, useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { MemoryBasis } from "../hyperagent/CoordinationMemorySource";
import { number, record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Button, Glyph } from "../../../../../packages/design-system/ui";
import { PageMessage, Pager, useCoordinationPage } from "../hyperagent/CoordinationPage";
import "./coordination-memories.css";

function Entry({ row, epoch, done }: { row: RecordValue; epoch: string; done: () => void }) {
  const t = useTranslation();
  const { api } = useClient();
  const [action, setAction] = useState<"revise" | "forget" | null>(null);
  const [draft, setDraft] = useState(text(row.content));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const request = useRef<{ signature: string; key: string } | null>(null);
  const basis = record(row.basis);
  const experience = Boolean(record(basis.report).id);
  const proposed = basis.strength === "inferred_experience";
  const active = row.status === "active";
  async function submit(decision: "revise" | "forget" | "confirm") {
    if (busy) return;
    setBusy(true);
    setError("");
    const content = draft.trim();
    const signature = JSON.stringify([row.id, row.version, epoch, decision, decision === "revise" && content]);
    if (request.current?.signature !== signature)
      request.current = { signature, key: crypto.randomUUID() };
    try {
      const operation = {
        revise: "reviseHyperMemory", forget: "forgetHyperMemory", confirm: "confirmHyperMemory",
      } as const;
      await api.mutate(operation[decision], {
        path: { memory_id: text(row.id) },
        body: { database_epoch: epoch, ...(decision === "revise" && { content }) },
        headers: { "If-Match": '"' + number(row.version) + '"', "Idempotency-Key": request.current.key },
      });
      done();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
      api.refresh("listHyperMemories");
    } finally {
      setBusy(false);
    }
  }
  return <div className="coordination-memory-detail">
    <small>{experience ? <>{t("Reporting workspace")} ·{" "}
      <span data-no-i18n>{text(record(basis.report).workspace_name)}</span></> :
      t(basis.strength === "user_correction" ? "User correction" : "Explicit user preference")}</small>
    {basis.policy_revision === null && <small>{t("Saved locally without an authorized model route")}</small>}
    {row.source_available === false ? <small>{t("Source unavailable")}</small> :
      <MemoryBasis basis={basis} />}
    {action === "revise" && <label>{t(experience ? "Lesson text" : "Preference text")}
      <textarea value={draft} onChange={event => setDraft(event.target.value)} rows={3} />
    </label>}
    {action === "forget" && <p>{t(experience ? "Forget this coordination lesson?" :
      "Forget this preference for future coordination decisions?")}</p>}
    <div className="coordination-memory-actions">
      {action ? <>
        <Button danger={action === "forget"} disabled={busy || (action === "revise" &&
          (!draft.trim() || draft.trim() === row.content))} onClick={() => void submit(action)}>
          {action === "revise" ? "Save correction" : "Confirm forget"}
        </Button>
        <Button disabled={busy} onClick={() => { setAction(null); setDraft(text(row.content)); }}>Cancel</Button>
      </> : <>
        {active && row.source_available !== false && (proposed ?
          <Button onClick={() => void submit("confirm")} disabled={busy}>Use in future coordination</Button> :
          <Button icon="edit" iconOnly={false} onClick={() => setAction("revise")}>
            {experience ? "Correct lesson" : "Correct preference"}</Button>)}
        <Button icon="trash" iconOnly={false} disabled={busy} onClick={() => setAction("forget")}>
          {experience ? "Forget lesson" : "Forget preference"}</Button>
      </>}
    </div>
    {error && <p role="alert">{error}</p>}
  </div>;
}

function Entries() {
  const t = useTranslation();
  const page = useCoordinationPage("listHyperMemories", {});
  const [selected, select] = useState("");
  return <div className="coordination-memory-list">
    <PageMessage page={page} empty="No coordination memories saved." />
    {page.loaded && !page.error && !page.rows.length && <p className="settings-section-description">
      {t("To save a preference, send /remember followed by the preference in HyperAgent.")}
    </p>}
    {page.rows.map(row => {
      const id = text(row.id), open = id === selected;
      const basis = record(row.basis);
      const state = row.status === "superseded" ? "Superseded" : basis.strength === "inferred_experience" ?
        "Awaiting confirmation" : basis.report ? "Confirmed experience" : "";
      return <article key={id}>
        <button type="button" className="coordination-memory-row" aria-expanded={open}
          onClick={() => select(open ? "" : id)}>
          <Glyph name={open ? "caret" : "chevron"} size={13} />
          <span data-no-i18n>{text(row.content)}</span>
          <small>{state ? t(state) : t("Revision") + " " + number(row.version)}</small>
        </button>
        {open && <Entry key={id + ":" + row.version} row={row} epoch={text(page.row.database_epoch)}
          done={() => select("")} />}
      </article>;
    })}
    <Pager page={page} />
  </div>;
}

export function CoordinationMemories() {
  const t = useTranslation();
  const [open, toggle] = useState(false);
  const id = useId();
  return <section className="settings-section-card coordination-memory">
    <button className="coordination-memory-heading" type="button" aria-expanded={open} aria-controls={id}
      onClick={() => toggle(!open)}>
      <Glyph name="brain" size={17} /><strong>{t("Coordination memory")}</strong>
      <Glyph name={open ? "caret" : "chevron"} size={14} />
    </button>
    <div id={id}>{open && <Entries />}</div>
  </section>;
}
