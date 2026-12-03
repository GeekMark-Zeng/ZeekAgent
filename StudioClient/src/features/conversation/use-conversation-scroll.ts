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
const messageElements = (area: HTMLElement) => [
  ...area.querySelectorAll<HTMLElement>(".message[data-message-id]"),
];
const atBottom = (area: HTMLElement) =>
  area.scrollHeight - area.clientHeight - area.scrollTop <= bottomTolerance;

export function useConversationScroll(revision: number, data: unknown) {
  const [area, setArea] = useState<HTMLDivElement | null>(null);
  const [content, setContent] = useState<HTMLDivElement | null>(null);
  const areaRef = useRef<HTMLDivElement | null>(null);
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
    setArea(element);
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
    const users = active.current
      ? []
      : messageElements(element).filter((node) =>
          node.classList.contains("user"),
        );
    const userIds = users.map((node) => node.dataset.messageId!);
    const top = element.getBoundingClientRect().top + 48;
    const activeId =
      (atBottom(element)
        ? users.at(-1)
        : users
            .filter((node) => node.getBoundingClientRect().top <= top)
            .at(-1) || users[0]
      )?.dataset.messageId || "";
    const away = !atBottom(element);
    setNavigation((previous) =>
      previous.away === away &&
      previous.activeId === activeId &&
      previous.userIds.length === userIds.length &&
      previous.userIds.every((id, index) => id === userIds[index])
        ? previous
        : { away, userIds, activeId },
    );
  }, []);
  const capture = useCallback(() => {
    const element = areaRef.current;
    if (!element || element.clientHeight <= 0) return;
    const position = current();
    position.top = element.scrollTop;
    position.following = atBottom(element);
    const top = element.getBoundingClientRect().top;
    const anchor = messageElements(element).find(
      (node) => node.getBoundingClientRect().bottom > top,
    );
    position.anchor = anchor
      ? {
          id: anchor.dataset.messageId!,
          offset: anchor.getBoundingClientRect().top - top,
        }
      : undefined;
  }, [current]);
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
        messageElements(element).find(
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
  }, [current, measure, writeTop]);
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
        messageElements(element).find((node) => node.dataset.messageId === id);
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
    [capture, current, measure, writeTop],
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
