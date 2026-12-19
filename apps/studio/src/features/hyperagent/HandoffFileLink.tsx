import { useEffect, useRef, useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { number, record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";

export function HandoffFileLink({ task, goal, handoff }: {
  task: string;
  goal: string;
  handoff: RecordValue;
}) {
  const { api, selectWorkspace, selectSession } = useClient();
  const t = useTranslation();
  const [opening, setOpening] = useState(false);
  const [error, setError] = useState("");
  const active = useRef(false);
  useEffect(() => {
    active.current = true;
    return () => { active.current = false; };
  }, []);

  async function open() {
    setOpening(true);
    setError("");
    try {
      const source = record(await api.read(
        "getHyperHandoffFileSource",
        { path: { task_id: task, handoff_id: text(handoff.id) }, query: { objective_id: goal } },
        true,
      ));
      if (!active.current) return;
      if (source.path !== handoff.path || source.digest !== handoff.digest ||
        !text(source.message_id) || !text(source.workspace_id) || !text(source.session_id) ||
        !text(source.run_id) || number(source.generation) < 1) {
        throw new Error("The original file receipt could not be verified.");
      }
      selectWorkspace(text(source.workspace_id));
      selectSession(text(source.session_id), {
        kind: "delivery_file",
        id: text(source.message_id),
        runId: text(source.run_id),
        generation: number(source.generation),
        path: text(source.path),
        digest: text(source.digest),
        revalidated: source.revalidated === true,
      });
    } catch (cause) {
      if (active.current) setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      if (active.current) setOpening(false);
    }
  }

  return <>
    <button type="button" className="hyper-handoff-file" title={t("Open delivered file in Changes")}
      disabled={opening} aria-busy={opening} onClick={() => void open()}>
      <Glyph name="file" size={15} />
      <code data-no-i18n>{text(handoff.path)}</code>
      <small data-no-i18n>v{number(handoff.publication_version)}</small>
      <Glyph name={opening ? "refresh" : "right"} className={opening ? "hyper-spinning" : undefined} size={13} />
    </button>
    {error && <p className="hyper-read-error" role="alert">{t(error)}</p>}
  </>;
}
