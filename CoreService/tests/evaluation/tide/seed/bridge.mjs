import { embark, restore, sail, undo } from "./voyage.mjs";

const find = id => document.getElementById(id);
const charts = await (await fetch("./levels.json")).json();
const saveKey = "patrol.route.v1";
const helm = find("helm");
const controls = [...helm.querySelectorAll("button")];
let voyage = null;
let browsing = true;
try {
  const raw = localStorage.getItem(saveKey);
  voyage = restore(raw, charts);
  browsing = !voyage;
  if (raw !== null && !voyage) find("storage").textContent = "Unreadable save. Start a new trip.";
} catch {
  find("storage").textContent = "Saving unavailable. You can still play.";
}

function chartList() {
  find("routes").replaceChildren(...charts.map((chart, i) => {
    const record = voyage?.records[i];
    const choice = document.createElement("button");
    choice.disabled = i > 0 && !voyage?.records[i - 1];
    choice.setAttribute("aria-label", "Start " + chart.name);
    const note = document.createElement("span");
    note.textContent = choice.disabled ? "Locked"
      : record ? "Best " + record.best + " · Wins " + record.wins : chart.moveLimit + " moves";
    choice.append(chart.name, note);
    choice.onclick = () => start(i);
    return choice;
  }));
}

function plot(chart, turn) {
  const symbols = { H: "⚓", P: "✦", "#": "▲", "~": "≈", ".": "·" };
  const water = find("water");
  const width = chart.map[0].length;
  water.style.setProperty("--cols", width);
  water.setAttribute("aria-label", chart.name + " · Boat at " + (turn.x + 1) + ", " + (turn.y + 1));
  const tiles = chart.map.join("").split("").map((terrain, position) => {
    const cell = document.createElement("div");
    const tile = turn.rescued.includes(position) ? "." : terrain;
    cell.dataset.tile = tile;
    cell.textContent = symbols[tile];
    if (position === turn.y * width + turn.x) {
      cell.className = "boat";
      cell.textContent = "⛵";
    }
    return cell;
  });
  water.replaceChildren(...tiles);
}

function render(message = "") {
  find("charts").hidden = !browsing;
  find("voyage").hidden = browsing;
  find("home").hidden = browsing;
  if (browsing) return chartList();
  const { level, phase, turn, records } = voyage;
  const chart = charts[level];
  const people = chart.map.join("").split("P").length - 1;
  find("location").textContent = chart.name;
  find("steps").textContent = turn.steps + " / " + chart.moveLimit;
  find("count").textContent = turn.rescued.length + " / " + people;
  find("tide").textContent = turn.tide;
  find("best").textContent = records[level]?.best ?? "—";
  find("position").textContent = "Column " + (turn.x + 1) + " · Row " + (turn.y + 1);
  plot(chart, turn);
  const status = {
    playing: turn.rescued.length === people ? "All aboard. Return to harbor." : "Pick up the survivors.",
    won: "Rescue complete! Wins: " + (records[level]?.wins ?? 0),
    lost: "Out of moves. Try this chart again.",
    paused: "Paused. Resume to continue.",
  };
  find("message").textContent = message || status[phase];
  find("message").dataset.phase = phase;
  for (const b of controls) b.disabled = phase !== "playing";
  find("pause").textContent = phase === "paused" ? "Resume" : "Pause";
  find("pause").hidden = ["won", "lost"].includes(phase);
  find("undo").disabled = phase !== "playing" || !voyage.log.length;
  find("next").hidden = phase !== "won" || !charts[level + 1];
}

function commit(state, message) {
  voyage = state;
  try {
    localStorage.setItem(saveKey, JSON.stringify(voyage));
    find("storage").textContent = "";
  } catch {
    find("storage").textContent = "Could not save the current trip.";
  }
  render(message);
}

function start(level) {
  browsing = false;
  commit(embark(level, charts, voyage?.records));
}

function move(direction) {
  if (browsing || voyage.phase !== "playing") return;
  const [updated, message] = sail(voyage, direction, charts[voyage.level]);
  commit(updated, message);
}
function toggle() {
  if (browsing || !["paused", "playing"].includes(voyage.phase)) return;
  commit({ ...voyage, phase: voyage.phase === "paused" ? "playing" : "paused" });
}
function back() {
  if (!browsing && voyage.phase === "playing") commit(undo(voyage), "Turn restored.");
}
for (const button of controls) {
  button.onclick = () => move(button.dataset.dir);
}
find("pause").onclick = toggle;
find("undo").onclick = back;
find("next").onclick = () => start(voyage.level + 1);
find("restart").onclick = () => start(voyage.level);
find("home").onclick = () => { browsing = true; render(); };
const arrows = { ArrowUp: "N", ArrowDown: "S", ArrowLeft: "W", ArrowRight: "E" };
document.addEventListener("keydown", event => {
  if (browsing || event.metaKey || event.altKey || event.ctrlKey || event.repeat) return;
  if (Object.hasOwn(arrows, event.key)) move(arrows[event.key]);
  else if (event.key.toLowerCase() === "z") back();
  else if (event.key === " " && event.target.tagName !== "BUTTON") toggle();
  else return;
  event.preventDefault();
});
render();
