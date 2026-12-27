import { useEffect, useRef, useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { number, text, type RecordValue } from "../../../../../packages/client-core/records";
import { catalogModelRef, configuredModels } from "../../../../../packages/client-core/providers/model-profiles";
import { MenuSelect } from "../shared/MenuSelect";

export function CoordinatorModel({
  onSaving,
}: {
  onSaving?: (saving: boolean) => void;
}) {
  const { api } = useClient();
  const t = useTranslation();
  const state = useQuery("getHyperAgent");
  const [providers, setProviders] = useState<RecordValue[]>([]);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const request = useRef<{ identity: string; key: string } | null>(null);
  const generation = useRef(0);
  useEffect(
    () => () => {
      generation.current++;
    },
    [api],
  );
  const version = number(state.row.config_revision);
  const epoch = text(state.row.database_epoch);
  if (!version || !epoch) return null;
  const selected = text(state.row.coordinator_model_ref);
  const reselect = state.row.model_status === "unavailable"
    && state.row.model_reason === "coordinator_binding_changed";
  const effective = text(state.row.effective_model_ref) || selected;
  const label = effective.slice(effective.indexOf("/") + 1);

  async function load() {
    const current = ++generation.current;
    setError("");
    try {
      const rows = await api.list("listProviders", {
        query: { limit: 100 },
      });
      if (generation.current === current) setProviders(rows);
    } catch (failure) {
      if (generation.current === current)
        setError(failure instanceof Error ? failure.message : String(failure));
    }
  }
  async function choose(value: string) {
    const identity = JSON.stringify([epoch, version, value]);
    if (request.current?.identity !== identity)
      request.current = { identity, key: crypto.randomUUID() };
    setSaving(true);
    onSaving?.(true);
    setError("");
    try {
      await api.mutate("updateHyperAgent", {
        headers: {
          "Idempotency-Key": request.current.key,
          "If-Match": `"${version}"`,
        },
        body: { database_epoch: epoch, coordinator_model_ref: value || null },
      });
      request.current = null;
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
      await state.reload().catch(() => {});
    } finally {
      setSaving(false);
      onSaving?.(false);
    }
  }
  return (
    <div className="hyper-model-control">
      <MenuSelect
        label="Coordination model"
        renderInWindow
        icon={state.row.model_status === "unavailable" ? "warning" : "cpu"}
        value={reselect ? null : catalogModelRef(providers, selected)}
        options={[
          { value: "", label: t("Follow user default") },
          ...configuredModels(providers).map((option) => ({ ...option, icon: null })),
        ]}
        triggerLabel={label || t("Follow user default")}
        hint={reselect
          ? "The saved provider changed. Select a model to continue."
          : "Applies to the next coordination decision."}
        searchLabel="Search models"
        panelWidth={300}
        disabled={saving}
        onOpen={() => void load()}
        onChange={(value) => void choose(value)}
      />
      {error && <small role="alert">{error}</small>}
    </div>
  );
}
