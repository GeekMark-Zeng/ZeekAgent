import { useEffect, useState } from "react";
import type { BrowserState } from "../../../../../contracts/ipc/browser";

export function useVerificationBrowserState(sessionId: string) {
  const [state, setState] = useState<BrowserState>();
  useEffect(() => {
    const browser = window.zeekDesktop?.browser;
    if (!browser || !sessionId) return;
    let alive = true;
    let received = false;
    const release = browser.onChanged((value) => {
      received = true;
      if (alive) setState(value);
    });
    void browser
      .state()
      .then((value) => {
        if (alive && !received) setState(value);
      })
      .catch(() => {});
    return () => {
      alive = false;
      release();
    };
  }, [sessionId]);
  return state;
}
