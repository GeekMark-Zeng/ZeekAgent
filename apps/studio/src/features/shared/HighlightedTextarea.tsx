import {
  useLayoutEffect,
  useMemo,
  useRef,
  type Ref,
  type TextareaHTMLAttributes,
} from "react";
import { highlightCode } from "../../code-format";

export function HighlightedTextarea({
  value,
  ref,
  onScroll,
  className = "",
  ...props
}: Omit<TextareaHTMLAttributes<HTMLTextAreaElement>, "value"> & {
  value: string;
  ref?: Ref<HTMLTextAreaElement>;
}) {
  const input = useRef<HTMLTextAreaElement>(null);
  const preview = useRef<HTMLPreElement>(null);
  const highlighted = useMemo(
    () => highlightCode(value.endsWith("\n") ? `${value} ` : value, "json"),
    [value],
  );
  const syncScroll = () => {
    if (!preview.current || !input.current) return;
    preview.current.scrollTop = input.current.scrollTop;
    preview.current.scrollLeft = input.current.scrollLeft;
  };
  useLayoutEffect(syncScroll, [value]);
  return (
    <div className="highlighted-textarea">
      <pre ref={preview} aria-hidden="true">
        <code dangerouslySetInnerHTML={{ __html: highlighted }} />
      </pre>
      <textarea
        {...props}
        className={`${className} highlighted-input`}
        value={value}
        ref={(element) => {
          input.current = element;
          if (typeof ref === "function") return ref(element);
          if (ref) ref.current = element;
        }}
        spellCheck={false}
        autoCorrect="off"
        autoCapitalize="off"
        wrap="off"
        onScroll={(event) => {
          syncScroll();
          onScroll?.(event);
        }}
      />
    </div>
  );
}
