"use strict";
/* Runs in the head, before the page paints (FORK.md): the page's body stays invisible until it has something real to
   show, so a refresh shows no empty placeholders ("Decode -", "Prefill -") and, on /models and /agent, no Console
   before that view. fork.js lifts it at the first state from the server (or when Models has drawn), at most 1.5 s on. */
document.documentElement.classList.add("fork-boot");
if (/(^|\/)(models\/?|agent(\/.*)?)$/.test(location.pathname)) document.documentElement.classList.add("fork-on-view");
if (/(^|\/)agent(\/.*)?$/.test(location.pathname)) {      // the agent view's files, fetched with the page's own
  for (const [href, as] of [["agent/app.css", "style"], ["agent/qr.js", "script"], ["agent/app.js", "script"]]) {
    const l = document.createElement("link");
    l.rel = "preload"; l.as = as; l.href = href;
    document.head.append(l);
  }
}
setTimeout(() => document.documentElement.classList.remove("fork-boot"), 1500);
