import { useId, useRef, useState } from "react";
import { useTranslation } from "../../i18n";
import { useClient } from "../../state/client-context";
import { CoordinationInstruction } from "../hyperagent/CoordinationMemorySource";
import { number, record, text, type RecordValue } from "../../state/records";
import { Button, Glyph } from "../../ui";
import { PageMessage, Pager, useCoordinationPage } from "../hyperagent/CoordinationPage";
import "./coordination-memories.css";

function Entry({ row, epoch, done }: { row: RecordValue; epoch: string; done: () => void }) {
  const t = useTranslation();
  const { api } = useClient();
  const [action, setAction] = useState<"revise" | "forget" | null>(null);
  const [opened, setOpened] = useState(false);
  const [draft, setDraft] = useState(text(row.content));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const request = useRef<{ signature: string; key: string } | null>(null);
  const basis = record(row.basis);
  const active = row.status === "active";
  async function submit() {
    if (!action || busy) return;
    setBusy(true);
    setError("");
    const content = draft.trim();
    const signature = JSON.stringify([row.id, row.version, epoch, action, action === "revise" && content]);
    if (request.current?.signature !== signature)
      request.current = { signature, key: crypto.randomUUID() };
    try {
      await api.mutate(action === "revise" ? "reviseHyperMemory" : "forgetHyperMemory", {
        path: { memory_id: text(row.id) },
        body: { database_epoch: epoch, ...(action === "revise" && { content }) },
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
    <small>{t(basis.strength === "user_correction" ? "User correction" : "Explicit user preference")}</small>
    {basis.policy_revision === null && <small>{t("Saved locally without an authorized model route")}</small>}
    {row.source_available === false ? <small>{t("Source unavailable")}</small> :
      <button type="button" className="text-button" aria-expanded={opened} onClick={() => setOpened(!opened)}>
        <Glyph name={opened ? "caret" : "chevron"} size={12} />{t("Original instruction")}
      </button>}
    {opened && row.source_available !== false && <CoordinationInstruction basis={basis} />}
    {action === "revise" && <label>{t("Preference text")}
      <textarea value={draft} onChange={event => setDraft(event.target.value)} rows={3} />
    </label>}
    {action === "forget" && <p>{t("Forget this preference for future coordination decisions?")}</p>}
    <div className="coordination-memory-actions">
      {action ? <>
        <Button danger={action === "forget"} disabled={busy || (action === "revise" &&
          (!draft.trim() || draft.trim() === row.content))} onClick={() => void submit()}>
          {action === "revise" ? "Save correction" : "Confirm forget"}
        </Button>
        <Button disabled={busy} onClick={() => { setAction(null); setDraft(text(row.content)); }}>Cancel</Button>
      </> : <>
        {active && row.source_available !== false && (
          <Button icon="edit" iconOnly={false} onClick={() => setAction("revise")}>Correct preference</Button>
        )}
        <Button icon="trash" iconOnly={false} onClick={() => setAction("forget")}>Forget preference</Button>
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
    <PageMessage page={page} empty="No coordination preferences saved." />
    {page.loaded && !page.error && !page.rows.length && <p className="settings-section-description">
      {t("To save a preference, send /remember followed by the preference in HyperAgent.")}
    </p>}
    {page.rows.map(row => {
      const id = text(row.id), open = id === selected;
      return <article key={id}>
        <button type="button" className="coordination-memory-row" aria-expanded={open}
          onClick={() => select(open ? "" : id)}>
          <Glyph name={open ? "caret" : "chevron"} size={13} />
          <span data-no-i18n>{text(row.content)}</span>
          <small>{row.status === "superseded" ? t("Superseded") : t("Revision") + " " + number(row.version)}</small>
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
