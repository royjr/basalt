"use strict";
/* Runs in the head, before the page paints (FORK.md): on /models the Console view stays hidden until fork.js shows the
   Models view, so a refresh does not flash the Console first. */
if (/(^|\/)models\/?$/.test(location.pathname)) document.documentElement.classList.add("fork-on-models");
