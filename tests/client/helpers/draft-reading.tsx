import { createRoot } from "react-dom/client";
import { useState } from "react";
import { TranscriptViewport } from "../../../apps/studio/src/features/conversation/ConversationViewport";
import { useComposerHeight } from "../../../apps/studio/src/features/conversation/use-composer-height";
import { useConversationScroll } from "../../../apps/studio/src/features/conversation/use-conversation-scroll";
import "../../../apps/studio/src/styles.css";

const messages = Array.from({ length: 42 }, (_, index) => ({
  id: String(index),
  content_blocks: [{ type: "text", text: "A long message for the navigation preview. ".repeat(12) }],
}));

function Transcript() {
  const [draft, edit] = useState("");
  const scroll = useConversationScroll(0, null);
  const input = useComposerHeight(draft);
  return (
    <section className="chat-pane" style={{ height: "100vh" }}>
      <TranscriptViewport scroll={scroll} messages={messages}>
        {messages.map(({ id }) => (
          <p key={id} className="message user" data-message-id={id}>
            Message {id}
          </p>
        ))}
      </TranscriptViewport>
      <div className="composer-wrap">
        <div className="composer">
          <textarea
            ref={input}
            value={draft}
            onChange={(event) => edit(event.target.value)}
          />
        </div>
      </div>
    </section>
  );
}

createRoot(document.getElementById("root")!).render(<Transcript />);
