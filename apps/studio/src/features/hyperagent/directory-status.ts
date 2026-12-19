import type { IconName } from "../../../../../packages/design-system/ui";

type DirectoryStatus = { label: string; tone: string; icon: IconName };
export const directoryStatuses: Record<string, DirectoryStatus> = {
  created: {
    label: "Empty workspace created",
    tone: "success",
    icon: "folderOpen",
  },
  registered: {
    label: "Workspace registered",
    tone: "success",
    icon: "folderOpen",
  },
  reused: {
    label: "Using existing workspace",
    tone: "success",
    icon: "folderOpen",
  },
  queued: {
    label: "Workspace registration queued",
    tone: "waiting",
    icon: "clock",
  },
  running: { label: "Registering workspace", tone: "active", icon: "activity" },
  cancelled: {
    label: "Workspace registration cancelled",
    tone: "muted",
    icon: "stop",
  },
  cancelling: {
    label: "Cancelling registration",
    tone: "waiting",
    icon: "clock",
  },
  failed: {
    label: "Workspace registration failed",
    tone: "attention",
    icon: "warning",
  },
  recovery_required: {
    label: "Directory creation needs review",
    tone: "attention",
    icon: "warning",
  },
};
