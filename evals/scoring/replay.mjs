// Twelve half-hour medians dampen process noise. Each fully drained board accounts for ten runs.
const halfHour = 1800;
const tail = 12 * halfHour;
const day = 24 * 3600;
const mib = 2 ** 20;
const fixed = (n, digits = 3) => Number(n.toFixed(digits));
const positive = (n) => Number.isSafeInteger(n) && n > 0;

function quantile(values, q = 0.5) {
  const sorted = values.toSorted((a, b) => a - b);
  const index = q * (values.length - 1);
  const low = sorted[Math.floor(index)];
  return low + (sorted[Math.ceil(index)] - low) * (index % 1);
}

function slope(points) {
  const rates = [];
  for (const [i, a] of points.entries()) {
    for (const b of points.slice(i + 1)) rates.push(((b.value - a.value) * 100) / (b.runs - a.runs));
  }
  return quantile(rates);
}

function measure(buckets, key, field, unit = 1) {
  const values = buckets.map((bucket) => bucket.map((row) => row[key][field] / unit));
  const points = buckets.map((bucket, index) => ({
    value: quantile(values[index]),
    runs: 10 * quantile(bucket.map((row) => row.boards)),
  }));
  const hours = Array.from({ length: 6 }, (_, i) => [...values[i * 2], ...values[i * 2 + 1]]);
  const recent = points.slice(-6);
  const allRate = slope(points);
  const recentRate = slope(recent);
  const floor = quantile(hours[5], 0.25);
  const ceiling = quantile(hours[3], 0.75);
  const rises = recent.flatMap((point, i) => (i && point.value > recent[i - 1].value ? [i] : []));
  const persistent = rises.length >= 2 && rises.at(-1) - rises[0] >= 2;
  let trend = "inconclusive";
  if (allRate > 0 && recentRate > 0 && persistent && floor > Math.max(ceiling, quantile(hours[0], 0.75))) {
    trend = "growing";
  } else if (recentRate <= 0 && floor <= ceiling) {
    trend = "level_or_falling";
  }
  return {
    trend,
    hourly_medians: hours.map((hour) => fixed(quantile(hour))),
    per_100_runs: fixed(allRate, 4),
    last_three_hours_per_100_runs: fixed(recentRate, 4),
  };
}

function inspectHeap(start, samples, buckets, service) {
  const native = start.heap_layout === "default_and_sqlite";
  const historical = Object.keys(samples[0].service_heap ?? {}).filter((k) => k.endsWith("AllocatedBlocks"));
  if (!native && (start.heap_layout !== undefined || historical.length !== 1)) return false;
  const counter = native ? "SqliteBytes" : historical[0];
  for (const { service_heap: heap } of samples) {
    if (
      heap?.Id !== service.pid ||
      !positive(heap.HeapCount) ||
      !positive(heap[counter]) ||
      !positive(heap.AllocatedBytes) ||
      !positive(heap.CommittedBytes) ||
      heap.CommittedBytes < heap.AllocatedBytes
    )
      return false;
  }
  service.native_heap = {
    allocated: measure(buckets, "service_heap", "AllocatedBytes", mib),
    committed: measure(buckets, "service_heap", "CommittedBytes", mib),
    [native ? "sqlite" : "live_blocks"]: measure(buckets, "service_heap", counter, native ? mib : 1),
  };
  return true;
}

function inspectTail(rows, start, drained, end, result) {
  const beginning = end - tail;
  const inside = (row) => row.monotonic_s >= beginning && row.monotonic_s <= end;
  if (rows.some((r) => ["host", "restart"].includes(r.event) && inside(r))) {
    return "The service or browser changed during the observation window.";
  }
  const samples = drained.filter(inside);
  const buckets = Array.from({ length: 12 }, () => []);
  let previous = beginning;
  for (const [index, row] of samples.entries()) {
    if (index && (row.boards !== samples[index - 1].boards + 1 || row.monotonic_s <= previous)) {
      return "The tail lacks consecutive drained boards.";
    }
    if (row.monotonic_s - previous > 720) return "Missing drained samples.";
    buckets[Math.min(11, Math.floor((row.monotonic_s - beginning) / halfHour))].push(row);
    previous = row.monotonic_s;
  }
  if (end - previous > 720 || buckets.some((bucket) => bucket.length < 3)) {
    return "Each half hour needs at least three drained samples with no gap over 720 seconds.";
  }
  const groups = ["service", "browser_host"];
  if (result.resource_scope === "browser_job_tree") {
    for (const { browser_host: host, browser_tree: tree } of samples) {
      if (
        !host ||
        !tree ||
        tree.Id !== host.Id ||
        !positive(tree.ProcessCount) ||
        tree.PrivateMemorySize64 < host.PrivateMemorySize64 ||
        tree.HandleCount < host.HandleCount
      ) {
        return "The browser tree is incomplete or belongs to another host.";
      }
    }
    groups.push("browser_tree");
  }
  for (const key of groups) {
    const pid = samples[0][key]?.Id;
    if (
      !positive(pid) ||
      samples.some(
        (r) => r[key]?.Id !== pid || !positive(r[key]?.PrivateMemorySize64) || !positive(r[key]?.HandleCount),
      )
    ) {
      return "A process changed or its counters were incomplete.";
    }
    result.processes[key] = {
      pid,
      samples: samples.length,
      private_memory: measure(buckets, key, "PrivateMemorySize64", mib),
      handles: measure(buckets, key, "HandleCount"),
    };
  }
  if (start.service_heap_sampling && !inspectHeap(start, samples, buckets, result.processes.service)) {
    return "The service heap samples are incomplete or from another process.";
  }
}

export function assess(rows) {
  const result = { status: "pending", workload_complete: false, boards: 0, processes: {} };
  const stop = (status, reason) => ({ ...result, status, reason });
  const starts = rows.filter((r) => r.event === "start");
  const ends = rows.filter((r) => r.event === "complete");
  if (!starts.length) return stop("pending", "The workload has not started.");
  if (starts.length !== 1 || ends.length > 1) return stop("review", "Multiple workloads share this journal.");
  const [start] = starts;
  const [complete] = ends;
  const scope = start.resource_scope ?? "service_and_host";
  if (!["service_and_host", "browser_job_tree"].includes(scope)) return stop("review", "Unknown resource scope.");
  result.resource_scope = scope;
  const data = rows.filter((r) => ["start", "board", "memory", "host", "restart", "complete"].includes(r.event));
  if (
    data[0] !== start ||
    (complete && data.at(-1) !== complete) ||
    data.some(
      (r, i) => !Number.isFinite(r.monotonic_s) || r.monotonic_s < 0 || (i && r.monotonic_s < data[i - 1].monotonic_s),
    )
  ) {
    return stop("review", "Missing or inconsistent timestamps.");
  }
  const cycles = rows.filter((r) => r.event === "board");
  const counts = cycles.every((r, i) => r.cycle === i) && complete?.boards === cycles.length;
  result.boards = cycles.length;
  if (start.profile !== "24h") {
    const expected = { smoke: 2, burst: 40 }[start.profile];
    result.workload_complete = counts && cycles.length === expected;
    return stop("not_applicable", "Short workloads do not establish day-long stability.");
  }
  const drained = rows.filter((r) => r.event === "memory");
  if (!drained.length) return stop(complete ? "review" : "pending", "No drained samples.");
  const end = complete?.monotonic_s ?? drained.at(-1).monotonic_s;
  const duration = end - start.monotonic_s;
  result.elapsed_hours = fixed(duration / 3600);
  if (complete) {
    if (
      duration < day ||
      !Number.isFinite(complete.seconds) ||
      complete.seconds < day ||
      !counts ||
      result.boards < 240 ||
      drained.at(-1).boards !== result.boards ||
      drained.some(
        (row) =>
          !positive(row.boards) || row.boards > result.boards || cycles[row.boards - 1].monotonic_s > row.monotonic_s,
      )
    ) {
      return stop("review", "The replay duration or board totals are inconsistent.");
    }
    result.workload_complete = true;
  }
  const reason = inspectTail(rows, start, drained, end, result);
  if (!complete) return stop("pending", reason ?? "The workload is still running.");
  if (reason) return stop("review", reason);
  const processes = Object.values(result.processes);
  if (processes.some((p) => p.private_memory.trend === "growing")) {
    return stop("growing", "Private memory continues to increase.");
  }
  const heap = result.processes.service.native_heap;
  if (heap && [heap.allocated, heap.sqlite ?? heap.live_blocks].some((value) => value.trend !== "level_or_falling")) {
    return stop("review", "Live heap allocation trends need review.");
  }
  if (processes.some((p) => [p.private_memory, p.handles].some((v) => v.trend !== "level_or_falling"))) {
    return stop("review", "The resource trend needs review.");
  }
  return { ...result, status: "passed" };
}
