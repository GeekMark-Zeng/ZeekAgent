import { useContext, useLayoutEffect, useRef, useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { record, text } from "../../../../../packages/client-core/records";
import { Button, Glyph, IconButton } from "../../../../../packages/design-system/ui";
import { isInputMethodKey } from "./input-method";
import { ReferenceMenu, ResourceInputs, type ReferenceField } from "./ResourceInputs";

type CollectionProps = {
  value: unknown;
  onChange: (value: unknown) => void;
  label: string;
  placeholder?: string;
  maximum?: number;
  required?: boolean;
  reference?: ReferenceField;
};

export function TextList({
  value,
  label,
  placeholder,
  maximum,
  required,
  onChange,
  reference,
}: CollectionProps) {
  const t = useTranslation();
  const resources = useContext(ResourceInputs);
  const list = useRef<HTMLDivElement>(null);
  const anchor = useRef<HTMLDivElement>(null);
  const focus = useRef<number | null>(null);
  const items: string[] = Array.isArray(value) ? value : [];
  const [pending, setPending] = useState<unknown>();
  const appending = !!items.length && pending === value;
  const rows = items.length && !appending ? items : [...items, ""];
  const canAdd = !appending && (maximum === undefined || items.length < maximum);
  const update = (index: number, next: string) => {
    setPending(undefined);
    const values = items.slice();
    values[index] = next;
    onChange(values);
  };
  const add = () => {
    focus.current = items.length;
    setPending(value);
  };
  const remove = (index: number) => {
    focus.current = Math.max(0, Math.min(index, rows.length - 2));
    setPending(undefined);
    if (index < items.length) onChange(items.filter((_, i) => i !== index));
  };
  useLayoutEffect(() => {
    if (focus.current === null) return;
    list.current?.querySelectorAll("input")[focus.current]?.focus();
    focus.current = null;
  }, [pending, value]);
  return (
    <div className="schema-entries" ref={list}>
      {rows.map((item, index) => (
        <div className="schema-entry" key={index} ref={index === rows.length - 1 ? anchor : undefined}>
          <input
            aria-label={index ? t(label) + " " + (index + 1) : t(label)}
            aria-required={required || undefined}
            placeholder={t(
              Array.isArray(value) && !items.length ? "Empty list" : placeholder || "Enter a value",
            )}
            value={item}
            onChange={(event) => update(index, event.target.value)}
            onKeyDown={(event) => {
              if (event.key !== "Enter" || isInputMethodKey(event.nativeEvent)) return;
              event.preventDefault();
              if (index < rows.length - 1) list.current?.querySelectorAll("input")[index + 1]?.focus();
              else if (item && canAdd) add();
            }}
          />
          <div className="schema-entry-actions">
            {resources && reference && index === rows.length - 1 && (
              <ReferenceMenu
                anchor={anchor}
                field={reference}
                value={item}
                entries={items}
                choose={(next) => update(index, next)}
              />
            )}
            {!!items.length && (
              <IconButton type="button" label="Remove item" icon="close" onClick={() => remove(index)} />
            )}
            {index === items.length - 1 && canAdd && (
              <IconButton type="button" label="Add item" icon="plus" onClick={add} />
            )}
          </div>
        </div>
      ))}
    </div>
  );
}

type Pair = [string, string];
const emptyPair = (): Pair => ["", ""];

const environmentName = /^[A-Za-z_][A-Za-z_0-9]*$/;
const environmentReference = /^\$(?:\{[A-Za-z_][A-Za-z_0-9]*\}|[A-Za-z_][A-Za-z_0-9]*)$/;

export function TextMap({ value, label, onChange, environment }: CollectionProps & { environment: boolean }) {
  const t = useTranslation();
  const list = useRef<HTMLDivElement>(null);
  const focus = useRef<number | null>(null);
  const [draft, setDraft] = useState<{ source: unknown; rows: Pair[] }>();
  // Keep incomplete and duplicate keys editable, without overwriting a committed entry.
  const rows: Pair[] =
    draft && draft.source === value
      ? draft.rows
      : Object.entries(record(value)).map(([key, entry]) => [key, text(entry)]);
  const seen = new Set<string>();
  const errors = rows.map(([key]) => {
    if (!key.trim()) return t("Enter a key.");
    if (environment && !environmentName.test(key)) return t("Use a valid environment variable name.");
    if (seen.has(key)) return t("This key already exists.");
    seen.add(key);
    return "";
  });
  const valueErrors = rows.map(([, content]) =>
    environment && !environmentReference.test(content) ? t("Reference a variable such as $ENV_VAR.") : "",
  );
  const update = (next: Pair[]) => {
    const names = next.map(([key]) => key);
    if (names.some((key) => !key.trim()) || new Set(names).size !== names.length) {
      setDraft({ source: value, rows: next });
      return;
    }
    const committed = Object.fromEntries(next);
    setDraft({ source: committed, rows: next });
    onChange(committed);
  };
  useLayoutEffect(() => {
    const inputs = list.current?.querySelectorAll<HTMLInputElement>("[data-entry-key]");
    inputs?.forEach((input, i) => input.setCustomValidity(errors[i] || ""));
    list.current
      ?.querySelectorAll<HTMLInputElement>("[data-entry-value]")
      .forEach((input, i) => input.setCustomValidity(valueErrors[i] || ""));
    if (focus.current !== null) inputs?.[focus.current]?.focus();
    focus.current = null;
  });
  return (
    <div className="schema-entries" ref={list}>
      {(rows.length ? rows : [emptyPair()]).map(([name, content], index) => {
        const prefix = t(label) + " " + (index + 1);
        const edit = (next: Pair) => {
          const updated = rows.slice();
          updated[index] = next;
          update(updated);
        };
        return (
          <div className="schema-pair" key={index}>
            <div className="schema-pair-inputs">
              <input
                data-entry-key
                aria-label={prefix + " " + t("Key")}
                aria-invalid={!!errors[index] || undefined}
                placeholder={t(environment ? "Variable name" : "Key")}
                value={name}
                onChange={(event) => edit([event.target.value, content])}
              />
              <Glyph name="right" size={14} />
              <div className="schema-entry">
                <input
                  data-entry-value
                  aria-label={prefix + " " + t("Value")}
                  aria-invalid={!!valueErrors[index] || undefined}
                  autoComplete="off"
                  placeholder={environment ? "$ENV_VAR" : t("Value")}
                  value={content}
                  onChange={(event) => edit([name, event.target.value])}
                />
                <div className="schema-entry-actions">
                  {!!rows.length && (
                    <IconButton
                      type="button"
                      label="Remove item"
                      icon="close"
                      onClick={() => {
                        focus.current = Math.max(0, Math.min(index, rows.length - 2));
                        update(rows.filter((_, i) => i !== index));
                      }}
                    />
                  )}
                  {index === rows.length - 1 && (
                    <IconButton
                      type="button"
                      label="Add item"
                      icon="plus"
                      onClick={() => {
                        focus.current = rows.length;
                        update([...rows, emptyPair()]);
                      }}
                    />
                  )}
                </div>
              </div>
            </div>
            {(errors[index] || valueErrors[index]) && (
              <small role="alert">{errors[index] || valueErrors[index]}</small>
            )}
          </div>
        );
      })}
    </div>
  );
}

export function ChoiceList({ value, options, onChange }: CollectionProps & { options: string[] }) {
  const t = useTranslation();
  const checked = Array.isArray(value) ? value : [];
  return (
    <div className="schema-choices">
      {options.map((option) => (
        <Button
          key={option}
          type="button"
          aria-pressed={checked.includes(option)}
          onClick={() =>
            onChange(
              checked.includes(option) ? checked.filter((item) => item !== option) : [...checked, option],
            )
          }
        >
          {checked.includes(option) && <Glyph name="check" size={14} />}
          {t(option)}
        </Button>
      ))}
    </div>
  );
}
