import { createRoot } from "react-dom/client";
import { useState } from "react";
import { useComposerHeight } from "../../src/features/conversation/use-composer-height";
import { useConversationScroll } from "../../src/features/conversation/use-conversation-scroll";
import "../../src/styles.css";
import "../../src/features/conversation/conversation-navigation.css";

function Transcript() {
  const [draft, edit] = useState("");
  const scroll = useConversationScroll(0, null);
  const input = useComposerHeight(draft);
  return (
    <section className="chat-pane" style={{ height: "100vh" }}>
      <div className="message-viewport">
        <div
          className="message-scroll"
          ref={scroll.scrollRef}
          onScroll={scroll.onScroll}
        >
          <div className="message-scroll-content" ref={scroll.contentRef}>
            {Array.from({ length: 42 }, (_, index) => (
              <p key={index} className="message" data-message-id={index}>
                Message {index}
              </p>
            ))}
          </div>
        </div>
      </div>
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
