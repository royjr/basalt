// Basalt Agent: the Browser tool's line into this Chrome (harness/browser.py, class Ext).
// It long-polls the agent on this computer for work, runs each job in a tab of the agent's own through
// chrome.debugger (Chrome shows a bar on that tab while it does), and posts the answer back. The agent is
// reached only at 127.0.0.1, and it answers only this extension's requests (harness/server.py, _ext).
const AGENT = "http://127.0.0.1:8081/api/ext";
const VERSION = chrome.runtime.getManifest().version;
const tabs = new Set();                 // the tabs this extension opened for the agent
let polling = false, groupId = null, lastOk = 0;

async function job(j) {
  const a = j.args || {};
  if (j.cmd === "open") {
    const t = await chrome.tabs.create({ url: "about:blank", active: false });
    tabs.add(t.id);
    try {                                // the agent's tabs sit together, in a group named Basalt
      if (groupId !== null) await chrome.tabs.group({ groupId, tabIds: [t.id] });
      else {
        groupId = await chrome.tabs.group({ tabIds: [t.id] });
        await chrome.tabGroups.update(groupId, { title: "Basalt", color: "orange", collapsed: true });
      }
    } catch (_) { groupId = null; }
    await chrome.debugger.attach({ tabId: t.id }, "1.3");
    return { tab: t.id };
  }
  if (!tabs.has(a.tab)) throw new Error("that tab is gone (closed in Chrome?)");
  if (j.cmd === "cdp") return await chrome.debugger.sendCommand({ tabId: a.tab }, a.method, a.params || {});
  if (j.cmd === "close") {
    tabs.delete(a.tab);
    try { await chrome.debugger.detach({ tabId: a.tab }); } catch (_) {}
    try { await chrome.tabs.remove(a.tab); } catch (_) {}
    return {};
  }
  throw new Error("unknown job " + j.cmd);
}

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

chrome.tabs.onRemoved.addListener(id => tabs.delete(id));
chrome.debugger.onDetach.addListener(src => { if (src.tabId) tabs.delete(src.tabId); });   // "Cancel" on Chrome's bar
chrome.alarms.create("keep", { periodInMinutes: 0.5 });   // wakes the worker again if Chrome put it to sleep
chrome.alarms.onAlarm.addListener(loop);
chrome.runtime.onStartup.addListener(loop);
chrome.runtime.onInstalled.addListener(loop);
chrome.runtime.onMessage.addListener((m, _, reply) => { if (m === "state") reply({ ok: Date.now() - lastOk < 45000, tabs: tabs.size }); });
loop();
