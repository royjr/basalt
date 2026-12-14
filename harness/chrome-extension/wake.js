// On the agent's page: wake this extension's worker, so it checks in with the agent at once rather than at its next
// half-minute alarm (Chrome puts the worker to sleep). Reads nothing on the page.
try { chrome.runtime.sendMessage("wake").catch(() => {}); } catch (_) {}
setInterval(() => { try { chrome.runtime.sendMessage("wake").catch(() => {}); } catch (_) {} }, 20000);
