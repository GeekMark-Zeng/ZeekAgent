import React, { useLayoutEffect, useRef, useState } from "react";
import { ArrowDown } from "@phosphor-icons/react";
import { copy } from "./content.js";

export function MessageHistory({ messages, children }) {
  const viewport = useRef(null);
  const following = useRef(true);
  const turns = messages.filter((message) => message.kind === "user");
  const previousUser = useRef(turns.at(-1)?.id);
  const [away, setAway] = useState(false);
  const [active, setActive] = useState(turns[0]?.id);
  const lastUser = turns.at(-1)?.id;

  function track() {
    const area = viewport.current;
    following.current = area.scrollHeight - area.clientHeight - area.scrollTop < 36;
    setAway(!following.current);
    const top = area.getBoundingClientRect().top + 24;
    const anchors = [...area.querySelectorAll("[data-user-turn]")];
    const current = anchors.findLast((anchor) => anchor.getBoundingClientRect().top <= top) ?? anchors[0];
    setActive(current?.dataset.userTurn);
  }
  function latest() {
    viewport.current.scrollTop = viewport.current.scrollHeight;
    track();
  }
  useLayoutEffect(() => {
    if (previousUser.current !== lastUser || following.current) latest();
    previousUser.current = lastUser;
  }, [messages, lastUser]);

  function jump(id) {
    const area = viewport.current;
    const target = [...area.querySelectorAll("[data-user-turn]")].find(
      (node) => node.dataset.userTurn === String(id),
    );
    if (!target) return;
    area.scrollTop += target.getBoundingClientRect().top - area.getBoundingClientRect().top - 12;
    track();
    setActive(id);
  }
  return (
    <div className="message-viewport">
      <div
        className={"chat-scroll" + (turns.length ? " has-navigation" : "")}
        role="region"
        aria-label={copy.messageHistory}
        onScroll={track}
        ref={viewport}
      >
        <div className="thread" role="log" aria-label={copy.channel} aria-live="polite">
          {children}
        </div>
      </div>
      {turns.length > 0 && (
        <nav className="turn-navigation" aria-label={copy.messageHistory}>
          <div>
            {turns.map((turn) => {
              const label = turn.text ?? copy[turn.key];
              return (
                <button
                  type="button"
                  key={turn.id}
                  title={label}
                  aria-label={copy.literalTurn + " · " + label}
                  aria-current={String(active) === String(turn.id) ? "location" : undefined}
                  onClick={() => jump(turn.id)}
                >
                  <span />
                </button>
              );
            })}
          </div>
        </nav>
      )}
      {away && (
        <button
          type="button"
          className="jump-latest"
          onClick={latest}
          title={copy.jumpLatest}
          aria-label={copy.jumpLatest}
        >
          <ArrowDown size={16} />
        </button>
      )}
    </div>
  );
}
