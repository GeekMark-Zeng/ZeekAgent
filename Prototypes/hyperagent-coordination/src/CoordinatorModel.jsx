import React from "react";
import { CaretDown, Cpu } from "@phosphor-icons/react";
import { copy } from "./content.js";
import { coordinatorBinding } from "./routing.mjs";

export function CoordinatorModel({ value, onChange }) {
  const { models } = copy;
  const binding = coordinatorBinding(value, models);
  const choices = Object.entries(models.bindings).filter(([, model]) => model.coordinator && model.enabled);
  return (
    <label className="model-choice" title={copy.modelPickerHint}>
      <Cpu size={16} aria-hidden="true" />
      <span>{copy.coordinatorModel}</span>
      <strong>{binding?.name ?? copy.unknownModel}</strong>
      <CaretDown size={10} aria-hidden="true" />
      <select
        aria-label={copy.coordinatorModel}
        aria-description={copy.modelPickerHint}
        value={value}
        onChange={(event) => onChange(event.target.value)}
      >
        <option value="default">
          {copy.modelDefault} · {models.bindings[models.defaultRef].name}
        </option>
        {!binding && value !== "default" && (
          <option value={value} disabled>
            {copy.unknownModel}
          </option>
        )}
        <optgroup label={copy.demoRoutes}>
          {choices.map(([id, model]) => (
            <option key={id} value={id}>
              {model.name} · {model.provider}
            </option>
          ))}
        </optgroup>
      </select>
    </label>
  );
}
