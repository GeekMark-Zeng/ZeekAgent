import { useEffect, useRef, useState } from "react";
import { useClient } from "../../state/client-context";
import {
  record,
  text,
  versionHeaders,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { Button } from "../../../../../packages/design-system/ui";
import { Localized } from "../../../../../packages/design-system/i18n";

export function SkillStateControl({ skill }: { skill: RecordValue }) {
  const { api, endpoint, connected, notice } = useClient();
  const [busy, setBusy] = useState(false);
  const pending = useRef(false);
  const generation = useRef(0);
  const id = text(skill.id);
  useEffect(() => {
    generation.current++;
    pending.current = false;
    setBusy(false);
    return () => {
      generation.current++;
    };
  }, [api, endpoint, connected, id]);
  const change = async () => {
    if (pending.current || !connected || !id) return;
    pending.current = true;
    setBusy(true);
    const started = generation.current;
    const current = () => generation.current === started;
    const enabled = skill.enabled === false;
    const options = { path: { skill_id: id } };
    try {
      const latest = record(await api.read("getSkill", options, true));
      if (!current()) return;
      if (latest.enabled !== enabled) {
        const response = await api.mutate("patchSkill", {
          ...options,
          headers: versionHeaders(latest),
          body: { enabled },
        });
        if (!current()) return;
        api.set("getSkill", options, response.data);
      }
      notice(enabled ? "Skill enabled." : "Skill disabled.");
    } catch (error) {
      if (current())
        notice(error instanceof Error ? error.message : String(error));
    } finally {
      if (current()) {
        pending.current = false;
        setBusy(false);
      }
    }
  };
  return (
    <Localized>
      <Button
        iconOnly={false}
        icon={skill.enabled === false ? "play" : "pause"}
        disabled={
          busy || !id || !connected || typeof skill.enabled !== "boolean"
        }
        onClick={() => void change()}
      >
        {skill.enabled === false ? "Enable skill" : "Disable skill"}
      </Button>
    </Localized>
  );
}
