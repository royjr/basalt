"use strict";
/* Fork additions to the Console (FORK.md):
   - the name Basalt+ in the tab's title;
   - Models and Agent, views of the shell beside Console and Requests: the server sends this page for /models and /agent
     too, and a click on the nav (or Back/Forward) switches in place, as between the other two, so the top bar, the chat
     drawer and their state stay. The shell knows two views; this file hides the one on screen and stops it while a fork
     view shows, and gives it back before the shell switches anywhere else;
   - a spinner in place of a model row's power button while that model loads (the button's label says so, in any language). */
(function () {
  const t = k => (typeof BTI18N !== "undefined" ? BTI18N.t(k) : "");
  /* the views this fork adds beside the shell's Console and Requests: each a <main> made the first time it shows, its
     code loaded then, and an object with mount(el), start(done), stop() (and route() for one with its own addresses) */
  const VIEWS = {
    models: { path: "models", test: p => /(^|\/)models\/?$/.test(p), title: "Basalt+ · Models", label: "Models",
              files: ["web/fork-models.js"], api: () => (typeof FMModels !== "undefined" ? FMModels : null) },
    agent: { path: "agent", test: p => /(^|\/)agent(\/.*)?$/.test(p), title: "Basalt+ · Agent", label: "Agent",
             files: ["agent/app.css", "agent/qr.js", "agent/genui.js", "agent/rich.js", "agent/demo.js", "agent/app.js"], api: () => (typeof BAgent !== "undefined" ? BAgent : null) },
  };
  const which = () => Object.keys(VIEWS).find(k => VIEWS[k].test(location.pathname)) || null;
  if (which()) document.documentElement.classList.add("fork-on-view");   // no flash of the Console before the switch
  let on = null;                                                          // the fork view showing, if any
  const made = {}, loads = {};
  let shellTitle = "";

  function mark() {
    if (/^Basalt(?!\+)/.test(document.title)) document.title = document.title.replace(/^Basalt/, "Basalt+");
    const nav = document.querySelector("#top .nav");
    if (nav) {
      for (const k of Object.keys(VIEWS)) {
        let a = nav.querySelector(`[data-fork-view="${k}"]`);
        if (!a) {
          nav.insertAdjacentHTML("beforeend", `<a href="${VIEWS[k].path}" data-fork-view="${k}">${VIEWS[k].label}</a>`);
          a = nav.querySelector(`[data-fork-view="${k}"]`);
        }
        // the bar's own links keep their attributes (it redraws only what it changed); while a fork view shows, a class
        // on the page dims the one it marks
        if (on === k && a.getAttribute("aria-current") !== "page") a.setAttribute("aria-current", "page");
        else if (on !== k && a.hasAttribute("aria-current")) a.removeAttribute("aria-current");
      }
    }
    const top = document.getElementById("top");
    if (top) document.documentElement.style.setProperty("--ag-top", top.offsetHeight + "px");
    // the chat's message box gets a name (Chrome flags a form field without one); kept out of upstream's chat.js
    document.querySelectorAll(".cin textarea:not([name])").forEach(el => { el.name = "message"; });
    const busy = new Set([t("ui.loading"), t("ui.loadingEllipsis"), t("ui.wakingUp")].filter(Boolean));
    document.querySelectorAll('#top .ib[data-act="rload"], #top .ib[data-act="rwake"]').forEach(b => {
      const on = busy.has(b.getAttribute("title"));
      if (b.classList.contains("fork-busy") !== on) b.classList.toggle("fork-busy", on);
    });
  }
  // the page changes hundreds of times a second while a reply streams: marked at most once a frame
  let markQ = 0;
  new MutationObserver(() => { if (!markQ) markQ = requestAnimationFrame(() => { markQ = 0; mark(); }); })
    .observe(document.documentElement, { childList: true, subtree: true });
  mark();

  const shellParts = name => [document.getElementById("view-" + name), document.getElementById("foot-" + name)].filter(Boolean);
  function load(k) {          // a view's code, the first time it shows
    return loads[k] || (loads[k] = Promise.all(VIEWS[k].files.map(f => new Promise((ok, fail) => {
      const el = f.endsWith(".css") ? Object.assign(document.createElement("link"), { rel: "stylesheet", href: f })
                                    : Object.assign(document.createElement("script"), { src: f, async: false });
      el.onload = ok; el.onerror = fail;
      document.head.append(el);
    }))));
  }
  async function enter(k, push, href) {
    if (push) history.pushState(null, "", href || VIEWS[k].path);
    if (on === k) { VIEWS[k].api()?.route?.(); return; }
    if (on) hide(on);
    else {
      shellTitle = document.title;
      const cur = BTShell.current();
      if (cur && BTViews[cur]) BTViews[cur].stop();
      for (const n of ["console", "requests"]) shellParts(n).forEach(el => { el.hidden = true; });
    }
    on = k;
    hexes(k === "agent");
    document.documentElement.classList.add("fork-in-view");
    mark();
    if (!made[k]) {
      const v = made[k] = document.createElement("main");
      v.id = "view-" + k; v.className = "fork-view"; v.tabIndex = -1; v.setAttribute("aria-label", VIEWS[k].label);
      v.hidden = true;
      document.getElementById("top").after(v);
      await load(k);
      VIEWS[k].api().mount(v);
    }
    if (on !== k) return;      // switched again while it loaded
    made[k].hidden = false;
    document.documentElement.classList.remove("fork-on-view");
    document.title = VIEWS[k].title;
    VIEWS[k].api().start(shown);
    made[k].focus({ preventScroll: true });
  }
  function hide(k) {
    VIEWS[k].api()?.stop();
    if (made[k]) made[k].hidden = true;
  }
  const hexes = show => { if (typeof BTEngine !== "undefined") (show ? BTEngine.start : BTEngine.stop)(); };   // the top bar's hexes: the Agent page's alone
  function leave() {             // give the shell back the view it had, before it switches
    if (!on) return;
    hide(on);
    on = null;
    hexes(false);
    document.documentElement.classList.remove("fork-in-view");
    if (shellTitle) document.title = shellTitle;
    const cur = BTShell.current();
    shellParts(cur).forEach(el => { el.hidden = false; });
    if (BTViews[cur]) BTViews[cur].start();
    mark();
  }
  // the body shows once there is something real in it: the first state from the server, or a fork view drawn
  const shown = () => document.documentElement.classList.remove("fork-boot");
  function ready() {
    if (typeof BTShell === "undefined") { shown(); return; }      // a page without the shell
    const first = setInterval(() => {
      if (typeof BTBar !== "undefined" && BTBar.snapshot() && !on && !which()) { clearInterval(first); requestAnimationFrame(shown); }
    }, 30);
    setTimeout(() => clearInterval(first), 1600);
    // capturing listeners run before the shell's own, so it always finds its view where it left it
    document.addEventListener("click", e => {
      if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      const a = e.target.closest && e.target.closest("#top a[href]");
      if (!a) return;
      if (a.dataset.forkView) { e.preventDefault(); e.stopPropagation(); enter(a.dataset.forkView, true); }
      else if (on && a.dataset.view) {
        leave();
        if (a.dataset.view === BTShell.current()) { e.preventDefault(); e.stopPropagation(); history.pushState(null, "", a.href); }
      }
    }, true);
    window.addEventListener("popstate", () => { const k = which(); if (k) enter(k, false); else leave(); }, true);
    const k = which();
    if (k) enter(k, false);
  }
  // after every deferred script (the shell among them) has run: fork.js runs before shell.js
  if (document.readyState === "complete") ready(); else document.addEventListener("DOMContentLoaded", ready);
})();
// the engine at a glance in the top bar, on every page (fork-engine.js)
document.head.append(Object.assign(document.createElement("script"), { src: "web/fork-engine.js", defer: true }));

// Pricing and totals: an "All models" line under the model's own figure. Upstream keeps totals per model, so the dialog
// counts only the model in use; this adds every model's file up (GET api/fork/totals, serve/fork/totals_all.py) and
// prices it at the rates typed in the dialog, with the dialog's own formula, as they are typed.
(function () {
  let all = null;
  const n = id => { const el = document.getElementById(id), v = el ? el.value.trim() : ""; return v === "" ? null : Math.max(0, parseFloat(v) || 0); };
  const shortN = v => v >= 1e9 ? `${(v / 1e9).toFixed(2)}B` : v >= 1e6 ? `${(v / 1e6).toFixed(1)}M` : v >= 1e3 ? `${(v / 1e3).toFixed(1)}K` : String(v);
  const money = v => v >= 100 ? `$${Math.round(v).toLocaleString()}` : `$${v.toFixed(2)}`;
  function draw(d) {
    const box = d.querySelector("#fork-all");
    if (!box || !all) return;
    if (!all.models || all.models.length < 2) { box.hidden = true; return; }
    const inp = n("p-in") ?? 0, out = n("p-out") ?? 0, cw = n("p-cw") ?? inp, ch = n("p-ch") ?? inp;
    const given = all.prompt || 0, held = Math.min(all.reused || 0, given);
    const cost = ((given - held) * cw + held * ch + (all.written || 0) * out) / 1e6;
    const since = all.since ? new Date(all.since * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "";
    box.hidden = false;
    box.innerHTML = `<span class="fa-l">All models</span><b class="fa-c"></b><span class="fa-m"></span>`;
    box.querySelector(".fa-c").textContent = money(cost);
    box.querySelector(".fa-m").textContent = `${shortN(all.requests || 0)} requests · ${shortN(given)} in · ${shortN(all.written || 0)} out`
      + (since ? ` · since ${since}` : "");
    box.title = `${all.models.length} models, each counted in its own totals file, priced at the rates above:\n`
      + all.models.map(m => `${m.model}: ${shortN(m.requests)} requests, ${shortN(m.prompt)} in, ${shortN(m.written)} out`).join("\n")
      + (all.skipped && all.skipped.length ? `\nLeft out (an earlier copy of a model's own file): ${all.skipped.join(", ")}` : "");
  }
  async function load(d) {
    try {
      const key = typeof apiKey === "function" ? apiKey() : "";
      const r = await fetch("api/fork/totals", { headers: key ? { Authorization: `Bearer ${key}` } : {} });
      if (r.ok) { all = await r.json(); draw(d); }
    } catch (_) { /* the dialog stands as upstream has it */ }
  }
  function attach(d) {
    if (d._forkAll) return;
    d._forkAll = true;
    const box = Object.assign(document.createElement("div"), { id: "fork-all", className: "fork-all", hidden: true });
    (d.querySelector(".price-since") || d.querySelector(".price-sum"))?.after(box);
    d.addEventListener("input", () => draw(d));
    new MutationObserver(() => { if (d.open) load(d); }).observe(d, { attributes: true, attributeFilter: ["open"] });
    if (d.open) load(d);
  }
  new MutationObserver(() => { const d = document.getElementById("pricing-dlg"); if (d) attach(d); })
    .observe(document.body, { childList: true });
})();
