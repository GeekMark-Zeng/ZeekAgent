import { bindTabIndicator } from "./tab-indicator";
import { Localized } from "./i18n";
import { BrandMark } from "./brand/BrandMark";
import { HyperAgentMark } from "./brand/HyperAgentMark";
import {
  Archive,
  Feather,
  ArrowUUpLeft,
  Pulse,
  FloppyDisk,
  Bug,
  PencilSimple,
  Palette,
  Eye,
  Translate,
  TextAa,
  User,
  Minus,
  CornersOut,
  CornersIn,
  PictureInPicture,
  ArrowSquareLeft,
  ArrowSquareRight,
  ArrowSquareUp,
  ArrowSquareDown,
  ArrowClockwise,
  ArrowDown,
  ArrowUp,
  ArrowElbowDownLeft,
  ArrowsInLineVertical,
  ArrowsOutLineVertical,
  Columns,
  Rows,
  Hash,
  Highlighter,
  Paragraph,
  FileArrowUp,
  FileArrowDown,
  ArrowLeft,
  ArrowRight,
  ArrowsClockwise,
  Bell,
  BookOpen,
  Brain,
  CaretDown,
  CaretRight,
  Check,
  CheckCircle,
  ChatCircle,
  ChatCircleText,
  ChatsCircle,
  Clock,
  ClockCounterClockwise,
  Code,
  Copy,
  Cpu,
  DotsThree,
  DownloadSimple,
  FileCode,
  FileText,
  Files,
  FlagPennant,
  GlobeSimple,
  Browsers,
  Folder,
  FolderOpen,
  GearSix,
  GitBranch,
  GitDiff,
  GitFork,
  Graph,
  HardDrives,
  House,
  ImageSquare,
  Key,
  Layout,
  List,
  ListChecks,
  MagnifyingGlass,
  Moon,
  PaperPlaneTilt,
  Paperclip,
  Pause,
  Play,
  Plus,
  Plugs,
  PuzzlePiece,
  ShieldCheck,
  SidebarSimple,
  SkipForward,
  Sparkle,
  Square,
  Sun,
  Terminal,
  Target,
  Trash,
  TreeStructure,
  UploadSimple,
  UsersThree,
  Warning,
  X,
  type Icon,
  type IconProps,
  type IconWeight,
} from "@phosphor-icons/react";
import { forwardRef, type ButtonHTMLAttributes, type ReactNode } from "react";

const NewSessionIcon = forwardRef<SVGSVGElement, IconProps>(
  function NewSessionIcon(props, ref) {
    return (
      <ChatCircle {...props} ref={ref} weight="regular">
        <path
          d="M96 128h64m-32-32v64"
          fill="none"
          stroke="currentColor"
          strokeWidth={16}
          strokeLinecap="round"
        />
      </ChatCircle>
    );
  },
);

export const icons = {
  hyperAgent: HyperAgentMark,
  archive: Archive,
  feather: Feather,
  unarchive: ArrowUUpLeft,
  activity: Pulse,
  save: FloppyDisk,
  bug: Bug,
  edit: PencilSimple,
  palette: Palette,
  preview: Eye,
  language: Translate,
  typography: TextAa,
  person: User,
  minus: Minus,
  fit: CornersOut,
  restorePanel: CornersIn,
  floatPanel: PictureInPicture,
  dockLeft: ArrowSquareLeft,
  dockRight: ArrowSquareRight,
  dockTop: ArrowSquareUp,
  dockBottom: ArrowSquareDown,
  refresh: ArrowClockwise,
  down: ArrowDown,
  up: ArrowUp,
  wrap: ArrowElbowDownLeft,
  fold: ArrowsInLineVertical,
  unfold: ArrowsOutLineVertical,
  columns: Columns,
  rows: Rows,
  number: Hash,
  highlight: Highlighter,
  whitespace: Paragraph,
  fileBefore: FileArrowUp,
  fileAfter: FileArrowDown,
  back: ArrowLeft,
  right: ArrowRight,
  sync: ArrowsClockwise,
  bell: Bell,
  book: BookOpen,
  brain: Brain,
  caret: CaretDown,
  chevron: CaretRight,
  check: Check,
  success: CheckCircle,
  chat: ChatCircleText,
  newSession: NewSessionIcon,
  sessions: ChatsCircle,
  clock: Clock,
  history: ClockCounterClockwise,
  code: Code,
  copy: Copy,
  cpu: Cpu,
  more: DotsThree,
  download: DownloadSimple,
  file: FileCode,
  text: FileText,
  files: Files,
  priority: FlagPennant,
  globe: GlobeSimple,
  goal: Target,
  browser: Browsers,
  folder: Folder,
  folderOpen: FolderOpen,
  settings: GearSix,
  branch: GitBranch,
  diff: GitDiff,
  fork: GitFork,
  graph: Graph,
  database: HardDrives,
  home: House,
  image: ImageSquare,
  key: Key,
  logo: BrandMark,
  menu: List,
  checklist: ListChecks,
  search: MagnifyingGlass,
  moon: Moon,
  send: PaperPlaneTilt,
  attach: Paperclip,
  pause: Pause,
  play: Play,
  plus: Plus,
  plug: Plugs,
  puzzle: PuzzlePiece,
  shield: ShieldCheck,
  sidebar: SidebarSimple,
  skip: SkipForward,
  layout: Layout,
  sparkle: Sparkle,
  stop: Square,
  sun: Sun,
  terminal: Terminal,
  trash: Trash,
  tree: TreeStructure,
  upload: UploadSimple,
  users: UsersThree,
  warning: Warning,
  close: X,
} satisfies Record<string, Icon>;
export type IconName = keyof typeof icons;
export function Glyph({
  name,
  size = 18,
  className = "",
  weight = "regular",
}: {
  name: IconName;
  size?: number;
  className?: string;
  weight?: IconWeight;
}) {
  const Component = icons[name];
  return (
    <Component
      size={size}
      className={className}
      weight={weight}
      aria-hidden="true"
    />
  );
}
export function Button({
  icon,
  children,
  primary,
  danger,
  iconOnly,
  className = "",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  icon?: IconName;
  primary?: boolean;
  danger?: boolean;
  iconOnly?: boolean;
}) {
  const label = typeof children === "string" ? children.trim() : "";
  const inferred: Record<string, IconName> = {
    Edit: "edit",
    Validate: "check",
    Step: "right",
    Stop: "stop",
    Refresh: "refresh",
    "Edit command": "edit",
    "Discover models": "search",
    "Configure model": "settings",
    "Configure providers & models": "cpu",
    "Configure memory separately": "brain",
    "Manage memory entries": "brain",
    "Rebuild memory index": "sync",
    "Test connection": "plug",
    "Apply state": "check",
    "Review evidence": "search",
    "View permissions": "shield",
    "Close dialog": "close",
    "Preview compression": "sparkle",
    "Inspect environment": "terminal",
  };
  const chosenIcon = icon ?? inferred[label];
  const compact = iconOnly ?? (!!chosenIcon && !primary && !danger && !!label);
  return (
    <Localized>
      <button
        className={`button ${compact ? "compact-action" : ""} ${primary ? "primary" : ""} ${danger ? "danger" : ""} ${className}`}
        {...props}
        aria-label={props["aria-label"] ?? (compact ? label : undefined)}
        data-tooltip={compact ? label : undefined}
        aria-describedby={compact ? "zeek-tooltip" : undefined}
      >
        {chosenIcon && <Glyph name={chosenIcon} size={16} />}
        {compact ? <span className="sr-only">{children}</span> : children}
      </button>
    </Localized>
  );
}
export function IconButton({
  icon,
  label,
  className = "",
  iconWeight = "regular",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  icon: IconName;
  label: string;
  iconWeight?: IconWeight;
}) {
  return (
    <Localized>
      <button
        className={`icon-button ${className}`}
        aria-label={label}
        data-tooltip={label}
        aria-describedby="zeek-tooltip"
        {...props}
        title={undefined}
      >
        <Glyph name={icon} weight={iconWeight} />
      </button>
    </Localized>
  );
}
export function Badge({
  children,
  tone = "",
}: {
  children: ReactNode;
  tone?: string;
}) {
  return (
    <Localized>
      <span className={`badge ${tone}`}>{children}</span>
    </Localized>
  );
}
export function SectionTitle({
  title,
  description,
  actions,
}: {
  title: string;
  description?: string;
  actions?: ReactNode;
}) {
  return (
    <Localized>
      <header className="section-title">
        <div>
          <h1>{title}</h1>
          {description && <p>{description}</p>}
        </div>
        <div className="actions">{actions}</div>
      </header>
    </Localized>
  );
}
export function DialogTitle({ icon, children, id, literal }: {
  icon?: IconName;
  children: ReactNode;
  id?: string;
  literal?: boolean;
}) {
  return (
    <Localized>
      <div className="dialog-title">
        {icon && <span><Glyph name={icon} size={19} /></span>}
        <h2 id={id} data-no-i18n={literal}>{children}</h2>
      </div>
    </Localized>
  );
}

export function Field({
  label,
  children,
  hint,
}: {
  label: string;
  children: ReactNode;
  hint?: string;
}) {
  return (
    <Localized>
      <label className="field">
        <span>{label}</span>
        {children}
        {hint && <small>{hint}</small>}
      </label>
    </Localized>
  );
}
export function Toggle({
  checked,
  onChange,
  label,
  disabled = false,
}: {
  checked: boolean;
  onChange: () => void;
  label: string;
  disabled?: boolean;
}) {
  return (
    <Localized>
      <button
        className={`toggle ${checked ? "on" : ""}`}
        role="switch"
        disabled={disabled}
        aria-checked={checked}
        aria-label={label}
        onClick={onChange}
      >
        <span />
      </button>
    </Localized>
  );
}
export function Empty({
  title,
  children,
}: {
  title: string;
  children?: ReactNode;
}) {
  return (
    <Localized>
      <div className="empty">
        <Glyph name="search" size={30} />
        <h3>{title}</h3>
        <p>{children}</p>
      </div>
    </Localized>
  );
}
export function Tabs({
  items,
  value,
  onChange,
}: {
  items: string[];
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <Localized>
      <div className="tabs" role="tablist" ref={bindTabIndicator}>
        {items.map((item, index) => (
          <button
            key={item}
            role="tab"
            type="button"
            tabIndex={value === item || (!index && !items.includes(value)) ? 0 : -1}
            onKeyDown={(event) => {
              if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
              let next: number;
              switch (event.key) {
                case "ArrowRight":
                  next = (index + 1) % items.length;
                  break;
                case "ArrowLeft":
                  next = (index + items.length - 1) % items.length;
                  break;
                case "Home":
                  next = 0;
                  break;
                case "End":
                  next = items.length - 1;
                  break;
                default:
                  return;
              }
              event.preventDefault();
              event.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>('[role="tab"]')[next]?.focus();
              if (items[next] !== value) onChange(items[next]);
            }}
            aria-selected={value === item}
            className={value === item ? "active" : ""}
            onClick={() => onChange(item)}
          >
            {item}
          </button>
        ))}
      </div>
    </Localized>
  );
}
export function statusText(value: string) {
  return value.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());
}
