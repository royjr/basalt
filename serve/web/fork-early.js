"use strict";
/* Runs in the head, before the page paints (FORK.md): the page's body stays invisible until it has something real to
   show, so a refresh shows no empty placeholders ("Decode -", "Prefill -") and, on /models and /agent, no Console
   before that view. fork.js lifts it at the first state from the server (or when Models has drawn), at most 1.5 s on. */
document.documentElement.classList.add("fork-boot");
if (/(^|\/)(models\/?|agent(\/.*)?)$/.test(location.pathname)) document.documentElement.classList.add("fork-on-view");
if (/(^|\/)agent(\/.*)?$/.test(location.pathname)) {      // the agent view's files, fetched with the page's own
  for (const [href, as] of [["agent/app.css", "style"], ["agent/qr.js", "script"], ["agent/genui.js", "script"], ["agent/rich.js", "script"], ["agent/demo.js", "script"], ["agent/app.js", "script"]]) {
    const l = document.createElement("link");
    l.rel = "preload"; l.as = as; l.href = href;
    document.head.append(l);
  }
}
setTimeout(() => document.documentElement.classList.remove("fork-boot"), 1500);

/* the page's own warnings and errors, kept from the first moment so the agent page can show them (its ⚠ button): what
   console.warn/error say, uncaught errors and unhandled promise failures. A browser extension's own errors run apart
   from the page and stay in DevTools only */
window.BTConsole = (() => {
  const list = [], subs = new Set(), MAX = 200;
  const text = a => a instanceof Error ? `${a.name}: ${a.message}` : typeof a === "string" ? a
    : (() => { try { return JSON.stringify(a); } catch (_) { return String(a); } })();
  const add = (level, msg, where) => {
    const last = list[list.length - 1];
    if (last && last.level === level && last.msg === msg && last.where === where) last.n++;     // the same again: counted
    else { list.push({ level, msg: String(msg).slice(0, 2000), where: where || "", t: Date.now(), n: 1 }); if (list.length > MAX) list.shift(); }
    subs.forEach(f => { try { f(); } catch (_) {} });
  };
  for (const level of ["warn", "error"]) {
    const orig = console[level].bind(console);
    console[level] = (...a) => { try { add(level, a.map(text).join(" ")); } catch (_) {} orig(...a); };
  }
  addEventListener("error", e => {
    if (e.target && e.target !== window && e.target.src) return add("error", `could not load ${e.target.src}`);   // a script or picture
    add("error", e.error ? text(e.error) : e.message, e.filename ? `${e.filename.split("/").pop()}:${e.lineno}` : "");
  }, true);
  addEventListener("unhandledrejection", e => add("error", `Uncaught (in promise) ${text(e.reason)}`));
  return { list, on: f => (subs.add(f), () => subs.delete(f)), clear: () => { list.length = 0; subs.forEach(f => f()); } };
})();

/* the theme (FORK.md): dark (Basalt's own), light, or the system's, saved per browser; set before the page paints */
window.BTForkTheme = (() => {
  const KEY = "basalt.theme", sys = matchMedia("(prefers-color-scheme: light)");
  const pick = () => { try { return localStorage.getItem(KEY) || "dark"; } catch (_) { return "dark"; } };
  const apply = () => {
    const p = pick(), light = p === "light" || (p === "system" && sys.matches);
    document.documentElement.dataset.theme = light ? "light" : "dark";
    let m = document.querySelector('meta[name="theme-color"]');
    if (!m) { m = document.createElement("meta"); m.name = "theme-color"; document.head.append(m); }
    m.content = light ? "#F9F9F8" : "#090B0D";
    window.dispatchEvent(new Event("bt-theme"));
  };
  apply();
  sys.addEventListener("change", apply);
  const NAMES = [["dark", "Dark"], ["light", "Light"], ["system", "Match the system"]];
  const check = '<svg class="ic" viewBox="0 0 16 16" aria-hidden="true"><path d="m3.5 8.5 3 3 6-7" fill="none" stroke="currentColor" stroke-width="1.6"/></svg>';
  // a menu that offers these picks (the agent page: its user menu, harness/web/app.js) handles them; menu() is kept for others
  const menu = () => '<div class="hr"></div><div class="lab"><span>Theme</span></div><div style="height:6px"></div>' + NAMES.map(([k, n]) =>
    `<button type="button" class="mi lng" role="menuitemradio" aria-checked="${k === pick()}" data-theme-pick="${k}"><span class="tx">${n}</span>${k === pick() ? check : ""}</button>`).join("");
  document.addEventListener("click", e => {
    const b = e.target.closest("[data-theme-pick]"); if (!b) return;
    try { localStorage.setItem(KEY, b.dataset.themePick); } catch (_) {}
    apply();
    for (const x of document.querySelectorAll("[data-theme-pick]")) {
      const on = x.dataset.themePick === b.dataset.themePick;
      x.setAttribute("aria-checked", on);
      x.querySelector(".ic")?.remove();
      if (on) x.insertAdjacentHTML("beforeend", check);
    }
  });
  return { menu, apply, pick };
})();
