/* The agent page's service worker. Phones show the agent's notifications from a worker (not a page); it brings the chat
   back when one is tapped, answers a prompt from a notification's button, keeps the home-screen icon's badge, and keeps
   the page itself so the app opens without a connection (the page shows its chats as they last were). */
const SHELL = "agent-shell-v2";
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil((async () => {
  for (const k of await caches.keys()) if (k.startsWith("agent-shell-") && k !== SHELL) await caches.delete(k);
  await self.clients.claim();
})()));

async function openChat(url) {
  const all = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
  for (const c of all) if (c.url.startsWith(self.location.origin + "/agent")) { await c.focus(); if (c.url !== url) c.navigate(url); return; }
  await self.clients.openWindow(url);
}

/* a button on a prompt's notification (Android, desktop; iOS shows none): the answer the page's own button sends, with
   the API key the page left here when the server has one. A prompt already answered, or no connection: the chat opens */
async function answer(d, action) {
  const b = (d.act.buttons || []).find(x => x.action === action);
  if (!b || !/^[\w-]{1,80}$/.test(String(d.act.session || "")) || !/^[\w-]{1,80}$/.test(String(d.act.ask || ""))) return false;   // a chat id and an ask id, nothing else
  const headers = { "Content-Type": "application/json" };
  try {
    const k = await (await caches.open("agent-key")).match("/agent/__key");
    if (k) headers.Authorization = `Bearer ${await k.text()}`;
  } catch (_) {}
  try {
    const r = await fetch(`/agent/api/sessions/${encodeURIComponent(d.act.session)}/answer`, {
      method: "POST", headers, body: JSON.stringify({ ask_id: d.act.ask, answer: b.answer }) });
    if (!r.ok) return false;
    const j = await r.json().catch(() => ({}));
    return j.ok !== false;
  } catch (_) { return false; }
}

self.addEventListener("notificationclick", e => {
  e.notification.close();
  const d = e.notification.data || {};
  let url = self.location.origin + "/agent";    // this site's pages only (a link elsewhere, or a broken one, opens the agent)
  try { const u0 = new URL(d.url || "/agent", self.location.origin); if (u0.origin === self.location.origin) url = u0.href; } catch (_) {}
  e.waitUntil((async () => {
    if (e.action && d.act && await answer(d, e.action)) return;
    await openChat(url);
  })());
});

/* a push from the agent (harness/push.py): a chat finished, waits for an answer, or a routine ran. Always shown: the agent
   already skips a chat on screen, and iOS stops delivering to a site whose pushes show nothing (it also reports a home-screen
   app in the background as visible, so a check here hid real notifications). */
self.addEventListener("push", e => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch (_) { d = { title: "Basalt+ Agent", body: e.data ? e.data.text() : "" }; }
  let url = self.location.origin + "/agent";    // this site's pages only (a link elsewhere, or a broken one, opens the agent)
  try { const u0 = new URL(d.url || "/agent", self.location.origin); if (u0.origin === self.location.origin) url = u0.href; } catch (_) {}
  e.waitUntil((async () => {
    if (typeof d.badge === "number" && "setAppBadge" in self.navigator)
      await (d.badge ? self.navigator.setAppBadge(d.badge) : self.navigator.clearAppBadge()).catch(() => {});
    const actions = d.act ? (d.act.buttons || []).map(b => ({ action: b.action, title: b.title })) : [];
    await self.registration.showNotification(d.title || "Basalt+ Agent", {
      body: d.body || "", tag: d.tag || undefined, renotify: !!d.tag, icon: "/agent/icon.png", badge: "/agent/icon.png",
      actions, data: { url, act: d.act || null } });
  })());
});

/* the offline shell: the page and its files from the network, kept as they come; from the copy when the network fails or
   is slow to answer (a phone off the tailnet often waits rather than fails, and a phone just woken can take seconds to
   bring its connection back): with a copy, the network gets well under a second, and what it brings later still
   replaces the copy for next time. The agent's data (its streams and API) and
   the Console's are never kept: the page keeps its own copy of the chats */
const FILE = /\.(js|css|svg|png|woff2?|ttf|webmanifest|json)$/;
self.addEventListener("fetch", e => {
  const r = e.request, u = new URL(r.url);
  if (r.method !== "GET" || u.origin !== self.location.origin) return;
  const page = r.mode === "navigate" && (u.pathname === "/agent" || u.pathname.startsWith("/agent/")) && !u.pathname.startsWith("/agent/api/");
  const file = !page && !u.pathname.includes("/api/") && !u.pathname.startsWith("/v1/") && FILE.test(u.pathname);
  if (!page && !file) return;
  const keyed = page ? "/agent" : r;                       // every chat's address is the same page
  e.respondWith((async () => {
    const cache = await caches.open(SHELL);
    const net = fetch(r).then(res => {
      if (res.ok && res.type === "basic") cache.put(keyed, res.clone()).catch(() => {});
      return res;
    });
    net.catch(() => {});                                   // answered from the copy: a late failure is no error
    e.waitUntil(net.catch(() => {}));                      // the copy is refreshed even when the copy answered
    const kept0 = await cache.match(keyed);
    const slow = new Promise(ok => setTimeout(ok, kept0 ? (page ? 900 : 600) : 15000));
    try {
      const res = await Promise.race([net, slow.then(() => null)]);
      if (res) return res;
      return kept0 || await net;
    } catch (_) {
      const kept = await cache.match(keyed);
      if (kept) return kept;
      throw _;
    }
  })());
});
