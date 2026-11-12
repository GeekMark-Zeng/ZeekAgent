import { useId } from "react";
import { useTranslation } from "../../i18n";
import { usePreferences } from "../../preferences";
import { text, type RecordValue } from "../../state/records";
import { Button, Glyph } from "../../ui";
import { MenuSelect } from "../shared/MenuSelect";
import { checkpointPathCount, savedId } from "../shared/checkpoint-catalog";
import {
  checkpointDateFormat,
  checkpointNodes,
  checkpointStep,
  checkpointTitle,
} from "../shared/checkpoint-labels";

export function TaskChangeScope({
  byCheckpoint,
  canChoose,
  changeRange,
}: {
  byCheckpoint: boolean;
  canChoose: boolean;
  changeRange: (byCheckpoint: boolean) => void;
}) {
  const t = useTranslation();
  const group = useId();
  return (
    <div
      role="radiogroup"
      aria-label={t("Change range")}
      className="change-range-options"
    >
      {([false, true] as const).map((byPoint) => (
        <label key={String(byPoint)}>
          <input
            type="radio"
            name={group}
            checked={byCheckpoint === byPoint}
            disabled={byPoint && !canChoose}
            onChange={() => changeRange(byPoint)}
          />
          <span>
            <Glyph name={byPoint ? "history" : "files"} size={14} />
            {byPoint ? t("By checkpoint") : t("All changes")}
          </span>
        </label>
      ))}
    </div>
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
        panelWidth="trigger"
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
      <Button
        icon="dockRight"
        iconOnly={false}
        disabled={!openCheckpoint}
        onClick={openCheckpoint}
      >
        {t("Open checkpoint")}
      </Button>
    </div>
  );
}
