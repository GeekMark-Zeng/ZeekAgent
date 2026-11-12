import { useId } from "react";
import { useTranslation } from "../../i18n";
import { usePreferences } from "../../preferences";
import { text, type RecordValue } from "../../state/records";
import { Glyph } from "../../ui";
import { MenuSelect } from "../shared/MenuSelect";
import { savedId } from "../shared/checkpoint-catalog";
import {
  checkpointDateFormat,
  checkpointNodes,
  checkpointStep,
  checkpointTitle,
} from "../shared/checkpoint-labels";

export function TaskChangeScope({
  byCheckpoint,
  rows,
  selectedId,
  changeRange,
  selectCheckpoint,
  openCheckpoint,
  onOpenPicker,
  canChoose,
  loading,
}: {
  byCheckpoint: boolean;
  rows: RecordValue[];
  selectedId: string;
  changeRange: (byCheckpoint: boolean) => void;
  selectCheckpoint: (row: RecordValue) => void;
  openCheckpoint?: () => void;
  onOpenPicker: () => void;
  canChoose: boolean;
  loading: boolean;
}) {
  const t = useTranslation();
  const { preferences } = usePreferences();
  const group = useId();
  const formatter = checkpointDateFormat(preferences.language);
  const options = rows.map((row) => {
    const step = checkpointStep(row, t);
    const title = checkpointTitle(row, checkpointNodes(row), step, t);
    const at = Date.parse(text(row.saved_at));
    const count =
      typeof row.changed_path_count === "number"
        ? row.changed_path_count
        : Array.isArray(row.changed_paths)
          ? row.changed_paths.length
          : 0;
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
    <div className="task-change-scope">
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
      {byCheckpoint && (
        <div className="change-checkpoint-picker">
          <MenuSelect
            icon="history"
            label="Choose checkpoint"
            options={options}
            value={selectedId}
            disabled={!options.length}
            onOpen={onOpenPicker}
            panelWidth={330}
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
          <button
            type="button"
            className="open-checkpoint-link"
            disabled={!openCheckpoint}
            onClick={openCheckpoint}
          >
            {t("Open checkpoint")}
            <Glyph name="right" size={13} />
          </button>
        </div>
      )}
    </div>
  );
}
