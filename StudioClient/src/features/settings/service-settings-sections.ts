import type { SettingSpec } from "./SettingControl";
export interface SettingsSection {
  title: string;
  description: string;
  fields?: SettingSpec[];
  advancedTitle?: string;
  advanced?: SettingSpec[];
  collapsed?: boolean;
}
const field = (
  path: string,
  label: string,
  hint?: string,
  unit?: string,
  scale?: number,
): SettingSpec => ({ path, label, hint, unit, scale });
const mib = (path: string, label: string) =>
  field(path, label, undefined, "MiB", 1048576);
const minutes = (path: string, label: string) =>
  field(path, label, undefined, "minutes", 60);
const permissionChoices: [string, string][] = [
  ["workspace_readonly", "Read only"],
  ["workspace_full", "Workspace access"],
  ["full", "Full access"],
];

export const serviceSections: Record<string, SettingsSection[]> = {
  Permissions: [
    {
      title: "Legacy permission defaults",
      collapsed: true,
      description:
        "Compatibility defaults for imported configurations without a session permission choice.",
      fields: [
        {
          path: "permissions.automatic_level",
          label: "Automatic level",
          choices: permissionChoices,
        },
        {
          path: "permissions.max_level",
          label: "Max level",
          choices: permissionChoices,
        },
        field(
          "permissions.allowed_tools",
          "Allowed tools",
          "Leave blank to allow all registered tools within the permission level.",
        ),
      ],
    },
  ],
  Execution: [
    {
      title: "Task execution",
      description:
        "Control parallel work and how long tools and runs may execute.",
      fields: [
        field(
          "default_agent",
          "Default for new conversations",
          "Leave unset to choose a mode before the first task. Existing conversations keep their choice.",
        ),
        field(
          "limits.subagents_per_run",
          "Concurrent subagents per run",
          "Delegated agents that may run at the same time.",
        ),
        field(
          "limits.build_subagents_per_run",
          "Concurrent build specialists",
          "UltraBuild and DeepBuild share this limit across developers and read-only specialists. The main agent is separate.",
        ),
        field(
          "limits.concurrent_model_requests",
          "Concurrent model requests",
          "Shared across active tasks.",
        ),
        field(
          "limits.tool_timeout_seconds",
          "Tool timeout seconds",
          "Time available to one tool call.",
          "seconds",
        ),
        field(
          "limits.run_active_seconds",
          "Run active seconds",
          "Active execution time for a run.",
          "seconds",
        ),
      ],
    },
    {
      title: "Planning & verification",
      description:
        "Choose how tasks are classified and checked before completion.",
      fields: [
        field(
          "pipeline.enabled",
          "Conversation pipeline",
          "Use the planning, build and verification stages.",
        ),
        {
          path: "pipeline.intent",
          label: "Intent analysis",
          choices: [
            ["auto", "Automatic"],
            ["always", "Every request"],
            ["off", "Off"],
          ],
        },
        field(
          "pipeline.verification.enabled",
          "Verification",
          "Check the result before completing a task.",
        ),
        field(
          "pipeline.verification.automatic",
          "Automatic check selection",
          "Choose built-in checks when no explicit checks are configured.",
        ),
      ],
      advancedTitle: "Advanced verification settings",
      advanced: [
        field(
          "pipeline.intent_max_output_tokens",
          "Intent output budget",
          "Leave blank to use the selected model's output limit.",
          "tokens",
        ),
        field("pipeline.verification.max_repairs", "Maximum repair attempts"),
        field("pipeline.verification.checks", "Verification checks"),
      ],
    },
    {
      title: "Conversation context",
      description: "Keep useful context while making room for new messages.",
      fields: [
        field(
          "context.automatic_compression",
          "Automatic compression",
          "Summarize older context when the window fills up.",
        ),
        field(
          "context.trigger_fraction",
          "Compression threshold",
          "Share of the context window used before compression, greater than 0 and less than 100%.",
          "%",
          0.01,
        ),
        field(
          "context.recent_turns",
          "Recent turns to keep",
          "Recent conversation turns retained without summarizing.",
        ),
      ],
      advancedTitle: "Advanced context settings",
      advanced: [
        field("context.fact_boundary_turns", "Fact boundary turns"),
        field(
          "context.summary_max_output_tokens",
          "Summary output budget",
          undefined,
          "tokens",
        ),
        field(
          "context.summary_chunk_tokens",
          "Summary chunk size",
          undefined,
          "tokens",
        ),
        field(
          "context.tool_preview_chars",
          "Tool preview length",
          undefined,
          "characters",
        ),
        minutes("context.preview_ttl_seconds", "Context preview lifetime"),
      ],
    },
    {
      title: "Web search",
      description: "Connect a search provider for information from the web.",
      fields: [
        field("search.enabled", "Web search enabled"),
        {
          path: "search.provider",
          label: "Search provider",
          choices: [
            ["tavily", "Tavily"],
            ["brave", "Brave"],
          ],
        },
        field(
          "search.credential_ref",
          "Search credential",
          "Reference to a credential registered with CoreService.",
        ),
      ],
    },
    {
      title: "File snapshots",
      collapsed: true,
      description:
        "Advanced capture and diff settings for workspace change tracking.",
      fields: [
        mib("working_copies.max_file_bytes", "Maximum captured file size"),
        field("working_copies.max_files", "Maximum captured files"),
        mib("working_copies.max_total_bytes", "Maximum snapshot size"),
        field(
          "working_copies.prepare_timeout_seconds",
          "Snapshot preparation timeout",
          undefined,
          "seconds",
        ),
        field("working_copies.capture_attempts", "Capture attempts"),
        mib("working_copies.max_diff_bytes", "Maximum diff size"),
        field("working_copies.max_diff_lines", "Maximum diff lines"),
        field(
          "working_copies.exclude",
          "Excluded paths",
          "One pattern per line.",
        ),
        field(
          "working_copies.include",
          "Included paths",
          "One pattern per line.",
        ),
      ],
    },
  ],
  Retention: [
    {
      title: "History & backups",
      description: "Choose how much run history and recovery data to retain.",
      fields: [
        field(
          "limits.event_retention_days",
          "Event retention days",
          "How long execution events remain available.",
          "days",
        ),
        field(
          "limits.checkpoints_per_thread",
          "Checkpoints per thread",
          "Saved recovery points retained per conversation.",
        ),
        field(
          "limits.upgrade_backups",
          "Upgrade backups",
          "Database backups retained after service upgrades.",
        ),
      ],
    },
    {
      title: "Fork previews",
      description: "Temporary data used when previewing conversation branches.",
      fields: [minutes("forks.preview_ttl_seconds", "Fork preview lifetime")],
      advancedTitle: "Advanced fork settings",
      advanced: [
        field("forks.max_preview_messages", "Maximum preview messages"),
        mib("forks.max_preview_bytes", "Maximum preview size"),
        field("forks.max_tree_sessions", "Maximum tree sessions"),
      ],
    },
  ],
  "Data & recovery": [
    {
      title: "Export & sharing",
      description:
        "Set sizes and preview lifetimes for exported conversations.",
      fields: [
        mib("exports.max_bytes", "Maximum export size"),
        minutes("exports.preview_ttl_seconds", "Export preview lifetime"),
      ],
      advancedTitle: "Advanced sharing settings",
      advanced: [
        mib("exports.gist_file_bytes", "Maximum shared file size"),
        mib("exports.gist_total_bytes", "Maximum shared total size"),
        field("exports.gist_max_files", "Maximum shared files"),
      ],
    },
    {
      title: "Package installation",
      description:
        "Advanced size and time limits for installing skills and plugins.",
      collapsed: true,
      fields: [
        field("installations.max_files", "Maximum package files"),
        mib("installations.max_file_bytes", "Maximum package file size"),
        mib("installations.max_package_bytes", "Maximum package size"),
        mib("installations.max_archive_bytes", "Maximum archive size"),
        field(
          "installations.source_timeout_seconds",
          "Download timeout",
          undefined,
          "seconds",
        ),
        field(
          "installations.install_timeout_seconds",
          "Installation timeout",
          undefined,
          "seconds",
        ),
        minutes("installations.plan_ttl_seconds", "Installation plan lifetime"),
      ],
    },
  ],
};
