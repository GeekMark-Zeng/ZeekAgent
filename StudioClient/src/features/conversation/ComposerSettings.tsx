import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { useQuery } from "../../state/queries";
import { useClient } from "../../state/client-context";
import {
  nameOf,
  number,
  record,
  records,
  text,
  versionHeaders,
  type RecordValue,
} from "../../state/records";
import { useTranslation } from "../../i18n";
import { Button } from "../../ui";
import { MenuSelect, type MenuOption } from "../shared/MenuSelect";
import { menuControlIcons } from "../shared/menu-control-icons";
import { LoadMore } from "../shared/LoadMore";
import { SessionReasoningControl } from "./SessionReasoningControl";
import { ConversationRuntimeControls } from "./ConversationRuntimeControls";

export function ComposerSettings({
  session,
  disabled,
  onBusyChange,
  onDraftChange,
  children,
  toolbarTarget,
  running,
  busyAction,
  onBusyActionChange,
}: {
  session: RecordValue;
  disabled: boolean;
  onBusyChange: (busy: boolean) => void;
  onDraftChange?: (value: RecordValue) => void;
  toolbarTarget?: HTMLElement | null;
  running: boolean;
  busyAction: string;
  onBusyActionChange: (value: string) => void;
  children: (slots: {
    permissions: ReactNode;
    agentMode: ReactNode;
    controls: ReactNode;
  }) => ReactNode;
}) {
  const { api, notice, connected, endpoint } = useClient();
  const t = useTranslation();
  const workspaceId = text(session.workspace_id);
  const options = workspaceId ? { query: { workspace_id: workspaceId } } : {};
  const providers = useQuery("listProviders", options);
  const agents = useQuery("listAgents", options);
  const [busy, setBusy] = useState(false);
  const pending = useRef(false);
  const generation = useRef(0);
  useEffect(() => {
    generation.current++;
    return () => {
      generation.current++;
    };
  }, [api, endpoint, connected, session.id]);
  const models: MenuOption[] = [
    {
      value: "",
      label: t("Use default model"),
      icon: menuControlIcons.defaultModel,
    },
  ];
  providers.rows
    .filter((provider) => provider.enabled !== false)
    .forEach((provider) => {
      records(record(provider.definition).model_profiles).forEach((model) =>
        models.push({
          value: `${text(provider.id)}/${text(model.name)}`,
          label: text(model.name),
          group: nameOf(provider),
        }),
      );
    });
  const modelRef = text(session.model_ref);
  const provider = providers.rows.find((row) =>
    modelRef.startsWith(`${row.id}/`),
  );
  const selectedProfile = records(
    record(provider?.definition).model_profiles,
  ).find(
    (profile) => `${text(provider?.id)}/${text(profile.name)}` === modelRef,
  );
  if (modelRef && !models.some((option) => option.value === modelRef)) {
    const provider = providers.rows.find((row) =>
      modelRef.startsWith(`${row.id}/`),
    );
    models.push({
      value: modelRef,
      label: provider ? modelRef.slice(text(provider.id).length + 1) : modelRef,
      description: t("Current selection is unavailable"),
      disabled: true,
    });
  }
  const mode = text(session.mode, onDraftChange ? "" : "build");
  const modes: MenuOption[] = [
    {
      value: "build",
      label: t("Build"),
      description: t("Implement and revise your project"),
      icon: menuControlIcons.build,
    },
    {
      value: "plan",
      label: t("Plan"),
      description: t("Explore and plan the work"),
      icon: menuControlIcons.plan,
    },
  ];
  agents.rows
    .filter(
      (agent) =>
        agent.enabled !== false && record(agent.definition).type === "main",
    )
    .forEach((agent) => {
      const name = text(record(agent.definition).name);
      if (!modes.some((option) => option.value === name))
        modes.push({ value: name, label: name });
    });
  if (onDraftChange)
    modes.unshift({
      value: "",
      label: t("Default"),
      description: t("Use workspace default"),
      icon: "home",
    });
  if (!modes.some((option) => option.value === mode))
    modes.push({
      value: mode,
      label: mode,
      description: t("Current selection is unavailable"),
      disabled: true,
    });
  const change = async (body: RecordValue) => {
    if (disabled || pending.current || !connected) return;
    if (onDraftChange) {
      onDraftChange({ ...session, ...body });
      return;
    }
    pending.current = true;
    setBusy(true);
    onBusyChange(true);
    const started = generation.current;
    const isCurrent = () => started === generation.current;
    const path = { session_id: text(session.id) };
    try {
      const snapshot = api.snapshot(api.key("getSession", { path }));
      const cached = record(snapshot.data);
      const base =
        cached.id === session.id &&
        number(cached.version) >= number(session.version)
          ? cached
          : session;
      const response = await api.mutate("patchSession", {
        path,
        headers: versionHeaders(
          base,
          base === cached ? snapshot.response?.headers.etag : undefined,
        ),
        body,
      });
      if (!isCurrent()) return;
      const latest = record(api.snapshot(api.key("getSession", { path })).data);
      if (number(record(response.data).version) >= number(latest.version))
        api.set("getSession", { path }, response.data);
    } catch (error) {
      if (isCurrent()) {
        notice(error instanceof Error ? error.message : String(error));
        api.refresh("getSession");
      }
    } finally {
      pending.current = false;
      setBusy(false);
      onBusyChange(false);
    }
  };
  const unavailable = disabled || busy || !connected;
  const permissions = (
    <MenuSelect
      label="Session permissions"
      icon="shield"
      className="permission-picker"
      align="start"
      value={text(
        session.permission_level,
        onDraftChange ? "workspace_full" : "",
      )}
      disabled={unavailable}
      hint="Takes effect immediately for subsequent tool calls"
      options={[
        ...(!onDraftChange && !session.permission_level
          ? [{ value: "", label: t("Choose permissions"), disabled: true }]
          : []),
        {
          value: "workspace_readonly",
          label: t("Read only"),
          description: t("Read workspace files without changing them"),
          icon: "book",
        },
        {
          value: "workspace_full",
          label: t("Workspace access"),
          description: t(
            "Edit files and run commands in the workspace. Outside or network access needs approval.",
          ),
          icon: "shield",
        },
        {
          value: "full",
          label: t("Full access"),
          description: t(
            "Allow local file changes and native shell commands for this session",
          ),
          icon: "key",
        },
      ]}
      onChange={(value) => void change({ permission_level: value })}
    />
  );
  const controls = (
    <MenuSelect
      label="Session model"
      icon="cpu"
      className="model-picker"
      value={modelRef}
      options={models}
      disabled={disabled || !connected}
      busy={busy}
      closeOnSelect={false}
      panelWidth={260}
      onChange={(value) =>
        void change({ model_ref: value || null, reasoning_effort: null })
      }
      searchLabel="Search models"
      footer={
        <div className="model-settings-footer">
          <SessionReasoningControl
            profile={selectedProfile}
            protocol={text(record(provider?.definition).protocol)}
            effort={text(session.reasoning_effort)}
            disabled={unavailable}
            onChange={(value) => void change({ reasoning_effort: value })}
          />
          {providers.error ? (
            <Button
              icon="refresh"
              onClick={() =>
                void providers.reload().catch((error) => notice(error.message))
              }
            >
              Retry
            </Button>
          ) : (
            <LoadMore
              operation="listProviders"
              options={options}
              data={providers.data}
            />
          )}
        </div>
      }
    />
  );
  const agentMode = (
    <MenuSelect
      label="Agent mode"
      icon="code"
      className="agent-picker"
      align="start"
      value={mode}
      options={modes}
      disabled={unavailable}
      hint="Applies to new turns"
      onChange={(value) => void change({ mode: value })}
      footer={
        agents.error ? (
          <Button
            icon="refresh"
            onClick={() =>
              void agents.reload().catch((error) => notice(error.message))
            }
          >
            Retry
          </Button>
        ) : (
          <LoadMore
            operation="listAgents"
            options={options}
            data={agents.data}
          />
        )
      }
    />
  );
  return (
    <>
      {children({ permissions, agentMode, controls })}
      {toolbarTarget &&
        createPortal(
          <ConversationRuntimeControls
            session={session}
            draft={!!onDraftChange}
            disabled={unavailable}
            running={running}
            busyAction={busyAction}
            onBusyActionChange={onBusyActionChange}
            onChange={(body) => void change(body)}
          />,
          toolbarTarget,
        )}
    </>
  );
}
