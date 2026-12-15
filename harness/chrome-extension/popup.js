chrome.runtime.sendMessage("state", s => {
  const el = document.getElementById("st"), on = !!(s && s.ok);
  el.className = "st" + (on ? " on" : "");
  el.textContent = on ? "Connected" : s && s.paired === false ? "Not paired: open the agent's page once" : "Not connected";
});
