"use strict";
/* Fork additions to the Console (FORK.md): the name Basalt+ in the tab's title, a Models link in the top bar's nav, put back each time the bar redraws; and a
   spinner in place of a model row's power button while that model loads (the button's label says so, in any language). */
(function () {
  const t = k => (typeof BTI18N !== "undefined" ? BTI18N.t(k) : "");
  const mark = () => {
    if (/^Basalt(?!\+)/.test(document.title)) document.title = document.title.replace(/^Basalt/, "Basalt+");
    const nav = document.querySelector("#top .nav");
    if (nav && !nav.querySelector("[data-fork-models]")) {
      nav.insertAdjacentHTML("beforeend", `<a href="models" data-fork-models>Models</a>`);
      if (/\/models\/?$/.test(location.pathname)) {         // on the Models page the bar marks no view of its own
        nav.querySelectorAll("[aria-current]").forEach(a => a.removeAttribute("aria-current"));
        nav.querySelector("[data-fork-models]").setAttribute("aria-current", "page");
      }
    }
    const loading = new Set([t("ui.loading"), t("ui.loadingEllipsis"), t("ui.wakingUp")].filter(Boolean));
    document.querySelectorAll('#top .ib[data-act="rload"], #top .ib[data-act="rwake"]').forEach(b => {
      const on = loading.has(b.getAttribute("title"));
      if (b.classList.contains("fork-busy") !== on) b.classList.toggle("fork-busy", on);
    });
  };
  new MutationObserver(mark).observe(document.documentElement, { childList: true, subtree: true });
  mark();
})();
