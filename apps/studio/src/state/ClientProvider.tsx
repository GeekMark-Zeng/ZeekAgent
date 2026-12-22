import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  request,
  configureConnection,
  desktopAvailable,
  subscribe,
} from "../../../../packages/desktop-bridge/channel-client";
import { CoreApi } from "../../../../packages/client-core/api";
import { serviceScope } from "../../../../packages/client-core/service-scope";
import { connectionMaintenance } from "../../../../packages/client-core/connection-maintenance";
import { EventRefresh } from "../../../../packages/client-core/events/event-refresh";
import {
  Context,
  type Page,
  type ActionDialog,
  type ConversationSource,
  type ObjectiveInputLocation,
} from "./client-context";
import { ToastRegion } from "../features/notifications/ToastRegion";
import { useNotifications } from "../features/notifications/use-notifications";
import { reportClientError } from "../../../../packages/desktop-bridge/diagnostics";
import type { ConnectionInfo, ConnectionMode } from "../../../../packages/client-sdk/protocol";
import { profileAllows, reviewSignal, type ProfileAccess } from "./profile-access";

export function ClientProvider({ children }: { children: ReactNode }) {
  const [profileAccess, setProfileAccess] = useState<ProfileAccess>(() => desktopAvailable() ? "checking" : "live");
  const access = useRef(profileAccess);
  const api = useMemo(() => new CoreApi((operation, options) =>
    profileAllows(access.current, operation)
      ? request(operation, options)
      : Promise.reject(new Error("The connected profile is read-only."))), []);
  const [page, setPage] = useState<Page>("sessions");
  const [objectiveLocation, setObjectiveLocation] = useState<{
    source: ObjectiveInputLocation; generation: number; scope: string;
  }>();
  const [conversationSource, setConversationSource] = useState<
    ConversationSource & { sessionId: string }
  >();
  const [selectedSessionId, selectSession] = useState("");
  useEffect(() => {
    api.sessionActivity.view(page === "sessions" ? selectedSessionId : "");
  }, [api, page, selectedSessionId]);
  const [workspaceId, selectWorkspace] = useState("");
  const [draftKey, setDraftKey] = useState(() => crypto.randomUUID());
  const [endpoint, setEndpoint] = useState("http://127.0.0.1:8765/");
  const [serviceConnection, setServiceConnection] =
    useState<ConnectionInfo | null>(null);
  const [connected, setConnected] = useState(false);
  const [connecting, setConnecting] = useState(false);
  const [connectionError, setConnectionError] = useState<Error | null>(null);
  const [dialog, openAction] = useState<ActionDialog | null>(null);
  const [showConnection, setShowConnection] = useState(false);
  const { notifications, notice, dismiss } = useNotifications();
  useEffect(() => {
    const failed = (event: Event) => {
      reportClientError("window", (event as CustomEvent).detail);
      notice("Unable to open menu. Please try again.");
    };
    window.addEventListener("studio:menu-error", failed);
    return () => window.removeEventListener("studio:menu-error", failed);
  }, [notice]);
  const activeConnection = useRef<AbortController | null>(null);
  const activeScope = useRef("");
  const connectionNotified = useRef(false);
  const connect = useCallback(
    async function connectService(endpoint?: string, mode?: ConnectionMode) {
      const notifyConnectionFailure = (message: string) => {
        if (connectionNotified.current) return;
        connectionNotified.current = true;
        notice(message);
      };
      activeConnection.current?.abort();
      const attempt = new AbortController();
      const { signal } = attempt;
      activeConnection.current = attempt;
      access.current = "checking";
      api.clear();
      setConnected(false);
      setConnecting(true);
      setConnectionError(null);
      try {
        const configured = await configureConnection(endpoint, mode);
        if (signal.aborted) return;
        setServiceConnection(configured);
        setConversationSource(undefined);
        const scope = serviceScope({
          endpoint: configured.endpoint,
          serviceConnection: configured,
        });
        if (activeScope.current && activeScope.current !== scope) {
          api.sessionActivity.view("");
          selectSession("");
          selectWorkspace("");
          setDraftKey(crypto.randomUUID());
          openAction(null);
        }
        activeScope.current = scope;
        setEndpoint(configured.endpoint);
        api.jobs.useConnection(
          configured.mode === "managed"
            ? `studio:managed:${configured.data_dir}`
            : configured.endpoint,
        );
        api.sessionActivity.useConnection(scope);
        const health = reviewSignal(await api.read("getHealth"));
        if (signal.aborted) return;
        if (health !== "absent") setProfileAccess("history");
        const capabilities = reviewSignal(await api.read("getCapabilities"));
        if (signal.aborted) return;
        if (health !== "absent" || capabilities !== "absent") {
          setProfileAccess("history");
          if ([health, capabilities].includes("invalid"))
            throw new Error("The read-only history diagnostic is invalid.");
          access.current = "history";
          api.sessionActivity.view("");
          setConnected(true);
          connectionNotified.current = false;
          return;
        }
        access.current = "live";
        setProfileAccess("live");
        await new Promise<void>((resolve, reject) => {
          let opened = false;
          let stop: (() => void) | undefined;
          const refresh = new EventRefresh(api);
          const deadline = setTimeout(() => {
            reject(new Error("CoreService event stream did not open in time."));
          }, 15000);
          signal.addEventListener(
            "abort",
            () => {
              clearTimeout(deadline);
              refresh.dispose();
              stop?.();
              resolve();
            },
            { once: true },
          );
          stop = subscribe({ exclude_deltas: true }, (event) => {
            if (signal.aborted) return;
            if (event.type === "stream_state") {
              api.sessionActivity.resetStream();
              if (event.state === "connected") {
                setConnected(true);
                setConnectionError(null);
                connectionNotified.current = false;
                if (!opened) {
                  opened = true;
                  clearTimeout(deadline);
                  resolve();
                } else api.refresh();
              }
              if (
                event.state === "failed" ||
                event.state === "reset_required"
              ) {
                const error = new Error(
                  event.error?.message || "Event stream requires recovery.",
                );
                setConnectionError(error);
                setConnected(false);
                notifyConnectionFailure(
                  "Service connection interrupted. Check the connection in Settings.",
                );
                clearTimeout(deadline);
                if (!opened) reject(error);
                else if (event.state === "reset_required")
                  queueMicrotask(() => {
                    if (!signal.aborted) void connectService();
                  });
              }
              if (event.state === "reconnecting") {
                api.jobs.markInterrupted();
                setConnected(false);
                setConnectionError(
                  new Error(
                    event.error?.message || "Event stream requires recovery.",
                  ),
                );
                notifyConnectionFailure(
                  "Service connection interrupted. Check the connection in Settings.",
                );
              }
            }
            if (
              event.type === "stream_event" &&
              !event.event.type.endsWith(".delta")
            ) {
              if (event.event.type === "job.status")
                void api.observeJobEvent(event.event.payload).catch(() => {});
              else api.jobs.observe(event.event.payload);
              refresh.accept(event.event);
            }
          });
        });
        if (signal.aborted) return;
        // Each catalog owns its loading and error state after the event stream is connected.
        void Promise.allSettled([
          api.read("listWorkspaces"),
          api.read("listSessions"),
          api.read("listProviders"),
        ]);
      } catch (error) {
        if (signal.aborted) return;
        attempt.abort();
        setConnectionError(
          error instanceof Error ? error : new Error(String(error)),
        );
        setConnected(false);
        setProfileAccess(current => current === "checking" ? "live" : current);
        const maintenance = mode !== "external" && connectionMaintenance(error);
        notifyConnectionFailure(
          maintenance
            ? `${maintenance.reason} See Settings → General → Manage connection for the command.`
            : "Unable to connect to the service. Check the connection in Settings.",
        );
      } finally {
        if (activeConnection.current === attempt) setConnecting(false);
      }
    },
    [api, notice],
  );
  useEffect(() => {
    if (desktopAvailable()) void connect();
    return () => {
      activeConnection.current?.abort();
      activeConnection.current = null;
    };
  }, [connect]);
  const scope = serviceScope({ endpoint, serviceConnection });
  const navigate = (target: Page, source?: ObjectiveInputLocation) => {
    setConversationSource(undefined);
    setObjectiveLocation(target === "hyperagent" && source
      ? { source, scope, generation: api.connectionGeneration } : undefined);
    setPage(target);
    openAction(null);
  };
  const startSessionDraft = (id: string) => {
    setObjectiveLocation(undefined);
    setConversationSource(undefined);
    selectWorkspace(id);
    selectSession("");
    setDraftKey(crypto.randomUUID());
    setPage("sessions");
    openAction(null);
  };
  return (
    <Context.Provider
      value={{
        api,
        page,
        navigate,
        objectiveSource: objectiveLocation?.scope === scope && objectiveLocation.generation === api.connectionGeneration
          ? objectiveLocation.source : undefined,
        selectedSessionId,
        conversationSource,
        selectSession: (id, source) => {
          setObjectiveLocation(undefined);
          setConversationSource(source && { ...source, sessionId: id });
          selectSession(id);
          setPage("sessions");
        },
        workspaceId,
        selectWorkspace,
        draftKey,
        startSessionDraft,
        endpoint,
        serviceConnection,
        profileAccess,
        connected,
        connecting,
        connectionError,
        connect,
        dialog,
        openAction,
        closeDialog: () => openAction(null),
        notice,
        showConnection,
        setShowConnection,
      }}
    >
      {children}
      <ToastRegion notifications={notifications} dismiss={dismiss} />
    </Context.Provider>
  );
}
