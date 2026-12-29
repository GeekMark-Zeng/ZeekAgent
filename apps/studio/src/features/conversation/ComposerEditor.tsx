import {
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ComponentPropsWithoutRef,
  type KeyboardEvent,
  type RefObject,
} from "react";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { IconButton } from "../../../../../packages/design-system/ui";
import { MarkdownMessage } from "../../MarkdownMessage";
import { isInputMethodKey } from "../shared/input-method";
import "./composer-editor.css";

type EditorProps = Omit<ComponentPropsWithoutRef<"textarea">, "value"> & {
  editor: RefObject<HTMLTextAreaElement | null>;
  value: string;
};

export function ComposerEditor({ editor, value, ...props }: EditorProps) {
  const t = useTranslation();
  const previewId = useId();
  const panel = useRef<HTMLDivElement>(null);
  const [preview, setPreview] = useState(false);
  const available = !props.disabled && !props.readOnly && /\S/.test(value);
  const active = available && preview;
  const scrollTop = useRef<number | null>(null);

  // Keep the native editor mounted so the draft retains its selection, undo history and measured height.
  useLayoutEffect(() => {
    if (!available) {
      scrollTop.current = null;
      if (preview) setPreview(false);
    } else if (preview) {
      panel.current?.focus({ preventScroll: true });
    } else if (scrollTop.current !== null && editor.current) {
      editor.current.focus({ preventScroll: true });
      editor.current.scrollTop = scrollTop.current;
      scrollTop.current = null;
    }
  }, [available, preview, editor]);

  function toggle() {
    if (!active) scrollTop.current = editor.current?.scrollTop ?? 0;
    setPreview(!active);
  }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (!available || event.defaultPrevented || isInputMethodKey(event.nativeEvent)) return;
    const shortcut = (event.ctrlKey || event.metaKey) && event.shiftKey && !event.altKey &&
      (event.key === "M" || event.key === "m");
    if (!shortcut && !(active && event.key === "Escape")) return;
    event.preventDefault();
    event.stopPropagation();
    if (!event.repeat) toggle();
  }

  const label = active ? "Edit draft" : "Preview Markdown";
  return (
    <div className="composer-editor" onKeyDown={onKeyDown}>
      <Localized>
        <textarea {...props} ref={editor} value={value} inert={active} aria-hidden={active || undefined} />
      </Localized>
      {active && (
        <div ref={panel} id={previewId} className="composer-preview" role="region"
          aria-label={t("Markdown preview")} tabIndex={0}>
          <MarkdownMessage text={value} inertLinks userInput />
        </div>
      )}
      {available && (
        <IconButton
          type="button"
          className="composer-preview-toggle"
          icon={active ? "edit" : "preview"}
          label={label}
          data-tooltip={t(label) + (active ? " · Esc" : " · Ctrl+Shift+M")}
          aria-keyshortcuts="Control+Shift+M"
          aria-controls={active ? previewId : undefined}
          aria-pressed={active}
          onClick={toggle}
        />
      )}
    </div>
  );
}
