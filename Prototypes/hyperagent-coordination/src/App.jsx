import React, { useEffect, useRef, useState } from "react";
import {
  ArrowCounterClockwise,
  CaretDown,
  ChatTeardropText,
  Check,
  CircleHalf,
  ClockCountdown,
  DotsThree,
  Flag,
  Pause,
  Play,
  Plus,
  Question,
  ShieldCheck,
  SidebarSimple,
  StackSimple,
  Compass,
  X,
} from "@phosphor-icons/react";
import brandUrl from "../brand.svg";
import { copy } from "./content.js";
import { coordinate, counts, initialGoal, newGoal } from "./coordination.mjs";
import { AgentAvatar, Conversation } from "./Conversation.jsx";
import { SessionPeek, StatusPanel } from "./StatusPanel.jsx";

function goalTitle(goal) {
  return goal.title || copy[goal.titleKey];
}

function Dialog({ label, onClose, children }) {
  const ref = useRef(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-label={label}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      onClick={(event) => {
        if (event.target === ref.current) onClose();
      }}
    >
      <div className="dialog-body">
        <button className="dialog-close icon-btn" title={copy.close} aria-label={copy.close} onClick={onClose}>
          <X />
        </button>
        {children}
      </div>
    </dialog>
  );
}

function storedPercent() {
  try {
    const n = Number(localStorage.getItem("hyperagent-demo.split"));
    return n >= 42 && n <= 68 ? n : 59;
  } catch {
    return 59;
  }
}

export function App() {
  const [goals, setGoals] = useState(() => [initialGoal()]);
  const [active, setActive] = useState("release");
  const nextId = useRef(1);
  const goal = goals.find((item) => item.id === active);
  const [drafts, setDrafts] = useState({});
  const [model, setModel] = useState(() => {
    try {
      return localStorage.getItem("hyperagent-demo.coordinator-model") || "default";
    } catch {
      return "default";
    }
  });
  const [menu, setMenu] = useState("");
  const [modal, setModal] = useState(null);
  const [selection, setSelection] = useState(null);
  const [focusRequest, setFocusRequest] = useState(null);
  const [drawer, setDrawer] = useState(false);
  const [split, setSplit] = useState(storedPercent);
  const [theme, setTheme] = useState(() => {
    try {
      return localStorage.getItem("hyperagent-demo.theme") === "light" ? "light" : "dark";
    } catch {
      return "dark";
    }
  });
  const workbench = useRef(null);
  const input = useRef(null);
  const total = counts(goal.tasks);
  const globalRunning = goals.reduce((sum, item) => sum + counts(item.tasks).running, 0);
  const progress = goal.pendingInput
    ? copy[goal.pendingInput.reason === "model" ? "waitingModel" : "needsClarification"]
    : !goal.tasks.length
      ? copy.emptyTasks
      : goal.paused
        ? copy.paused
        : total.done === goal.tasks.length
          ? copy.goalComplete
          : total.running
            ? copy.coordinating
            : total.approval || total.blocked
              ? copy.needsDecision
              : copy.waiting;
  const draft = drafts[active] ?? "";
  const pickerButton = useRef(null);
  const openStatusButton = useRef(null);
  const closeStatusButton = useRef(null);
  const [narrow, setNarrow] = useState(() => window.matchMedia("(max-width: 760px)").matches);
  useEffect(() => {
    const media = window.matchMedia("(max-width: 760px)");
    const change = () => {
      setNarrow(media.matches);
      if (!media.matches) setDrawer(false);
    };
    media.addEventListener("change", change);
    return () => media.removeEventListener("change", change);
  }, []);
  useEffect(() => {
    if (narrow && drawer) closeStatusButton.current?.focus();
  }, [drawer, narrow]);
  function closeDrawer() {
    setDrawer(false);
    if (narrow) requestAnimationFrame(() => openStatusButton.current?.focus());
  }
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem("hyperagent-demo.theme", theme);
    } catch {
      /* Storage is optional. */
    }
  }, [theme]);
  useEffect(() => {
    try {
      localStorage.setItem("hyperagent-demo.split", String(split));
    } catch {
      /* Storage is optional. */
    }
  }, [split]);
  useEffect(() => {
    const onOutside = (event) => {
      if (!event.target.closest("[data-menu]")) setMenu("");
    };
    const onKey = (event) => {
      if (event.key === "Escape") {
        setMenu("");
        if (!modal && drawer) closeDrawer();
      }
    };
    document.addEventListener("pointerdown", onOutside);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onOutside);
      document.removeEventListener("keydown", onKey);
    };
  }, [modal, drawer, narrow]);
  function changeModel(value) {
    setModel(value);
    try {
      localStorage.setItem("hyperagent-demo.coordinator-model", value);
    } catch {
      /* Storage is optional. */
    }
  }
  useEffect(() => {
    const sync = (event) => {
      if (event.key === "hyperagent-demo.coordinator-model" || event.key === null)
        setModel(event.newValue || "default");
    };
    window.addEventListener("storage", sync);
    return () => window.removeEventListener("storage", sync);
  }, []);
  function dispatch(action) {
    setGoals((old) => coordinate(old, active, action, copy));
  }
  function choose(id) {
    setActive(id);
    setMenu("");
    setDrawer(false);
    setSelection(null);
    setFocusRequest(null);
  }
  function create() {
    const id = `objective-${nextId.current++}`;
    setGoals((old) => [...old, newGoal(id)]);
    choose(id);
    requestAnimationFrame(() => input.current?.focus());
  }
  function reset() {
    dispatch({ type: "reset" });
    setDrafts((old) => ({ ...old, [active]: "" }));
    choose(active);
    setFocusRequest({ id: null });
  }
  function inspect(id) {
    setSelection(id);
    setFocusRequest({ id });
    if (narrow) setDrawer(true);
  }
  function send() {
    if (!draft.trim()) return;
    dispatch({ type: "send", text: draft, model });
    setDrafts((old) => ({ ...old, [active]: "" }));
  }
  function resize(event) {
    if (!event.currentTarget.hasPointerCapture(event.pointerId)) return;
    const rect = workbench.current.getBoundingClientRect();
    setSplit(Math.max(42, Math.min(68, Math.round(((event.clientX - rect.left) / rect.width) * 100))));
  }
  const currentTask = modal?.id ? goal.tasks.find((task) => task.id === modal.id) : null;
  const showReview = (id) => setModal({ kind: "review", id });
  const showSession = (id) => setModal({ kind: "session", id });
  const cue = { "aria-expanded": menu === "objectives", "aria-controls": "goals-dropdown" };
  return (
    <div className="studio">
      <header className="app-bar" inert={narrow && drawer}>
        <div className="brand">
          <img src={brandUrl} alt="" />
          <strong>ZeekAgent</strong>
          <span>Studio</span>
        </div>
        <span className="top-divider" />
        <div className="breadcrumb">
          <Compass size={18} weight="bold" />
          <b>HyperAgent</b>
        </div>
        <div className="bar-end">
          <span className="demo-badge">
            <span />
            {copy.prototype}
          </span>
          <button
            className="icon-btn"
            aria-label={copy.appearance}
            title={copy.appearance}
            onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
          >
            <CircleHalf />
          </button>
        </div>
      </header>
      <div className="app-body">
        <nav className="rail" aria-label={copy.global}>
          <button
            className="rail-current"
            title="HyperAgent"
            aria-label="HyperAgent"
            onClick={() => {
              setDrawer(false);
              setMenu("");
              workbench.current?.focus();
            }}
          >
            <Compass weight="bold" />
          </button>
          <button
            className="rail-history"
            title={copy.history}
            aria-label={copy.history}
            onClick={() => {
              setDrawer(false);
              setMenu("objectives");
              pickerButton.current?.focus();
            }}
          >
            <ClockCountdown />
          </button>
          <div className="rail-spacer" />
          <button title={copy.guide} aria-label={copy.guide} onClick={() => setModal({ kind: "guide" })}>
            <Question />
          </button>
        </nav>
        <main
          className={`workbench ${drawer ? "drawer-open" : ""}`}
          style={{ "--split": `${split}%` }}
          ref={workbench}
          tabIndex={-1}
        >
          <section className="conversation" aria-label={copy.channel} inert={narrow && drawer}>
            <header className="goal-header">
              <div className="goal-line">
                <div className="kicker">
                  <ChatTeardropText size={15} weight="bold" />
                  {copy.channel}
                </div>
                <button
                  ref={openStatusButton}
                  className="icon-btn mobile-only"
                  aria-label={copy.openStatus}
                  title={copy.statusTitle}
                  aria-expanded={drawer}
                  aria-controls="workspace-status"
                  onClick={() => setDrawer(true)}
                >
                  <SidebarSimple />
                </button>
              </div>
              <div className="goal-title-row">
                <div data-menu className="goal-selector">
                  <button
                    ref={pickerButton}
                    className="goal-title"
                    aria-label={`${copy.objectives}: ${goalTitle(goal)}`}
                    {...cue}
                    onClick={() => setMenu(menu === "objectives" ? "" : "objectives")}
                  >
                    <h1>{goalTitle(goal)}</h1>
                    <CaretDown size={15} />
                  </button>
                  {menu === "objectives" && (
                    <div id="goals-dropdown" className="menu goals-menu">
                      <span className="menu-caption">{copy.history}</span>
                      {goals.map((item) => (
                        <button key={item.id} onClick={() => choose(item.id)}>
                          <Flag size={15} />
                          <span>{goalTitle(item)}</span>
                          {item.id === active && <Check size={15} />}
                        </button>
                      ))}
                      <hr />
                      <button onClick={create}>
                        <Plus size={16} />
                        {copy.newGoal}
                      </button>
                    </div>
                  )}
                </div>
                <div className="header-actions" data-menu>
                  <button
                    className="icon-btn"
                    title={copy.goalTools}
                    aria-label={copy.goalTools}
                    aria-expanded={menu === "actions"}
                    onClick={() => setMenu(menu === "actions" ? "" : "actions")}
                  >
                    <DotsThree size={23} weight="bold" />
                  </button>
                  {menu === "actions" && (
                    <div className="menu right-menu">
                      <button onClick={create}>
                        <Plus />
                        {copy.newGoal}
                      </button>
                      <button
                        disabled={!goal.tasks.some((t) => t.status !== "done")}
                        onClick={() => {
                          dispatch({ type: "pause" });
                          setMenu("");
                        }}
                      >
                        {goal.paused ? <Play /> : <Pause />}
                        {goal.paused ? copy.resume : copy.pause}
                      </button>
                      <hr />
                      <button onClick={reset}>
                        <ArrowCounterClockwise />
                        {copy.reset}
                      </button>
                    </div>
                  )}
                </div>
              </div>
              <div className="objective-meta">
                <span>{progress}</span>
                {goal.tasks.length > 0 && (
                  <>
                    <i />
                    <span>
                      {goal.tasks.length} {copy.workspaceCount}
                    </span>
                  </>
                )}
              </div>
            </header>
            <Conversation
              key={active}
              goal={goal}
              onOpen={inspect}
              onReview={showReview}
              onSend={send}
              draft={draft}
              setDraft={(value) => {
                setDrafts((old) => ({ ...old, [active]: value }));
              }}
              model={model}
              setModel={changeModel}
              onRetry={(inputId) => dispatch({ type: "retry", inputId, model })}
              inputRef={input}
            />
          </section>
          <div
            className="splitter"
            role="separator"
            tabIndex={0}
            aria-label={copy.keyboard}
            aria-orientation="vertical"
            aria-valuenow={split}
            aria-valuemin={42}
            aria-valuemax={68}
            onPointerDown={(event) => event.currentTarget.setPointerCapture(event.pointerId)}
            onPointerMove={resize}
            onPointerUp={(event) => event.currentTarget.releasePointerCapture(event.pointerId)}
            onKeyDown={(event) => {
              if (["ArrowLeft", "ArrowRight"].includes(event.key)) {
                event.preventDefault();
                setSplit((old) => Math.max(42, Math.min(68, old + (event.key === "ArrowRight" ? 2 : -2))));
              }
            }}
          />
          {drawer && <button className="drawer-shade" onClick={closeDrawer} tabIndex={-1} aria-hidden="true" />}
          <StatusPanel
            key={active}
            goal={goal}
            selected={selection}
            onSelect={setSelection}
            onReview={showReview}
            onSession={showSession}
            onClose={closeDrawer}
            onAdvance={() => dispatch({ type: "advance" })}
            globalRunning={globalRunning}
            closeButton={closeStatusButton}
            modalDrawer={narrow && drawer}
            focusRequest={focusRequest}
          />
        </main>
      </div>
      {modal && (
        <Dialog
          key={modal.kind}
          label={
            copy[
              modal.kind === "review" ? "reviewTitle" : modal.kind === "guide" ? "guideTitle" : "sessionPreview"
            ]
          }
          onClose={() => setModal(null)}
        >
          {modal.kind === "review" && currentTask && (
            <>
              <span className="review-icon">
                <ShieldCheck size={25} />
              </span>
              <div className="modal-kicker">{copy.reviewScope}</div>
              <h2>{copy.reviewTitle}</h2>
              <p>{copy.reviewText}</p>
              <div className="file-ref">
                <StackSimple size={18} />
                <code>{copy.sample}</code>
              </div>
              <small className="meta">{copy.reviewWarning}</small>
              <div className="modal-actions">
                <button
                  className="secondary-btn"
                  onClick={() => {
                    dispatch({ type: "review", id: currentTask.id, allow: false });
                    setModal(null);
                    inspect(currentTask.id);
                  }}
                >
                  {copy.deny}
                </button>
                <button
                  className="primary-btn"
                  onClick={() => {
                    dispatch({ type: "review", id: currentTask.id, allow: true });
                    setModal(null);
                    inspect(currentTask.id);
                  }}
                >
                  <Check size={15} />
                  {copy.allow}
                </button>
              </div>
            </>
          )}
          {modal.kind === "session" && currentTask && (
            <SessionPeek
              task={currentTask}
              onBack={() => {
                setModal(null);
                inspect(currentTask.id);
              }}
            />
          )}
          {modal.kind === "guide" && (
            <>
              <AgentAvatar large />
              <h2>{copy.guideTitle}</h2>
              <ol className="guide-steps">
                {[copy.guideOne, copy.guideTwo, copy.guideThree].map((value) => (
                  <li key={value}>{value}</li>
                ))}
              </ol>
              <details className="guide-capabilities">
                <summary>{copy.capabilityTitle}</summary>
                <dl>
                  {copy.capabilityNotes.map(([name, text]) => (
                    <React.Fragment key={name}>
                      <dt>{name}</dt>
                      <dd>{text}</dd>
                    </React.Fragment>
                  ))}
                </dl>
              </details>
              <small className="meta">{copy.onlyDemo}</small>
            </>
          )}
        </Dialog>
      )}
    </div>
  );
}
