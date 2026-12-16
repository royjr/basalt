// Basalt Agent: the Browser tool's line into this Chrome (harness/browser.py, class Ext).
// It long-polls the agent on this computer for work, runs each job in a tab of the agent's own through
// chrome.debugger (Chrome shows a bar on that tab while it does), and posts the answer back. The agent is
// reached only at 127.0.0.1, and it answers only this extension's requests (harness/server.py, _ext): each carries the
// key the agent's page gave it (wake.js), kept in this extension's own storage, which no page or other extension reads.
const AGENT = "http://127.0.0.1:8081/api/ext";
let KEY = "";
const keyReady = chrome.storage.local.get("key").then(({ key }) => { KEY = key || ""; }).catch(() => {});
const hdr = () => ({ "X-Basalt-Ext": KEY });
const VERSION = chrome.runtime.getManifest().version;
const tabs = new Set();                 // the tabs this extension opened for the agent
const kids = new Map();                 // a tab its pages opened (a link to a new tab, a popup) -> the agent's tab it came from
const born = new Map();                 // such a tab -> when it opened (follow: only one opened by the latest click)
let polling = false, lastOk = 0;

// Chrome puts this worker to sleep between jobs and starts it afresh: what it opened is kept in session storage, so a
// tab opened before the nap is still the agent's (to use and to close), and its children with it
const ready = chrome.storage.session.get("basalt").then(({ basalt }) => {
  for (const id of basalt?.tabs || []) tabs.add(id);
  for (const [k, v] of basalt?.kids || []) kids.set(k, v);
}).catch(() => {});
ready.then(() => animate?.());
const save = () => chrome.storage.session.set({ basalt: { tabs: [...tabs], kids: [...kids] } }).catch(() => {});

// every tab of the agent's sits in one group named Basalt: the one there is (found by its name, so a restarted worker
// finds it), else a new one (Chrome removes a group when its last tab closes)
async function group(tabId) {
  for (let i = 0; i < 2; i++) {
    try {
      const t = await chrome.tabs.get(tabId);
      const [g] = await chrome.tabGroups.query({ title: "Basalt", windowId: t.windowId });
      if (g) { await chrome.tabs.group({ groupId: g.id, tabIds: [tabId] }); return; }
      // made in the tab's own window: left out, Chrome makes the group in the window in front and moves the tab there
      const id = await chrome.tabs.group({ tabIds: [tabId], createProperties: { windowId: t.windowId } });
      await chrome.tabGroups.update(id, { title: "Basalt", color: "orange", collapsed: true });
      return;
    } catch (_) {}                     // the group went as it was used: once more
  }
}
const owner = id => tabs.has(id) ? id : kids.get(id);     // the agent's tab behind a tab, if any

// a tab in the "Basalt" group is the agent's, even when this worker has lost its note of it
async function ours(id) {
  try {
    const t = await chrome.tabs.get(+id);
    if (t.groupId < 0) return false;
    return (await chrome.tabGroups.get(t.groupId)).title === "Basalt";
  } catch (_) { return false; }
}

async function job(j) {
  await ready;
  const a = j.args || {};
  if (j.cmd === "reload") { setTimeout(() => chrome.runtime.reload(), 200); return {}; }   // newer files: load them
  if (j.cmd === "open") {
    // a window of its own, not a tab behind yours: Chrome rations a hidden tab's work to a few wake-ups a second (each
    // step of the agent took seconds), while the tab a window shows runs at full speed, even under other windows.
    // Opened without taking focus, the size the agent's pages are laid out at.
    let t, why = "";
    if (a.near != null) {                 // another tab of the agent's, in the window its first one has, shown in front
      try {
        const n = await chrome.tabs.get(a.near);
        t = await chrome.tabs.create({ url: "about:blank", windowId: n.windowId, active: true });
      } catch (_) { t = null; }
    }
    if (!t) try {
      const w = await chrome.windows.create({ url: "about:blank", focused: false, width: 1280, height: 900, state: "normal" });
      t = w.tabs[0];
    } catch (e) { why = String(e && e.message || e); t = await chrome.tabs.create({ url: "about:blank", active: false }); }
    tabs.add(t.id); save();
    await group(t.id);
    await chrome.debugger.attach({ tabId: t.id }, "1.3");
    return { tab: t.id, ...(why ? { why } : {}) };
  }
  if (j.cmd === "chrome") return await chromeJob(a);
  if (!tabs.has(a.tab) && await ours(a.tab)) { tabs.add(a.tab); save(); }   // lost track of it (a worker restart): it's still ours
  if (!tabs.has(a.tab)) throw new Error("that tab is gone (closed in Chrome?)");
  if (j.cmd === "cdp") {
    try { return await chrome.debugger.sendCommand({ tabId: a.tab }, a.method, a.params || {}); }
    catch (e) {                           // the page crashed or Chrome let go of it: take it up again, once
      if (!/not attached|detached|no tab/i.test(String(e && e.message))) throw e;
      try { await chrome.debugger.attach({ tabId: a.tab }, "1.3"); } catch (_) {}
      return await chrome.debugger.sendCommand({ tabId: a.tab }, a.method, a.params || {});
    }
  }
  if (j.cmd === "follow") {              // a click opened a new tab: the agent goes on in it, as you would
    const fresh = [...kids].filter(([k, p]) => p === a.tab && (born.get(k) || 0) >= (+a.since || 0)).map(([k]) => k);
    const nt = fresh.at(-1);
    if (nt == null) return {};
    tabs.add(nt); kids.delete(nt);        // a tab of the agent's own now; the one it left stays its tab too (1.18 on)
    save();
    try { await chrome.debugger.attach({ tabId: nt }, "1.3"); } catch (e) { if (!/already attached/i.test(String(e && e.message))) throw e; }
    return { tab: nt };
  }
  if (j.cmd === "show") {                // one of its tabs in front in its window: the one the agent works in
    await chrome.tabs.update(a.tab, { active: true });
    return {};
  }
  if (j.cmd === "shot") {                // the window's last drawn frame: a capture through the page waits for a new
    const t = await chrome.tabs.get(a.tab);   // one, which a window behind others may not draw for a long while
    if (!t.active) {
      const w = await chrome.windows.get(t.windowId, { populate: true });
      throw new Error(`not the tab its window shows (window ${w.id} ${w.state} ${w.type}, ${w.tabs.length} tabs, focused ${w.focused})`);
    }
    const url = await chrome.tabs.captureVisibleTab(t.windowId, { format: "jpeg", quality: Math.min(90, +a.quality || 55) });
    return { data: url.slice(url.indexOf(",") + 1) };
  }
  if (j.cmd === "close" && !tabs.has(a.tab)) return {};
  if (j.cmd === "close") {               // the agent's tab, and every tab its pages opened
    const all = [a.tab, ...[...kids].filter(([, p]) => p === a.tab).map(([k]) => k)];
    tabs.delete(a.tab); all.forEach(id => kids.delete(id)); save();
    try { await chrome.debugger.detach({ tabId: a.tab }); } catch (_) {}
    try { await chrome.tabs.remove(all); } catch (_) { for (const id of all) try { await chrome.tabs.remove(id); } catch (_) {} }
    return {};
  }
  throw new Error("unknown job " + j.cmd);
}

// what the agent may ask of this Chrome beyond its own tabs (harness/tools/browser.py: tabs, history, bookmarks,
// downloads): each a plain read, or a download into the Downloads folder, its answer kept short
async function chromeJob(a) {
  const n = Math.min(Math.max(+a.limit || 25, 1), 100), q = String(a.text || "");
  const page = x => ({ title: x.title || "", url: x.url || "" });
  if (a.what === "tabs") {
    const ts = await chrome.tabs.query({});
    return { items: ts.filter(t => !tabs.has(t.id) && !kids.has(t.id)).map(t => ({ tab: t.id, ...page(t), active: t.active })).slice(0, n) };
  }
  if (a.what === "read") {               // one of your own tabs, read only: its text and links, nothing clicked or changed
    const t = a.tab ? await chrome.tabs.get(+a.tab) : (await chrome.tabs.query({ active: true, lastFocusedWindow: true }))[0];
    if (!t || tabs.has(t.id) || kids.has(t.id)) throw new Error("no such tab of yours: list them with tabs");
    if (!/^https?:|^file:/.test(t.url || "")) throw new Error("Chrome doesn't let extensions read that page (" + (t.url || "?") + ")");
    const [r] = await chrome.scripting.executeScript({ target: { tabId: t.id }, func: () => ({
      text: (document.body?.innerText || "").slice(0, 60000),
      links: [...document.links].slice(0, 150).map(l => (l.innerText.trim().slice(0, 80) || "(link)") + " -> " + l.href),
      sel: String(getSelection() || "").slice(0, 5000) }) });
    return { page: { ...page(t), ...(r?.result || {}) } };
  }
  if (a.what === "history") {
    const days = Math.min(Math.max(+a.days || 30, 1), 3650);
    const hs = await chrome.history.search({ text: q, maxResults: n, startTime: Date.now() - days * 864e5 });
    return { items: hs.map(h => ({ ...page(h), visits: h.visitCount, last: h.lastVisitTime ? new Date(h.lastVisitTime).toISOString() : "" })) };
  }
  if (a.what === "bookmarks") {
    const bs = q ? await chrome.bookmarks.search(q) : await chrome.bookmarks.getRecent(n);
    return { items: bs.filter(b => b.url).slice(0, n).map(page) };
  }
  if (a.what === "downloads") {
    if (a.url) {
      const id = await chrome.downloads.download({ url: a.url, ...(a.filename ? { filename: a.filename } : {}), conflictAction: "uniquify" });
      for (let i = 0; i < 600; i++) {               // until it finishes (a minute at most): the agent gets the file's place
        const [d] = await chrome.downloads.search({ id });
        if (d && d.state !== "in_progress") {
          if (d.state === "complete") chrome.notifications.create({ type: "basic", iconUrl: "icons/icon128.png", title: "Basalt Agent downloaded a file",
            message: d.filename.split(/[\\/]/).pop() }, () => void chrome.runtime.lastError);
          return { item: { file: d.filename, state: d.state, error: d.error || "", bytes: d.fileSize } };
        }
        await new Promise(r => setTimeout(r, 100));
      }
      return { item: { state: "in_progress", id } };
    }
    const ds = await chrome.downloads.search({ orderBy: ["-startTime"], limit: n, ...(q ? { query: [q] } : {}) });
    return { items: ds.map(d => ({ file: d.filename, url: d.finalUrl || d.url, state: d.state, when: d.startTime })) };
  }
  throw new Error("unknown request " + a.what);
}

// a page in one of the agent's tabs opened another (target=_blank, window.open): it goes in the group too, and closes
// with the tab it came from. Chrome names the tab it came from here (a tab's openerTabId names the window's active tab
// instead when the agent's tab is in the background, as it always is)
chrome.webNavigation.onCreatedNavigationTarget.addListener(async d => {
  await ready;
  const from = owner(d.sourceTabId);
  if (from == null) return;
  kids.set(d.tabId, from); born.set(d.tabId, Date.now()); save();
  await group(d.tabId);
});

// the toolbar icon, animated while the agent works here (a tab of its open, or a job under way): the chat's spinner
// (harness/web/app.js LOGO_SPIN): the six outer cells light in turn, clockwise, and the ember core breathes
const HEX = [ // the logo's cells (serve/web/favicon.svg), clockwise from the top left; the core last
  [21.17, 13.24], [42.83, 13.24], [53.67, 32], [42.83, 50.76], [21.17, 50.76], [10.33, 32], [32, 32]];
const mix = (a, b, t) => a.map((v, i) => Math.round(v + (b[i] - v) * t));
const DIM = [42, 50, 58], MID = [58, 69, 80], LIT = [140, 153, 166];
function cellColor(p) {                  // ls-step: 0% dim, 18% lit, 45% mid, back to dim
  if (p < .18) return mix(DIM, LIT, p / .18);
  if (p < .45) return mix(LIT, MID, (p - .18) / .27);
  return mix(MID, DIM, (p - .45) / .55);
}
function frame(size, t) {
  const c = new OffscreenCanvas(size, size), g = c.getContext("2d"), k = size / 64;
  const hex = (x, y, r) => { g.beginPath(); for (let i = 0; i < 6; i++) { const a = Math.PI / 3 * i + Math.PI / 6; g.lineTo((x + r * Math.cos(a)) * k, (y + r * Math.sin(a)) * k); } g.closePath(); g.fill(); };
  HEX.slice(0, 6).forEach(([x, y], i) => {
    const p = ((t / 1200 - i * .2 / 1.2) % 1 + 1) % 1;
    g.fillStyle = `rgb(${cellColor(p)})`; hex(x, y, 11.9);
  });
  const s = .9 + .15 * (.5 - .5 * Math.cos(2 * Math.PI * (t % 1200) / 1200));   // ls-core: .9 to 1.05
  const grad = g.createLinearGradient(20 * k, 20 * k, 44 * k, 44 * k);
  grad.addColorStop(0, "#FFC566"); grad.addColorStop(.55, "#F2662B"); grad.addColorStop(1, "#C9461C");
  g.shadowColor = "rgba(242,102,43,.8)"; g.shadowBlur = 3 * k * s; g.fillStyle = grad; hex(32, 32, 11.9 * s);
  return g.getImageData(0, 0, size, size);
}
let spin = 0, lastJob = 0, jobsNow = 0;
function animate() {
  const on = tabs.size > 0 || jobsNow > 0 || Date.now() - lastJob < 3000;
  if (on && !spin) spin = setInterval(() => {
    if (!(tabs.size > 0 || jobsNow > 0 || Date.now() - lastJob < 3000)) { clearInterval(spin); spin = 0; chrome.action.setIcon({ path: { 16: "icons/icon16.png", 32: "icons/icon32.png" } }).catch(() => {}); return; }
    const t = performance.now();
    chrome.action.setIcon({ imageData: { 16: frame(16, t), 32: frame(32, t) } }).catch(() => {});
  }, 100);
}

async function answer(j) {
  jobsNow++; lastJob = Date.now(); animate();
  let body;
  try { body = { id: j.id, result: (await job(j)) || {} }; }
  catch (e) { body = { id: j.id, error: String(e && e.message || e) }; }
  jobsNow--; lastJob = Date.now();
  try {
    await fetch(AGENT + "/result", { method: "POST", headers: { "Content-Type": "application/json", ...hdr() }, body: JSON.stringify(body) });
  } catch (_) {}
}

// Not paired (or the agent forgot this key): ask it, with a key of our own making; the user allows it on the agent's page,
// on any device. Until then nothing runs. The agent knows this extension by the Origin Chrome puts on the request.
async function askToPair() {
  let { pending } = await chrome.storage.local.get("pending").catch(() => ({}));
  if (!pending) {
    const b = crypto.getRandomValues(new Uint8Array(32));
    pending = btoa(String.fromCharCode(...b)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
    await chrome.storage.local.set({ pending }).catch(() => {});
  }
  try {
    const r = await fetch(AGENT + "/pair", { method: "POST", headers: { "Content-Type": "application/json", "X-Basalt-Ext": "pair" },
                                             body: JSON.stringify({ key: pending }) });
    if (r.ok && (await r.json()).paired) {
      KEY = pending;
      await chrome.storage.local.set({ key: KEY }).catch(() => {});
      await chrome.storage.local.remove("pending").catch(() => {});
    }
  } catch (_) {}
}

async function loop() {
  if (polling) return;
  polling = true;
  try {
    while (true) {
      chrome.runtime.getPlatformInfo(() => {});      // an extension call: keeps this worker from sleeping mid-poll
      await keyReady;
      if (!KEY) { await askToPair(); await new Promise(res => setTimeout(res, 5000)); continue; }
      let r;
      try { r = await fetch(`${AGENT}/poll?v=${VERSION}`, { headers: hdr() }); }
      catch (_) { await new Promise(res => setTimeout(res, 1000)); continue; }   // the agent is restarting, or off
      if (r.status === 403) { await askToPair(); await new Promise(res => setTimeout(res, 5000)); continue; }   // unpaired
      if (!r.ok) { await new Promise(res => setTimeout(res, 1000)); continue; }
      lastOk = Date.now();
      const { jobs = [] } = await r.json();
      jobs.forEach(answer);                           // at once: the agent may run several tabs, one per chat
    }
  } finally { polling = false; }
}

chrome.tabs.onRemoved.addListener(async id => { await ready; tabs.delete(id); kids.delete(id); save(); });
// "Cancel" on Chrome's bar takes the tab from the agent; any other letting go (the page crashed, a reload of this
// extension) leaves it the agent's, taken up again at its next step
chrome.debugger.onDetach.addListener(async (src, reason) => {
  await ready;
  if (src.tabId && reason === "canceled_by_user") { tabs.delete(src.tabId); save(); }
});
chrome.alarms.create("keep", { periodInMinutes: 0.5 });   // wakes the worker again if Chrome put it to sleep
chrome.alarms.onAlarm.addListener(loop);
chrome.runtime.onStartup.addListener(loop);
chrome.runtime.onInstalled.addListener(loop);
// installed or reloaded: Chrome adds wake.js only to pages loaded after that, so an agent page already open gets it now
// (and pairs at once, without a reload of that page)
chrome.runtime.onInstalled.addListener(async () => {
  try {
    const open = await chrome.tabs.query({ url: chrome.runtime.getManifest().content_scripts[0].matches });
    for (const t of open) chrome.scripting.executeScript({ target: { tabId: t.id }, files: ["wake.js"] }).catch(() => {});
  } catch (_) {}
});
chrome.runtime.onMessage.addListener((m, _, reply) => {
  if (m === "state") {                  // the popup: a worker just woken knows of no poll yet, so the agent is asked at once
    if (Date.now() - lastOk < 45000) { reply({ ok: true, tabs: tabs.size }); return; }
    if (!KEY) { keyReady.then(() => reply({ ok: false, paired: !!KEY, tabs: tabs.size })); return true; }
    const ctl = new AbortController(); setTimeout(() => ctl.abort(), 2500);
    keyReady.then(() => fetch(AGENT + "/ping", { headers: hdr(), signal: ctl.signal }))
      .then(r => { if (r.ok) lastOk = Date.now(); reply({ ok: r.ok, tabs: tabs.size }); }, () => reply({ ok: false, tabs: tabs.size }));
    loop();
    return true;                          // the answer comes later
  }
  if (m === "wake") { loop(); reply(true); }       // the agent's page is open (wake.js): check in now
  // the key, from this extension's own script on the agent's page (onMessage hears only this extension; a page can't send)
  if (m && typeof m.key === "string" && /^[\w-]{32,100}$/.test(m.key) && _.id === chrome.runtime.id && _.tab
      && /^(https:\/\/[^/]+\.ts\.net(:\d+)?|http:\/\/(127\.0\.0\.1|localhost)(:\d+)?)\/agent/.test(_.url || "")) {
    if (m.key !== KEY)                    // kept only if the agent takes it: another page at a look-alike address can't
      fetch(AGENT + "/ping", { headers: { "X-Basalt-Ext": m.key } })   // swap in a key that would cut this one off
        .then(r => { if (r.ok) { KEY = m.key; chrome.storage.local.set({ key: KEY }).catch(() => {}); loop(); } }, () => {});
    loop(); reply(true);
  }
});
loop();
