// Count task requests in the main process clock domain, from input dispatch
// until the renderer returns the measured result. The renderer measures both
// frames independently. Intersecting wall clocks can drop whole requests.
function observedWait(sample, requests, { start, end }) {
  let until = start;
  let wait = 0;
  let count = 0;
  for (const line of requests) {
    const from = Math.max(until, line.start);
    const to = Math.min(end, line.end ?? end);
    if (to > from) {
      wait += to - from;
      until = to;
    }
    if (to > start && line.start < end) ++count;
  }
  const details = requests.filter(line => line.detail);
  const verifiedDetail = details.length === 1 && details[0].status === 200 &&
    details[0].start >= start && details[0].end >= details[0].start && details[0].end <= end;
  return {
    ...sample,
    verifiedDetail,
    serviceWaitMs: wait,
    taskRequests: count,
    renderWaitMs: Math.max(0, sample.detailMs - sample.contentMs),
    otherMs: Math.max(0, sample.detailMs - wait),
  };
}

module.exports = { observedWait };
