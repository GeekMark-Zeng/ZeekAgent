import { useId, useRef, useState } from "react";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { Badge, IconButton } from "../../../../../packages/design-system/ui";

export function NodeIdentity({
  id,
  isEntry,
  onRename,
  onSetEntry,
  onRemove,
}: {
  id: string;
  isEntry: boolean;
  onRename: (id: string) => void;
  onSetEntry: () => void;
  onRemove: () => void;
}) {
  const t = useTranslation();
  const [draft, setDraft] = useState(id);
  const [error, setError] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const errorId = useId();
  const changed = draft !== id;
  const cancel = () => {
    setDraft(id);
    setError("");
    input.current?.setCustomValidity("");
  };
  const submit = () => {
    try {
      const next = draft.trim();
      onRename(next);
      setDraft(next);
      setError("");
      input.current?.setCustomValidity("");
    } catch (error) {
      const message =
        error instanceof Error ? error.message : "Unable to rename node.";
      setError(message);
      input.current?.setCustomValidity(t(message));
    }
  };
  return (
    <Localized>
      <div className="node-identity">
        <label className="node-id-label">
          <span>Node ID</span>
          <span className="node-id-input">
            <input
              ref={input}
              aria-label="Node ID"
              value={draft}
              spellCheck={false}
              aria-invalid={!!error}
              aria-describedby={error ? errorId : undefined}
              onChange={(event) => {
                setDraft(event.target.value);
                setError("");
                event.currentTarget.setCustomValidity(
                  event.target.value !== id
                    ? t("Apply or cancel the node ID change before saving.")
                    : "",
                );
              }}
              onKeyDown={(event) => {
                if (event.nativeEvent.isComposing || event.keyCode === 229)
                  return;
                if (event.key === "Enter") {
                  event.preventDefault();
                  submit();
                }
                if (event.key === "Escape") {
                  event.preventDefault();
                  event.stopPropagation();
                  cancel();
                }
              }}
            />
            {changed && (
              <>
                <IconButton icon="check" label="Rename node" onClick={submit} />
                <IconButton
                  icon="close"
                  label="Cancel rename"
                  onClick={cancel}
                />
              </>
            )}
          </span>
        </label>
        {error && (
          <small id={errorId} className="error-text" role="alert">
            {error}
          </small>
        )}
        {changed && !error && (
          <small className="node-id-hint">
            Press Enter or the checkmark to rename.
          </small>
        )}
        <div className="node-identity-actions">
          {isEntry ? (
            <Badge tone="blue">Entry node</Badge>
          ) : (
            <IconButton
              icon="play"
              label="Set entry node"
              onClick={onSetEntry}
            />
          )}
          <IconButton
            icon="trash"
            className="icon-button node-remove"
            label="Remove node"
            onClick={onRemove}
          />
        </div>
      </div>
    </Localized>
  );
}
