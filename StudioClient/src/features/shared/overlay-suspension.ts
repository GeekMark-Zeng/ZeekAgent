import { createContext, useContext, type ReactNode, type RefObject } from "react";
import { createPortal } from "react-dom";
import { useModalFocus } from "./use-modal-focus";

export const OverlaySuspended = createContext(false);

export function useDialogPortal(panel: RefObject<HTMLElement | null>, close: () => void) {
  const suspended = useContext(OverlaySuspended);
  useModalFocus(panel, close, !suspended);
  return (content: ReactNode) =>
    suspended ? null : createPortal(content, document.querySelector(".app") ?? document.body);
}
