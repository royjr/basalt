/* The agent page's service worker: only so phones can show its notifications (they allow them from a worker, not a
   page) and bring the chat back when one is tapped. It caches nothing and handles no requests. */
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));
self.addEventListener("notificationclick", e => {
  e.notification.close();
  const url = new URL(e.notification.data && e.notification.data.url || "/agent", self.location.origin).href;
  e.waitUntil((async () => {
    const all = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const c of all) if (c.url.startsWith(self.location.origin + "/agent")) { await c.focus(); if (c.url !== url) c.navigate(url); return; }
    await self.clients.openWindow(url);
  })());
});
/* a push from the agent (harness/push.py): a chat finished, waits for an answer, or a routine ran. Shown unless that chat
   is on screen in a window you are looking at (the agent skips those too; this covers the seconds between). */
self.addEventListener("push", e => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch (_) { d = { title: "Basalt+ Agent", body: e.data ? e.data.text() : "" }; }
  const url = new URL(d.url || "/agent", self.location.origin).href;
  e.waitUntil((async () => {
    const all = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    if (all.some(c => c.visibilityState === "visible" && c.focused && c.url === url)) return;
    await self.registration.showNotification(d.title || "Basalt+ Agent", {
      body: d.body || "", tag: d.tag || undefined, renotify: !!d.tag, icon: "/agent/icon.png", badge: "/agent/icon.png", data: { url } });
  })());
});
