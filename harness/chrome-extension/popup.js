chrome.runtime.sendMessage("state", s => {
  const el = document.getElementById("st"), on = !!(s && s.ok);
  el.className = "st" + (on ? " on" : "");
  el.textContent = on ? "Connected" : "Not connected";
});
