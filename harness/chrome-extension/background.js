// Basalt Agent: the Browser tool's line into this Chrome (harness/browser.py, class Ext).
// It long-polls the agent on this computer for work, runs each job in a tab of the agent's own through
// chrome.debugger (Chrome shows a bar on that tab while it does), and posts the answer back. The agent is
// reached only at 127.0.0.1, and it answers only this extension's requests (harness/server.py, _ext).
const AGENT = "http://127.0.0.1:8081/api/ext";
const VERSION = chrome.runtime.getManifest().version;
const tabs = new Set();                 // the tabs this extension opened for the agent
const kids = new Map();                 // a tab its pages opened (a link to a new tab, a popup) -> the agent's tab it came from
let polling = false, lastOk = 0;

// Chrome puts this worker to sleep between jobs and starts it afresh: what it opened is kept in session storage, so a
// tab opened before the nap is still the agent's (to use and to close), and its children with it
const ready = chrome.storage.session.get("basalt").then(({ basalt }) => {
  for (const id of basalt?.tabs || []) tabs.add(id);
  for (const [k, v] of basalt?.kids || []) kids.set(k, v);
}).catch(() => {});
const save = () => chrome.storage.session.set({ basalt: { tabs: [...tabs], kids: [...kids] } }).catch(() => {});

// every tab of the agent's sits in one group named Basalt: the one there is (found by its name, so a restarted worker
// finds it), else a new one (Chrome removes a group when its last tab closes)
async function group(tabId) {
  for (let i = 0; i < 2; i++) {
    try {
      const t = await chrome.tabs.get(tabId);
      const [g] = await chrome.tabGroups.query({ title: "Basalt", windowId: t.windowId });
      if (g) { await chrome.tabs.group({ groupId: g.id, tabIds: [tabId] }); return; }
      const id = await chrome.tabs.group({ tabIds: [tabId] });
      await chrome.tabGroups.update(id, { title: "Basalt", color: "orange", collapsed: true });
      return;
    } catch (_) {}                     // the group went as it was used: once more
  }
}
const owner = id => tabs.has(id) ? id : kids.get(id);     // the agent's tab behind a tab, if any

async function job(j) {
  await ready;
  const a = j.args || {};
  if (j.cmd === "open") {
    const t = await chrome.tabs.create({ url: "about:blank", active: false });
    tabs.add(t.id); save();
    await group(t.id);
    await chrome.debugger.attach({ tabId: t.id }, "1.3");
    return { tab: t.id };
  }
  if (!tabs.has(a.tab)) throw new Error("that tab is gone (closed in Chrome?)");
  if (j.cmd === "cdp") return await chrome.debugger.sendCommand({ tabId: a.tab }, a.method, a.params || {});
  if (j.cmd === "close") {               // the agent's tab, and every tab its pages opened
    const all = [a.tab, ...[...kids].filter(([, p]) => p === a.tab).map(([k]) => k)];
    tabs.delete(a.tab); all.forEach(id => kids.delete(id)); save();
    try { await chrome.debugger.detach({ tabId: a.tab }); } catch (_) {}
    try { await chrome.tabs.remove(all); } catch (_) { for (const id of all) try { await chrome.tabs.remove(id); } catch (_) {} }
    return {};
  }
  throw new Error("unknown job " + j.cmd);
}

// a page in one of the agent's tabs opened another (target=_blank, window.open): it goes in the group too, and closes
// with the tab it came from. Chrome names the tab it came from here (a tab's openerTabId names the window's active tab
// instead when the agent's tab is in the background, as it always is)
chrome.webNavigation.onCreatedNavigationTarget.addListener(async d => {
  await ready;
  const from = owner(d.sourceTabId);
  if (from == null) return;
  kids.set(d.tabId, from); save();
  await group(d.tabId);
});

async function answer(j) {
  let body;
  try { body = { id: j.id, result: (await job(j)) || {} }; }
  catch (e) { body = { id: j.id, error: String(e && e.message || e) }; }
  try {
    await fetch(AGENT + "/result", { method: "POST", headers: { "Content-Type": "application/json", "X-Basalt-Ext": "1" }, body: JSON.stringify(body) });
  } catch (_) {}
}

async function loop() {
  if (polling) return;
  polling = true;
  try {
    while (true) {
      chrome.runtime.getPlatformInfo(() => {});      // an extension call: keeps this worker from sleeping mid-poll
      let r;
      try { r = await fetch(`${AGENT}/poll?v=${VERSION}`, { headers: { "X-Basalt-Ext": "1" } }); }
      catch (_) { await new Promise(res => setTimeout(res, 5000)); continue; }   // the agent is restarting, or off
      if (!r.ok) { await new Promise(res => setTimeout(res, 5000)); continue; }
      lastOk = Date.now();
      const { jobs = [] } = await r.json();
      jobs.forEach(answer);                           // at once: the agent may run several tabs, one per chat
    }
  } finally { polling = false; }
}

chrome.tabs.onRemoved.addListener(async id => { await ready; tabs.delete(id); kids.delete(id); save(); });
chrome.debugger.onDetach.addListener(async src => { await ready; if (src.tabId) { tabs.delete(src.tabId); save(); } });   // "Cancel" on Chrome's bar
chrome.alarms.create("keep", { periodInMinutes: 0.5 });   // wakes the worker again if Chrome put it to sleep
chrome.alarms.onAlarm.addListener(loop);
chrome.runtime.onStartup.addListener(loop);
chrome.runtime.onInstalled.addListener(loop);
chrome.runtime.onMessage.addListener((m, _, reply) => { if (m === "state") reply({ ok: Date.now() - lastOk < 45000, tabs: tabs.size }); });
loop();
