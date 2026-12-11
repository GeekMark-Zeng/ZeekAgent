import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";

interface ReadingPosition {
  top: number;
  following: boolean;
  anchor?: { id: string; offset: number };
}
const bottomTolerance = 8;
const messageSelector = ".message[data-message-id]";
const emptyIds: string[] = [];

function indexMessages(area: HTMLElement) {
  const messages = [...area.querySelectorAll<HTMLElement>(messageSelector)]
    .filter(node => !node.closest("[hidden]"));
  const users = messages.filter(node => node.classList.contains("user"));
  return { messages, users, userIds: users.map(node => node.dataset.messageId!) };
}

function messagesChanged(changes: MutationRecord[]) {
  return changes.some(change => {
    if (change.type === "attributes") return true;
    return [...change.addedNodes, ...change.removedNodes].some(node =>
      node instanceof HTMLElement && (node.matches(messageSelector) || node.querySelector(messageSelector)),
    );
  });
}

// The transcript lays out messages vertically. Measure only the nodes needed
// to locate the viewport, even when a streamed reply changes their heights.
function firstAfter(nodes: HTMLElement[], edge: "top" | "bottom", threshold: number) {
  let start = 0;
  let end = nodes.length;
  while (start < end) {
    const middle = Math.floor((start + end) / 2);
    if (nodes[middle].getBoundingClientRect()[edge] <= threshold) start = middle + 1;
    else end = middle;
  }
  return start;
}

const atBottom = (area: HTMLElement) =>
  area.scrollHeight - area.clientHeight - area.scrollTop <= bottomTolerance;

export function useConversationScroll(revision: number, data: unknown, navigateMessages = true) {
  const [area, setArea] = useState<HTMLDivElement | null>(null);
  const [content, setContent] = useState<HTMLDivElement | null>(null);
  const areaRef = useRef<HTMLDivElement | null>(null);
  const index = useRef<ReturnType<typeof indexMessages> | null>(null);
  const mutations = useRef<MutationObserver | null>(null);
  const [viewId, setViewId] = useState("");
  const active = useRef("");
  const changing = useRef(false);
  const positions = useRef(new Map<string, ReadingPosition>());
  const programmaticTop = useRef<number | undefined>(undefined);
  const [navigation, setNavigation] = useState({
    away: false,
    userIds: [] as string[],
    activeId: "",
  });
  const scrollRef = useCallback((element: HTMLDivElement | null) => {
    areaRef.current = element;
    index.current = null;
    setArea(element);
  }, []);
  useLayoutEffect(() => {
    if (!area) return;
    const observer = new MutationObserver(changes => {
      if (messagesChanged(changes)) index.current = null;
    });
    observer.observe(area, {
      childList: true, subtree: true, attributeFilter: ["data-message-id", "data-message-role", "hidden"],
    });
    mutations.current = observer;
    index.current = null;
    return () => {
      observer.disconnect();
      mutations.current = null;
      index.current = null;
    };
  }, [area]);
  const messageIndex = useCallback((element: HTMLElement) => {
    // A layout effect may run before the observer is notified of a React commit.
    const pending = mutations.current?.takeRecords();
    if (!index.current || !pending || messagesChanged(pending)) index.current = indexMessages(element);
    return index.current;
  }, []);
  const current = useCallback(() => {
    let position = positions.current.get(active.current);
    if (!position) {
      position = { top: 0, following: true };
      positions.current.set(active.current, position);
    }
    return position;
  }, []);
  const measure = useCallback(() => {
    const element = areaRef.current;
    if (!element || element.clientHeight <= 0) return;
    const navigation = navigateMessages && !active.current ? messageIndex(element) : undefined;
    const userIds = navigation?.userIds ?? emptyIds;
    const away = !atBottom(element);
    const selected = navigation && away
      ? Math.max(0, firstAfter(navigation.users, "top", element.getBoundingClientRect().top + 48) - 1)
      : userIds.length - 1;
    const activeId = userIds[selected] ?? "";
    setNavigation((previous) =>
      previous.away === away &&
      previous.activeId === activeId &&
      previous.userIds === userIds
        ? previous
        : { away, userIds, activeId },
    );
  }, [messageIndex, navigateMessages]);
  const capture = useCallback(() => {
    const element = areaRef.current;
    if (!element || element.clientHeight <= 0) return;
    const position = current();
    position.top = element.scrollTop;
    position.following = atBottom(element);
    if (position.following) {
      position.anchor = undefined;
      return;
    }
    const top = element.getBoundingClientRect().top;
    const { messages } = messageIndex(element);
    const anchor = messages[firstAfter(messages, "bottom", top)];
    position.anchor = anchor
      ? {
          id: anchor.dataset.messageId!,
          offset: anchor.getBoundingClientRect().top - top,
        }
      : undefined;
  }, [current, messageIndex]);
  const writeTop = useCallback((top: number) => {
    const element = areaRef.current;
    if (!element) return;
    element.scrollTop = Math.max(
      0,
      Math.min(top, element.scrollHeight - element.clientHeight),
    );
    programmaticTop.current = element.scrollTop;
  }, []);
  const restore = useCallback(() => {
    const element = areaRef.current;
    if (!element || element.clientHeight <= 0 || changing.current) return;
    const position = current();
    if (position.following) writeTop(element.scrollHeight);
    else {
      const anchor =
        position.anchor &&
        messageIndex(element).messages.find(
          (node) => node.dataset.messageId === position.anchor!.id,
        );
      writeTop(
        anchor
          ? element.scrollTop +
              anchor.getBoundingClientRect().top -
              element.getBoundingClientRect().top -
              position.anchor!.offset
          : position.top,
      );
    }
    measure();
  }, [current, measure, messageIndex, writeTop]);
  const switchView = useCallback(
    (id: string) => {
      if (id === active.current) return;
      capture();
      if (!positions.current.has(id))
        positions.current.set(id, { top: 0, following: true });
      changing.current = true;
      active.current = id;
      programmaticTop.current = undefined;
      setViewId(id);
    },
    [capture],
  );
  const onScroll = useCallback(() => {
    const element = areaRef.current;
    if (!element || element.clientHeight <= 0 || changing.current) return;
    const expected = programmaticTop.current;
    programmaticTop.current = undefined;
    if (expected === undefined || Math.abs(element.scrollTop - expected) > 1)
      capture();
    measure();
  }, [capture, measure]);
  useLayoutEffect(() => {
    changing.current = false;
    restore();
  }, [area, content, viewId, revision, data, restore]);
  useEffect(() => {
    if (!area || !content) return;
    const observer =
      typeof ResizeObserver === "undefined"
        ? null
        : new ResizeObserver(restore);
    observer?.observe(area);
    observer?.observe(content);
    window.addEventListener("resize", restore);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", restore);
    };
  }, [area, content, restore]);
  const jumpToLatest = useCallback(() => {
    const element = areaRef.current;
    if (!element) return;
    current().following = true;
    writeTop(element.scrollHeight);
    measure();
  }, [current, measure, writeTop]);
  const jumpToMessage = useCallback(
    (id: string, keepSourceVisible = false) => {
      const element = areaRef.current;
      const target =
        element &&
        messageIndex(element).messages.find((node) => node.dataset.messageId === id);
      if (!element || !target) return;
      writeTop(
        element.scrollTop +
          target.getBoundingClientRect().top -
          element.getBoundingClientRect().top -
          12,
      );
      capture();
      if (keepSourceVisible) {
        // The source can fit before the rest of a plan loads. Keep its position even if
        // jumping to it initially placed the viewport at the end of the short transcript.
        const position = current();
        position.following = false;
        position.anchor = { id, offset: 12 };
      }
      measure();
    },
    [capture, current, measure, messageIndex, writeTop],
  );
  return {
    area,
    scrollRef,
    contentRef: setContent,
    onScroll,
    switchView,
    viewId,
    jumpToLatest,
    jumpToMessage,
    ...navigation,
  };
}
