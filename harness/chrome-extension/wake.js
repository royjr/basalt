// On the agent's page: pair this extension with the agent (the key it sends on every call, which only this page's own
// origin can read), and wake its worker, so it checks in at once rather than at its next half-minute alarm (Chrome puts
// the worker to sleep). Reads nothing on the page.
(() => {                      // its own scope: injected again into an open page, nothing clashes
const send = m => { try { chrome.runtime.sendMessage(m).catch(() => {}); } catch (_) {} };
fetch(location.origin + "/agent/api/extkey", { credentials: "same-origin", cache: "no-store" })
  .then(r => r.ok ? r.json() : null).then(j => j && typeof j.key === "string" && send({ key: j.key })).catch(() => {});
send("wake");
setInterval(() => send("wake"), 20000);
})();
