import {
  Bell,
  BookBookmark,
  BookOpenText,
  ChartBar,
  FileText,
  FlagPennant,
  ChatDots,
  Pause,
  Heartbeat,
  Gauge,
  GearSix,
  Folder,
  Folders,
  Signpost,
  Kanban,
  Faders,
  Chats,
  ChatsCircle,
  TreeStructure,
  GitFork,
  ClockCounterClockwise,
  ChatText,
  ChatCircleDots,
  PlayCircle,
  ArrowsClockwise,
  Textbox,
  TextAa,
  Function as FunctionIcon,
  Question,
  Export,
  ShareNetwork,
  File,
  Stack,
  StackSimple,
  WarningDiamond,
  TerminalWindow,
  Camera,
  Broadcast,
  ShieldCheck,
  ShieldStar,
  FolderOpen,
  GitDiff,
  Files,
  GlobeSimple,
  ImageSquare,
  GitBranch,
  Robot,
  PuzzlePiece,
  Cloud,
  Cpu,
  GraduationCap,
  HardDrives,
  Link,
  Wrench,
  LockKey,
  Graph,
  GitCommit,
  Brain,
  Database,
  Funnel,
  Key,
  Package,
  DownloadSimple,
  Bug,
  Record as RecordIcon,
  Notebook,
  BracketsCurly,
  Terminal,
  BookOpen,
  Briefcase,
  Layout,
  Eye,
  ListBullets,
  Plus,
  PencilSimple,
  Trash,
  ArrowDown,
  ArrowUp,
  Scan,
  ArrowClockwise,
  PaperPlaneTilt,
  X,
  Play,
  Gavel,
  Prohibit,
  Check,
  Square,
  UploadSimple,
  CheckCircle,
  HandPalm,
  Binoculars,
  Pulse,
  ClipboardText,
  XCircle,
  ArrowBendDownLeft,
  ArrowsLeftRight,
  Lightning,
  MagnifyingGlass,
  Eraser,
  ArrowsIn,
  ArrowCounterClockwise,
  Intersect,
  SkipForward,
  UsersThree,
  ChatCenteredDots,
} from "@phosphor-icons/react";
import { Glyph, icons, type IconName } from "../../../../../packages/design-system/ui";

export const resourceGlyphs = {
  health: Heartbeat,
  capabilities: Gauge,
  serviceSettings: GearSix,
  workspaces: Folder,
  coordinationWorkspaces: Folders,
  coordinationTargets: Signpost,
  coordinationTasks: Kanban,
  coordinationAgents: icons.hyperAgent,
  coordinationObjectives: FlagPennant,
  coordinationConversations: ChatsCircle,
  coordinationInputs: ChatDots,
  coordinationContext: BookOpenText,
  coordinationNotifications: Bell,
  coordinationReports: FileText,
  coordinationMemory: BookBookmark,
  workspaceConfig: Faders,
  sessions: Chats,
  sessionTitle: TextAa,
  sessionTree: TreeStructure,
  forks: GitFork,
  checkpoints: ClockCounterClockwise,
  messages: ChatText,
  turns: ChatCircleDots,
  runs: PlayCircle,
  attempts: ArrowsClockwise,
  runInputs: Textbox,
  invocations: FunctionIcon,
  questions: Question,
  sessionExport: Export,
  shares: ShareNetwork,
  artifacts: File,
  operations: Stack,
  unknownOperations: WarningDiamond,
  jobOperations: StackSimple,
  processes: TerminalWindow,
  snapshots: Camera,
  events: Broadcast,
  approvals: ShieldCheck,
  grants: ShieldStar,
  workingCopy: FolderOpen,
  changeSets: GitDiff,
  changeFiles: Files,
  gitOperations: GitBranch,
  agents: Robot,
  agentTasks: UsersThree,
  taskMessages: ChatCenteredDots,
  providerIntegrations: PuzzlePiece,
  providers: Cloud,
  models: Cpu,
  skills: GraduationCap,
  mcpServers: HardDrives,
  mcpConnections: Link,
  mcpTools: Wrench,
  authorizations: LockKey,
  workflows: Graph,
  workflowVersions: GitCommit,
  memories: Brain,
  memoryIndex: Database,
  memoryJobs: Funnel,
  credentials: Key,
  plugins: Package,
  installationPlans: DownloadSimple,
  debugState: Bug,
  breakpoints: RecordIcon,
  sessionContext: Notebook,
  invocationContext: BracketsCurly,
  commands: Terminal,
  catalog: BookOpen,
  jobs: Briefcase,
  layout: Layout,
  browserPages: GlobeSimple,
  browserVerification: ImageSquare,
} as const;

export const actionGlyphs = {
  history: ClockCounterClockwise,
  input: Textbox,
  prioritize: FlagPennant,
  count: ChartBar,
  read: Eye,
  list: ListBullets,
  create: Plus,
  edit: PencilSimple,
  delete: Trash,
  import: ArrowDown,
  export: ArrowUp,
  preview: Scan,
  retry: ArrowClockwise,
  submit: PaperPlaneTilt,
  cancel: X,
  resume: Play,
  pause: Pause,
  decide: Gavel,
  revoke: Prohibit,
  resolve: Check,
  stop: Square,
  upload: UploadSimple,
  content: DownloadSimple,
  apply: CheckCircle,
  abandon: HandPalm,
  discover: Binoculars,
  test: Pulse,
  validate: ShieldCheck,
  plan: ClipboardText,
  close: XCircle,
  authorize: Key,
  callback: ArrowBendDownLeft,
  convert: ArrowsLeftRight,
  run: Lightning,
  search: MagnifyingGlass,
  clear: Eraser,
  compress: ArrowsIn,
  reset: ArrowCounterClockwise,
  merge: Intersect,
  step: SkipForward,
  rebuild: ArrowsClockwise,
} as const;

export interface ResourceMenuIcon {
  resource: keyof typeof resourceGlyphs;
  action: keyof typeof actionGlyphs;
}
export type MenuIcon = IconName | ResourceMenuIcon;

export function menuIconSignature(icon: MenuIcon) {
  return typeof icon === "string"
    ? `glyph:${icon}`
    : `${icon.resource}:${icon.action}`;
}

// Never silently reuse a fallback icon for distinct items in a menu.
export function uniqueMenuIcons(
  options: readonly { icon?: MenuIcon | null }[],
) {
  const counts = new Map<string, number>();
  for (const { icon } of options) {
    if (!icon) continue;
    const key = menuIconSignature(icon);
    counts.set(key, (counts.get(key) || 0) + 1);
  }
  return options.map(({ icon }) =>
    icon && counts.get(menuIconSignature(icon)) === 1 ? icon : null,
  );
}

export function MenuGlyph({ icon }: { icon: MenuIcon }) {
  if (typeof icon === "string")
    return (
      <span
        className="menu-glyph"
        data-menu-icon={menuIconSignature(icon)}
        aria-hidden="true"
      >
        <Glyph name={icon} size={16} />
      </span>
    );
  const Resource = resourceGlyphs[icon.resource];
  const Action = actionGlyphs[icon.action];
  return (
    <span
      className="menu-glyph menu-glyph-compound"
      data-menu-icon={menuIconSignature(icon)}
      aria-hidden="true"
    >
      <Resource size={17} />
      <span className="menu-glyph-badge">
        <Action size={10} weight="bold" />
      </span>
    </span>
  );
}
