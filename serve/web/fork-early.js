"use strict";
/* Runs in the head, before the page paints (FORK.md): the page's body stays invisible until it has something real to
   show, so a refresh shows no empty placeholders ("Decode -", "Prefill -") and, on /models, no Console before the
   Models view. fork.js lifts it at the first state from the server (or when Models has drawn), at most 1.5 s on. */
document.documentElement.classList.add("fork-boot");
if (/(^|\/)models\/?$/.test(location.pathname)) document.documentElement.classList.add("fork-on-models");
setTimeout(() => document.documentElement.classList.remove("fork-boot"), 1500);
