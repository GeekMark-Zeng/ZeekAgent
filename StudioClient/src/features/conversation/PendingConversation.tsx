import { useEffect, useState } from "react";
import { MarkdownMessage } from "../../MarkdownMessage";
import { Localized } from "../../i18n";
import { records, text, type RecordValue } from "../../state/records";

export function PendingConversation({ input }: { input: RecordValue }) {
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
        <article className="message user">
          <div className="message-content">
            <header>
              <strong>You</strong>
            </header>
            {records(input.content_blocks)
              .filter((block) => block.type === "text")
              .map((block, index) => (
                <MarkdownMessage key={index} text={text(block.text)} />
              ))}
          </div>
        </article>
        <div
          className="submission-state"
          role="status"
          aria-label="Submitting first message"
        >
          <span className="agent-spinner" aria-hidden="true" />
          <strong>Submitting first message</strong>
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
