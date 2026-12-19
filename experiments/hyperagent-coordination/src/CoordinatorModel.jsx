import React, { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { CaretDown, Check, Cpu, MagnifyingGlass } from "@phosphor-icons/react";
import { copy } from "./content.js";
import { coordinatorBinding } from "./routing.mjs";

export function CoordinatorModel({ value, onChange }) {
  const { models } = copy;
  const selected = coordinatorBinding(value, models);
  const options = [
    { id: "default", name: copy.modelDefault, description: models.bindings[models.defaultRef].name },
    ...Object.entries(models.bindings)
      .filter(([, model]) => model.coordinator && model.enabled)
      .map(([id, model]) => ({ id, name: model.name, group: model.provider })),
  ];
  if (!selected && value !== "default") options.push({ id: value, name: copy.unknownModel, disabled: true });
  const [position, setPosition] = useState(null);
  const [query, setQuery] = useState("");
  const trigger = useRef(null);
  const panel = useRef(null);
  const search = useRef(null);
  const listId = useId();
  const filtered = options.filter((option) =>
    [option.name, option.group, option.description]
      .filter(Boolean)
      .join(" ")
      .toLocaleLowerCase()
      .includes(query.trim().toLocaleLowerCase()),
  );

  function toggle() {
    if (position) {
      setPosition(null);
      return;
    }
    const rect = trigger.current.getBoundingClientRect();
    const width = Math.min(260, window.innerWidth - 16);
    const above = rect.top - 16;
    const below = window.innerHeight - rect.bottom - 16;
    const upwards = above >= 280 || above >= below;
    setQuery("");
    setPosition({
      width,
      left: Math.max(8, Math.min(rect.left, window.innerWidth - width - 8)),
      maxHeight: Math.max(0, upwards ? above : below),
      ...(upwards ? { bottom: window.innerHeight - rect.top + 8 } : { top: rect.bottom + 8 }),
    });
  }
  useLayoutEffect(() => {
    if (position) search.current?.focus();
  }, [position]);
  useEffect(() => {
    if (!position) return;
    const outside = (event) => {
      if (!trigger.current?.contains(event.target) && !panel.current?.contains(event.target)) setPosition(null);
    };
    const dismiss = () => setPosition(null);
    document.addEventListener("pointerdown", outside, true);
    document.addEventListener("focusin", outside);
    window.addEventListener("resize", dismiss);
    window.addEventListener("blur", dismiss);
    return () => {
      document.removeEventListener("pointerdown", outside, true);
      document.removeEventListener("focusin", outside);
      window.removeEventListener("resize", dismiss);
      window.removeEventListener("blur", dismiss);
    };
  }, [position]);
  function navigate(event) {
    if (event.nativeEvent.isComposing || event.keyCode === 229) return;
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      setPosition(null);
      trigger.current.focus();
      return;
    }
    const items = [...panel.current.querySelectorAll('[role="option"]:not(:disabled)')];
    if (!items.length) return;
    const index = items.indexOf(document.activeElement);
    if (event.key === "Enter" && index === -1) {
      event.preventDefault();
      items[0].click();
      return;
    }
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    event.preventDefault();
    const next =
      event.key === "ArrowDown"
        ? (index + 1) % items.length
        : (Math.max(0, index) - 1 + items.length) % items.length;
    items[next].focus();
  }
  return (
    <>
      <button
        ref={trigger}
        type="button"
        className="model-picker"
        aria-label={copy.coordinatorModel}
        aria-description={copy.modelPickerHint}
        title={copy.coordinatorModel}
        aria-haspopup="listbox"
        aria-expanded={Boolean(position)}
        aria-controls={position ? listId : undefined}
        onClick={toggle}
        onKeyDown={(event) => {
          if (!position && event.key === "ArrowDown") {
            event.preventDefault();
            toggle();
          }
        }}
      >
        <Cpu size={15} />
        <span>{selected?.name ?? copy.unknownModel}</span>
        <CaretDown size={11} />
      </button>
      {position &&
        createPortal(
          <div ref={panel} className="model-menu" style={position} onKeyDown={navigate}>
            <div className="model-menu-heading">
              {copy.coordinatorModel}
              <kbd>Esc</kbd>
            </div>
            <label className="model-menu-search">
              <MagnifyingGlass size={15} />
              <input
                type="search"
                ref={search}
                aria-label={copy.modelSearch}
                placeholder={copy.modelSearch}
                value={query}
                onChange={(event) => setQuery(event.target.value)}
              />
            </label>
            <div className="model-menu-options" role="listbox" aria-label={copy.coordinatorModel} id={listId}>
              {filtered.map((option, index) => (
                <React.Fragment key={option.id}>
                  {option.group && option.group !== filtered[index - 1]?.group && (
                    <div className="model-group" role="presentation">
                      {option.group}
                    </div>
                  )}
                  <button
                    type="button"
                    role="option"
                    aria-label={option.name}
                    aria-selected={value === option.id}
                    disabled={option.disabled}
                    onClick={() => onChange(option.id)}
                  >
                    <span>
                      <strong>{option.name}</strong>
                      {option.description && <small>{option.description}</small>}
                    </span>
                    {value === option.id && <Check size={15} />}
                  </button>
                </React.Fragment>
              ))}
              {!filtered.length && <p role="status">{copy.noMatchingModel}</p>}
            </div>
            <div className="model-menu-footer">{copy.modelPickerHint}</div>
          </div>,
          document.body,
        )}
    </>
  );
}
