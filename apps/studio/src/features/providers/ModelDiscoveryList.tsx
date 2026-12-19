import { useMemo, useState } from "react";
import { Localized } from "../../../../../packages/design-system/i18n";
import { Glyph } from "../../../../../packages/design-system/ui";
import { text, type RecordValue } from "../../../../../packages/client-core/records";

function creationTime(model: RecordValue) {
  const value = Date.parse(text(model.created_at));
  return Number.isFinite(value) ? value : -Infinity;
}

export function ModelDiscoveryList({
  models,
  configured,
  selected,
  onSelect,
}: {
  models: RecordValue[];
  configured: Set<string>;
  selected: Set<string>;
  onSelect: (value: Set<string>) => void;
}) {
  const [query, setQuery] = useState("");
  const sorted = useMemo(
    () =>
      [
        ...new Map(models.map((model) => [text(model.name), model])).values(),
      ].sort((a, b) => {
        const first = creationTime(a),
          second = creationTime(b);
        return first === second
          ? text(a.name).localeCompare(text(b.name))
          : first > second
            ? -1
            : 1;
      }),
    [models],
  );
  const words = query.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
  const visible = sorted.filter((model) => {
    const haystack =
      `${text(model.name)} ${text(model.display_name)}`.toLocaleLowerCase();
    return words.every((word) => haystack.includes(word));
  });
  const available = visible.filter(
    (model) => !configured.has(text(model.name)),
  );
  const allSelected =
    available.length > 0 &&
    available.every((model) => selected.has(text(model.name)));
  const toggle = (names: string[], checked: boolean) => {
    const next = new Set(selected);
    for (const name of names) {
      if (checked) next.add(name);
      else next.delete(name);
    }
    onSelect(next);
  };
  return (
    <Localized>
      <label className="model-discovery-search">
        <Glyph name="search" />
        <input
          data-autofocus
          type="search"
          aria-label="Search models"
          placeholder="Search model ID or name…"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
      </label>
      <div className="model-discovery-list-heading">
        <label className="check-label">
          <input
            type="checkbox"
            aria-label="Select visible models"
            checked={allSelected}
            disabled={!available.length}
            onChange={(event) =>
              toggle(
                available.map((model) => text(model.name)),
                event.target.checked,
              )
            }
          />
          Select visible models
        </label>
        <span>Newest first · undated last</span>
      </div>
      <div className="model-discovery-list" aria-label="Discovered models">
        {visible.map((model) => {
          const name = text(model.name),
            added = configured.has(name),
            created = creationTime(model);
          return (
            <label
              className={`model-discovery-row ${selected.has(name) ? "selected" : ""}`}
              key={name}
            >
              <input
                data-no-i18n
                type="checkbox"
                aria-label={name}
                disabled={added}
                checked={added || selected.has(name)}
                onChange={(event) => toggle([name], event.target.checked)}
              />
              <span className="model-discovery-name" data-no-i18n>
                <strong>{name}</strong>
                {!!model.display_name && model.display_name !== name && (
                  <small>{text(model.display_name)}</small>
                )}
              </span>
              <span className="model-discovery-date">
                {added ? (
                  "Configured"
                ) : Number.isFinite(created) ? (
                  <time dateTime={text(model.created_at)}>
                    {new Date(created).toISOString().slice(0, 10)}
                  </time>
                ) : (
                  "No date"
                )}
              </span>
            </label>
          );
        })}
        {!visible.length && <div className="empty">No matching models.</div>}
      </div>
    </Localized>
  );
}
