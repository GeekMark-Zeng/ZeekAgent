const directions = { N: [0, -1], E: [1, 0], S: [0, 1], W: [-1, 0] };

export function embark(level, charts, records = {}) {
  const { map, initialTide } = charts[level];
  const y = map.findIndex(row => row.includes("H"));
  const x = map[y].indexOf("H");
  return {
    level, phase: "playing", records, log: [],
    turn: { x, y, tide: initialTide, steps: 0, rescued: [] },
  };
}

export function sail(voyage, bearing, chart) {
  if (voyage.phase !== "playing") return [voyage, ""];
  const current = voyage.turn;
  const [dx, dy] = directions[bearing];
  const x = current.x + dx;
  const y = current.y + dy;
  const tile = chart.map[y]?.[x];
  if (!tile) return [voyage, "Edge of the chart."];
  if (tile === "#") return [voyage, "Rocks ahead."];
  if (tile === "~" && current.tide !== "low") return [voyage, "Shoal closed at high tide."];
  const position = y * chart.map[0].length + x;
  const rescued = [...current.rescued];
  const pickup = tile === "P" && !rescued.includes(position);
  if (pickup) rescued.push(position);
  const steps = current.steps + 1;
  const turn = { x, y, steps, rescued, tide: current.tide === "low" ? "high" : "low" };
  const log = [...voyage.log, current];
  const allAboard = rescued.length === chart.map.join("").split("P").length - 1;
  const won = tile === "H" && allAboard;
  const phase = won ? "won" : steps >= chart.moveLimit ? "lost" : "playing";
  const records = { ...voyage.records };
  if (phase === "won") {
    const prior = records[voyage.level];
    records[voyage.level] = {
      best: Math.min(prior?.best ?? Infinity, steps),
      wins: (prior?.wins ?? 0) + 1,
    };
  }
  const message = pickup ? "Passenger aboard." : "";
  return [{ ...voyage, phase, turn, log, records }, message];
}

export function undo(voyage) {
  if (voyage.phase !== "playing" || !voyage.log.length) return voyage;
  const previous = voyage.log.at(-1);
  return { ...voyage, turn: previous, log: voyage.log.slice(0, -1) };
}

export function restore(raw, charts) {
  if (raw === null) return null;
  try {
    const saved = JSON.parse(raw);
    const chart = charts[saved.level];
    if (!Number.isInteger(saved.level) || !chart || !Array.isArray(saved.log)) return null;
    if (!["playing", "paused", "won", "lost"].includes(saved.phase)) return null;
    if (!saved.records || typeof saved.records !== "object") return null;
    if (saved.log.length !== saved.turn.steps || saved.turn.steps > chart.moveLimit) return null;
    for (const turn of [saved.turn, ...saved.log]) {
      if (!Number.isInteger(turn.x) || !Number.isInteger(turn.y)) return null;
      const tile = chart.map[turn.y]?.[turn.x];
      if (!tile || tile === "#" || !Array.isArray(turn.rescued)) return null;
      if (!["low", "high"].includes(turn.tide)) return null;
    }
    return saved;
  } catch {
    return null;
  }
}
