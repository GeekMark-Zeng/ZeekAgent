import { useContext, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { desktopBridge } from "../../../../../packages/desktop-bridge/channel-client";
import { Button, DialogTitle, Field } from "../../../../../packages/design-system/ui";
import { LanguageContext, Localized } from "../../../../../packages/design-system/i18n";
import { useModalFocus } from "../shared/use-modal-focus";

export function FactoryReset({ managed }: { managed: boolean }) {
  const [open, setOpen] = useState(false);
  if (!managed) return null;
  const review = desktopBridge()?.reviewFactoryReset;
  if (!review) return null;
  return (
    <>
      <Localized>
        <div className="setting-row">
          <div>
            <strong>Factory reset</strong>
            <p>Remove local Studio data and settings. Project files in external workspaces stay in place.</p>
          </div>
          <Button danger onClick={() => setOpen(true)}>Review reset</Button>
        </div>
      </Localized>
      {open && createPortal(
        <ResetReview review={review} close={() => setOpen(false)} />,
        document.body,
      )}
    </>
  );
}

function ResetReview({ review, close }: {
  review: (language: "en" | "zh-CN") => Promise<void>;
  close: () => void;
}) {
  const language = useContext(LanguageContext);
  const panel = useRef<HTMLElement>(null);
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  useModalFocus(panel, () => { if (!busy) close(); });
  async function proceed() {
    if (busy || value !== "RESET") return;
    setBusy(true);
    try {
      await review(language);
    } catch {
      setError(true);
      setBusy(false);
    }
  }
  return (
    <Localized>
      <div className="modal-backdrop">
        <section className="modal service-connection" role="dialog" aria-modal="true" aria-label="Factory reset" ref={panel}>
          <header><DialogTitle icon="database">Factory reset</DialogTitle></header>
          <div className="modal-body factory-reset-review">
            <strong>This permanently removes local history and recovery options.</strong>
            <p>Sessions, checkpoints, model connections, saved credentials, managed backups and local preferences will be erased.</p>
            <p>External workspace files and exported copies are kept. Finish running tasks before continuing.</p>
            <p>Studio will close. Review the paths in a separate Windows dialog before making the final decision.</p>
            <Field label="Type RESET to continue">
              <input value={value} autoComplete="off" spellCheck={false} disabled={busy}
                onChange={event => setValue(event.currentTarget.value)} />
            </Field>
            {error && <p role="alert" className="error-panel">Could not open maintenance. Check the built-in service and installation.</p>}
          </div>
          <footer>
            <Button disabled={busy} onClick={close}>Cancel</Button>
            <Button danger disabled={busy || value !== "RESET"} onClick={() => void proceed()}>
              Exit and review
            </Button>
          </footer>
        </section>
      </div>
    </Localized>
  );
}
