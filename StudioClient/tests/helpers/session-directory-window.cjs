module.exports = async (web, step) => {
  step("waiting for the short first page to fill");
  return web.executeJavaScript(`(async () => {
    const frame = () => new Promise(requestAnimationFrame);
    const wait = async check => {
      for (let n = 0; n < 120; n++) {
        await frame();
        if (check()) return;
      }
      const marker = document.querySelector(".session-directory-end");
      const area = document.querySelector(".session-list");
      throw Error("List stalled: " + JSON.stringify({
        calls: window.calls, count: rows().length, sample: document.body.innerText.slice(0, 140),
        marker: marker?.getBoundingClientRect(), bounds: area?.getBoundingClientRect(),
        height: area?.scrollHeight,
      }));
    };
    const rows = () => [...document.querySelectorAll(".session-item")];
    await wait(() => rows().length === 31);
    const list = document.querySelector(".session-list");
    const initial = window.calls.slice();
    const deltas = [];
    for (const [cursor, total] of [["older", 51], ["last", 71]]) {
      list.scrollTop = list.scrollHeight;
      await wait(() => window.calls.includes(cursor));
      if (cursor === "last") list.scrollTop -= 295;
      await frame();
      const anchor = rows().find(item => item.getBoundingClientRect().top >= list.getBoundingClientRect().top);
      const before = anchor.getBoundingClientRect().top;
      window.release(cursor);
      await wait(() => rows().length === total);
      await frame();
      deltas.push(anchor.getBoundingClientRect().top - before);
    }
    list.scrollTop = list.scrollHeight;
    await frame();
    await frame();
    return { initial, deltas, calls: window.calls, unique: new Set(rows().map(r => r.textContent)).size };
  })()`);
};
module.exports.width = 980;
