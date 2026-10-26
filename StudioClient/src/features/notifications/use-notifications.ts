import { useCallback, useEffect, useReducer, useRef } from "react";

export const toastLifetime = 5000;
export const toastExitDuration = 180;
const toastLimit = 3;

interface PendingNotice {
  id: number;
  message: string;
}
export interface ToastNotice extends PendingNotice {
  expiresAt: number;
  removeAt?: number;
}
interface NoticeQueue {
  visible: ToastNotice[];
  pending: PendingNotice[];
}
type NoticeAction =
  | { type: "add"; item: PendingNotice; now: number }
  | { type: "dismiss"; id: number; now: number }
  | { type: "tick"; now: number };

function reduceQueue(state: NoticeQueue, action: NoticeAction): NoticeQueue {
  const { now } = action;
  if (action.type === "add") {
    if (state.visible.length < toastLimit)
      return {
        ...state,
        visible: [
          ...state.visible,
          { ...action.item, expiresAt: now + toastLifetime },
        ],
      };
    const pending = [...state.pending, action.item].slice(-toastLimit);
    let overflow =
      state.visible.filter((item) => item.removeAt === undefined).length +
      pending.length -
      toastLimit;
    const visible = state.visible.map((item) => {
      if (item.removeAt !== undefined || overflow <= 0) return item;
      overflow--;
      return { ...item, removeAt: now + toastExitDuration };
    });
    return { visible, pending };
  }
  if (action.type === "dismiss")
    return {
      ...state,
      visible: state.visible.map((item) =>
        item.id === action.id && item.removeAt === undefined
          ? { ...item, removeAt: now + toastExitDuration }
          : item,
      ),
    };
  const visible = state.visible
    .filter((item) => item.removeAt === undefined || item.removeAt > now)
    .map((item) =>
      item.removeAt === undefined && item.expiresAt <= now
        ? { ...item, removeAt: now + toastExitDuration }
        : item,
    );
  const pending = [...state.pending];
  while (pending.length && visible.length < toastLimit)
    visible.push({ ...pending.shift()!, expiresAt: now + toastLifetime });
  return { visible, pending };
}

export function useNotifications() {
  const [queue, dispatch] = useReducer(reduceQueue, {
    visible: [],
    pending: [],
  });
  const sequence = useRef(0);
  const notice = useCallback((message: string) => {
    if (!message) return;
    dispatch({
      type: "add",
      item: { id: ++sequence.current, message },
      now: Date.now(),
    });
  }, []);
  const dismiss = useCallback((id: number) => {
    dispatch({ type: "dismiss", id, now: Date.now() });
  }, []);
  useEffect(() => {
    if (!queue.visible.length) return;
    const deadline = Math.min(
      ...queue.visible.map((item) => item.removeAt ?? item.expiresAt),
    );
    const timer = setTimeout(
      () => dispatch({ type: "tick", now: Date.now() }),
      Math.max(0, deadline - Date.now()),
    );
    return () => clearTimeout(timer);
  }, [queue.visible]);
  return { notifications: queue.visible, notice, dismiss };
}
