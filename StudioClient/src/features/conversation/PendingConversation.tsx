import { useEffect, useState } from "react";
import { MessageView } from "./MessageView";
import { Localized } from "../../i18n";
import { type RecordValue } from "../../state/records";
import { Glyph } from "../../ui";

export function PendingConversation({ input }: { input: RecordValue }) {
  const [submittedAt] = useState(() => new Date().toISOString());
  const [elapsed, setElapsed] = useState(0);
  useEffect(() => {
    const began = Date.now();
    const timer = setInterval(
      () => setElapsed(Math.floor((Date.now() - began) / 1000)),
      1000,
    );
    return () => clearInterval(timer);
  }, [input]);
  return (
    <Localized>
      <div className="pending-first-message">
        <MessageView
          message={{ ...input, role: "user", created_at: submittedAt }}
        />
        <div
          className="submission-state"
          role="status"
          aria-label="Submitting first message"
        >
          <Glyph name="send" size={14} />
          <strong className="activity-loading">Submitting first message</strong>
          <span>{elapsed}s</span>
          <p>Waiting for the background service to accept the message</p>
          {elapsed >= 10 && (
            <p>
              Connection or setup is taking longer than usual. Your message is
              preserved; retry will reuse the same request.
            </p>
          )}
        </div>
      </div>
    </Localized>
  );
}
