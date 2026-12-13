chrome.runtime.sendMessage("state", s => {
  const el = document.getElementById("st");
  el.className = "st" + (s && s.ok ? " on" : "");
  el.textContent = s && s.ok ? `Connected${s.tabs ? ` · ${s.tabs} tab${s.tabs > 1 ? "s" : ""} open` : ""}` : "Not connected: is the agent running?";
});
