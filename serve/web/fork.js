"use strict";
/* Fork additions to the Console (FORK.md):
   - the name Basalt+ in the tab's title;
   - Models, a third view of the shell beside Console and Requests: the server sends this page for /models too, and a click
     on the nav (or Back/Forward) switches in place, as between the other two, so the top bar, the chat drawer and their
     state stay. The shell knows two views; this file hides the one on screen and stops it while Models shows, and gives
     it back before the shell switches anywhere else;
   - a spinner in place of a model row's power button while that model loads (the button's label says so, in any language). */
(function () {
  const t = k => (typeof BTI18N !== "undefined" ? BTI18N.t(k) : "");
  const isModels = () => /(^|\/)models\/?$/.test(location.pathname);
  if (isModels()) document.documentElement.classList.add("fork-on-models");   // no flash of the Console before the switch
  let inModels = false, view = null, loading = null;

  function mark() {
    if (/^Basalt(?!\+)/.test(document.title)) document.title = document.title.replace(/^Basalt/, "Basalt+");
    const nav = document.querySelector("#top .nav");
    if (nav) {
      let a = nav.querySelector("[data-fork-models]");
      if (!a) {
        nav.insertAdjacentHTML("beforeend", `<a href="models" data-fork-models>Models</a>`);
        a = nav.querySelector("[data-fork-models]");
      }
      if (!nav.querySelector("[data-fork-agent]")) nav.insertAdjacentHTML("beforeend", `<a href="agent/" data-fork-agent>Agent</a>`);
      // the bar's own links keep their attributes (it redraws only what it changed); while Models shows, a class on the
      // page dims the one it marks
      if (inModels && a.getAttribute("aria-current") !== "page") a.setAttribute("aria-current", "page");
      else if (!inModels && a.hasAttribute("aria-current")) a.removeAttribute("aria-current");
    }
    const busy = new Set([t("ui.loading"), t("ui.loadingEllipsis"), t("ui.wakingUp")].filter(Boolean));
    document.querySelectorAll('#top .ib[data-act="rload"], #top .ib[data-act="rwake"]').forEach(b => {
      const on = busy.has(b.getAttribute("title"));
      if (b.classList.contains("fork-busy") !== on) b.classList.toggle("fork-busy", on);
    });
  }
  new MutationObserver(mark).observe(document.documentElement, { childList: true, subtree: true });
  mark();

  // ---- the Models view ----
  const shellParts = name => [document.getElementById("view-" + name), document.getElementById("foot-" + name)].filter(Boolean);
  function script() {        // fork-models.js, loaded the first time Models shows
    if (typeof FMModels !== "undefined") return Promise.resolve();
    return loading || (loading = new Promise((ok, fail) => {
      const s = document.createElement("script");
      s.src = "web/fork-models.js"; s.onload = ok; s.onerror = fail;
      document.head.append(s);
    }));
  }
  async function enter(push) {
    if (push) history.pushState(null, "", "models");
    if (inModels) return;
    inModels = true;
    const cur = BTShell.current();
    if (cur && BTViews[cur]) BTViews[cur].stop();
    for (const n of ["console", "requests"]) shellParts(n).forEach(el => { el.hidden = true; });
    if (!view) {
      view = document.createElement("main");
      view.id = "view-models"; view.className = "fork-view"; view.tabIndex = -1; view.setAttribute("aria-label", "Models");
      document.getElementById("top").after(view);
      await script();
      FMModels.mount(view);
    }
    view.hidden = false;
    document.documentElement.classList.remove("fork-on-models");
    document.documentElement.classList.add("fork-in-models");
    document.title = "Basalt+ · Models";
    mark();
    FMModels.start(shown);
    view.focus({ preventScroll: true });
  }
  function leave() {             // give the shell back the view it had, before it switches
    if (!inModels) return;
    inModels = false;
    if (typeof FMModels !== "undefined") FMModels.stop();
    view.hidden = true;
    document.documentElement.classList.remove("fork-in-models");
    const cur = BTShell.current();
    shellParts(cur).forEach(el => { el.hidden = false; });
    if (BTViews[cur]) BTViews[cur].start();
    mark();
  }
  // the body shows once there is something real in it: the first state from the server, or Models drawn
  const shown = () => document.documentElement.classList.remove("fork-boot");
  function ready() {
    if (typeof BTShell === "undefined") { shown(); return; }      // a page without the shell
    const first = setInterval(() => {
      if (typeof BTBar !== "undefined" && BTBar.snapshot() && !inModels && !isModels()) { clearInterval(first); requestAnimationFrame(shown); }
    }, 30);
    setTimeout(() => clearInterval(first), 1600);
    // capturing listeners run before the shell's own, so it always finds its view where it left it
    document.addEventListener("click", e => {
      if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      const a = e.target.closest && e.target.closest("#top a[href]");
      if (!a) return;
      if (a.hasAttribute("data-fork-models")) { e.preventDefault(); e.stopPropagation(); enter(true); }
      else if (inModels && a.dataset.view) {
        leave();
        if (a.dataset.view === BTShell.current()) { e.preventDefault(); e.stopPropagation(); history.pushState(null, "", a.href); }
      }
    }, true);
    window.addEventListener("popstate", () => { if (isModels()) enter(false); else leave(); }, true);
    if (isModels()) enter(false);
  }
  // after every deferred script (the shell among them) has run: fork.js runs before shell.js
  if (document.readyState === "complete") ready(); else document.addEventListener("DOMContentLoaded", ready);
})();
