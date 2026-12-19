import { bindTabIndicator } from "../../../../../packages/design-system/tab-indicator";
import { useId } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { usePreferences } from "../../preferences";
import { text, type RecordValue } from "../../../../../packages/client-core/records";
import { Glyph, IconButton } from "../../../../../packages/design-system/ui";
import { MenuSelect } from "../shared/MenuSelect";
import { checkpointPathCount, savedId } from "../shared/checkpoint-catalog";
import {
  checkpointDateFormat,
  checkpointNodes,
  checkpointStep,
  checkpointTitle,
} from "../../../../../packages/client-core/shared/checkpoint-labels";

export function TaskChangeScope({
  selected,
  canChoose,
  changeRange,
}: {
  selected?: "all" | "checkpoint";
  canChoose: boolean;
  changeRange: (byCheckpoint: boolean) => void;
}) {
  const t = useTranslation();
  const { preferences } = usePreferences();
  const group = useId();
  const ranges = [
    { value: "all", label: t("All changes"), icon: "files" as const },
    {
      value: "checkpoint",
      label: t("By checkpoint"),
      icon: "history" as const,
      disabled: !canChoose,
    },
  ];
  return (
    <>
      <div
        role="radiogroup"
        aria-label={t("Change range")}
        className="change-range-options"
        ref={bindTabIndicator}
      >
        {ranges.map((range) => (
          <label key={range.value} data-tab-selected={range.value === selected ? "" : undefined}>
            <input
              type="radio"
              name={group}
              checked={range.value === selected}
              disabled={range.disabled}
              onChange={() => changeRange(range.value === "checkpoint")}
            />
            <span>
              <Glyph name={range.icon} size={14} />
              {range.label}
            </span>
          </label>
        ))}
      </div>
      <MenuSelect
        className="change-range-select"
        label="Change range"
        icon="files"
        value={selected ?? ""}
        options={ranges}
        panelWidth={12 * preferences.uiFontSize}
        showHeading={false}
        onChange={(value) => changeRange(value === "checkpoint")}
      />
    </>
  );
}

export function CheckpointChangePicker({
  rows,
  selectedId,
  selectCheckpoint,
  openCheckpoint,
  onOpenPicker,
  loading,
}: {
  rows: RecordValue[];
  selectedId: string;
  selectCheckpoint: (row: RecordValue) => void;
  openCheckpoint?: () => void;
  onOpenPicker: () => void;
  loading: boolean;
}) {
  const t = useTranslation();
  const { preferences } = usePreferences();
  const formatter = checkpointDateFormat(preferences.language);
  const options = rows.map((row) => {
    const step = checkpointStep(row, t);
    const title = checkpointTitle(row, checkpointNodes(row), step, t);
    const at = Date.parse(text(row.saved_at));
    const count = checkpointPathCount(row);
    const label = step && title !== step ? `${step} · ${title}` : title;
    const description = [
      Number.isFinite(at) ? formatter.format(at) : "",
      t("{count} files").replace("{count}", String(count)),
    ]
      .filter(Boolean)
      .join(" · ");
    return { value: savedId(row), label, description };
  });
  return (
    <div className="change-checkpoint-picker">
      <MenuSelect
        icon="history"
        label="Choose checkpoint"
        options={options}
        value={selectedId}
        disabled={!options.length}
        onOpen={onOpenPicker}
        className="checkpoint-select"
        panelWidth={15 * preferences.uiFontSize}
        showHeading={false}
        triggerLabel={
          options.some((o) => o.value === selectedId)
            ? undefined
            : loading
              ? "Loading checkpoints…"
              : "Choose checkpoint"
        }
        onChange={(id) => {
          const row = rows.find((row) => savedId(row) === id);
          if (row) selectCheckpoint(row);
        }}
      />
      <IconButton
        icon="dockRight"
        label={t("Open checkpoint")}
        className="change-open-checkpoint"
        disabled={!openCheckpoint}
        onClick={openCheckpoint}
      />
    </div>
  );
}
