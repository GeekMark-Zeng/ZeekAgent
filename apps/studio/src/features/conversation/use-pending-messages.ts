import { useEffect, useRef, useState } from "react";
import { record, text, type RecordValue } from "../../../../../packages/client-core/records";

export interface PendingMessage {
  id: string;
  input: RecordValue;
  createdAt: string;
  receipt?: RecordValue;
}

function represented(pending: PendingMessage, history: RecordValue[]) {
  const receipt = pending.receipt;
  if (!receipt) return false;
  return history.some(
    (message) =>
      message.role === "user" &&
      (receipt.kind === "steer"
        ? record(message.run_input).id === receipt.id ||
          (Array.isArray(message.source_ids) &&
            message.source_ids.includes(receipt.id))
        : !!receipt.turn_id && message.turn_id === receipt.turn_id),
  );
}

export function usePendingMessages(history: RecordValue[]) {
  const [pending, setPending] = useState<PendingMessage[]>([]);
  const current = useRef("");
  const visible = pending.filter((message) => !represented(message, history));
  useEffect(() => {
    if (pending.some((message) => represented(message, history)))
      setPending((previous) =>
        previous.filter((message) => !represented(message, history)),
      );
  }, [history, pending]);
  return {
    messages: visible,
    start: (input: RecordValue | null) => {
      if (input) {
        current.current = crypto.randomUUID();
        const item = {
          id: current.current,
          input,
          createdAt: new Date().toISOString(),
        };
        setPending((previous) => [...previous, item]);
      } else {
        const id = current.current;
        setPending((previous) =>
          previous.filter((message) => message.id !== id || message.receipt),
        );
      }
    },
    accept: (receipt: RecordValue) => {
      const id = current.current;
      const accepted =
        text(receipt.turn_id) || receipt.kind === "steer"
          ? receipt
          : record(receipt.run);
      setPending((previous) =>
        previous.map((message) =>
          message.id === id ? { ...message, receipt: accepted } : message,
        ),
      );
    },
  };
}
