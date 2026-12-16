/* Basalt+: storage for a page shown in the Files panel. The panel's frame has no origin of its own (sandboxed, so the page
   can't reach the agent's app or its key), and there localStorage throws: a page that keeps a theme, a score or a draft
   broke. This stands in for it before the page's own scripts run: what the page had saved comes in through the frame's
   name (set by the panel, read here once), and each change goes back to the panel by postMessage, which keeps it per chat
   and file. Where real storage works (it doesn't here) nothing is touched. Added to the page by harness/server.py (_view)
   and by the panel itself for a page given as text. */
(function () {
  try { window.localStorage.getItem("_"); return; } catch (_) {}
  var TAG = "__basalt_store=", data = {};
  try {
    if (String(window.name).indexOf(TAG) === 0) { data = JSON.parse(window.name.slice(TAG.length)) || {}; window.name = ""; }
  } catch (_) { data = {}; }
  function store(d, keep) {
    var own = function (k) { return Object.prototype.hasOwnProperty.call(d, k); };
    var api = {
      getItem: function (k) { k = String(k); return own(k) ? d[k] : null; },
      setItem: function (k, v) { d[String(k)] = String(v); keep(); },
      removeItem: function (k) { delete d[String(k)]; keep(); },
      clear: function () { for (var k in d) if (own(k)) delete d[k]; keep(); },
      key: function (i) { var ks = Object.keys(d); return i < ks.length ? ks[i] : null; },
      get length() { return Object.keys(d).length; }
    };
    return new Proxy(api, {             // localStorage.theme = "dark" and localStorage.theme work as they do for real
      get: function (t, p) { if (p in t) return typeof t[p] === "function" ? t[p].bind(t) : t[p]; return typeof p === "string" && own(p) ? d[p] : undefined; },
      set: function (t, p, v) { t.setItem(p, v); return true; },
      deleteProperty: function (t, p) { t.removeItem(p); return true; },
      has: function (t, p) { return p in t || own(p); },
      ownKeys: function () { return Object.keys(d); },
      getOwnPropertyDescriptor: function (t, p) { return own(p) ? { value: d[p], enumerable: true, configurable: true, writable: true } : undefined; }
    });
  }
  var send = function () { try { if (window.parent !== window) window.parent.postMessage({ basaltStore: data }, "*"); } catch (_) {} };
  try {
    Object.defineProperty(window, "localStorage", { value: store(data, send), configurable: true });
    Object.defineProperty(window, "sessionStorage", { value: store({}, function () {}), configurable: true });
  } catch (_) {}
})();

/* A link to another site opens in a tab of its own: in this frame most refuse to load (YouTube and the like send
   "don't frame me", so the frame showed ERR_BLOCKED_BY_RESPONSE). Links to the page's own files stay in the frame. */
document.addEventListener("click", function (e) {
  var a = e.target && e.target.closest ? e.target.closest("a[href]") : null;
  if (!a || e.defaultPrevented || (a.target && a.target !== "_self")) return;
  var u; try { u = new URL(a.href, location.href); } catch (_) { return; }
  if (!/^https?:$/.test(u.protocol) || u.origin === location.origin) return;
  a.target = "_blank"; a.rel = "noopener noreferrer";
}, true);

/* The page's errors and warnings, for the Files panel's console button: console.error/warn, uncaught errors, rejected
   promises and files that failed to load, each sent to the panel as it happens (the panel can't read the frame's
   console). A fresh start says so, so a reload starts the list again. Nothing changes for the page itself. */
(function () {
  if (window.parent === window) return;            // opened in a tab of its own: the browser's console is there
  var sent = 0;
  function text(a) {
    if (a instanceof Error) return a.stack || String(a);
    if (a && typeof a === "object") { try { return JSON.stringify(a); } catch (_) { return String(a); } }
    return String(a);
  }
  function post(level, args) {
    if (level !== "reset" && sent++ > 300) return;  // a page in a loop: the first 300 are enough
    var t = "";
    try { t = [].map.call(args || [], text).join(" ").slice(0, 3000); } catch (_) {}
    try { window.parent.postMessage({ basaltConsole: { level: level, text: t } }, "*"); } catch (_) {}
  }
  post("reset");
  ["error", "warn"].forEach(function (l) {
    var own = console[l];
    console[l] = function () { post(l, arguments); return own.apply(console, arguments); };
  });
  window.addEventListener("error", function (e) {
    var el = e.target;
    if (el && el !== window && (el.src || el.href)) post("error", ["Failed to load " + (el.src || el.href)]);
    else post("error", [(e.message || "Error") + (e.filename ? " (" + e.filename.split("/").pop() + ":" + e.lineno + ")" : "")]);
  }, true);
  window.addEventListener("unhandledrejection", function (e) {
    var r = e.reason;
    post("error", ["Unhandled promise rejection: " + (r && (r.stack || r.message) || text(r))]);
  });
})();
