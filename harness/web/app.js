"use strict";
/* Basalt+ Agent, the web app. One page: the sessions on the left, the conversation on the right.

   A session is followed over one server-sent event stream (/api/sessions/ID/stream?after=N): the log after event N,
   then a snapshot of what is under way (the reply being written, the output of running commands), then everything as
   it happens. The page keeps the number of the last event it has, so a reload, a phone that slept or a dropped
   connection picks up exactly where it was: nothing is lost and nothing shows twice. */
const OTHER_OPT = /^\s*(something else|other|others|other \(.*\)|none of (?:the|these)(?: above)?|custom|my own|write my own|something different|else)\s*[.!…]*\s*$/i;
const BAgent = (function () {
  const TEMPLATE = `
<div class="app">
  <aside class="side" id="ag-side">
    <div class="side-grip" id="ag-side-grip" role="separator" aria-orientation="vertical" aria-label="Resize the sidebar" title="Drag to resize · double-click to reset" tabindex="0"></div>
    <div class="side-nav">
      <button class="nav-row new" id="ag-new" title="New session (a folder, or a sandbox)"><svg viewBox="0 0 20 20"><path d="M10 4.5v11M4.5 10h11"/></svg>New chat</button>
      <label class="nav-row side-find"><svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="9" cy="9" r="5"/><path d="m13 13 3.5 3.5"/></svg><input id="ag-filter" type="search" placeholder="Search" aria-label="Find a session (Ctrl K)" title="Ctrl K"></label>
      <button class="nav-row" id="ag-arts" title="Everything the agent made, in every chat"><svg viewBox="0 0 20 20"><rect x="3" y="3" width="6" height="6" rx="1.5"/><rect x="11" y="3" width="6" height="6" rx="1.5"/><rect x="3" y="11" width="6" height="6" rx="1.5"/><rect x="11" y="11" width="6" height="6" rx="1.5"/></svg>Artifacts</button><button class="nav-row" id="ag-dreams" title="What it made while you were away"><span class="dd-ico"><svg viewBox="0 0 20 20"><path d="M6 15.5h8.2a3.3 3.3 0 0 0 .4-6.6A4.6 4.6 0 0 0 5.8 8.3 3.6 3.6 0 0 0 6 15.5z"/><path d="M14.8 2.5v2.4M13.6 3.7H16"/></svg><span class="dd-ic"><i></i><i></i><i></i></span></span><span class="dd-lab"><span class="dd-name">Daydreams</span><small class="dd-doing"></small></span><b class="dd-n" id="ag-dreams-n" hidden></b></button><button class="nav-row bg-btn" id="ag-bg" hidden aria-haspopup="dialog" title="Tasks still running in the background, in every session"><svg viewBox="0 0 20 20"><path d="M10 3.2 17 7l-7 3.8L3 7z"/><path d="m3 10.4 7 3.8 7-3.8"/><path d="m3 13.6 7 3.8 7-3.8"/></svg>Background <b id="ag-bg-n"></b></button></div>
    <button class="dream-row" id="ag-dream" hidden></button>
    <nav class="sessions" id="ag-sessions" aria-label="Sessions"></nav>
    <div class="side-foot"><div class="me-wrap"><button class="nav-row me" id="ag-settings" aria-haspopup="menu" aria-expanded="false" title="Usage and settings"><span class="me-t me-btn" id="ag-me-name"></span><b class="dd-n fail-dot" id="ag-set-n" hidden title="New failures: see Settings > Failures"></b><svg class="me-chev" viewBox="0 0 16 16"><path d="m4.5 6.5 3.5 3.5 3.5-3.5"/></svg></button><div class="menu-list me-menu" id="ag-me-menu" role="menu" hidden></div></div><span class="conn" id="ag-conn" hidden></span></div>
  </aside>
  <div class="scrim" id="ag-scrim" hidden></div>

  <div class="main" id="ag-main">
    <button class="ib menu" id="ag-menu" aria-label="Sessions" title="Sessions"><svg class="m-burger" viewBox="0 0 20 20"><path d="M3 5.5h14M3 10h14M3 14.5h14"/></svg><svg class="m-panel" viewBox="0 0 20 20"><rect x="3" y="4" width="14" height="12" rx="2"/><path d="M8 4v12"/></svg></button>
    <section class="chat" id="ag-chat">
      <div class="chat-head">
        <div class="ch-title">
          <div class="trow"><a class="crumb" id="ag-crumb" hidden></a><input id="ag-title" class="title-in" aria-label="Session title" spellcheck="false"></div>
          <div class="ch-sub"><span id="ag-where"></span></div>
        </div>
        <span class="grow"></span>
        <div class="hbg">
          <button class="hb lb-btn" id="ag-lb-btn" hidden title="Watch the agent's browser live, or take it over" aria-label="Live browser"><svg viewBox="0 0 16 16"><rect x="1.8" y="2.8" width="12.4" height="10.4" rx="1.8"/><path d="M1.8 5.8h12.4"/><circle cx="4" cy="4.3" r=".4"/><circle cx="5.6" cy="4.3" r=".4"/></svg></button>
          <button class="hb bg-pill" id="ag-bg-here" hidden aria-haspopup="dialog" title="This session's tasks still running in the background"><svg viewBox="0 0 20 20"><path d="M10 3.2 17 7l-7 3.8L3 7z"/><path d="m3 10.4 7 3.8 7-3.8"/><path d="m3 13.6 7 3.8 7-3.8"/></svg><b></b></button>
          <button class="hb cons-btn" id="ag-cons" hidden title="This page's warnings and errors" aria-label="Page warnings and errors" aria-haspopup="dialog"><svg viewBox="0 0 16 16"><path d="M8 2.2 14.3 13H1.7z M8 6.4v3.2 M8 11.3v.1"/></svg><b id="ag-cons-n"></b></button>
          <button class="hb files-btn" id="ag-agents-btn" hidden title="The agents this session started" aria-label="Agents" aria-haspopup="menu"><svg viewBox="0 0 16 16"><circle cx="8" cy="5" r="2.3"/><path d="M3.6 13.5c.5-2.4 2.3-3.8 4.4-3.8s3.9 1.4 4.4 3.8"/><circle cx="3.2" cy="6.6" r="1.5"/><circle cx="12.8" cy="6.6" r="1.5"/></svg><b id="ag-agents-n"></b></button>
          <button class="hb files-btn" id="ag-files-btn" hidden title="The files this session made" aria-label="Files"><svg viewBox="0 0 16 16"><path d="M4 1.8h5l3.5 3.5v8.9H4z M9 1.8v3.5h3.5"/></svg><b id="ag-files-n"></b></button>
          <div class="hb ctx" id="ag-ctx" title="Context used" role="button" tabindex="0" aria-haspopup="dialog"><svg class="brain" viewBox="0 0 16 16" aria-hidden="true"><path d="M8 3.4v9.4M8 3.4C7.4 2.4 5.6 2.1 4.7 3.1c-.9-.1-1.8.6-1.7 1.6-1 .4-1.4 1.6-.9 2.5-.8.7-.8 2 .1 2.7-.3 1 .5 2 1.5 2 .4 1 1.6 1.4 2.5.9.8.1 1.6-.2 1.8-.9M8 3.4c.6-1 2.4-1.3 3.3-.3.9-.1 1.8.6 1.7 1.6 1 .4 1.4 1.6.9 2.5.8.7.8 2-.1 2.7.3 1-.5 2-1.5 2-.4 1-1.6 1.4-2.5.9-.8.1-1.6-.2-1.8-.9M5.6 6.2c.8 0 1.4.5 1.6 1.2M10.4 6.2c-.8 0-1.4.5-1.6 1.2"/></svg><span class="n"></span></div>
          <button class="hb dots" id="ag-more" aria-label="Session menu" title="Session menu"><svg width="16" height="4" viewBox="0 0 16 4" aria-hidden="true"><circle cx="2" cy="2" r="1.5" fill="currentColor"/><circle cx="8" cy="2" r="1.5" fill="currentColor"/><circle cx="14" cy="2" r="1.5" fill="currentColor"/></svg></button>
        </div>
      </div>
      <canvas class="lava" id="ag-lava" aria-hidden="true"></canvas>
      <section class="empty" id="ag-welcome">
        <svg class="hero-mark" viewBox="0 0 64 64" aria-hidden="true"><defs><linearGradient id="hm-ember" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#FFC566"/><stop offset=".55" stop-color="#F2662B"/><stop offset="1" stop-color="#C9461C"/></linearGradient></defs><rect width="64" height="64" rx="14" fill="#0E1114"/><polygon class="hx" style="--i:2" points="47.59,23.90 54.60,27.95 54.60,36.05 47.59,40.10 40.57,36.05 40.57,27.95" fill="#2C353E"/><polygon class="hx" style="--i:3" points="39.79,37.40 46.81,41.45 46.81,49.55 39.79,53.60 32.78,49.55 32.78,41.45" fill="#222A31"/><polygon class="hx" style="--i:4" points="24.21,37.40 31.22,41.45 31.22,49.55 24.21,53.60 17.19,49.55 17.19,41.45" fill="#2C353E"/><polygon class="hx" style="--i:5" points="16.41,23.90 23.43,27.95 23.43,36.05 16.41,40.10 9.40,36.05 9.40,27.95" fill="#222A31"/><polygon class="hx" style="--i:0" points="24.21,10.40 31.22,14.45 31.22,22.55 24.21,26.60 17.19,22.55 17.19,14.45" fill="#3A4550"/><polygon class="hx" style="--i:1" points="39.79,10.40 46.81,14.45 46.81,22.55 39.79,26.60 32.78,22.55 32.78,14.45" fill="#2C353E"/><polygon class="hx core" points="32.00,23.90 39.01,27.95 39.01,36.05 32.00,40.10 24.99,36.05 24.99,27.95" fill="url(#hm-ember)"/></svg>
        <h1>Basalt<span class="plus">+</span> Agent</h1>
        <p class="where-q" id="ag-where-q">Where should it work?</p>
        <div class="where" id="ag-starts" role="radiogroup" aria-label="Where the session works" hidden></div>
        <section class="shelf" id="ag-shelf" hidden aria-label="Made while you were away"></section>
      </section>
      <div class="log" id="ag-log" tabindex="-1" aria-live="polite"></div>
      <div class="loading" id="ag-loading" hidden role="status" aria-label="Loading the chat"></div>
      <div class="load-note" id="ag-load-note" hidden>Still connecting… <button type="button" class="link" id="ag-load-retry">Try again</button></div>
      <button class="jump" id="ag-jump" hidden aria-label="Jump to the latest" title="Jump to the latest"><svg viewBox="0 0 16 16"><path d="M8 3v10m0 0-4-4m4 4 4-4"/></svg></button>
      <div class="dock">
        <div class="todos" id="ag-todos" hidden></div>
        <div class="queued" id="ag-queued" hidden></div>
        <div class="sub-note" id="ag-subnote" hidden></div>
        <div class="goal-bar" id="ag-goal" hidden></div>
        <form class="composer" id="ag-composer">
          <div class="c-box">
          <div class="quotes" id="ag-quotes" hidden></div>
          <div class="atts" id="ag-atts" hidden></div>
          <div class="c-main">
            <button type="button" class="ib" id="ag-attach" title="Attach an image" aria-label="Attach an image"><svg viewBox="0 0 20 20"><path d="M13.5 6.5 7.8 12.2a1.6 1.6 0 0 0 2.3 2.3l6-6a3.2 3.2 0 0 0-4.5-4.5l-6 6a4.8 4.8 0 0 0 6.8 6.8l5-5"/></svg></button>
            <input type="file" id="ag-file" multiple hidden>
            <textarea id="ag-input" rows="1" aria-label="Message"></textarea>
            <button type="button" class="ib" id="ag-mic" title="Talk: speak your message" aria-label="Talk" hidden><svg viewBox="0 0 20 20"><rect x="7.5" y="2.5" width="5" height="9.5" rx="2.5"/><path d="M4.5 9.5a5.5 5.5 0 0 0 11 0M10 15v2.5"/><path class="mx" d="M3 3l14 14"/></svg></button>
            <button type="button" class="send live" id="ag-live" title="Live voice: talk with the agent" aria-label="Live voice" hidden><svg class="wv" viewBox="0 0 20 20"><path d="M3 10v0M6 7v6M9 4v12M12 7v6M15 9v2M17.5 10v0"/></svg><svg class="x" viewBox="0 0 20 20"><path d="M5.5 5.5l9 9M14.5 5.5l-9 9"/></svg></button>
            <button type="submit" class="send" id="ag-send" aria-label="Send"><svg viewBox="0 0 20 20"><path d="M10 16V4m0 0-5 5m5-5 5 5"/></svg></button>
            <button type="button" class="send stop" id="ag-stop" aria-label="Stop" hidden><svg viewBox="0 0 20 20"><rect x="5.5" y="5.5" width="9" height="9" rx="1.5"/></svg></button>
          </div>
          </div>
          <div class="c-row">
            <div class="pick" id="ag-mode-pick" title="Permissions: what the agent may do without asking">
              <svg viewBox="0 0 16 16"><path d="M8 1.8 13 3.6v4c0 3.2-2.2 5.6-5 6.6-2.8-1-5-3.4-5-6.6v-4z"/></svg>
              <select id="ag-mode" aria-label="Permissions">
                <option value="plan">Plan</option><option value="default">Ask</option><option value="auto">Auto</option><option value="bypass">Bypass</option>
              </select>
            </div>
            <div class="pick" id="ag-effort-pick" title="Thinking: how much the model reasons before it answers">
              <svg viewBox="0 0 16 16"><path d="M6 12.5h4M6.5 14.5h3M8 1.8a4.4 4.4 0 0 0-2.6 8c.4.3.6.8.6 1.2v.5h4V11c0-.4.2-.9.6-1.2A4.4 4.4 0 0 0 8 1.8z"/></svg>
              <select id="ag-effort" aria-label="Thinking">
                <option value="">Default</option><option value="auto">Auto</option><option value="none">Off</option><option value="low">Low</option>
                <option value="medium">Medium</option><option value="high">High</option><option value="max">Max</option>
              </select>
            </div>
            <div class="pick" id="ag-style-pick" title="Style: shorter replies and less code, for speed">
              <svg viewBox="0 0 16 16"><path d="M9 1.8 3.5 9h4l-.8 5.2L12.5 7h-4z"/></svg>
              <select id="ag-style" aria-label="Style">
                <option value="">Normal</option><option value="caveman">Caveman</option><option value="ponytail">Ponytail</option><option value="both">Centaur</option>
              </select>
            </div>
            <button type="button" class="pick place" id="ag-place" aria-haspopup="menu"><span class="pi"></span><span class="pv"></span></button>
          </div>
        </form>
        <div class="slash" id="ag-slash" hidden></div>
      </div>
    </section>
    <aside class="files" id="ag-files" hidden aria-label="Files">
      <div class="fp-grip" id="ag-fp-grip" role="separator" aria-orientation="vertical" aria-label="Resize the Files panel" title="Drag to resize · double-click to reset" tabindex="0"></div>
      <div class="fp-head" id="ag-fp-head"></div>
      <div class="fp-tabs" id="ag-fp-tabs" hidden><button class="ft-arrow l" data-tabscroll="-1" aria-label="Earlier tabs" title="Earlier tabs" hidden><svg viewBox="0 0 16 16"><path d="M10 3 5 8l5 5"/></svg></button><div class="ft-row" id="ag-ft-row" role="tablist" aria-label="Open files"></div><button class="ft-arrow r" data-tabscroll="1" aria-label="Later tabs" title="Later tabs" hidden><svg viewBox="0 0 16 16"><path d="m6 3 5 5-5 5"/></svg></button></div>
      <div class="fp-body" id="ag-fp-body"></div>
    </aside>
  </div>
</div>

<dialog class="dlg" id="ag-dlg"><div id="ag-dlg-body"></div></dialog>
<div class="toast" id="ag-toast" hidden></div>`;

  /* boot(root): the app, drawn in root (the shell's #view-agent); it returns start() and stop(), called as the view
     shows and hides. */
  function boot(root) {
  const $ = s => document.querySelector(s);
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const num = n => n == null ? "" : Number(n).toLocaleString("en");
  const base = p => String(p || "").split("/").filter(Boolean).pop() || p || "";
  const touch = matchMedia("(pointer: coarse)").matches;
  const I = {
    check: `<svg viewBox="0 0 16 16"><path d="m3.5 8.5 3 3 6-7"/></svg>`,
    x: `<svg viewBox="0 0 16 16"><path d="m4.5 4.5 7 7m0-7-7 7"/></svg>`,
    pause: `<svg viewBox="0 0 16 16"><path d="M6 4v8m4-8v8"/></svg>`,
    folder: `<svg viewBox="0 0 20 20"><path d="M2.5 5.5a1.5 1.5 0 0 1 1.5-1.5h3.6l1.8 2h6.6a1.5 1.5 0 0 1 1.5 1.5v7a1.5 1.5 0 0 1-1.5 1.5H4a1.5 1.5 0 0 1-1.5-1.5v-9Z"/></svg>`,
    eye: `<svg viewBox="0 0 20 20"><path d="M2 10s3-5.5 8-5.5 8 5.5 8 5.5-3 5.5-8 5.5S2 10 2 10Z"/><circle cx="10" cy="10" r="2.3"/></svg>`,
    unlock: `<svg viewBox="0 0 20 20"><rect x="4" y="9" width="12" height="8.5" rx="1.5"/><path d="M7 9V6.5a3 3 0 0 1 5.8-1"/></svg>`,
    plus: `<svg viewBox="0 0 16 16"><path d="M8 3v10M3 8h10"/></svg>`,
    box: `<svg viewBox="0 0 20 20"><path d="m10 2.5 7 3.8v7.4l-7 3.8-7-3.8V6.3l7-3.8Zm0 0v15M3 6.3l7 3.9 7-3.9"/></svg>`,
    file: `<svg viewBox="0 0 16 16"><path d="M4 1.8h5l3.5 3.5v8.9H4z M9 1.8v3.5h3.5"/></svg>`,
    edit: `<svg viewBox="0 0 16 16"><path d="m10.5 2.5 3 3-8 8H2.5v-3z"/></svg>`,
    term: `<svg viewBox="0 0 16 16"><path d="m3 4.5 3 3-3 3M8 11.5h5"/></svg>`,
    search: `<svg viewBox="0 0 16 16"><circle cx="7" cy="7" r="4.3"/><path d="m10.2 10.2 3.3 3.3"/></svg>`,
    globe: `<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="6"/><path d="M2 8h12M8 2c2 2.2 2 9.8 0 12M8 2c-2 2.2-2 9.8 0 12"/></svg>`,
    agent: `<svg viewBox="0 0 16 16"><circle cx="8" cy="5.5" r="2.8"/><path d="M2.8 14c.6-2.8 2.6-4.3 5.2-4.3s4.6 1.5 5.2 4.3"/></svg>`,
    list: `<svg viewBox="0 0 16 16"><path d="M6 4h8M6 8h8M6 12h8M2.5 4h.01M2.5 8h.01M2.5 12h.01"/></svg>`,
    q: `<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="6"/><path d="M6.3 6.2a1.8 1.8 0 1 1 2.4 1.7c-.5.2-.7.6-.7 1.1v.4M8 11.5h.01"/></svg>`,
    gear: `<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="2.2"/><path d="M8 1.5v2M8 12.5v2M1.5 8h2M12.5 8h2M3.4 3.4l1.4 1.4M11.2 11.2l1.4 1.4M3.4 12.6l1.4-1.4M11.2 4.8l1.4-1.4"/></svg>`,
  };
  const TOOL_ICON = { OpenFile: "file", Read: "file", Write: "edit", Edit: "edit", MultiEdit: "edit", ApplyPatch: "edit", Glob: "search", Grep: "search",
    Bash: "term", BashOutput: "term", KillShell: "term", Wait: "pause", WebFetch: "globe", WebSearch: "globe", Agent: "agent",
    TodoWrite: "list", AskUserQuestion: "q", ExitPlanMode: "list", Skill: "gear", Cd: "folder", Worktree: "folder",
    SessionSearch: "search", SessionRead: "file", RenameSession: "edit" };
  const OUTSIDE = "outside this chat's access: ";       // an ask past the access (harness/permissions.py)
  const MODES = { default: "Ask", acceptEdits: "Auto", auto: "Auto", bypass: "Bypass", plan: "Plan" };   // Accept edits, gone, is Auto now
  const MODE_ORDER = ["plan", "default", "auto", "bypass"];      // least to most the agent may do alone

  // ---------- the key and the API ----------
  /* The agent is served by the Basalt server under /agent, so it uses the Console's key when the server has one (the
     same per-tab store as the Console's lock); without one, this machine and the tailnet get in with none. */
  const key = () => { try { return sessionStorage.getItem("basalt.key") || localStorage.getItem("basalt.agent.key") || ""; } catch (_) { return ""; } };
  const hdrs = (json) => ({ ...(json ? { "Content-Type": "application/json" } : {}), ...(key() ? { Authorization: `Bearer ${key()}` } : {}) });
  async function api(path, body) {
    const r = await fetch(path, { method: body === undefined ? "GET" : "POST", headers: hdrs(body !== undefined),
      body: body === undefined ? undefined : JSON.stringify(body) });
    if (r.status === 401) { askKey(); throw new Error("this needs the Basalt API key"); }
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error((j.error && (j.error.message || j.error)) || `HTTP ${r.status}`);
    return j;
  }
  function askKey() {
    if ($("#ag-dlg").open) return;
    dialog(`<h3>API key</h3>
      <p class="dim" style="margin:0">This Basalt server has an API key; the agent needs it too.</p>
      <input type="password" id="ag-k" placeholder="Key" autocomplete="off" spellcheck="false">
      <div class="acts"><button class="btn primary" id="ag-k-ok">Connect</button></div>`);
    $("#ag-k-ok").onclick = () => { const k = $("#ag-k").value.trim();
      try { sessionStorage.setItem("basalt.key", k); localStorage.setItem("basalt.agent.key", k); } catch (_) {} location.reload(); };
  }

  /* A server-sent event stream over fetch (so the key can go in a header), reconnecting by itself: `url()` is asked
     again for each attempt, so a session stream resumes after the last event it has. */
  function stream(url, onEvent, onState, onGone, note) {
    let stopped = false, ctrl = null, tries = 0, t0 = 0, why = "";
    const say = w => note && note(`${w} after ${Math.round(performance.now() - t0)}ms`);
    async function run() {
      while (!stopped) {
        ctrl = new AbortController();
        // a phone just woken can hold a dead connection: nothing within a few seconds (or, once going, no ping for 40
        // seconds; the server sends one every 15) and the stream starts again on a new one
        const c = ctrl; let quiet = setTimeout(() => { why = "nothing in 6s"; c.abort(); }, 6000);
        t0 = performance.now(); why = "";
        const heard = () => { clearTimeout(quiet); quiet = setTimeout(() => c.abort(), 40000); };
        try {
          const r = await fetch(url(), { headers: hdrs(false), signal: ctrl.signal, cache: "no-store" });
          if (r.status === 401) { askKey(); return; }
          if (r.status === 403) {        // refused: said once, then tried again now and then (it may be passing)
            const j = await r.json().catch(() => ({})); say("HTTP 403");
            if (!tries) toast((j.error && j.error.message) || "Not allowed");
            tries = Math.max(tries, 10); throw new Error("HTTP 403");
          }
          if (r.status === 404) { const j = await r.json().catch(() => ({})); onState && onState(true); onGone && onGone((j.error && j.error.message) || "Not found"); return; }
          if (!r.ok || !r.body) throw new Error(`HTTP ${r.status}`);
          tries = 0; say("connected");
          onState && onState(true);
          const rd = r.body.getReader(), dec = new TextDecoder();
          let buf = "";
          for (;;) {
            const { value, done } = await rd.read();
            if (done) break;
            heard();
            buf += dec.decode(value, { stream: true });
            let i;
            while ((i = buf.indexOf("\n\n")) >= 0) {
              const chunk = buf.slice(0, i); buf = buf.slice(i + 2);
              const data = chunk.split("\n").filter(l => l.startsWith("data: ")).map(l => l.slice(6)).join("\n");
              if (data) { try { onEvent(JSON.parse(data)); } catch (e) { console.error(e); } }
            }
          }
        } catch (e) {
          if (stopped) return;
          say(why || (e && e.name === "AbortError" ? "restarted" : `failed (${(e && e.message) || e})`));
        } finally { clearTimeout(quiet); }
        if (stopped) return;
        onState && onState(false);
        tries++;
        await new Promise(r => setTimeout(r, tries >= 10 ? 10000 : Math.min(4000, 300 * tries)));
      }
    }
    run();
    return { stop() { stopped = true; ctrl && ctrl.abort(); }, kick() { ctrl && ctrl.abort(); } };
  }

  // ---------- state ----------
  let info = { models: [] }, sessions = [], current = null, listStream = null, infoTimer = null, procTimer = null;
  // the session on screen
  const S = { id: null, meta: {}, events: [], last: -1, els: new Map(), cards: new Map(), draft: new Map(), reacts: {}, live: {}, stream: null, busy: false };
  // the screen stays on while you talk to it or it talks to you: live mode, the mic, a reply read aloud, or the open
  // chat's reply still being worked on. A phone that locks mid-way stops listening or playing. The browser lets the lock go whenever the page is hidden, so it's taken
  // again on coming back if still wanted
  const awake = {
    lock: null, asking: false,
    want() { try { return live.on || !!voice.rec || !!tts.playing || !!S.busy; } catch (_) { return false; } },   // before these exist: no
    sync() { this.want() ? this.hold() : this.free(); },
    async hold() {
      if (this.lock || this.asking || document.hidden || !navigator.wakeLock) return;
      this.asking = true;
      try { const l = this.lock = await navigator.wakeLock.request("screen"); l.onrelease = () => { if (this.lock === l) this.lock = null; }; }
      catch (_) { this.lock = null; }
      this.asking = false;
      if (!this.want()) this.free();           // ended while it was being asked for
    },
    free() { const l = this.lock; this.lock = null; l?.release().catch(() => {}); },
  };
  document.addEventListener("visibilitychange", () => { if (!document.hidden) awake.sync(); });

  // ---------- markdown ----------
  let md = null, mdUser = null;
  // what you send is drawn as Markdown too, keeping your line breaks (a message typed line by line stays that way)
  // each block takes its direction from its own words (an Arabic paragraph reads right to left, its full stop at its
  // end); one mostly in Arabic is marked "ar", for the wider spaces its larger letters need
  const AR = /[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]/g, LETTER = /\p{L}/gu;
  const HARAKAT = /[\u064B-\u065F\u0670\u06D6-\u06ED]+/g;
  const HARAKAT1 = new RegExp(HARAKAT.source);   // a test without the global search's memory
  function blockDirs(html) {
    return html.replace(/<(p|li|h[1-6]|blockquote|td|th)>([\s\S]*?)(?=<\/\1>|<(?:p|li|h[1-6]|blockquote|td|th|ul|ol)\b)/g, (all, tag, body) => {
      const txt = body.replace(/<[^>]*>/g, ""), ar = (txt.match(AR) || []).length, n = (txt.match(LETTER) || []).length;
      // the line's direction is its main language's: mostly Arabic reads right to left; English with an Arabic phrase in
      // it stays left to right, its own "?" at its end (dir=auto went by the first letter only)
      const most = n && ar / n > .6;
      // tashkeel (the vowel marks) a shade lighter than the letters: there for reading, quieter than the words
      // a browser paints a mark in its letter's colour, whatever its own: so the block is drawn twice, stacked exactly:
      // the whole text in grey below (the one you select and copy), and above it the same without its marks (they take
      // no room, so every letter lands on its twin), which leaves only the marks grey
      const dir = most ? "rtl" : ar ? "ltr" : "auto";
      if (ar && HARAKAT1.test(txt) && !/<(img|svg|input|video|iframe|canvas)\b/i.test(body)) {
        const bare = body.split(/(<[^>]*>)/).map((x, i) => i % 2 ? x : x.replace(HARAKAT, "")).join("");
        return `<${tag} dir="${dir}" class="${most ? "ar " : ""}hkp"><span class="hk-all">${body}</span><span class="hk-top" aria-hidden="true">${bare}</span>`;
      }
      return `<${tag} dir="${dir}"${most ? ' class="ar"' : ""}>${body}`;
    });
  }
  // the languages speech is heard in (Settings › Voice); English and Arabic unless chosen otherwise
  const STT_LANGS = [["en,ar", "English and Arabic"], ["en", "English only"], ["ar", "Arabic only"], ["any", "Any language"]];
  // the mic's sensitivity (Settings › Voice): "auto" (the room's own sound sets the line) or 0..100, higher = hears softer
  const micSens = () => { const v = localStorage.getItem("ag-mic-sens") || "auto"; return /^(auto|\d{1,3})$/.test(v) ? v : "auto"; };
  const sttLangs = () => { const v = localStorage.getItem("ag-stt-langs"); return STT_LANGS.some(([k]) => k === v) ? v : "en,ar"; };
  function mdUserRender(text) {
    if (!mdUser) { mdRender(""); if (md) { mdUser = new marked.Marked({ gfm: true, breaks: true }); mdUser.use(md._fork); } }
    if (!mdUser) return `<p dir="auto">${esc(text).replace(/\n/g, "<br>")}</p>`;
    // a block typed (or pasted) on one line, ```chart {...}```: Markdown would make it inline code; it is the block
    text = text.replace(/```([a-z][\w+-]*)[ \t]+([^\n`][^\n]*?)```/gi, "\n```$1\n$2\n```\n");
    const m = window.BRich ? BRich.protect(text) : { text, restore: h => h };
    try { return blockDirs(m.restore(mdUser.parse(m.text || ""))); } catch (_) { return `<p dir="auto">${esc(text)}</p>`; }
  }
  // a reply's hidden spoken line (<!--say: ...-->, asked for in voice mode: harness/prompts.py VOICE): read aloud, never shown
  const SAY = /\s*<!--\s*say:?([\s\S]*?)(?:-->|$)/i;
  const unsaid = t => (t || "").replace(new RegExp(SAY.source, "gi"), "").replace(/\s*<(!(-(-\s*(s(ay?)?)?)?)?)?$/i, "");   // and its first characters as they stream in
  // live voice's mood tags: the agent may open a sentence with one to set how its voice says it (harness/prompts.py);
  // they are for the voice (live.queue), never shown or read
  const MOODS = { calm: .3, gentle: .35, serious: .35, sad: .45, warm: .5, happy: .7, playful: .75, excited: .95 };
  // Chatterbox's voice and how much feeling it shows (Settings › Voice): a mood is a strength, and, in a voice made for
  // it (harness/cbox_voices.py), that voice saying a line in that mood, which its lines take after
  const CVOICES = [["", "Default"], ["heart", "Heart · warm"], ["bella", "Bella · bright"], ["emma", "Emma · British"],
    ["michael", "Michael · steady"], ["fenrir", "Fenrir · deep"], ["george", "George · British"]];
  const cvoice = {
    name: () => localStorage.getItem("ag-cvoice") || "",
    level: () => localStorage.getItem("ag-express") || "",              // "off", "" (normal) or "strong"
    of(mood) {
      const lv = this.level(), m = mood && MOODS[mood] != null ? mood : "", ex = m ? MOODS[m] : .5;
      if (lv === "off") return { voice: this.name(), mood: "", ex: .3 };
      return { voice: this.name(), mood: m, ex: lv === "strong" ? Math.min(1.25, ex * 1.35 + .1) : ex };
    },
  };
  const MOOD_RE = /\[(calm|gentle|serious|sad|warm|happy|playful|excited)\]\s?/gi;
  // the language of a line to be spoken (the expressive voice needs to be told): its script, else its commonest words
  // base: the language of the whole reply. A line in the Latin script keeps it unless the line itself is plainly another
  // language: a short English line with a number and no common English word ("A 22-minute ride.") read as Portuguese
  // for its "a" before, the voice switching language mid-reply and back
  const latinOnly = t => t.replace(/[^\p{Script=Latin}\p{N}\p{P}\s]/gu, " ");   // a reply's language: from its Latin words
  function langOf(t, base) {
    if (/[\u0600-\u06FF]/.test(t)) return "ar";
    if (/[\u0590-\u05FF]/.test(t)) return "he";
    if (/[\u3040-\u30FF]/.test(t)) return "ja";
    if (/[\uAC00-\uD7AF]/.test(t)) return "ko";
    if (/[\u4E00-\u9FFF]/.test(t)) return "zh";
    if (/[\u0400-\u04FF]/.test(t)) return "ru";
    if (/[\u0370-\u03FF]/.test(t)) return "el";
    if (/[\u0900-\u097F]/.test(t)) return "hi";
    const w = t.toLowerCase().match(/[\p{L}']+/gu) || [], score = {};
    const common = {
      en: "the and is are you i it to of in that this what with for on be was have not", es: "el la los las que es y de en un una por para con no se lo mi tu está qué pero muy",
      fr: "le la les des est et que un une je vous il pas pour dans ce qui sur avec mais très", de: "der die das und ist ich nicht ein eine zu mit sie es du auf für den wir sehr",
      it: "il la che è e di un una non per sono mi ti con questo ma molto gli le", pt: "o a os as que é e de em um uma não para com você eu está muito mas",
      nl: "de het een en is niet ik je dat van op met voor maar zijn ook", tr: "bir ve bu da de ne çok ben sen için ama mı değil var",
    };
    for (const [l, ws] of Object.entries(common)) { const set = new Set(ws.split(" ")); score[l] = w.filter(x => set.has(x)).length; }
    const best = Object.entries(score).sort((a, b) => b[1] - a[1])[0];
    const sure = best && best[1] >= 1 && (best[1] >= 2 || /[à-öø-ÿ¿¡]/i.test(t));   // one stray "a" or "de" isn't a language
    if (base) return sure && best[0] !== base && best[1] > 2 * (score[base] || 0) ? best[0] : base;
    return sure && best[1] > (score.en || 0) ? best[0] : "en";
  }
  /* a file the agent sends you in its reply, [name](path): sound and video play right here, anything else is a card that
     opens it in Files, each with its download */
  const MEDIA_RE = /\.(mp3|wav|ogg|oga|opus|flac|m4a|aac|weba|mp4|m4v|webm|mov|ogv)$/i;
  function attachment(path, label) {
    const name = path.split(/[?#]/)[0].split("/").pop() || path, ext = (name.match(/\.(\w+)$/) || [])[1]?.toLowerCase() || "";
    const lbl = esc(label && label !== path && label !== name ? label : name), p = esc(path), dl = esc(fileUrl(path, true));
    const down = `<a class="att-dl" href="${dl}" download="${esc(name)}" title="Download" aria-label="Download"><svg viewBox="0 0 16 16"><path d="M8 2.5v8m0 0-3-3m3 3 3-3M3 13h10"/></svg></a>`;
    const head = (ic) => `<span class="att-hd"><span class="att-ic">${ic}</span><span class="att-nm" title="${esc(name)}">${lbl}</span><span class="att-ext">${esc(ext)}</span>${down}</span>`;
    const note = `<svg viewBox="0 0 16 16"><path d="M6 12.5V3.5l7-1.5v9"/><circle cx="4.5" cy="12.5" r="1.8"/><circle cx="11.5" cy="11" r="1.8"/></svg>`;
    const film = `<svg viewBox="0 0 16 16"><rect x="2" y="3.5" width="12" height="9" rx="1.5"/><path d="m7 6.3 3 1.7-3 1.7z"/></svg>`;
    const doc = `<svg viewBox="0 0 16 16"><path d="M4 1.8h5l3 3v9.4H4z"/><path d="M9 1.8v3h3"/></svg>`;
    if (/^(mp3|wav|ogg|oga|opus|flac|m4a|aac|weba)$/.test(ext))
      return `<span class="att aud" data-path="${p}">${head(note)}<audio controls preload="metadata" src="${esc(fileUrl(path))}"></audio></span>`;
    if (/^(mp4|m4v|webm|mov|ogv)$/.test(ext))
      return `<span class="att vid" data-path="${p}">${head(film)}<video controls playsinline preload="metadata" src="${esc(fileUrl(path))}#t=0.1"></video></span>`;
    return `<span class="att doc" data-path="${p}" role="button" tabindex="0" title="Open in Files">${head(doc)}</span>`;
  }
  function mdRender(text) {
    text = unsaid(text).replace(MOOD_RE, "");
    if (!md && typeof marked !== "undefined") {
      md = new marked.Marked({ gfm: true, breaks: false });
      const ext = { renderer: { html(t) { return esc(t.text || t.raw || ""); },
        // only ~~two tildes~~ strike through: one is "about" ("~$500 ... ~$600"), which GFM would cross out between them
        del(t) { const inner = this.parser.parseInline(t.tokens); return /^~~/.test(t.raw || "") ? `<del>${inner}</del>` : `~${inner}~`; },
        link(t) { const href = esc(t.href || ""); const safe = /^(https?:|mailto:|#|\/(agent|api|models|console)\b)/i.test(t.href || "");
          if (!safe && t.href && !/^([a-z][\w+.-]*:|\/\/)/i.test(t.href)) {   // a file of this chat: sent to you; a picture shows
            const h = t.href.trim();
            if (isPic(h)) { const name = h.split(/[?#]/)[0].split("/").pop(); return picHtml(h, t.text && t.text !== name && t.text !== h ? esc(t.text) : ""); }
            return attachment(h, t.text);
          }
          return safe ? `<a href="${href}" target="_blank" rel="noopener noreferrer">${this.parser.parseInline(t.tokens)}</a>` : this.parser.parseInline(t.tokens); },
        // a picture from the chat's own files shows inline (a tap opens it in Files); one on the web is only a link, so
        // the page never loads anything from another site
        image(t) {
          const h = (t.href || "").trim(), alt = esc(t.text || "");
          if (!h || /^(data:|javascript:)/i.test(h)) return alt;
          if (/^(https?:)?\/\//i.test(h)) return `<a href="${esc(h)}" target="_blank" rel="noopener noreferrer">[picture: ${alt || esc(h)}]</a>`;
          if (!isPic(h)) return attachment(h, t.text);
          return picHtml(h, alt);
        } } };
      const isPic = h => !MEDIA_RE.test(h) && /\.(png|jpe?g|gif|webp|avif|bmp|svg)$/i.test(h.split(/[?#]/)[0]);
      const picHtml = (h, alt) => {
          return `<span class="rimg"><img src="${esc(fileUrl(h))}" alt="${alt}" loading="lazy" data-img="${esc(h)}"><a class="rimg-dl" href="${esc(fileUrl(h, true))}" download title="Download" aria-label="Download"><svg viewBox="0 0 16 16"><path d="M8 2.5v8m0 0-3-3m3 3 3-3M3 13h10"/></svg></a>${alt ? `<span class="cap">${alt}</span>` : ""}</span>`;
      };
      md.use(ext); md._fork = ext;
    }
    if (!md) return `<p dir="auto">${esc(text).replace(/\n/g, "<br>")}</p>`;
    const m = window.BRich ? BRich.protect(text) : { text, restore: h => h };   // maths kept out of Markdown's way (rich.js)
    // each block takes its direction from its own words: an Arabic paragraph reads right to left, its full stop at its end
    try { return blockDirs(m.restore(md.parse(m.text || ""))); } catch (_) { return `<p dir="auto">${esc(text)}</p>`; }
  }
  /* a YouTube link in a reply gets the video's player under its paragraph, from YouTube's no-cookie address */
  const ytId = href => {
    try {
      const u = new URL(href);
      if (/(^|\.)youtu\.be$/.test(u.hostname)) return u.pathname.slice(1).split("/")[0];
      if (!/(^|\.)youtube(-nocookie)?\.com$/.test(u.hostname)) return "";
      if (u.pathname === "/watch") return u.searchParams.get("v") || "";
      const m = u.pathname.match(/^\/(shorts|embed|live)\/([\w-]{6,})/); return m ? m[2] : "";
    } catch (_) { return ""; }
  };
  function ytEmbeds(el) {
    const done = new Set();
    el.querySelectorAll("a[href]").forEach(a => {
      const id = ytId(a.href);
      if (!/^[\w-]{6,20}$/.test(id) || done.has(id) || a.closest(".yt, pre, code")) return;
      done.add(id);
      const u = new URL(a.href), t = u.searchParams.get("t") || u.searchParams.get("start") || (u.hash.match(/[#&]t=([^&]+)/) || [])[1] || "";
      const hms = String(t).match(/^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s?)?$/);   // 90, 90s or 1m30s
      const start = hms ? (+hms[1] || 0) * 3600 + (+hms[2] || 0) * 60 + (+hms[3] || 0) : 0, short = a.href.includes("/shorts/");
      const host = a.closest("p, li") || a;
      if (host.nextElementSibling?.classList?.contains("yt")) return;
      const card = document.createElement("div");
      card.className = "yt" + (short ? " short" : ""); card.dataset.yt = id;
      const f = document.createElement("iframe");            // the player at once, as on any page with a video
      f.src = `https://www.youtube-nocookie.com/embed/${encodeURIComponent(id)}?rel=0${start ? `&start=${start}` : ""}`;
      f.allow = "encrypted-media; picture-in-picture; fullscreen"; f.allowFullscreen = true; f.loading = "lazy";
      f.referrerPolicy = "strict-origin-when-cross-origin"; f.title = a.textContent.trim() || "YouTube video";
      card.append(f);
      host.after(card);
    });
  }
  function decorate(el) {
    if (window.BRich) BRich.enhance(el);        // maths, highlighting, diagrams and charts (rich.js)
    ytEmbeds(el);
    el.querySelectorAll("pre").forEach(pre => {
      if (pre.querySelector(".copy")) return;
      const b = document.createElement("button");
      b.className = "copy"; b.textContent = "Copy"; b.type = "button";
      b.onclick = () => copy(pre.innerText.replace(/Copy$/, "").replace(/Copied$/, "")).then(() => copied(b, "Copied"));
      pre.append(b);
    });
  }
  async function copy(text) {
    try { await navigator.clipboard.writeText(text); return true; }
    catch (_) { const t = document.createElement("textarea"); t.value = text; document.body.append(t); t.select(); document.execCommand("copy"); t.remove(); return true; }
  }
  // a copy button turns into a check for a moment once it has copied
  const CHECK = `<svg viewBox="0 0 16 16"><path d="m3.5 8.5 3 3 6-7"/></svg>`;
  function copied(b, label) {
    if (!b) return;
    if (!b._was) b._was = b.innerHTML;
    b.innerHTML = label ? `${CHECK}<span>${label}</span>` : CHECK; b.classList.add("done");
    clearTimeout(b._t); b._t = setTimeout(() => { b.innerHTML = b._was; b._was = null; b.classList.remove("done"); }, 1400);
  }
  function toast(msg) {
    const t = $("#ag-toast"); t.textContent = msg; t.hidden = false;
    clearTimeout(toast.t); toast.t = setTimeout(() => t.hidden = true, 2600);
  }
  function dialog(html) { $("#ag-dlg-body").innerHTML = html; if (!$("#ag-dlg").open) $("#ag-dlg").showModal(); }
  $("#ag-dlg").addEventListener("click", e => { if (e.target === $("#ag-dlg") || e.target.closest("[data-close]")) $("#ag-dlg").close(); });

  // ---------- the top bar ----------

  // ---------- the session list ----------
  let picked = null;              // the row the arrow keys are on, from the search box
  /* the subagents this chat started, by a button beside Files: how many (a dot while one works), and a menu that opens
     each one's own session */
  let subs = [], subsFor = null, subsAt = 0;   // subagents aren't in the chat list (hidden): asked for, by chat
  async function loadSubs() {
    const id = S.id; if (!id) { subs = []; subsFor = null; return drawAgentsBtn(); }
    subsAt = Date.now();
    try { const r = await api(`/agent/api/sessions/${id}/agents`); if (S.id !== id) return; subs = r.agents || []; subsFor = id; } catch (_) { return; }
    drawAgentsBtn();
  }
  setInterval(() => {                     // while the chat works or one of them does: new ones, and who's done
    if (S.id && Date.now() - subsAt > 2500 && (S.busy && $("#ag-log").querySelector('.tool[data-name="Agent"]') || subs.some(x => x.state && x.state !== "idle"))) loadSubs();
  }, 1000);
  function drawAgentsBtn() {
    const b = $("#ag-agents-btn"); if (!b) return;
    if (subsFor !== S.id) subs = [];
    const busy = subs.filter(x => x.state && x.state !== "idle").length;
    b.hidden = !subs.length;
    $("#ag-agents-n").textContent = subs.length || "";
    for (const x of subs) { const c = x.call && S.cards.get(x.call); if (c && !c.dataset.session) agentLink(c, x.id); }   // a page loaded mid-run: its cards' Open
    b.classList.toggle("agents-busy", !!busy);
    b.title = busy ? `${busy} of ${subs.length} agents working` : "The agents this session started";
    try { agentClocks(); } catch (_) {}               // before the page's clock helpers are set up: the next tick does it
  }
  // an Agent step returns at once (the agent goes on in the background): its card's time is the agent's own, counting
  // up while it works and its total once it is done
  function agentClocks() {
    let flip = false;
    for (const x of subs) {
      const c = x.call && S.cards.get(x.call), t = c?.querySelector(":scope > .th > .tm"); if (!t || !x.created) continue;
      const run = x.state && x.state !== "idle", n = (run ? Date.now() / 1000 : x.updated || x.created) - x.created;
      c._agentSecs = Math.max(0, n);                  // the one clock for this card (the step clock leaves it alone)
      if (c._agentRun !== run) { c._agentRun = run; flip = true; }
      const txt = dur(c._agentSecs); if (t.textContent !== txt) t.textContent = txt;
      if (!run) c.dataset.secs = Math.max(0, n).toFixed(1);
    }
    if (flip) $("#ag-log").querySelectorAll(".stepsum").forEach(sum => {   // "running 4 agents…" becomes "ran 4 agents"
      if (!sum._run) return; const w = stepWords(sum._run); if (sum._words !== w) { sum._words = w; sum.querySelector(".ts").innerHTML = w; }
    });
  }
  setInterval(() => { if (S.id && subsFor === S.id && subs.some(x => x.state && x.state !== "idle")) agentClocks(); }, 1000);
  $("#ag-agents-btn").onclick = e => {
    popMenu(e.currentTarget, "Agents", subs.map(x => ({
      label: x.title || "Agent", sub: x.state && x.state !== "idle" ? (x.waiting ? "waiting for you" : "working") : "done",
      icon: `<span class="bg-dot${x.state && x.state !== "idle" ? "" : " off"}"></span>`, run: () => open(x.id, true) })));
  };
  function drawSessions() {
    $("#ag-new").classList.toggle("on", !S.id);       // shaded only on the new-chat page, like the chat it opens
    const f = $("#ag-filter").value.trim().toLowerCase();
    const list = sessions.filter(s => !s.archived && (!f || `${s.title} ${s.cwd} ${s.preview}`.toLowerCase().includes(f)));
    // newest first, under when they last changed; each row names its folder
    const day0 = new Date().setHours(0, 0, 0, 0) / 1000, when = t => t >= day0 ? "Today" : t >= day0 - 86400 ? "Yesterday"
      : t >= day0 - 6 * 86400 ? "Previous 7 days" : t >= day0 - 29 * 86400 ? "Previous 30 days" : "Older";
    const groups = new Map();
    for (const s of [...list].sort((a, b) => (b.updated || 0) - (a.updated || 0))) {
      const g = when(s.updated || 0);
      if (!groups.has(g)) groups.set(g, []);
      groups.get(g).push(s);
    }
    const where = s => s.sandbox ? "sandbox" : base(s.cwd || "");
    // a dot only for news: a chat that finished, or is waiting for you, since you last had it open
    const dot = s => {
      if (s.state !== "idle" && !s.waiting) return "busy";          // working: a spinning ring, in place of the words
      if (s.id === S.id || s.id === S.meta.parent) { seen(s); return ""; }
      const local = readSeen()[s.id];
      if (local >= s.updated && (s.seen || 0) < s.updated) postSeen(s.id, s.updated);   // read here before the server kept it: tell it
      return s.updated > Math.max(s.seen || 0, local ?? seenFrom) ? (s.waiting ? "wait" : "new") : "";
    };
    $("#ag-sessions").innerHTML = [...groups].map(([g, ss]) =>       // no day headings: one list, newest first

      ss.map(s => `<button class="si${s.id === picked ? " kb" : ""}" data-sid="${esc(s.id)}" aria-current="${s.id === S.id || s.id === S.meta.parent}">
        <span class="dot ${dot(s)}"></span><span class="b"><span class="t">${esc(s.title || "New session")}</span>
        <span class="p"><span class="fo" title="${esc(s.sandbox ? "Sandbox" : s.cwd || "")}">${esc(where(s))}</span>${(t => t ? `<span>${esc(t)}</span>` : "")(s.waiting ? "Waiting for you" : s.preview || "")}</span></span></button>`).join("")).join("")
      || (f && found.q === f && found.rows.length ? "" : `<p class="dim" style="padding:10px;font-size:13px">${f ? (found.q === f ? "No session matches." : "Searching…") : "No sessions yet."}</p>`);
    // what the search found inside chats (harness/server.py search_chats), past those already listed by name
    const shown = new Set(list.map(s => s.id)), more = f && found.q === f ? found.rows.filter(r => !shown.has(r.id)) : [];
    if (more.length) $("#ag-sessions").insertAdjacentHTML("beforeend", `<div class="grp"><span>In messages</span></div>` + more.map(r =>
      `<button class="si found${r.id === picked ? " kb" : ""}" data-sid="${esc(r.id)}" data-nth="${r.whole ? r.nth : -1}"><span class="dot"></span><span class="b"><span class="t">${esc(r.title || "New session")}</span>
        <span class="p">${litSnip(r.snippet, f)}</span></span></button>`).join(""));
    markRunning();
    appBadge();
  }
  /* a message search: the words found, lit in its snippet; and on opening that chat, the place they are lit too */
  function litSnip(text, q) {
    const terms = q.toLowerCase().split(/\s+/).filter(t => t.length > 1).map(t => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
    if (!terms.length) return esc(text);
    const re = new RegExp(`(?<![\\p{L}\\p{N}])(${terms.join("|")})`, "giu"), m = re.exec(text);
    if (m && m.index > 16) {                    // one line shows: start a few words before the match, so it's in view
      let k = m.index - 16; const sp = text.indexOf(" ", k); if (sp >= 0 && sp < m.index) k = sp + 1;
      text = "…" + text.slice(k).replace(/^…/, "");
    }
    const h = esc(text);
    return h.replace(new RegExp(`(?<![\\p{L}\\p{N}])(${terms.join("|")})`, "giu"), "<mark>$1</mark>");
  }
  let findJump = null;                          // {id, q, nth}: open this chat at what was searched for
  function findHere() {
    const j = findJump; if (!j || j.id !== S.id) return false;
    drawHeld(true);                             // what was searched for may be in the chat's older part
    const log = $("#ag-log"); let want = j.q.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "");
    if (!want || !log.querySelector(".msg")) return false;
    let flat = "", map = [];
    for (const md of log.querySelectorAll(".msg .md, .msg.md")) {
      const w = document.createTreeWalker(md, NodeFilter.SHOW_TEXT, { acceptNode: n => n.parentElement.closest(".hk-top, .katex") ? 2 : 1 });
      for (let n; (n = w.nextNode());) for (let i = 0; i < n.data.length; i++) { const c = n.data[i].toLowerCase(); if (/[\p{L}\p{N}]/u.test(c)) { flat += c; map.push([n, i]); } }
    }
    const find = w => { const at = []; for (let i = flat.indexOf(w); w && i >= 0; i = flat.indexOf(w, i + 1)) at.push(i); return at; };
    let at = find(want);
    if (!at.length) {                           // not the whole phrase here: its longest word
      const w = j.q.toLowerCase().split(/\s+/).map(x => x.replace(/[^\p{L}\p{N}]+/gu, "")).sort((a, b) => b.length - a.length)[0];
      at = w && w !== want ? find(w) : []; if (!at.length) return false;
      j.nth = 0; want = w;
    }
    const ranges = at.map(i => { const r = document.createRange(), b = map[i + want.length - 1]; r.setStart(map[i][0], map[i][1]); r.setEnd(b[0], b[1] + 1); return r; });
    const k = j.nth >= 0 && j.nth < ranges.length ? j.nth : ranges.length - 1, cur = ranges[k];
    if (window.CSS?.highlights) { CSS.highlights.set("ag-find", new Highlight(...ranges)); CSS.highlights.set("ag-find-cur", new Highlight(cur)); }
    findJump = null;
    const go = () => {                          // again as the chat finishes opening (it would go to its end)
      if (S.id !== j.id || !cur.startContainer.isConnected) return;
      stick = false;
      const r = cur.getBoundingClientRect(), lr = log.getBoundingClientRect();
      if (r.top < lr.top + 40 || r.bottom > lr.bottom - 80) log.scrollTop += r.top - lr.top - lr.height / 3;
    };
    [0, 150, 400, 800, 1500].forEach(ms => setTimeout(go, ms));
    return true;
  }
  function findGo(id, q, nth) {
    window.CSS?.highlights?.delete("ag-find"); window.CSS?.highlights?.delete("ag-find-cur");
    findJump = { id, q, nth };
    let n = 0; const t = setInterval(() => { if (findHere() || ++n > 60 || findJump?.id !== id) clearInterval(t); }, 100);
  }
  /* the find box searches inside chats too, a moment after you stop typing */
  const found = { q: "", rows: [] };
  let findT = 0;
  function findInChats() {
    clearTimeout(findT);
    const q = $("#ag-filter").value.trim().toLowerCase();
    if (q.length < 2) { found.q = q; found.rows = []; return; }
    findT = setTimeout(async () => {
      try { const r = await api(`/agent/api/search?q=${encodeURIComponent(q)}`); if ($("#ag-filter").value.trim().toLowerCase() === q) { found.q = q; found.rows = r.results; drawSessions(); } }
      catch (_) {}
    }, 250);
  }
  const seenFrom = (() => { try { let t = +localStorage.getItem("agent.seen0"); if (!t) { t = Date.now() / 1000; localStorage.setItem("agent.seen0", t); } return t; } catch (_) { return 0; } })();
  let seenMap = null;
  function readSeen() { if (!seenMap) { try { seenMap = JSON.parse(localStorage.getItem("agent.seen") || "{}"); } catch (_) { seenMap = {}; } } return seenMap; }
  /* what you have read is kept on the server, so every device and address agrees (each address has its own browser
     storage); the copy here only saves a round trip */
  const seenPosted = new Map();
  function postSeen(id, t) {
    if ((seenPosted.get(id) || 0) >= t) return;
    seenPosted.set(id, t);
    api(`/agent/api/sessions/${id}/seen`, { t }).catch(() => seenPosted.delete(id));
  }
  function seen(s) {
    const m = readSeen();
    if ((m[s.id] || 0) < s.updated) { m[s.id] = s.updated; try { localStorage.setItem("agent.seen", JSON.stringify(m)); } catch (_) {} }
    if ((s.seen || 0) < s.updated) postSeen(s.id, s.updated);
  }
  /* word when a chat finishes its reply or stops to ask, if you are not looking at it: a system notification where the
     browser allows one (a secure page: localhost or https, and permission, asked with your first message), and a count
     in the tab's title until you come back. Subagents' own sessions say nothing: their chat's card does */
  const notes = { was: new Map(), unseen: 0, base: "" };
  const canNotify = () => "Notification" in window && window.isSecureContext;
  const worker = window.isSecureContext && "serviceWorker" in navigator
    ? navigator.serviceWorker.register("/agent/sw.js", { scope: "/agent" }).then(async reg => {
        // the worker serves /agent and below (the manifest's scope is wider, "/", only so the Console's tabs open inside the
        // home-screen app; offline, only the agent opens); an older worker for /agent/ only goes, and
        // with it its notifications: they are turned on again in Settings
        for (const r of await navigator.serviceWorker.getRegistrations()) if (r !== reg && r.scope.endsWith("/agent/")) r.unregister();
        return reg;
      }).catch(() => null) : Promise.resolve(null);
  /* the worker answers a prompt from a notification's button (harness/web/sw.js) as the page would: with this server's
     API key when it has one, which it reads from here (a worker cannot see the page's storage) */
  function shareKey() {
    if (!("caches" in window)) return;
    caches.open("agent-key").then(c => key() ? c.put("/agent/__key", new Response(key())) : c.delete("/agent/__key")).catch(() => {});
  }
  worker.then(reg => { if (reg) shareKey(); });
  /* the home-screen icon's badge: the chats with a dot (news since you had them open), as the server counts it for a push */
  const news = s => !s.archived && !s.parent && s.id !== S.id && s.id !== S.meta.parent && (s.state === "idle" || s.waiting)
    && s.updated > Math.max(s.seen || 0, readSeen()[s.id] ?? seenFrom);
  function appBadge() {
    if (!("setAppBadge" in navigator) || !listLive) return;
    const n = sessions.filter(news).length;
    (n ? navigator.setAppBadge(n) : navigator.clearAppBadge()).catch(() => {});
  }
  /* the connection, when it isn't there: offline (the device has no network; what's on screen is as it last was) or
     reconnecting (the network is up, the agent isn't answering yet) */
  let connOk = true;
  function connShow(ok) {
    if (ok !== undefined) connOk = ok;
    const el = $("#ag-conn"); if (!el) return;
    const off = !navigator.onLine;
    el.hidden = connOk && !off;
    if (el.hidden) return;
    el.className = "conn " + (off ? "is-off" : "is-re");
    el.title = off ? "No network on this device: what's on screen is as it last was. It catches up when you're back online."
                   : "The agent isn't answering yet: it may be restarting. This retries by itself.";
    el.innerHTML = `<span class="conn-dot"></span><span>${off ? "Offline" : "Reconnecting…"}</span>`;
  }
  addEventListener("online", () => connShow()); addEventListener("offline", () => connShow());
  /* the offline shell: the list and the chat on screen are kept here as they last were, and shown when the page opens
     without a connection (the worker keeps the page itself); the streams bring them up to date once they connect */
  const SNAP_MAX = 2_000_000;
  let snapTimer = null, listLive = false;
  function snapSoon() {
    clearTimeout(snapTimer);
    snapTimer = setTimeout(() => {
      try {
        if (listLive) localStorage.setItem("agent.snap.list", JSON.stringify(sessions));
        if (S.id && S.last >= 0) {
          const j = JSON.stringify({ id: S.id, meta: S.meta, since: S.since, events: S.events });
          if (j.length < SNAP_MAX) localStorage.setItem("agent.snap.chat", j); else localStorage.removeItem("agent.snap.chat");
        }
      } catch (_) {}
    }, 1500);
  }
  function snapList() {
    if (listLive || sessions.length) return;
    try { sessions = JSON.parse(localStorage.getItem("agent.snap.list") || "[]"); } catch (_) { sessions = []; }
    if (sessions.length) { drawSessions(); if (!S.id) setTimeout(drawn); }
  }
  function snapChat(id) {
    if (S.id !== id || S.last >= 0) return;
    let c = null;
    try { c = JSON.parse(localStorage.getItem("agent.snap.chat") || "null"); } catch (_) {}
    if (!c || c.id !== id || !c.events.length) return;
    onEvent({ kind: "hello", events: c.events, meta: c.meta, now: c.since || 0, changed: [], busy: false, live: { draft: [] } });
  }
  function askNotify() { if (canNotify() && Notification.permission === "default") Notification.requestPermission().catch(() => {}); }
  function badge() {
    const t = document.title.replace(/^\(\d+\) /, "");
    const want = notes.unseen ? `(${notes.unseen}) ${t}` : t;
    if (document.title !== want) document.title = want;
  }
  new MutationObserver(badge).observe(document.querySelector("title") || document.head, { childList: true, subtree: true, characterData: true });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) { notes.unseen = 0; badge(); } });
  function watchTurn(x) {
    const old = notes.was.get(x.id); notes.was.set(x.id, { state: x.state, waiting: x.waiting });
    if (!old || x.parent) return;
    const done = old.state !== "idle" && x.state === "idle", asks = !old.waiting && x.waiting;
    if (!done && !asks) return;
    const looking = !document.hidden && S.id === x.id && active;
    if (looking) return;
    const title = x.title || "Session", body = asks ? "Needs your answer to go on" : (x.preview || "Finished").slice(0, 140);
    if (document.hidden) { notes.unseen++; badge(); }
    if (!asks) return;                                     // a finished chat shows its dot and the tab's count, no alert
    if (!document.hidden) toast(`${title} needs your answer`);
    if (canNotify() && Notification.permission === "granted" && document.hidden) {
      const head = `${title} needs you`, opts = { body, tag: "agent-" + x.id, icon: "/agent/icon.png", data: { url: `/agent/${x.id}` } };
      worker.then(reg => {                              // through the worker where there is one (phones need it)
        if (reg) return reg.showNotification(head, opts);
        const n = new Notification(head, opts);
        n.onclick = () => { window.focus(); if (S.id !== x.id) open(x.id); n.close(); };
      }).catch(() => {});
    }
  }
  function followList() {
    snapList();                                            // the chats as last seen, at once; the stream's list replaces them
    listStream = stream(() => "/agent/api/stream", ev => {
      if (ev.kind === "hello") { listLive = true; sessions = ev.sessions; for (const x of sessions) watchTurn(x); if (!S.id) setTimeout(drawn); }
      else if (ev.kind === "session") {
        watchTurn(ev.session);
        const i = sessions.findIndex(s => s.id === ev.session.id);
        if (i >= 0) sessions[i] = ev.session; else sessions.unshift(ev.session);
        sessions.sort((a, b) => (b.updated || 0) - (a.updated || 0));
      } else if (ev.kind === "deleted") sessions = sessions.filter(s => s.id !== ev.id);
      drawSessions(); snapSoon();
      if (!S.id) drawStarts();
    }, ok => { connShow(ok); if (!ok) snapList(); });
  }

  // ---------- welcome and new sessions ----------

  /* Where a session started from the start page works: a sandbox (the default) or a folder picked; the last
     choice is kept. Sending the first message makes the session there. */
  let where = (() => { try { return JSON.parse(localStorage.getItem("agent.where")) || null; } catch (_) { return null; } })();
  const tilde = p => info.home && p.startsWith(info.home) ? "~" + p.slice(info.home.length) : p;
  // a line for the time of day, picked afresh each time the start page shows: short and plain
  const NIGHT = ["Working late?", "Late night. What are we building?", "Quiet hours. What's the task?", "Night session. Where to?", "Still up? What's next?"];
  const GREET = [
    [5, NIGHT],
    [8, ["Early start. What's first?", "Good morning. Where to?", "Early. What are we building?", "Morning. What's the plan?"]],
    [12, ["Good morning. What's first?", "Good morning. Where to?", "Morning. What are we building?", "Morning. What needs doing?"]],
    [17, ["Good afternoon. What's next?", "Afternoon. Where to?", "Good afternoon. What are we building?", "Afternoon. What needs doing?"]],
    [21, ["Good evening. What's next?", "Evening. Where to?", "Good evening. What are we building?", "Evening. What needs doing?"]],
    [24, NIGHT],
  ];
  const DAYS = {"1": ["Monday. What's first this week?"], "5": ["Friday. What's left this week?"], "6": ["Saturday. What are we making?"], "0": ["Sunday. What are we making?"]};     // a day's own lines join that day's (not at night)
  let lastGreet = "";
  function greeting() {
    const now = new Date(), h = now.getHours();
    let lines = (GREET.find(([end]) => h < end) || GREET[0])[1];
    if (h >= 5 && h < 21) lines = lines.concat(DAYS[now.getDay()] || []);
    let pick;
    do pick = lines[Math.floor(Math.random() * lines.length)]; while (pick === lastGreet && lines.length > 1);
    return (lastGreet = pick);
  }
  // a new line every 10 seconds while the start page shows, faded across (not while the tab is hidden)
  setInterval(() => {
    const q = $("#ag-where-q");
    if (S.id || document.hidden || !q.offsetParent) return;
    q.classList.add("fade");
    setTimeout(() => { q.textContent = greeting(); requestAnimationFrame(() => q.classList.remove("fade")); }, 380);
  }, 10000);
  /* the new-session screen's ground, drawn as basaltllm.com draws its own: a height field of layered noise and a few
     hills low on the right, traced into contour lines (marching squares) and coloured by height, slate low down, then
     rust, ember, gold and ash. It drifts slowly while the screen shows; under reduced motion it holds still */
  const lava = (() => {
    const c = $("#ag-lava"), ctx = c.getContext && c.getContext("2d");
    if (!ctx) return { on() {}, off() {} };
    const STEP = 4, COARSE = 3, LEVELS = 26, still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    let seed = 821.7;
    const hash = (x, y) => { const s = Math.sin(x * 127.1 + y * 311.7 + seed) * 43758.5453; return s - Math.floor(s); };
    const noise = (x, y) => {
      const i = Math.floor(x), j = Math.floor(y); let u = x - i, v = y - j; u = u * u * (3 - 2 * u); v = v * v * (3 - 2 * v);
      const a = hash(i, j) + (hash(i + 1, j) - hash(i, j)) * u, b = hash(i, j + 1) + (hash(i + 1, j + 1) - hash(i, j + 1)) * u;
      return a + (b - a) * v;
    };
    const fbm = (x, y) => noise(x, y) * .62 + noise(x * 2.1 + 5, y * 2.1 + 9) * .26 + noise(x * 4.3 + 17, y * 4.3 + 3) * .12;
    const hill = (x, y, cx, cy, rx, ry, a, h) => {
      const dx = x - cx, dy = y - cy, u = dx * Math.cos(a) + dy * Math.sin(a), v = dy * Math.cos(a) - dx * Math.sin(a);
      return h * Math.exp(-((u / rx) ** 2 + (v / ry) ** 2));
    };
    // in a 1600 x 900 frame placed as a cover picture is, right and bottom; t moves the warp, so the lines flow
    // the hills: the big one always low on the right, where the eye ends; the others placed afresh each time
    let hills = [];
    const height = (x, y, t) => {
      const wx = x + (fbm(x / 260 + t * .02, y / 260) - .5) * 230, wy = y + (fbm(x / 260 + 31, y / 260 + 47 - t * .015) - .5) * 230;
      let v = fbm(wx / 330, wy / 250) * .62;
      for (const h of hills) v += hill(wx, wy, ...h);
      return v;
    };
    let LO = .1, HI = 1.07;
    function reseed() {           // a new ground each time the screen shows: new noise, new hills, its own height range
      const r = (a, b) => a + Math.random() * (b - a);
      seed = Math.random() * 1000;
      hills = [[r(1250, 1600), r(820, 960), r(420, 620), r(120, 190), r(-.7, .1), r(.5, .7)],
        ...Array.from({ length: 2 + Math.floor(Math.random() * 3) }, () => [r(500, 1700), r(80, 700), r(180, 360), r(100, 170), r(-.8, .8), r(.12, .36)])];
      let lo = Infinity, hi = -Infinity;
      for (let y = 0; y <= 900; y += 30) for (let x = 0; x <= 1600; x += 30) { const v = height(x, y, 0); lo = Math.min(lo, v); hi = Math.max(hi, v); }
      LO = lo; HI = hi + .02;
    }
    const light = () => document.documentElement.dataset.theme === "light";
    const look = k => { const t = k / LEVELS;
      if (light()) return t > .8 ? ["rgba(150,96,52,.75)", 1.8] : t > .7 ? ["rgba(214,138,40,.8)", 1.7] : t > .52 && k % 3 === 0 ? ["rgba(222,96,40,.75)", 1.7]
        : t > .36 && k % 2 === 0 ? ["rgba(190,70,30,.55)", 1.4] : ["rgba(110,118,126,.45)", 1];
      return t > .8 ? ["rgba(232,220,196,.8)", 1.8] : t > .7 ? ["rgba(255,197,102,.75)", 1.7] : t > .52 && k % 3 === 0 ? ["rgba(255,122,61,.7)", 1.7]
        : t > .36 && k % 2 === 0 ? ["rgba(201,70,28,.55)", 1.4] : ["rgba(58,69,80,.5)", 1]; };
    let W = 0, H = 0, raf = 0, last = 0, clock = 0, running = false, slow = 0;
    function size() {
      const d = Math.min(devicePixelRatio || 1, 2);
      W = c.clientWidth; H = c.clientHeight;
      c.width = Math.max(1, W * d); c.height = Math.max(1, H * d); ctx.setTransform(d, 0, 0, d, 0, 0);
    }
    function paint() {
      if (!W || !H) return;
      // the heights on a coarse grid (the costly part), then curved out to the fine one (Catmull-Rom), so the lines
      // traced on it run smooth instead of in straight pieces
      const C = STEP * COARSE, cx = Math.ceil(W / C) + 3, cy = Math.ceil(H / C) + 3, k = Math.max(W / 1600, H / 900), g = new Float32Array(cx * cy);
      for (let j = 0; j < cy; j++) for (let i = 0; i < cx; i++)
        g[j * cx + i] = (height(((i - 1) * C - W) / k + 1600, ((j - 1) * C - H) / k + 900, clock) - LO) / (HI - LO);
      const cr = (p0, p1, p2, p3, t) => p1 + .5 * t * (p2 - p0 + t * (2 * p0 - 5 * p1 + 4 * p2 - p3 + t * (3 * (p1 - p2) + p3 - p0)));
      const nx = Math.ceil(W / STEP) + 1, ny = Math.ceil(H / STEP) + 1, z = new Float32Array(nx * ny), rowsX = new Float32Array(cy * nx);
      for (let j = 0; j < cy; j++) for (let i = 0; i < nx; i++) {          // across first
        const u = i / COARSE + 1, i0 = Math.floor(u), t = u - i0, r = j * cx;
        rowsX[j * nx + i] = cr(g[r + i0 - 1], g[r + i0], g[r + i0 + 1], g[r + Math.min(i0 + 2, cx - 1)], t);
      }
      for (let j = 0; j < ny; j++) {                                        // then down
        const v = j / COARSE + 1, j0 = Math.floor(v), t = v - j0;
        for (let i = 0; i < nx; i++)
          z[j * nx + i] = cr(rowsX[(j0 - 1) * nx + i], rowsX[j0 * nx + i], rowsX[(j0 + 1) * nx + i], rowsX[Math.min(j0 + 2, cy - 1) * nx + i], t);
      }
      const paths = Array.from({ length: LEVELS }, () => new Path2D());
      for (let j = 0; j < ny - 1; j++) for (let i = 0; i < nx - 1; i++) {        // marching squares: the levels each cell spans
        const a = z[j * nx + i], b = z[j * nx + i + 1], e = z[(j + 1) * nx + i + 1], f = z[(j + 1) * nx + i];
        const px = i * STEP, py = j * STEP, hiV = Math.max(a, b, e, f);
        for (let l = Math.max(1, Math.ceil(Math.min(a, b, e, f) * LEVELS)); l < hiV * LEVELS && l < LEVELS; l++) {
          const v = l / LEVELS, p = [];
          if ((a > v) !== (b > v)) p.push(px + STEP * (v - a) / (b - a), py);
          if ((b > v) !== (e > v)) p.push(px + STEP, py + STEP * (v - b) / (e - b));
          if ((f > v) !== (e > v)) p.push(px + STEP * (v - f) / (e - f), py + STEP);
          if ((a > v) !== (f > v)) p.push(px, py + STEP * (v - a) / (f - a));
          for (let n = 0; n + 3 < p.length; n += 4) { paths[l].moveTo(p[n], p[n + 1]); paths[l].lineTo(p[n + 2], p[n + 3]); }
        }
      }
      ctx.clearRect(0, 0, W, H); ctx.lineCap = "round"; ctx.lineJoin = "round";
      ctx.save(); ctx.translate(0, 4); ctx.strokeStyle = light() ? "rgba(245,242,236,.3)" : "rgba(7,9,11,.7)"; ctx.lineWidth = 7;   // a shadow under each line
      for (let l = 1; l < LEVELS; l++) ctx.stroke(paths[l]);
      ctx.restore();
      for (let l = 1; l < LEVELS; l++) { const [col, w] = look(l); ctx.strokeStyle = col; ctx.lineWidth = w; ctx.stroke(paths[l]); }
    }
    function frame(now) {
      raf = 0;
      if (!running || document.hidden) return;
      if (now - last > 66) {                                   // about 15 frames a second: it moves slowly
        clock += Math.min(now - last, 120) / 1000; last = now;
        const t0 = performance.now(); paint();
        slow = performance.now() - t0 > 30 ? slow + 1 : 0;
        if (slow > 5) return;                                 // too much for this device: it stays as it is
      }
      raf = requestAnimationFrame(frame);
    }
    new ResizeObserver(() => { if (c.offsetParent) { size(); paint(); } }).observe(c);
    addEventListener("bt-theme", () => { if (c.offsetParent) paint(); });     // its colours follow the theme
    document.addEventListener("visibilitychange", () => { if (running && !document.hidden && !raf && !still) raf = requestAnimationFrame(frame); });
    let seeded = false;
    return {
      // the new-session screen: the ground flowing (a new one only with each page load: chats and new keep the same)
      on() { if (running) return; running = true; if (!seeded) { reseed(); seeded = true; } size(); paint(); if (!still && !raf) { last = performance.now(); raf = requestAnimationFrame(frame); } },
      // in a chat: the same ground, dim and still, so it costs nothing while you work
      dim() { running = false; if (raf) cancelAnimationFrame(raf); raf = 0; if (!seeded) { reseed(); seeded = true; } size(); paint(); },
      off() { running = false; if (raf) cancelAnimationFrame(raf); raf = 0; },
    };
  })();
  function drawStarts() {
    if (!lastGreet) $("#ag-where-q").textContent = greeting();
    where = accessOf(where);
    const p = where, folder = p.access === "folders", f = p.folders[0];
    const chip = (attr, on, ic, label, sub) => `<button class="wh" ${attr} role="radio" aria-checked="${on}"><span class="ic">${ic}</span><span><b>${esc(label)}</b><span>${esc(sub)}</span></span></button>`;
    $("#ag-starts").innerHTML =
      chip("data-sandbox", p.access === "sandbox", I.box, "Sandbox", "can't see your files") +
      chip("data-open-folder", folder, I.folder, folder && f ? base(f) + (p.folders.length > 1 ? ` +${p.folders.length - 1}` : "") : "A folder…",
           folder && f ? tilde(f) : "pick a project");
  }
  function setWhere(w) { where = w; try { localStorage.setItem("agent.where", JSON.stringify(w)); } catch (_) {} drawStarts(); drawPlace(); if (matchMedia("(hover: hover)").matches) input.focus(); }
  async function newSession(opts) {
    const a = accessOf(opts);
    const { session } = await api("/agent/api/sessions", { access: a.access, folders: a.folders, mode: opts.mode || lastMode(),
                                                          effort: opts.effort || null, style: opts.style || null });
    if (!sessions.some(s => s.id === session.id)) sessions.unshift(session);
    open(session.id, true);
    setTimeout(() => $("#ag-input").focus(), 50);
  }
  function newDialog(startPath, onPick) {
    let path = startPath || info.home, sandbox = false;
    dialog(`<h3>${onPick ? "Choose a folder" : "New session"}</h3>
      <div id="ag-nd-folder" style="display:flex;flex-direction:column;gap:10px;min-height:0">
        <div class="fs"><div class="fs-path"><button class="ib" data-up title="Up">↑</button><input id="ag-nd-path" spellcheck="false"></div><div class="fs-list" id="ag-nd-list"></div></div>
      </div>
      <p class="nd-why" id="ag-nd-why" role="status" hidden></p>
      <div class="acts"><button class="btn" data-close>Cancel</button><button class="btn primary" id="ag-nd-go">${onPick ? "Choose" : "Start"}</button></div>`);
    const load = async p => {
      try {
        const r = await api(`/agent/api/fs?path=${encodeURIComponent(p)}`);
        path = r.path; $("#ag-nd-path").value = r.path;
        // a folder no chat may write in (the whole disk, home, a system folder, one holding keys): said, and not chosen
        const bad = onPick && r.problem;
        $("#ag-nd-why").textContent = bad ? r.problem : ""; $("#ag-nd-why").hidden = !bad; $("#ag-nd-go").disabled = !!bad;
        $("#ag-nd-list").innerHTML = (r.git ? `<p class="dim" style="font-size:12px;margin:8px 12px">git repository</p>` : "") +
          r.dirs.map(d => `<button data-dir="${esc(d)}">${I.folder}${esc(d)}</button>`).join("") || `<p class="dim" style="margin:12px">No folders inside.</p>`;
      } catch (e) { toast(e.message); }
    };
    load(path);
    const body = $("#ag-dlg-body");
    body.onclick = e => {
      const t = e.target.closest("button"); if (!t) return;
      if (t.dataset.dir) load(path.replace(/\/$/, "") + "/" + t.dataset.dir);
      else if (t.dataset.go) load(t.dataset.go);
      else if (t.hasAttribute("data-up")) load(path.replace(/\/[^/]+\/?$/, "") || "/");
      else if (t.id === "ag-nd-go") {
        $("#ag-dlg").close();
        if (onPick) { onPick(sandbox ? { sandbox: true } : { cwd: path }); return; }
        newSession({ cwd: path, sandbox, mode: $("#ag-mode").value }).catch(x => toast(x.message));
      }
    };
    $("#ag-nd-path").onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); load(e.target.value); } };
  }
  /* the message box takes the keys: on opening a chat or the page, with a mouse (a phone's keyboard would jump up), and
     when nothing else that takes typing has them */
  function focusInput() {
    if (!matchMedia("(hover: hover)").matches || input.disabled || input.closest("[hidden]")) return;
    const a = document.activeElement;
    if (a && a !== document.body && a !== input && a.matches("input, textarea, select, [contenteditable], dialog *")) return;
    if (String(getSelection()).length) return;
    input.focus({ preventScroll: true });
  }
  // ---------- opening a session ----------
  function open(id, push) {
    if (id !== S.id) { quiet(); if (LB?.el) lbClose(); setTimeout(() => lbCheck(), 300); }
    if (live.on && S.id && id !== S.id) live.stop();    // live voice belongs to the chat it was started in: leaving it ends it
    setTimeout(viewingTick, 400);                       // this chat is on screen now: no pushes for it
    if (S.stream) S.stream.stop();
    S.stream = null;
    Object.assign(S, { id, meta: {}, events: [], held: [], last: -1, since: 0, busy: false, live: {} });
    loadSubs();
    S.els = new Map(); S.cards = new Map(); S.draft = new Map(); S.reacts = {};
    $("#ag-log").innerHTML = "";
    $("#ag-loading").classList.remove("slow"); $("#ag-load-note").hidden = true;
    $("#ag-loading").hidden = !id;              // till its log comes (a big chat takes a moment): a spinner, after a beat
    $("#ag-log").classList.remove("arrive"); $("#ag-log").classList.toggle("waiting", !!id); S.arrive = !!id;   // held back until its log comes
    if (id) setTimeout(() => { if (S.id === id && S.arrive) { S.arrive = false; $("#ag-log").classList.remove("waiting"); } }, 2500);   // never hidden for long
    stick = true; $("#ag-jump").hidden = true;      // a new log starts at its end
    F.list = []; F.view = null; F.disk = null; F.tabs = []; $("#ag-fp-body").innerHTML = ""; drawFiles();
    // where its files stand on disk, asked now, while its log loads, not after: the Files button shows without a wait
    F.pre = id ? { id, p: api(`/agent/api/sessions/${encodeURIComponent(id)}/files`).catch(() => null) } : null;
    $("#ag-welcome").hidden = !!id; root.classList.toggle("no-session", !id);
    setPad(0);                                   // room held under the last chat's end isn't this one's
    if (!id) {                                          // the mark assembles again, and the screen rises in as a chat does
      const m = $("#ag-welcome .hero-mark"), w = $("#ag-welcome");
      m.classList.remove("play"); w.classList.remove("arrive"); void w.offsetWidth; m.classList.add("play"); w.classList.add("arrive");
    }
    if (id) { lava.off(); requestAnimationFrame(() => lava.dim()); } else requestAnimationFrame(() => lava.on());
    if (push !== false) history.pushState(null, "", id ? `/agent/${encodeURIComponent(id)}` : "/agent");
    root.classList.remove("side-open"); $("#ag-scrim").hidden = true;
    drawSessions();
    drawProcs(); loadProcs();                           // its "N running" pill at once from what's known, then checked
    if (!id) {
      document.title = "Basalt+ · Agent"; drawStarts(); drawPlace();
      S.meta = { mode: lastMode(), effort: localStorage.getItem("agent.effort") || "", style: localStorage.getItem("agent.style") || "" };   // a new session starts as the last one was set
      drawCrumb();                                       // no parent: the message box back, no agent note or breadcrumb
      $("#ag-mode").value = S.meta.mode; $("#ag-mode-pick").dataset.v = S.meta.mode;
      showEffort(S.meta.effort); showStyle(S.meta.style); loadLevels();
      input.placeholder = "";                            // the last chat's guessed next message isn't this one's
      S.busy = false; drawBusy?.();
      setTimeout(() => { if (!S.id && matchMedia("(hover: hover)").matches) input.focus(); }, 30);
      return;
    }
    stick = true;
    setTimeout(focusInput, 60);
    S.tries = { id, t0: performance.now(), lines: [] };
    const tr = S.tries, waitNote = n => { if (S.id !== id || S.tries !== tr) return;
      $("#ag-loading").classList.add("slow");
      $("#ag-load-note").hidden = false;
      if (n) S.stream?.kick();
    };
    setTimeout(() => waitNote(false), 5000); setTimeout(() => waitNote(true), 8000); setTimeout(() => waitNote(true), 16000);
    // the log first by a plain request, whole, and then the stream from its end: a phone (Safari, over the tailnet) could
    // hold the last part of a stream's first big message for many seconds, where a plain answer comes at once
    const go = () => { if (S.id !== id || S.stream) return; tr.lines.push(`stream from ${S.last} at ${Math.round(performance.now() - tr.t0)}ms`); S.stream = listen(); };
    api(`/agent/api/sessions/${encodeURIComponent(id)}`).then(j => {
      if (S.id !== id || S.last >= 0 || !j || !Array.isArray(j.events)) return;
      tr.lines.push(`log loaded at ${Math.round(performance.now() - tr.t0)}ms`);
      onEvent({ kind: "hello", events: j.events, meta: j.meta || {}, now: 0, changed: [], busy: !!j.busy, live: { draft: [], outputs: {} } });
    }, e => tr.lines.push(`log request failed (${e.message})`)).finally(go);
    setTimeout(go, 4000);                                // a plain request slow too: the stream brings it all instead
    const listen = () => stream(() => `/agent/api/sessions/${id}/stream?after=${S.last}${S.since ? `&since=${S.since}` : ""}`, onEvent,
      ok => { connShow(ok); if (!ok) snapChat(id); },
      () => { if (S.id !== id) return; toast("That session no longer exists"); sessions = sessions.filter(x => x.id !== id); open(null, false); history.replaceState(null, "", "/agent"); },
      w => tr.lines.push(w));
  }
  function routeFromPath() {
    const m = location.pathname.match(/^\/agent\/([\w-]+)\/?$/), old0 = new URLSearchParams(location.search).get("s");
    const old = old0 && /^[\w-]+$/.test(old0) ? old0 : null;   // a session id, nothing else
    const id = (m && m[1]) || old;
    if (old) history.replaceState(null, "", `/agent/${encodeURIComponent(old)}`);   // an older ?s= link, tidied
    if (id && id === S.id && S.stream) return;
    open(id || null, false);
  }

  // a web image address the chat has seen: in what a tool brought back, or in what the user sent (rich.js, genui.js)
  const seenImg = new Map();
  window.BImgSeen = u => {
    const k = S.id + " " + u;
    if (seenImg.has(k)) return seenImg.get(k);
    let same = false; try { same = new URL(u, location.href).origin === location.origin; } catch (_) {}
    const ok = same || S.events.some(e => (e.kind === "tool_result" || e.kind === "user") && JSON.stringify(e.content ?? e.text ?? "").includes(u));
    if (ok) seenImg.set(k, ok);              // a miss is asked again: the result that has it may still be coming
    return ok;
  };
  // ---------- events ----------
  function onEvent(ev) {
    snapSoon();
    switch (ev.kind) {
      case "hello":
        if (ev.reset || (S.last >= 0 && ev.events.length && ev.events[0].seq !== S.last + 1)) {   // the log is not the one we had
          $("#ag-log").innerHTML = ""; S.events = []; S.held = []; S.els.clear(); S.cards.clear(); S.last = -1;
        }
        S.since = ev.now;
        setMeta(ev.meta);
        for (const c of ev.changed || []) { const e = S.events.find(x => x.seq === c.seq); if (e) { Object.assign(e, c); redraw(e); } }
        { const cut = !S.events.length && ev.events.length > HOLD_FROM ? holdCut(ev.events, HOLD_PART) : 0;
          ev.events.forEach((e, i) => addEvent(e, i < cut)); }
        F.list = collectFiles(); drawFiles(true); checkDisk(true);
        clearDraft();
        drawQueued(ev.live.queued || { count: 0 });
        if (!S.arrive) $("#ag-loading").hidden = true;   // a first load keeps it till the chat rises in (below)
        $("#ag-load-note").hidden = true; $("#ag-loading").classList.remove("slow");
        if (S.tries && S.tries.id === S.id) {              // a load that took long: how its tries went, to the agent's log
          const took = performance.now() - S.tries.t0, lines = S.tries.lines; S.tries = null;
          if (took > 4000) api("/agent/api/clientlog", { ua: navigator.userAgent, lines: [`chat shown after ${Math.round(took)}ms`, ...lines] }).catch(() => {});
        }
        if (S.arrive) {                                  // the chat's first load: it rises in rather than just appearing,
          S.arrive = false; const lg = $("#ag-log"), at = S.id;    // once its charts and diagrams are drawn (not popping in after)
          const rise = () => {
            if (S.id !== at || !lg.classList.contains("waiting")) return;
            lg.classList.remove("waiting"); $("#ag-loading").hidden = true; log.scrollTop = log.scrollHeight; scrollEnd(true);
            void lg.offsetWidth; lg.classList.add("arrive");
          };
          Promise.race([window.BRich ? BRich.settled() : null, new Promise(ok => setTimeout(ok, 1500))]).then(() => requestAnimationFrame(rise));
        }
        S.live = ev.live.outputs || {};
        for (const [id, text] of Object.entries(S.live)) liveOutput(id, text, true);
        ev.live.draft.forEach((b, i) => draftStart(b._index ?? i, b));
        S.busy = ev.busy;
        drawBusy();
        log.scrollTop = log.scrollHeight;                  // at the end at once, not a frame later
        scrollEnd(true);
        drawn();
        return;
      case "meta": setMeta(ev.meta); return;
      case "btw_delta": btwDelta(ev.id, ev.text); return;
      case "rewound": open(S.id, false); return;
      case "open_file": if (ev.path) showFile(ev.path); return;     // the agent opened a file it made, for you to see         // edited or retried, here or on another device: drawn again
      case "update": {
        const e = S.events.find(x => x.seq === ev.seq);
        if (e) { Object.assign(e, ev.data); redraw(e); }
        return;
      }
      case "block_start": draftStart(ev.index, ev.block); return;
      case "delta": draftDelta(ev.index, ev.type, ev.text); ctxLive(ev.text); if (live.on && ev.type === "text") live.feed(ev.text); return;
      case "block_stop": {               // thinking done, the reply goes on: the card stops its clock
        const x = S.draft.get(ev.index);
        if (x && x.el.classList.contains("think")) {
          x.el._stopClock?.();
          if (ev.seconds != null) { x.el.querySelector(".tm").textContent = dur(ev.seconds); x.el.dataset.secs = ev.seconds; }
          x.el.classList.remove("live"); x.el.querySelector(".lbl").textContent = "Thought";
          const st = x.el.querySelector(".st"); st.className = "st ok"; st.innerHTML = `<svg viewBox="0 0 16 16"><path d="m3.5 8.5 3 3 6-7"/></svg>`;
          thinkPreview(x.el);
        } else if (x && live.on) live.flush(false, true);   // its words are done (a tool or thinking comes next): said now, not when that ends
        return;
      }
      case "draft_clear": clearDraft(); S.phase = ""; ctxStream = 0; if (live.on) live.flush(); return;
      case "tool_start": { const c = S.cards.get(ev.id); if (c) setStatus(c, "run"); return; }
      case "tool_output": liveOutput(ev.id, ev.text); return;
      case "tool_done": return;
      case "queued": drawQueued(ev); if (live.on) live.onQueued(ev); return;
      case "subagent": { const c = S.cards.get(ev.id); if (c) { agentLink(c, ev.session); if (!c.querySelector(":scope > .tbody").hidden) agentSteps(c); } return; }
      default:
        if (typeof ev.seq === "number") { if (ev.kind === "error") sfx.play("error"); addEvent(ev); }
    }
  }
  // the /goal banner: the goal, its round, and a stop; after it ends, how it ended, until the next message
  function drawGoal() {
    const g = S.meta.goal, bar = $("#ag-goal");
    const show = g && (g.status === "active" || g.status === "waiting" || ((g.status === "met" || g.status === "capped") && Date.now() / 1000 - (g.done || g.t || 0) < 3600 && !S.meta.parent));
    bar.hidden = !show;
    if (!show) return;
    const word = { active: g.round ? `round ${g.round}` : "starting", waiting: "waiting for you", met: `met in ${Math.max(1, g.round || 0)} round${Math.max(1, g.round || 0) === 1 ? "" : "s"}`, capped: `stopped after ${g.max} rounds`, stopped: "stopped" }[g.status] || g.status;
    bar.className = `goal-bar ${g.status}`;
    bar.innerHTML = `<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="6"/><circle cx="8" cy="8" r="3"/><circle cx="8" cy="8" r=".6" fill="currentColor"/></svg>`
      + `<span class="gt" title="${esc(g.text)}"><b>Goal</b> ${esc(g.text)}</span><span class="gs">${esc(word)}</span>`
      + (g.status === "active" || g.status === "waiting" ? `<button type="button" class="ib" id="ag-goal-stop" aria-label="Stop goal" title="Stop goal"><svg viewBox="0 0 16 16"><path d="m4.5 4.5 7 7M11.5 4.5l-7 7"/></svg></button>` : `<button type="button" class="ib" id="ag-goal-x" aria-label="Hide"><svg viewBox="0 0 16 16"><path d="m4.5 4.5 7 7M11.5 4.5l-7 7"/></svg></button>`);
    const stop = $("#ag-goal-stop"), x = $("#ag-goal-x");
    if (stop) stop.onclick = () => api(`/agent/api/sessions/${S.id}/goal`, { stop: true }).catch(e => toast(e.message));
    if (x) x.onclick = () => { bar.hidden = true; };
  }
  function setMeta(m) {
    if (S.meta && (m.context_used !== S.meta.context_used || m.compact_at !== S.meta.compact_at)) contextChanged();
    const was = S.meta || {};
    S.meta = m || {};
    const busy = S.meta.state && S.meta.state !== "idle";
    if (S.metaId === S.id && m && m !== was) {
      if (!was.waiting && m.waiting) sfx.play("ask");
      else if (S.busy && !busy && !m.waiting) sfx.play("done");
    }
    if (S.busy && !busy && S.metaId === S.id) { if (live.on) live.turnEnded(); else voice.turnEnded(); }
    if (!S.busy && busy && S.metaId === S.id && live.on) live.turnStarted();   // a new reply, however it was asked: it's spoken
    S.metaId = S.id;
    S.busy = busy;
    if ((was.auto_effort || "") !== (S.meta.auto_effort || "")) $("#ag-effort")._paint?.();
    if (document.activeElement !== $("#ag-title")) $("#ag-title").value = S.meta.title || "New session";
    document.title = S.meta.title || "Session";
    // the folder, under the title; not for a sandbox (the place button below says so) or a subagent (its chat's place)
    $("#ag-where").textContent = "";                    // no folder under the title: the access picker says where it works
    drawCrumb();
    drawPlace();
    drawGoal();
    // no "working / running tools / waiting for you" under the title: the chat and its sidebar dot already show it
    const mode = S.meta.mode === "acceptEdits" ? "auto" : S.meta.mode || "default";
    $("#ag-mode").value = mode; $("#ag-mode-pick").dataset.v = mode;
    showEffort(S.meta.effort || ""); showStyle(S.meta.style);
    $("#ag-input").placeholder = !S.busy && S.meta.suggest ? S.meta.suggest : "";   // the guessed next message, greyed: → takes it
    drawTodos(S.meta.todos);
    const used = S.meta.context_used || 0, max = ctxMax(S.meta.model);
    const pct = max ? Math.min(100, used * 100 / max) : 0;
    $("#ag-ctx").hidden = !used;
    $("#ag-ctx .n").textContent = max ? `${pct > 0 && pct < 1 ? 1 : Math.round(pct)}%`          // the share; the size is in the tooltip
      : used >= 1000 ? `${Math.round(used / 1000)}k` : used;
    $("#ag-ctx").classList.toggle("hi", pct > 70);
    $("#ag-ctx").title = max ? `${num(used)} of ${num(max)} tokens of context (${pct.toFixed(0)}%); it is summarized near the limit` : `${num(used)} tokens of context`;
    drawBusy();
  }
  function ctxMax(model) {
    const m = info.models.find(x => x.status?.value === "loaded") || info.models.find(x => x.id === model) || {};
    return m.context_length || (m.meta && m.meta.n_ctx) || 0;
  }
  function sendState() {         // the send button, from the box alone: what typing changes
    const empty = !$("#ag-input").value.trim() && !atts.length && !quotes.some(q => q.reply.trim());
    const on = root.classList.contains("living");          // live: the button is its X, to end it
    // nothing typed: live voice in the send button's place; not while a reply is written (Stop and the mic are enough),
    // but on while live voice itself is (its X ends it)
    const talk = empty && $("#ag-live").dataset.ok === "1" && (!S.busy || on);
    $("#ag-live").setAttribute("aria-label", on ? "End live voice" : "Live voice");
    // live: the orb interrupts, the X ends; something typed while it works: Send in Stop's place (Esc still stops)
    $("#ag-stop").hidden = on || !S.busy || !empty;
    $("#ag-live").hidden = !talk;
    $("#ag-send").hidden = (S.busy && empty) || talk;
    $("#ag-send").classList.toggle("idle", empty);          // orange once there is something to send
  }
  /* the loader: the Basalt mark from the start screen, its ring of stones lighting one after another around the ember */
  queueMicrotask(() => { $("#ag-loading").innerHTML = LOGO_SPIN; });
  const LOGO_SPIN = (() => {
    const ring = [["24.21,10.40 31.22,14.45 31.22,22.55 24.21,26.60 17.19,22.55 17.19,14.45"], ["39.79,10.40 46.81,14.45 46.81,22.55 39.79,26.60 32.78,22.55 32.78,14.45"],
      ["47.59,23.90 54.60,27.95 54.60,36.05 47.59,40.10 40.57,36.05 40.57,27.95"], ["39.79,37.40 46.81,41.45 46.81,49.55 39.79,53.60 32.78,49.55 32.78,41.45"],
      ["24.21,37.40 31.22,41.45 31.22,49.55 24.21,53.60 17.19,49.55 17.19,41.45"], ["16.41,23.90 23.43,27.95 23.43,36.05 16.41,40.10 9.40,36.05 9.40,27.95"]];
    return `<svg class="logo-spin" viewBox="8 9 48 46" aria-hidden="true">${ring.map((p, i) => `<polygon class="ls" style="--i:${i}" points="${p}"/>`).join("")}`
      + `<polygon class="lc" points="32.00,23.90 39.01,27.95 39.01,36.05 32.00,40.10 24.99,36.05 24.99,27.95"/></svg>`;
  })();
  // every spinning mark keeps one beat: a new one (the next step's, "Reading") joins the page's clock, not starting over
  new MutationObserver(ms => {
    for (const m of ms) for (const n of m.addedNodes) {
      if (n.nodeType !== 1) continue;
      for (const sv of n.matches(".logo-spin") ? [n] : n.querySelectorAll(".logo-spin"))
        for (const an of sv.getAnimations({ subtree: true })) if (an.animationName === "ls-step" || an.animationName === "ls-core") an.startTime = 0;
    }
  }).observe(root, { childList: true, subtree: true });
  /* speeds while it works, from Basalt's own /slots: while the model reads the prompt, how far and how fast (on the
     "Reading" row); while it thinks, how fast it writes (on the live Thought card) */
  let ppTimer = 0, ppLast = null, ppSeen = 0, ppSkew = 0;
  function ppStop() { clearInterval(ppTimer); ppTimer = 0; ppLast = null; document.querySelectorAll("#ag-log .working .wpp, #ag-log .think .tg").forEach(x => x.remove()); }
  async function ppTick() {
    if (!S.busy) return ppStop();
    let rows;
    try {
      const res = await fetch("/slots", { cache: "no-store" }), at = Date.now() / 1000;
      // this device's clock may be off from the server's (a phone, another computer): its Date header says by how much
      const sv = Date.parse(res.headers.get("Date") || "") / 1000;
      if (sv) { const off = sv + 0.5 - at; ppSkew = Math.abs(off - ppSkew) > 2 ? off : ppSkew; }
      rows = await res.json();
    } catch (_) { return; }
    rows = Array.isArray(rows) ? rows : [];
    // this chat's request: the one that started as its "Reading" began (other chats may be running at the same time)
    const t0 = (S.reqT0 || 0) + ppSkew;
    const ours = st => rows.filter(x => x.state === st && x.started && Math.abs(x.started - t0) < 5)
      .sort((a, b) => Math.abs(a.started - t0) - Math.abs(b.started - t0))[0];
    const w = $("#ag-log .working"), r = ours("prefill"), d = ours("decoding");
    const reading = w && w.querySelector(".wt")?.textContent === "Reading";
    // "Prefill" as the Console shows it: a read of MIN_READ new tokens or more has a speed worth showing; a mostly cached
    // read shows the last real one's. Any finished read seen here (any chat) is remembered, across reloads.
    const MIN_READ = 512, newOf = x => Math.max(0, (x.prompt_tokens || 0) - (x.reused || 0));
    for (const x of rows) if (x.prompt_ms > 0 && newOf(x) >= MIN_READ && x.started && x.started !== ppSeen) {
      ppSeen = x.started; try { localStorage.setItem("ag-prefill", String(Math.round(newOf(x) / (x.prompt_ms / 1000)))); } catch (_) {}
    }
    const last = +localStorage.getItem("ag-prefill") || 0, rateTxt = n => `${kfmt(Math.round(n))} tok/s`;   // the bar already says Reading
    let pp = w?.querySelector(".wpp"), text = "", pct = null;
    if (reading && r && r.prompt_tokens) {
      const base = r.reused || 0, done = Math.max(0, (r.prefill_done || 0) - base), total = Math.max(1, r.prompt_tokens - base);
      const secs = Date.now() / 1000 + ppSkew - (r.started || 0), rate = done > 0 && secs > 0.05 ? done / secs : 0;
      if (total >= MIN_READ && r.prefill_done == null) text = `${kfmt(total)} tokens`;   // no progress reported yet
      else if (total >= MIN_READ) { text = `${kfmt(done)} of ${kfmt(total)}${rate ? ` · ${rateTxt(rate)}` : ""}`; pct = Math.min(100, 100 * done / total); }
    }
    const read = d && d.prompt_ms > 0 && newOf(d) >= MIN_READ ? { n: newOf(d), rate: newOf(d) / (d.prompt_ms / 1000) } : null;
    if (reading && !text) text = read ? `${kfmt(read.n)} · ${rateTxt(read.rate)}` : "";
    if (w) { if (pct == null) w.style.removeProperty("--pp"); else w.style.setProperty("--pp", pct.toFixed(1) + "%"); w.classList.toggle("ag-pp", pct != null); }
    if (text) { if (!pp) { pp = document.createElement("span"); pp.className = "wpp"; w.append(pp); } if (pp.textContent !== text) pp.textContent = text; }
    else pp?.remove();
    const live = [...document.querySelectorAll("#ag-log .think.live")].pop();
    let tg = live?.querySelector(".tg");
    if (live && d && d.tok_s) {
      if (!tg) { tg = document.createElement("span"); tg.className = "tg"; live.querySelector("summary .tm")?.before(tg); }
      const t = `${num(Math.round(d.tok_s))} tok/s`;
      if (tg.textContent !== t) tg.textContent = t;
    } else tg?.remove();
  }

  function drawBusy() {
    awake.sync();                              // a reply being worked on keeps the screen on too
    regroup();
    if (S.busy && !ppTimer) { ppTick(); ppTimer = setInterval(ppTick, 200); } else if (!S.busy && ppTimer) ppStop();
    if (!S.busy) $("#ag-log").querySelectorAll(".tool .st.run").forEach(st => setStatus(st.closest(".tool"), "stop"));  // cut off
    $("#ag-stop").hidden = !S.busy;
    $("#ag-todos").classList.toggle("live", !!S.busy);   // the task line moves while the agent works
    if (!S.busy) { stopDone(); setTimeout(() => lbCheck(), 600); }   // closed as the turn ends, unless kept open
    hum?.sync();
    sendState();
    let w = $("#ag-log .working");
    // not while a tool card already spins for the work under way
    const show = S.busy && !S.draft.size && !S.meta.waiting && !(S.meta.state === "tools" && $("#ag-log .tool .st.run"));
    if (show && !w) { w = document.createElement("div"); w.className = "working"; $("#ag-log").append(w); }
    if (w) {
      if (!show) w.remove();
      else {
        const say = { tools: "Running tools…", compacting: "Summarizing the conversation…" }[S.meta.state] || (S.phase === "thinking" ? "Thinking…" : "Reading");   // before its first word: the model reading the chat
        if (!w.firstChild) w.innerHTML = `${LOGO_SPIN}<span class="wt"></span>`;   // drawn once: redrawing would restart the animation
        const wt = w.querySelector(".wt");
        if (wt.textContent !== say) {
          if (say === "Reading") { S.reqT0 = Date.now() / 1000; w.querySelector(".wpp")?.remove(); }   // a model call begins: its own request, found by when it started
          wt.textContent = say;
        }
        $("#ag-log").append(w);
      }
    }
    drawSessions();
  }

  /* steps taken back to back, folded into one line ("Thought · ran 2 commands · edited 1 file") that opens them; the run
     under way stays open */
  const condense = true;
  try { localStorage.removeItem("agent.condense"); } catch (_) {}
  const foldOpen = new WeakSet();               // runs opened by a click, known by their first step
  const foldShut = new WeakSet();               // steps under way, folded by a click on their summary line
  let foldSolo = null;                          // Folded: the steps under way, shown as their latest alone
  // a click on that one line (or "Reading" in its place) opens them all, the summary line above to fold them again
  root.addEventListener("click", e => {
    const run = foldSolo, hit = e.target.closest?.(".tool > .th, .think > summary, #ag-log > .working");
    if (!run || !hit) return;
    const el = hit.closest(".tool, .think, .working");
    if (!el.classList.contains("working") && !run.includes(el)) return;
    e.preventDefault(); e.stopPropagation();
    // the summary line takes the clicked line's place, the steps open down from it
    foldOpen.add(run[0]); stick = false; keepPlace(el, fold, () => run[0].previousElementSibling?.classList.contains("stepsum") ? run[0].previousElementSibling : el);
  }, true);
  // a fold opened or closed by a click: the line clicked stays where it was on screen, the chat doesn't jump around it
  // Near the chat's end a fold closing leaves too little below to scroll to: room is held at the bottom for it,
  // given back when the chat next grows
  function keepPlace(el, change, then) {
    const log = $("#ag-log"), y = el.getBoundingClientRect().top;
    change();
    if (then) el = then();
    if (!el?.offsetParent) return;
    const want = log.scrollTop + el.getBoundingClientRect().top - y, max = log.scrollHeight - log.clientHeight;
    if (want > max) setPad(padOf() + want - max);
    log.scrollTop = want;
    trimPad();
  }
  // room held under the chat's end so a fold closed there stays put: it's given back only where it's out of view (below
  // the screen), as the chat grows into it or you scroll up, never pulling what you're looking at down
  const padOf = () => +$("#ag-log").dataset.pad || 0;
  function setPad(px) {
    const log = $("#ag-log"); px = Math.max(0, Math.round(px));
    log.style.paddingBottom = ""; if (!px) { delete log.dataset.pad; return; }
    log.dataset.pad = px; log.style.paddingBottom = `${parseFloat(getComputedStyle(log).paddingBottom) + px}px`;
  }
  function trimPad() {
    const log = $("#ag-log"), pad = padOf();
    if (!pad) return;
    const below = log.scrollHeight - log.scrollTop - log.clientHeight;   // what's past the screen's bottom
    if (below > 0) setPad(pad - Math.min(pad, below));
  }
  let foldQ = 0;
  // what fold() itself changes (classes, the groups' buttons) is not news to fold again: dropped as it finishes
  // before the next paint (a microtask, not a frame): a new step never shows unfolded for a moment
  function regroup() { if (!foldQ) { foldQ = 1; queueMicrotask(() => { foldQ = 0; fold(); markAgents(); foldWatch?.takeRecords(); }); } }
  // an agent it started is never folded away with the reads and searches: its card is the way into that agent's chat
  const isStep = el => el.matches(".think, .tool, .procc, .think-switch") && !el.classList.contains("stepsum") && !el.classList.contains("perm");
  function stepRuns() {
    const runs = []; let run = [];
    const end = () => { if (run.length) runs.push(run); run = []; };
    for (const top of $("#ag-log").children) {
      for (const el of top.classList.contains("turn") ? top.children : [top]) {
        if (el.classList.contains("stepsum") || el.hidden || el.classList.contains("perm")) continue;
        if (isStep(el)) run.push(el); else end();
      }
    }
    end();
    return runs;
  }
  function stepWords(run) {
    const n = {}, files = { edit: new Set(), read: new Set() }, order = []; let thought = 0; const lvls = [];
    const add = (k, v = 1) => { if (!(k in n)) { order.push(k); n[k] = 0; } n[k] += v; };
    for (const el of run) {
      if (el.classList.contains("think")) { add("think"); thought += +el.dataset.secs || 0; continue; }
      if (el.classList.contains("procc")) continue;
      if (el.dataset.ev) { add("ev:" + el.dataset.ev); continue; }
      if (el.classList.contains("think-switch")) { if (el.dataset.lv && el.dataset.lv !== lvls.at(-1)) lvls.push(el.dataset.lv); add("level", 0); continue; }
      const name = el.dataset.name || "", what = el.querySelector(".ts")?.textContent || "";
      if (/^(Edit|Write|MultiEdit|NotebookEdit|ApplyPatch)$/.test(name)) { files.edit.add(what); add("edit", 0); }
      else if (name === "Read") { files.read.add(what); add("read", 0); }
      else if (name === "Bash") add(el._input?.run_in_background ? "bg" : "bash");
      else if (name === "Grep") add("search");
      else if (name === "Glob") add("list");
      else if (name === "WebSearch") add("web");
      else if (name === "WebFetch") add("fetch");
      else if (name === "Agent") { add("agent"); if (el._agentRun) n.agentrun = (n.agentrun || 0) + 1; }   // not a word of its own: it turns "ran" into "running"
      else if (name === "TodoWrite") add("todo");
      else if (name === "AskUserQuestion") add("ask", (el._input?.questions || []).length || 1);
      else if (name === "ExitPlanMode") add("plan");
      else if (name === "BashOutput") add("peek");
      else if (name === "KillShell") add("kill");
      else if (name === "Skill") add("skill");
      else if (name === "SessionSearch" || name === "SessionRead") add("past");
      else if (name === "Memory") add(el._input?.action === "save" ? "remember" : el._input?.action === "delete" ? "forget" : "recall");
      else if (name === "RenameSession") add("rename");
      else if (name === "Cd") add("cd");
      else if (name === "OpenFile") add("open");
      else if (name === "Wait") add("wait");
      else if (name === "Worktree") add("tree");
      else add("tool:" + name);
    }
    const pl = (k, one, many) => k === 1 ? one : many.replace("#", k);
    return order.map(k => ({
      "ev:restart": "restarted", "ev:pause": "paused", "ev:review": "reviewed the changes", "ev:review-run": "reviewing the changes…", "ev:goal": pl(n["ev:goal"], "checked the goal", "checked the goal # times"), "ev:sub": pl(n["ev:sub"], "a subagent finished", "# subagents finished"), "ev:bg": pl(n["ev:bg"], "a task finished", "# tasks finished"),
      level: "thinking " + lvls.map(v => v === "none" ? "off" : THINK_WORD[v] || v).join(" → "),
      think: "thought",   /* its time is in the line's total, at the end */ bg: pl(n.bg, "started a background task", "started # background tasks"),
      edit: pl(files.edit.size, "edited 1 file", "edited # files"), read: pl(files.read.size, "read 1 file", "read # files"),
      bash: pl(n.bash, "ran a command", "ran # commands"), search: pl(n.search, "searched files", "searched files # times"), list: pl(n.list, "listed files", "listed files # times"),
      web: pl(n.web, "searched the web", "searched the web # times"), fetch: pl(n.fetch, "opened a web page", "opened # web pages"),
      agent: n.agentrun ? pl(n.agent, "running an agent…", "running # agents…") : pl(n.agent, "ran an agent", "ran # agents"), todo: "updated the tasks",
      ask: pl(n.ask, "asked a question", "asked # questions"), plan: "proposed a plan",
      peek: pl(n.peek, "checked a background task", "checked background tasks # times"),
      kill: pl(n.kill, "stopped a background task", "stopped # background tasks"),
      skill: pl(n.skill, "used a skill", "used # skills"), past: "looked through past chats", remember: pl(n.remember, "saved a memory", "saved # memories"), forget: "forgot a memory", recall: "checked memories", rename: "named the chat", cd: "changed folder", open: pl(n.open, "opened a file", "opened # files"), wait: "waited", tree: "used a branch copy",
    }[k] || (k.startsWith("tool:") ? `used ${k.slice(5)}` : k))).map((w, i) => i ? w : w[0].toUpperCase() + w.slice(1))
      .map(w => { const k = w.indexOf(" "); return k < 0 ? `<b>${esc(w)}</b>` : `<b>${esc(w.slice(0, k))}</b>${esc(w.slice(k))}`; }).join(" · ");
  }
  // a step's time: its seconds once done, else how long it has been going; a folded stack's, all of its steps' together
  function stepSecs(el) {
    if (el._agentSecs != null) return el._agentSecs;   // an agent's own time (agentClocks)
    if (el.dataset.secs) return +el.dataset.secs;
    return el._t0 && el.querySelector(":scope > .th .st.run, :scope > summary .st:not(.ok)") ? (Date.now() - el._t0) / 1000 : 0;
  }
  function runSecs(run) {                // steps one after another add up; those of one reply ran side by side: the longest
    let total = 0; const grp = new Map();
    for (const el of run) { const n = stepSecs(el); if (el._grp == null) total += n; else grp.set(el._grp, Math.max(grp.get(el._grp) || 0, n)); }
    for (const n of grp.values()) total += n;
    return total;
  }
  function sumTime(sum) {
    const total = runSecs(sum._run || []);
    const txt = [sum._ft, dur(total)].filter(Boolean).join(" · "), tm = sum.querySelector(".tm");
    if (tm.textContent !== txt) tm.textContent = txt;
  }
  setInterval(() => {                     // the clocks of steps under way, and of the stacks they're folded into
    const log = $("#ag-log"); if (!log || !S.busy) return;
    for (const c of log.querySelectorAll(".tool:not(.stepsum)")) {
      if (!c._t0 || c.dataset.bg || c._agentSecs != null || !c.querySelector(":scope > .th > .st.run")) continue;
      const t = c.querySelector(":scope > .th > .tm"), n = (Date.now() - c._t0) / 1000;
      if (t && (c._clock || !t.textContent)) { c._clock = true; t.textContent = dur(n); }
    }
    log.querySelectorAll(".stepsum").forEach(sumTime);
    soloTime();
  }, 1000);
  function soloTime() {
    if (!foldSolo) return;
    const t = foldSolo.at(-1)?.querySelector(":scope > .th > .tt, :scope > summary > .tt"); if (!t) return;
    const txt = dur(runSecs(foldSolo)); if (t.textContent !== txt) t.textContent = txt;
  }
  function fold() {
    const log = $("#ag-log");
    log.querySelectorAll(":scope .stepsum").forEach(x => x._seen = false);
    const runs = condense ? stepRuns() : [];
    foldSolo = null;
    if (!S.busy || localStorage.getItem("ag-steps") !== "folded") log.querySelectorAll(".solo-last").forEach(x => x.classList.remove("solo-last"));
    runs.forEach((run, i) => {
      // the steps under way: open, to watch. Settings › Chat › Folded: only the latest shows (or "Reading" in its place),
      // and the summary line comes once they're done
      const under = S.busy && i === runs.length - 1, live = under && (localStorage.getItem("ag-steps") !== "folded" || run.some(el => el.dataset.name === "Agent"));
      const first = run[0];
      let sum = first.previousElementSibling?.classList.contains("stepsum") ? first.previousElementSibling : null;
      if (under && !live && !foldOpen.has(first)) {      // opened by a click: shown in full, under their summary line
        if (sum) { sum.hidden = true; sum._seen = true; sum._run = run; }
        foldSolo = run;
        const w = log.querySelector(":scope > .working");
        run.forEach((el, k) => el.classList.toggle("folded", !!w || k < run.length - 1));
        // the one step shown stands for them all: its clock is their time together, going on from step to step
        log.querySelectorAll(".solo-last").forEach(x => x !== run.at(-1) && x.classList.remove("solo-last"));
        const last = run.at(-1), head = last.querySelector(":scope > .th, :scope > summary");
        last.classList.add("solo-last");
        if (head && !head.querySelector(":scope > .tt")) head.append(frag(`<span class="tt"></span>`));
        soloTime();
        return;
      }
      if (sum?.hidden) sum.hidden = false;
      if (run.length < 2) { if (sum) { sum.hidden = true; sum._seen = true; } run.forEach(el => el.classList.remove("folded")); return; }
      if (!sum) {
        sum = document.createElement("div");
        sum.className = "tool stepsum";
        sum.innerHTML = `<button class="th" type="button" aria-expanded="false"><span class="tic"><svg viewBox="0 0 16 16"><path d="M3 4.5h10M3 8h10M3 11.5h6"/></svg></span><span class="ts"></span><span class="tm"></span></button>`;
        sum.querySelector(".th").onclick = () => {
          const f = sum._run?.[0]; if (!f) return;
          const set = sum._live ? foldShut : foldOpen;   // under way they show open: a click folds them
          if (set.has(f)) set.delete(f); else set.add(f);
          stick = false; touched?.(); keepPlace(sum, fold);
        };
        first.before(sum);
      }
      sum._seen = true; sum._run = run; sum._live = live;   // under way: its line shows over them too, with their time so far
      const open = live ? !foldShut.has(first) : foldOpen.has(first), failed = run.filter(el => el.querySelector(":scope > .th > .st.err")).length;
      // only on a change: rewriting it under a click would swallow the click
      const words = stepWords(run), ts = sum.querySelector(".ts"), tm = sum.querySelector(".tm"), ft = failed ? `${failed} failed` : "";
      if (sum._words !== words) { sum._words = words; ts.innerHTML = words; }
      sum._ft = ft; sumTime(sum);
      sum.classList.toggle("has-err", !!failed);
      sum.querySelector(".th").setAttribute("aria-expanded", String(open));
      run.forEach(el => el.classList.toggle("folded", !open));
    });
    log.querySelectorAll(":scope .stepsum").forEach(x => { if (!x._seen) { (x._run || []).forEach(el => el.classList.remove("folded")); x.remove(); } });
    if (!condense) log.querySelectorAll(".folded").forEach(el => el.classList.remove("folded"));
  }
  // folding reads only the log's rows (and a turn's): which there are, and their class and hidden; what streams inside
  // a row (its words, a tool's output, a spinner) changes none of that, and is most of what changes
  const rowLevel = el => el && (el.id === "ag-log" || el.classList?.contains("turn"));
  const foldWatch = new MutationObserver(ms => {
    if (ms.some(m => m.type === "childList" ? rowLevel(m.target) : rowLevel(m.target.parentElement) && !m.target.classList.contains("stepsum"))) regroup();
  });
  foldWatch.observe($("#ag-log"), { childList: true, subtree: true, attributes: true, attributeFilter: ["class", "hidden"] });
  function addEvent(e, hold) {
    if (e.seq <= S.last && S.events.some(x => x.seq === e.seq)) return;
    S.last = Math.max(S.last, e.seq);
    S.events.push(e);
    if (hold) {                                          // an older part of a long chat: drawn once scrolled up to (drawHeld)
      if (e.kind === "react") S.reacts[e.target] = e.emoji || null;
      if (e.kind === "tool_result") filesChanged(e);
      S.held.push(e);
      return;
    }
    if (e.kind === "user") lockStyle();
    if (e.kind === "tool_result") filesChanged(e);
    // voice mode: its words before a step are read now, while it works (not a reply loaded from the past)
    if (e.kind === "assistant" && e.t && Date.now() / 1000 - e.t < 60 && S.busy && (e.content || []).some(b => b.type === "tool_use")) {
      const md = (e.content || []).filter(b => b.type === "text" && b.text?.trim()).map(b => b.text).join("\n\n");
      try { if (md && !live.on && voice.speak()) tts.step(e.seq, md); } catch (_) {}
    }
    if (e.kind !== "state") contextChanged();
    const el = render(e);
    if (el) {
      S.els.set(e.seq, el);
      const w = $("#ag-log .working");
      $("#ag-log").insertBefore(el, $("#ag-draft") || w || null);
      trimPad();                                         // room held for a closed fold: given back as the chat grows into it
    }
    scrollEnd();
  }
  // a long chat opens on its newest part: drawing thousands of steps at once holds a phone up for seconds. The rest is
  // drawn a part at a time as the chat is scrolled up to it, each cut at a message of the user's, so a reply's steps
  // come with their results
  const HOLD_FROM = 150, HOLD_PART = 100;
  const holdCut = (evs, n) => { let i = Math.max(0, evs.length - n); while (i > 0 && evs[i].kind !== "user") i--; return i; };
  function drawHeld(all) {
    if (!S.held?.length) return;
    const part = S.held.splice(all ? 0 : holdCut(S.held, HOLD_PART)), lg = $("#ag-log");
    const h0 = lg.scrollHeight, top0 = lg.scrollTop, first = lg.firstChild;
    for (const e of part) { const el = render(e); if (el) { S.els.set(e.seq, el); lg.insertBefore(el, first); } }
    lg.scrollTop = top0 + (lg.scrollHeight - h0);      // what was on screen stays put
  }
  function redraw(e) {
    if (e.kind === "proc") { render(e); return; }   // no step of its own: its Run step takes the news
    const old = S.els.get(e.seq);
    if (!old) return;
    if (e.kind === "assistant") return;
    const el = render(e);
    if (el) { old.replaceWith(el); S.els.set(e.seq, el); } else old.remove();
  }
  // ---------- reactions: an emoji on a reply; the agent answers it (agent.react) ----------
  const REACTS = ["👍", "👎", "❤️", "😂", "🤔", "🎉", "👀", "🙏"];
  const reactHtml = seq => reactBtn((S.reacts || {})[seq], `data-react-pick="${seq}"`);
  const reactBtn = (r, attr) => r ? `<button class="react-chip" ${attr} title="Your reaction: click to change or remove">${esc(r)}</button>`
      : `<button class="ib react-add" ${attr} title="React" aria-label="React"><svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="6"/><path d="M5.6 9.6c.6.9 1.4 1.3 2.4 1.3s1.8-.4 2.4-1.3"/><circle cx="6" cy="6.6" r=".5" fill="currentColor"/><circle cx="10" cy="6.6" r=".5" fill="currentColor"/></svg></button>`;
  function reactPicker(btn) {
    const seq = +btn.dataset.reactPick, cur = (S.reacts || {})[seq];
    emojiPop(btn, cur, async emoji => {
      S.reacts[seq] = emoji; $(`#ag-log [data-react="${seq}"]`).innerHTML = reactHtml(seq);
      stick = true;
      try { await api(`/agent/api/sessions/${S.id}/react`, { seq, emoji }); } catch (y) { S.reacts[seq] = cur || null; $(`#ag-log [data-react="${seq}"]`).innerHTML = reactHtml(seq); toast(y.message); }
    });
  }
  /* the reactions menu above a button: pick(emoji), or pick(null) to take it back (the one already chosen, again) */
  function emojiPop(btn, cur, pick) {
    document.querySelector(".react-pop")?.remove();
    const pop = frag(`<div class="react-pop" role="menu">${REACTS.map(r => `<button type="button" role="menuitem" class="${r === cur ? "on" : ""}" data-r="${r}">${r}</button>`).join("")}${cur ? `<button type="button" class="rm" data-r="" title="Remove">✕</button>` : ""}</div>`);
    (btn.closest("dialog") || document.body).append(pop);      // in an open dialog, on top with it
    const b = btn.getBoundingClientRect(), w = pop.offsetWidth;
    pop.style.left = Math.max(8, Math.min(innerWidth - w - 8, b.left - 6)) + "px";
    pop.style.top = (b.top - pop.offsetHeight - 6 < 8 ? b.bottom + 6 : b.top - pop.offsetHeight - 6) + "px";
    const close = ev => { if (!pop.contains(ev.target) && ev.target !== btn) { pop.remove(); document.removeEventListener("pointerdown", close, true); } };
    document.addEventListener("pointerdown", close, true);
    const esc_ = ev => { if (ev.key === "Escape") { pop.remove(); document.removeEventListener("keydown", esc_, true); } };
    document.addEventListener("keydown", esc_, true);
    pop.querySelector("button").focus();
    pop.onclick = async ev => {
      const x = ev.target.closest("[data-r]"); if (!x) return;
      pop.remove(); document.removeEventListener("pointerdown", close, true);
      pick(x.dataset.r && x.dataset.r !== cur ? x.dataset.r : null);
    };
  }
  function frag(html) { const d = document.createElement("div"); d.innerHTML = html.trim(); return d.firstElementChild; }

  // when a message was sent: the time today; the date too before that
  function when(t) {
    const d = new Date(t * 1000), now = new Date(), hm = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit", second: "2-digit" });
    if (d.toDateString() === now.toDateString()) return hm;
    const y = new Date(now); y.setDate(now.getDate() - 1);
    if (d.toDateString() === y.toDateString()) return `Yesterday ${hm}`;
    return d.toLocaleDateString([], { month: "short", day: "numeric", ...(d.getFullYear() !== now.getFullYear() ? { year: "numeric" } : {}) }) + `, ${hm}`;
  }
  const fullTime = t => new Date(t * 1000).toLocaleString([], { dateStyle: "full", timeStyle: "short" });
  function render(e) {
    switch (e.kind) {
      case "user": {
        // in a subagent's session, what the agent that started it sent: its brief (the first message, in older logs)
        if (e.brief || (S.meta.parent && !S.events.some(x => x.kind === "user" && x.seq < e.seq)))
          return frag(`<div class="brief"><div class="bh">${I.agent}<b>Brief from ${esc(parentTitle())}</b></div><div class="md">${mdRender(e.text || "")}</div></div>`);
        const saved = (e.files || []).filter(f => f.image);        // each picture's saved copy, in order (newer messages)
        const imgs = (e.images || []).map((im, i) => `<img class="uimg" src="data:${esc(im.media_type)};base64,${esc(im.data)}" alt=""${saved[i] ? ` data-path="${esc(saved[i].path)}"` : ""}>`).join("") +
          ((e.files || []).some(f => !f.image) ? `<div class="ufiles">${e.files.filter(f => !f.image).map(f => `<a class="ufile" href="/agent/api/sessions/${encodeURIComponent(S.id)}/file?path=${encodeURIComponent(f.path)}" target="_blank" rel="noopener" title="${esc(f.path)}">${fileFace(f.name, f.size)}</a>`).join("")}</div>` : "");
        const acts = S.meta.parent ? "" : `<button class="ib" data-ma="retry" title="Retry: send it again" aria-label="Retry"><svg viewBox="0 0 16 16"><path d="M3 8a5 5 0 1 0 1.5-3.6M3 2.5v3h3"/></svg></button><button class="ib" data-ma="branch" title="Branch: a new chat from here, to take it another way (this one stays)" aria-label="Branch from here"><svg viewBox="0 0 16 16"><circle cx="4.5" cy="3.5" r="1.5"/><circle cx="4.5" cy="12.5" r="1.5"/><circle cx="11.5" cy="5.5" r="1.5"/><path d="M4.5 5v6M11.5 7c0 2.5-2 3-5 4"/></svg></button>`;
        const um = frag(`<div class="msg user" data-seq="${e.seq}"><div class="bubble">${e.research ? `<div class="rtag"><svg viewBox="0 0 16 16"><circle cx="7" cy="7" r="4.2"/><path d="m10.2 10.2 3.3 3.3"/></svg>Research</div>` : ""}${imgs}<div class="md">${mdUserRender(e.text || "")}</div></div><div class="mact">${e.t ? `<time datetime="${new Date(e.t * 1000).toISOString()}" title="${esc(fullTime(e.t))}">${esc(when(e.t))}</time>` : ""}<button class="ib" data-tts="${e.seq}" title="Read aloud" aria-label="Read aloud">${I_SPEAK}</button>${acts}
          <button class="ib" data-ma="copy" title="Copy" aria-label="Copy"><svg viewBox="0 0 16 16"><rect x="5" y="5" width="8.5" height="8.5" rx="1.5"/><path d="M3 10.5V3.8A1.3 1.3 0 0 1 4.3 2.5H10"/></svg></button></div></div>`);
        decorate(um);                    // maths, code colours, a copy button on code
        return um;
      }
      case "assistant": {
        const box = document.createElement("div");
        box.className = "turn";
        const keep = S.keepOpen || []; S.keepOpen = null; let nth = 0;
        (e.content || []).forEach((b, j) => {
          if (b.type === "thinking" && (b.thinking || "").trim()) { const t = thinkEl(b.thinking, false, (e.think_seconds || {})[j]); t.open = !!keep[nth++]; box.append(t); }
          else if (b.type === "text" && b.text?.trim()) { const m = frag(`<div class="msg md">${mdRender(b.text)}</div>`); decorate(m); box.append(m); }
          else if (b.type === "tool_use") { const c = toolCard(b); c._grp = e.seq; c._t0 = toolBegan.get(b.id) || (e.t ? (e.t - ppSkew) * 1000 : Date.now()); box.append(c); }
        });
        if (e.stop_reason === "end_turn" || e.stop_reason === "max_tokens") {
          const t = e.timings || {}, u = e.usage || {};
          const bits = [t.predicted_per_second ? `${Math.round(t.predicted_per_second)} tok/s` : "", u.output_tokens ? `${num(u.output_tokens)} out` : ""].filter(Boolean);
          if (e.t) bits.unshift(when(e.t));
          box.append(frag(`<div class="meta-line"><span class="react-slot" data-react="${e.seq}">${reactHtml(e.seq)}</span><button class="ib" data-tts="${e.seq}" title="Read aloud" aria-label="Read aloud">${I_SPEAK}</button><button class="ib" data-rc="${e.seq}" title="Copy the reply" aria-label="Copy the reply"><svg viewBox="0 0 16 16"><rect x="5" y="5" width="8.5" height="8.5" rx="1.5"/><path d="M3 10.5V3.8A1.3 1.3 0 0 1 4.3 2.5H10"/></svg></button><span class="meta-info"${e.t ? ` title="${esc(fullTime(e.t))}"` : ""}>${esc(bits.join(" · "))}</span></div>`));
        }
        return box;
      }
      case "react": {
        S.reacts[e.target] = e.emoji || null;
        const slot = $(`#ag-log [data-react="${e.target}"]`);
        if (slot) slot.innerHTML = reactHtml(e.target);
        return null;
      }
      case "thinking_level": return frag(`<div class="think-switch" data-lv="${esc(e.level)}" title="Thinking is on Auto: it picked this for your message">${thinkCardHtml(e.level, "set")}</div>`);   // Auto's pick for a new message (agent._auto_pick)
      case "tool_result": {
        const c = S.cards.get(e.tool_use_id);
        if (c) fillCard(c, e);
        return null;
      }
      case "ask": return askEl(e);
      case "btw": { document.querySelector(`#ag-log .btw[data-btw="${CSS.escape(e.id || "")}"]:not([data-seq])`)?.remove(); return btwEl(e); }
      case "note": {
        // a permission-mode change: said plainly; a run of them shows only the last (older chats kept every one)
        const m = e.mode || ({ "plan mode": "plan", "ask first": "default", "ask": "default", "accept edits": "acceptEdits", "auto": "auto", "bypass": "bypass" })[(/^The user changed the permission mode to ([a-z ]+):/.exec(e.text || "") || [])[1]];
        if (m) return frag(`<div class="note-line modenote" title="${esc(e.text)}">Mode changed to ${esc(MODES[m] || m)}</div>`);
        if (e.access) return frag(`<div class="note-line modenote" title="${esc(e.text)}">Access changed to ${esc({ sandbox: "Sandbox", read: "Read", folders: "Folders", everything: "Everything" }[e.access] || e.access)}${e.access === "folders" && e.folders ? `: ${esc(e.folders)}` : ""}</div>`);
        const rs = e.restart || (/^the agent service restarted during this turn/.test(e.text || "") ? "resumed" : /^the agent service restarted; the turn under way was stopped/.test(e.text || "") ? "stopped" : "");
        // a /goal's check after a turn: a card, the full instructions the model got on hover (older chats: read from the text)
        const gc = e.goal_check != null ? [e.goal_check, e.goal] : (() => {
          const m = /^goal check (\d+)(?: of \d+)?\. The goal: ([^\n]*)/.exec(e.text || "") || /^The user set a goal while you were working: ([^\n]*)/.exec(e.text || "");
          return m ? (m.length === 3 ? [+m[1], m[2]] : [0, m[1]]) : null;
        })();
        if (gc) return frag(evCard("goal", EV_IC.goal, gc[0] ? `Goal check ${gc[0]}` : "Goal set", gc[1] || "", e.text));
        if (e.review) {             // the independent review at the end of a turn that changed files (agent._review)
          if (e.review !== "running") document.querySelectorAll('#ag-log [data-ev="review-run"]').forEach(x => x.remove());
          if (e.review === "running") return frag(evCard("review-run", EV_IC.review, "Review", "checking the changes…",
            "A separate subagent, shown only your request and the diff, is checking the changes"));
          if (e.review === "ok") return frag(evCard("review", EV_IC.review, "Review", "no problems found",
            "A separate subagent, shown only your request and the diff, checked the changes"));
          if (e.review === "failed") return frag(evCard("review", EV_IC.review, "Review", "didn't finish", e.text || ""));
          const n = (String(e.review_findings || "").match(/^\s*\d+[.)]/gm) || []).length;
          return frag(evCard("review", EV_IC.review, "Review", `found ${n > 1 ? n + " problems" : n === 1 ? "a problem" : "problems"}, sent to the agent`,
            e.review_findings || e.text || ""));
        }
        if (/^paused: /.test(e.text || "")) {          // a daydream stepping aside (agent._stopped)
          const t = /time for this run ran out/.test(e.text) ? "its time for this run ran out" : /user sent a message/.test(e.text) ? "you sent a message, so it stepped aside" : "it stepped aside for now";
          return frag(evCard("pause", EV_IC.pause, "Paused", t, "It carries on the next time you're away"));
        }
        if (rs) return frag(evCard("restart", EV_IC.restart, "Restarted", rs === "resumed" ? "the agent restarted and carried on" : "the agent restarted, so this reply stopped",
                                   "The agent service restarted (an update or a crash)"));
        if (e.background === "reaction" || e.background === "nudge" || e.background === "proc") return null;   // the chip / the command's own step says it; nudges are for the model
        if (/^the user interrupted your reply with a new message/.test(e.text || "")) return null;
        if (/^The user has taken over the browser and has control of it now/.test(e.text || "")) return null;   // older: for the model
        if (/^that is \d+ (reads of .* in a row|\S+ calls in a row with the same arguments)/.test(e.text || "")) return null;   // older chats: the repeat warning, for the model   // for the model: your message shows it
        if (/^the command's cd to .* was not kept:/.test(e.text || "")) return null;   // older chats: for the model, now said in the command's result
        if (e.background === "subagent") {
          const what = (/^Subagent \S+ \((.+?)\) finished/.exec(e.text || "") || [])[1] || "";
          return frag(evCard("sub", EV_IC.sub, "Subagent", what ? `finished: ${what}` : "finished", "A subagent this chat started finished; its report went to the agent"));
        }
        if (e.background) return frag(evCard("bg", EV_IC.bg, "Background", "a task finished", e.text || ""));
        return frag(`<div class="note-line">${esc(e.text)}</div>`);
      }
      case "error": return frag(`<div class="error"><b>Something went wrong.</b> ${esc(e.message)}${e.trace ? `<details><summary class="dim">Details</summary><pre>${esc(e.trace)}</pre></details>` : ""}</div>`);
      case "compact": { const d = frag(`<details class="compact"><summary>The conversation above was summarized to free context</summary><div class="md"></div></details>`); d.querySelector(".md").innerHTML = mdRender(e.summary); return d; }
      case "proc": {                // a background command: how it stands shows on the Run step that started it, not as a step of its own
        procState.set(e.id, e);
        document.querySelectorAll(`#ag-log .tool[data-bg="${CSS.escape(e.id)}"]`).forEach(bgState);
        return null;
      }
      default: return null;
    }
  }
  const I_SPEAK = `<svg viewBox="0 0 16 16"><path d="M2.5 6h2.2L8 3.2v9.6L4.7 10H2.5z"/><path d="M10.6 5.6a3.3 3.3 0 0 1 0 4.8M12.4 3.9a5.7 5.7 0 0 1 0 8.2"/></svg>`;
  const I_STOP = `<svg viewBox="0 0 16 16"><rect x="4" y="4" width="8" height="8" rx="1.5" fill="currentColor" stroke="none"/></svg>`;
  const dur = n => n < 1 ? "" : n < 60 ? `${Math.floor(n)}s` : secs(n);   // a step's time, whole seconds counted up: none under 1s
  const secs = n => n < 60 ? `${Math.max(1, Math.round(n))}s` : `${Math.floor(n / 60)}m ${Math.floor(n % 60)}s`;
  const THINK_ICON = `<svg viewBox="0 0 16 16"><path d="M6 12.5h4M6.5 14.5h3M8 1.8a4.4 4.4 0 0 0-2.6 8c.4.3.6.8.6 1.2v.5h4V11c0-.4.2-.9.6-1.2A4.4 4.4 0 0 0 8 1.8z"/></svg>`;
  function thinkEl(text, live, seconds) {
    const d = document.createElement("details");
    d.className = "think" + (live ? " live" : "");
    if (seconds != null) d.dataset.secs = seconds;
    d.innerHTML = `<summary><span class="st ${live ? "run" : "ok"}">${live ? LOGO_SPIN : `<svg viewBox="0 0 16 16"><path d="m3.5 8.5 3 3 6-7"/></svg>`}</span>
      <svg class="tic" viewBox="0 0 16 16"><path d="M6 12.5h4M6.5 14.5h3M8 1.8a4.4 4.4 0 0 0-2.6 8c.4.3.6.8.6 1.2v.5h4V11c0-.4.2-.9.6-1.2A4.4 4.4 0 0 0 8 1.8z"/></svg>
      <span class="tn lbl">${live ? "Thinking" : "Thought"}</span><span class="ts"></span><span class="tm">${seconds != null ? dur(seconds) : ""}</span></summary><div class="tb"></div>`;
    d.querySelector(".tb").textContent = text;
    thinkPreview(d);
    if (live) {                         // a clock while it thinks; it stops when the card leaves (the reply is saved)
      const t0 = d._t0 = Date.now(), tm = d.querySelector(".tm");
      const tick = setInterval(() => { if (!d.isConnected && t0 + 2000 < Date.now()) return clearInterval(tick); tm.textContent = dur((Date.now() - t0) / 1000); }, 1000);
      d._stopClock = () => clearInterval(tick);
    }
    return d;
  }
  function thinkPreview(d) {          // the first line of the thinking, beside the label, as a tool card shows its input
    d.querySelector(".ts").textContent = (d.querySelector(".tb").textContent.trim().split("\n")[0] || "").slice(0, 200);
  }
  function thinkLatest(d) {           // while it thinks: its latest finished sentence, a glimpse of what it is doing now
    if (d._glimpse) return;             // at most once a second, and only the text's end is read: deltas come by the hundred
    d._glimpse = setTimeout(() => {
      d._glimpse = null;
      const text = d.querySelector(".tb").textContent, tail = text.slice(-1200);
      const parts = tail.split(/(?<=[.!?])\s+|\n+/);
      parts.pop();                      // the sentence still being written
      const clean = x => x.trim().replace(/^[-*#>:·•\d.)\s]+/, "");
      let line = "";
      for (let k = parts.length - 1; k >= 0 && !line; k--) { const c = clean(parts[k]); if (c.length >= 12) line = c; }
      if (!line && text.length === tail.length) line = clean(text.split("\n")[0]);
      line = line.slice(0, 200);
      const ts = d.querySelector(".ts");
      if (line && ts.textContent !== line) { ts.textContent = line; ts.classList.remove("swap"); requestAnimationFrame(() => ts.classList.add("swap")); }
    }, 1000);
  }


  // ---------- tool cards ----------
  function summary(name, inp) {
    inp = inp || {};
    const p = s => {
      s = String(s || "");
      if (S.meta.sandbox) s = s.replace(/^\/(sandbox|work)(\/|$)/, "");     // a sandbox chat's own folder goes without saying
      else s = s.replace(S.meta.cwd ? S.meta.cwd + "/" : "\u0000", "");
      return s === "" || s === "." || s === "./" ? "this folder" : s;
    };
    const task = id => { const e = S.events.find(x => x.kind === "proc" && x.id === id); return e?.command || id || ""; };
    switch (name) {
      case "OpenFile": return p(inp.path);
      case "Memory": return [inp.action === "list" ? "list" : "", inp.name, inp.scope === "project" ? "(this project)" : ""].filter(Boolean).join(" ");
      case "Read": return p(inp.file_path) + (inp.offset ? `, from line ${inp.offset}` : "");
      case "Write": case "Edit": case "MultiEdit": return p(inp.file_path);
      case "ApplyPatch": return ((inp.patch || "").match(/^\*\*\* (?:Add|Delete|Update) File: .+$/gm) || []).map(l => p(l.replace(/^\*\*\* \w+ File: /, ""))).join(", ");
      case "Bash": return inp.description || inp.command || "";
      case "Glob": return (/^(\*\*\/)?\*$/.test(inp.pattern || "") ? "all files" : inp.pattern) + (inp.path ? ` in ${p(inp.path)}` : "");
      case "Grep": return inp.pattern + (inp.path ? ` in ${p(inp.path)}` : "") + (inp.glob ? ` (${inp.glob})` : "");
      case "WebFetch": return inp.url || "";
      case "WebSearch": return inp.query || "";
      case "Agent": return inp.description || "";
      case "BashOutput": return task(inp.bash_id);
      case "KillShell": return task(inp.shell_id);
      case "TodoWrite": { if (!inp.todos) return inp.advance ? "next step" : "update"; const t = inp.todos; return `${todoStep(t)}/${t.length}`; }
      case "AskUserQuestion": return (inp.questions || [])[0]?.question || "";
      case "Skill": return inp.name || "";
      case "Cd": return inp.path || "";
      case "Worktree": return [inp.action, inp.branch || inp.path].filter(Boolean).join(" ");
      case "Wait": return "for background work to finish";
      default: return Object.values(inp).filter(v => typeof v === "string").join(" ").slice(0, 200);
    }
  }
  /* an Agent card's way into the subagent's own session, on its header line (the card stays collapsed): what it read,
     ran and wrote, step by step */
  function agentLink(c, id) {
    c.dataset.session = id;
    if (c.querySelector(".ag-open")) return;
    const a = document.createElement("a");
    a.className = "ag-open"; a.href = `/agent/${id}`; a.dataset.sub = id; a.title = "Open this agent's own session: every step it took";
    a.innerHTML = `Open <svg viewBox="0 0 16 16"><path d="M6 3.5 10.5 8 6 12.5"/></svg>`;
    c.classList.add("has-open"); c.querySelector(".th").after(a);      // beside the header button, not in it
  }
  /* a subagent's session says so: the chat it belongs to above its title (a way back), the parent's place in the
     list stays lit, and its first message reads as the brief it was given */
  function parentTitle() {
    const p = sessions.find(x => x.id === S.meta.parent);
    return p ? (p.title || "New session") : "the main agent";
  }
  function drawCrumb() {
    const c = $("#ag-crumb"), p = S.meta.parent;
    root.classList.toggle("is-sub", !!p);
    c.hidden = !p;
    $("#ag-composer").hidden = !!p;          // a subagent takes its work from the agent that started it, not from here
    $("#ag-subnote").hidden = !p;
    if (p) $("#ag-subnote").innerHTML = `${I.agent}<span>This is an agent's session. To give it more to do, ask in <a href="/agent/${esc(p)}" data-sub="${esc(p)}">${esc(parentTitle())}</a>.</span>`;

    if (!p) return;
    c.href = `/agent/${p}`;
    c.dataset.sub = p;
    c.innerHTML = `<span>${esc(parentTitle())}</span><i>›</i>`;
    c.title = "Back to the chat that started this agent";
  }
  $("#ag-crumb").onclick = e => { e.preventDefault(); open($("#ag-crumb").dataset.sub, true); };
  $("#ag-subnote").onclick = e => { const a = e.target.closest("[data-sub]"); if (a) { e.preventDefault(); open(a.dataset.sub, true); } };
  /* an open Agent card shows the subagent's own steps, the same cards as the chat's (each opens), set apart in a box of
     its own so they read as the agent's, not this chat's; added to as it works */
  async function agentSteps(c) {
    const body = c.querySelector(":scope > .tbody");
    let box = body.querySelector(":scope > .ag-steps");
    if (!box) {
      box = document.createElement("div"); box.className = "ag-steps";
      box.innerHTML = `<div class="asb"></div>`;
      box._seen = new Set(); box._cards = new Map();
      body.prepend(box);
    }
    const list = box.querySelector(".asb");
    clearTimeout(c._stepsT);
    let d;
    try { d = await api(`/agent/api/sessions/${encodeURIComponent(c.dataset.session)}`); } catch (x) { list.innerHTML = `<div class="dim">${esc(x.message)}</div>`; return; }
    const busy = d.meta.state && d.meta.state !== "idle";
    // a subagent sent follow-ups has one run per call: this card shows only its own, the nth brief's for the nth card
    const scope = c.closest(".asb") || $("#ag-log");
    const nth = [...scope.querySelectorAll(`.tool[data-name="Agent"][data-session="${CSS.escape(c.dataset.session)}"]`)].indexOf(c);
    const briefs = d.events.filter(e => e.kind === "user").map(e => e.seq);
    const from = briefs[Math.max(0, nth)] ?? 0, to = briefs[Math.max(0, nth) + 1] ?? Infinity;
    const live = busy && to === Infinity;
    for (const e of d.events) {
      if (e.seq < from || e.seq >= to) continue;
      if (e.kind === "assistant") (e.content || []).forEach((b, j) => {
        const key = `${e.seq}.${j}`;
        if (box._seen.has(key)) return;
        if (b.type === "thinking" && (b.thinking || "").trim()) list.append(thinkEl(b.thinking, false, (e.think_seconds || {})[j]));
        else if (b.type === "tool_use") {
          const t = toolCard(b);
          S.cards.delete(b.id);                       // the agent's, not this chat's: its result comes from here
          setStatus(t, live ? "run" : "stop");
          box._cards.set(b.id, t); list.append(t);
        } else if (b.type === "text" && b.text.trim() && e.seq !== lastText(d.events.filter(x => x.seq >= from && x.seq < to))) {
          const m = document.createElement("div"); m.className = "as-text md"; m.innerHTML = mdRender(b.text); list.append(m);
        } else if (b.type !== "text") return;
        box._seen.add(key);
      });
      if (e.kind === "tool_result" && !box._seen.has("r" + e.seq)) {
        const t = box._cards.get(e.tool_use_id);
        if (t) { fillCard(t, e); box._seen.add("r" + e.seq); }
      }
    }
    if (!live) for (const t of box._cards.values()) if (t.querySelector(".st.run")) setStatus(t, "stop");
    if (!list.children.length) list.innerHTML = `<div class="dim">${live ? "Starting…" : "It took no steps."}</div>`;
    else list.querySelector(":scope > .dim")?.remove();
    if (live && !body.hidden && c.isConnected) c._stepsT = setTimeout(() => agentSteps(c), 1500);
  }
  const lastText = evs => { for (let i = evs.length - 1; i >= 0; i--) if (evs[i].kind === "assistant" && (evs[i].content || []).some(b => b.type === "text" && b.text.trim())) return evs[i].seq; return -1; };
  const openCards = new Set();
  // the name a step shows, where the tool's own name is for the model
  const TOOL_LABEL = { AskUserQuestion: "Asking", ExitPlanMode: "Plan", BashOutput: "Output", KillShell: "Stop",
    TodoWrite: "Tasks", SessionSearch: "Past chats", SessionRead: "Past chat", RenameSession: "Rename", ApplyPatch: "Edit", MultiEdit: "Edit",
    Bash: "Run", Glob: "List files", Grep: "Search files", WebFetch: "Open page", WebSearch: "Web search", Cd: "Change folder",
    Worktree: "Branch copy", Browser: "Browser", Agent: "Agent", Skill: "Skill", Wait: "Wait", OpenFile: "Open" };
  /* Thinking on Auto (harness/tools/thinking.py): the level it switched to, a line of its own in the chat, not a step */
  const THINK_WORD = { none: "no", low: "low", medium: "medium", high: "high", max: "max" };
  /* a thing that happened among the steps (a restart, a subagent finishing): a card like the steps', joined into their
     stack and folded with them (stepWords: data-ev) */
  const EV_IC = {
    goal: `<circle cx="8" cy="8" r="6"/><circle cx="8" cy="8" r="3"/><circle cx="8" cy="8" r=".6" fill="currentColor"/>`,
    restart: `<path d="M13 8a5 5 0 1 1-1.5-3.6M13 2.5v3h-3"/>`,
    sub: `<circle cx="8" cy="5.5" r="2.5"/><path d="M3.5 13.5a4.5 4.5 0 0 1 9 0"/>`,
    bg: `<path d="m3.5 8.5 3 3 6-7"/>`,
    pause: `<path d="M6 4v8M10 4v8"/>`,
    review: `<circle cx="7" cy="7" r="4.5"/><path d="m10.4 10.4 3.1 3.1M5 7l1.4 1.4L9 5.8"/>`,
  };
  const evCard = (ev, ic, label, text, title) => `<div class="think-switch ev-card" data-ev="${ev}" title="${esc(title || "")}"><svg class="tic" viewBox="0 0 16 16">${ic}</svg>
    <span class="tn">${esc(label)}</span><span class="ts">${esc(text)}</span></div>`;
  const thinkCardHtml = (lv, how) => `<svg class="tic" viewBox="0 0 16 16"><path d="M6 12.5h4M6.5 14.5h3M8 1.8a4.4 4.4 0 0 0-2.6 8c.4.3.6.8.6 1.2v.5h4V11c0-.4.2-.9.6-1.2A4.4 4.4 0 0 0 8 1.8z"/></svg>
    <span class="tn">Thinking</span><span class="ts">${!lv ? "changing…" : lv === "none" ? (how === "set" ? "off for this message" : "switched off") : `${how === "set" ? "set to" : "switched to"} <b class="lv-${esc(lv)}">${esc(THINK_WORD[lv] || lv)}</b>`}</span>`;
  function thinkSwitch(b) {
    const lv = b.input?.level, c = document.createElement("div");
    c.className = "think-switch"; c.dataset.id = b.id || ""; if (lv) c.dataset.lv = lv === "off" ? "none" : lv;
    c.innerHTML = thinkCardHtml(lv ? (lv === "off" ? "none" : lv) : "", "switched");
    return c;
  }
  // a thinking card that names the level already in effect says nothing new: taken out
  new MutationObserver(() => {
    let cur = "";
    for (const x of root.querySelectorAll("#ag-log .think-switch[data-lv]")) { if (x.dataset.lv === cur) x.remove(); else cur = x.dataset.lv; }   // gone, not hidden: the steps either side join
  }).observe(root.querySelector("#ag-log"), { childList: true, subtree: true });
  function toolCard(b) {
    if (b.name === "Thinking") return thinkSwitch(b);
    if (b.name === "Task") b = { ...b, name: "Agent" };    // its name before it was renamed, in older sessions
    const c = document.createElement("div");
    c.className = "tool"; c.dataset.id = b.id; c.dataset.name = b.name;
    c.innerHTML = `<button class="th" type="button" aria-expanded="false"><span class="st run">${LOGO_SPIN}</span><span class="tic">${I[TOOL_ICON[b.name] || "gear"]}</span>
      <span class="tn">${esc(TOOL_LABEL[b.name] || b.name)}</span><span class="ts">${esc(summary(b.name, b.input))}</span><span class="tm"></span></button><div class="tbody" hidden></div>`;
    c._input = b.input || {};
    S.cards.set(b.id, c);
    const body = c.querySelector(".tbody");
    if (b.name === "Bash" && c._input.command) body.innerHTML = `<div class="cmd">${esc(c._input.command)}</div>`;
    if (b.name === "TodoWrite" && c._input.todos) { body.innerHTML = todoList(c._input.todos); }
    // opened while the reply was still streaming in: stays open now that it's saved
    const drafted = $(`#ag-draft .tool[data-id="${CSS.escape(b.id)}"]`);
    if (openCards.has(b.id) || (drafted && !drafted.querySelector(":scope > .tbody").hidden)) {
      openCards.delete(b.id); body.hidden = false; c.querySelector(".th").setAttribute("aria-expanded", "true");
    }
    const pending = S.live[b.id];
    if (pending) liveOutput(b.id, pending, true);
    return c;
  }
  const toolBegan = new Map();                  // a step's id: when the model began writing it (its clock counts from there)
  function setStatus(c, st) {
    if (st === "run") c._t0 ||= toolBegan.get(c.dataset.id) || Date.now(); else if (c._t0) { c._t0 = 0; if (c._clock) { c._clock = false; const t = c.querySelector(":scope > .th > .tm"); if (t && !c.dataset.secs) t.textContent = ""; } }
    const s = c.querySelector(".st");
    s.className = "st " + st;
    s.innerHTML = st === "ok" ? I.check : st === "err" || st === "stop" ? I.x : st === "wait" ? I.pause : st === "run" ? LOGO_SPIN : "";
    s.title = { ok: "Done", err: "Failed", stop: "Did not finish", wait: "Not run", run: "Running" }[st] || "";
    const tn = c.querySelector(":scope > .th > .tn");
    if (tn && c.dataset.name === "Wait") tn.textContent = st === "run" ? "Wait" : "Waited";   // its name says when it's over
  }
  function liveOutput(id, text, replace) {
    const c = S.cards.get(id);
    if (!c) { S.live[id] = (replace ? "" : S.live[id] || "") + text; return; }
    const body = c.querySelector(".tbody");
    let pre = body.querySelector("pre.live");
    if (!pre) { pre = document.createElement("pre"); pre.className = "out live"; body.append(pre); }
    pre.textContent = replace ? text : (pre.textContent + text).slice(-60000);   // there for a click: the card stays shut
    if (!body.hidden) { pre.scrollTop = pre.scrollHeight; scrollEnd(); }
  }
  function diffHtml(d) {
    return `<div class="diff">${d.split("\n").map(l => `<div class="${l.startsWith("+++") || l.startsWith("---") ? "f" : l[0] === "+" ? "a" : l[0] === "-" ? "d" : l.startsWith("@@") ? "h" : ""}">${esc(l) || " "}</div>`).join("")}</div>`;
  }
  function diffCount(d) { let a = 0, r = 0; for (const l of d.split("\n")) { if (l[0] === "+" && !l.startsWith("+++")) a++; else if (l[0] === "-" && !l.startsWith("---")) r++; } return [a ? `<i class="a">+${a}</i>` : "", r ? `<i class="d">−${r}</i>` : ""].filter(Boolean).join(" ") || "no change"; }
  function todoList(todos) {
    return `<ul class="todo-list">${(todos || []).map(t => `<li class="${t.status === "completed" ? "done" : t.status === "in_progress" ? "now" : ""}">
      <span class="ck">${t.status === "completed" ? "✓" : t.status === "in_progress" ? "▸" : t.status === "cancelled" ? "×" : "○"}</span><span>${esc(t.status === "in_progress" && t.activeForm ? t.activeForm : t.content)}</span></li>`).join("")}</ul>`;
  }
  function textOf(content) {
    if (typeof content === "string") return content;
    if (Array.isArray(content)) return content.filter(b => b.type === "text").map(b => b.text).join("\n");
    return "";
  }
  const procState = new Map();                 // background commands, by id: their latest state (the "proc" events)
  function bgState(c) {                        // a Run step that went to the background: running, then how it ended
    const e = procState.get(c.dataset.bg); if (!e) return;
    const st = e.state === "running" ? "run" : e.state === "lost" ? "stop" : e.exit === 0 ? "ok" : e.exit < 0 ? "stop" : "err";
    const how = e.state === "running" ? "running in background" : e.state === "lost" ? "ended with the agent" : e.exit === 0 ? "finished" : e.exit < 0 ? "stopped" : `exit ${e.exit ?? "?"}`;
    // who stopped it, when the harness knows: you (from the Background list), the agent, or something outside it
    const by = e.state !== "running" && e.by ? (e.by.startsWith("you") ? "stopped by you" : e.by.startsWith("something outside") ? "killed from outside" : `stopped by ${e.by.replace(/ \(.*\)$/, "")}`) : "";
    const tm = c.querySelector(":scope > .th .tm"); if (tm) { tm.textContent = [by || how, dur(+c.dataset.secs || 0)].filter(Boolean).join(" · "); tm.title = e.id + (e.by ? ` — stopped by ${e.by}${e.ended ? " at " + new Date(e.ended * 1000).toLocaleTimeString() : ""}` : ""); }
    setStatus(c, st);
  }
  function fillCard(c, e) {
    const d = e.display || {}, name = c.dataset.name, body = c.querySelector(".tbody");
    setStatus(c, e.is_error ? "err" : "ok");
    if (name === "AskUserQuestion") c.querySelector(".tn").textContent = "Asked";   // "Asking" while it waits
    const meta = [];
    if (d.seconds != null) c.dataset.secs = d.seconds;
    if (d.denied) meta.push("denied");
    if (d.guard?.injection) { meta.push("⚠ instructions to AI"); c.title = "The guard found text written as instructions to an AI in this result:\n" + d.guard.injection.join("\n") + "\nThe agent was told to treat it as information, not to follow it."; }
    if (d.guard?.redacted) meta.push(`secret hidden`);
    if (name === "Bash" && d.exit) meta.push(`exit ${d.exit}`);
    if (d.background && name === "Bash") { meta.push("background"); c.dataset.bg = d.background; }
    if (d.lines != null && name === "Read") meta.push(`${num(d.lines)} lines`);
    if (d.count != null) meta.push(`${num(d.count)}`);
    if (d.matches != null) meta.push(`${num(d.matches)} matches`);
    const dc = d.diff ? diffCount(d.diff) : "";
    if (d.results != null) meta.push(`${d.results} results`);
    if (d.problems) meta.push(`${d.problems} problem${d.problems > 1 ? "s" : ""}`);   // the check after an edit (harness/checks.py)
    if (name === "AskUserQuestion" && d.answers) meta.push(Object.keys(d.answers).length > 1 ? `${Object.keys(d.answers).length} answers` : "answered");
    const took = dur(d.seconds || 0);                    // its time, last (none under a second)
    c.querySelector(".tm").innerHTML = [...meta.map(esc), dc, took].filter(Boolean).join(" · ");   // the diff's lines in git's colors
    if (c.dataset.bg) bgState(c);              // a background command's own state, once it's known
    body.querySelector("pre.live")?.remove();
    const text = textOf(e.content);
    let html = "";
    if (d.diff) html = diffHtml(d.diff);
    else if (name === "TodoWrite") html = todoList(d.todos || c._input.todos);   // an {advance} call: the list it made
    else if (name === "Agent" && !e.is_error) html = `<div class="sub md">${mdRender(text.replace(/\n\n\[subagent [\w-]+;[^\]]*\]$/, ""))}</div>`;
    else if (Array.isArray(e.content) && e.content.some(b => b.type === "image")) html = `<div class="img">${e.content.filter(b => b.type === "image").map(b => `<img src="data:${esc(b.source.media_type)};base64,${esc(b.source.data)}" alt="">`).join("")}</div>`;
    else if (name === "AskUserQuestion" && d.answers) html = `<div class="qa">${(c._input.questions || []).map((q, i) => {
        const a = d.answers[String(i)], shown = Array.isArray(a) ? a.join(", ") : a;
        return `<div class="q">${esc(q.question)}</div><div class="result">→ ${esc(shown || "no answer")}</div>`; }).join("")}</div>`;
    else if (name === "WebSearch" && !e.is_error) html = `<div class="sub md">${mdRender(text)}</div>`;
    else html = `<pre class="out${e.is_error ? " err" : ""}">${esc(text.length > 40000 ? text.slice(0, 40000) + "\n…" : text)}</pre>`;
    const cmd = name === "Bash" && c._input.command ? `<div class="cmd">${esc(c._input.command)}</div>` : "";
    const was = !body.hidden;
    body.innerHTML = cmd + html;
    decorate(body);
    if (name === "Agent" && (d.session || c.dataset.session)) { agentLink(c, d.session || c.dataset.session); if (d.background) setTimeout(loadProcs, 300); }
    if (name === "Schedule" && d.routine && !c._rtCard) routineCard(c, d.routine);
    if (name === "Browser" && !PV.el) lbCheck();
    // a Browser screenshot also shows under its card, in the chat (a click opens it full size); an image it read shows
    // only in the opened card
    c.querySelector(":scope > .shot")?.remove();
    if ((name === "Browser" || name === "Desktop") && !e.is_error && Array.isArray(e.content)) {
      const im = e.content.find(b => b.type === "image");
      if (im) c.append(frag(`<span class="rimg shot"><img src="data:${esc(im.source.media_type)};base64,${esc(im.source.data)}" alt="${esc(d.title || "Screenshot")}"></span>`));
    }
    const open = was;                                    // every step collapsed, to-dos too: opened only by a click (kept open if it was)
    body.hidden = !open;
    c.querySelector(".th").setAttribute("aria-expanded", String(open));
    if (open && name === "Agent" && c.dataset.session) agentSteps(c);
  }

  // ---------- prompts: permission, questions, the plan ----------
  /* /btw: a side question and its answer, aside from the conversation (harness/agent.py btw): live as it streams, then
     the logged one takes its place */
  function btwEl(e, live) {
    const el = frag(`<div class="btw${live ? " live" : ""}" data-btw="${esc(e.id || "")}"${live ? "" : ` data-seq="${e.seq}"`}>
      <div class="btw-q"><b>By the way</b> ${quoted(e.question)}</div><div class="md btw-a${e.is_error ? " err" : ""}"></div>
      <div class="btw-f dim">Not kept in the conversation</div></div>`);
    const box = el.querySelector(".btw") || el, a = box.querySelector(".btw-a");
    if (e.answer) { a.innerHTML = mdRender(e.answer); decorate(a); } else a.innerHTML = `<span class="dim">Thinking…</span>`;
    box._text = "";
    return el;
  }
  function btwDelta(id, text) {
    const box = document.querySelector(`#ag-log .btw.live[data-btw="${CSS.escape(id)}"]`); if (!box) return;
    box._text += text;
    const a = box.querySelector(".btw-a");
    if (!box._q) { box._q = 1; requestAnimationFrame(() => { box._q = 0; a.innerHTML = mdRender(box._text); window.BRich?.live?.(a); fresh(a); scrollEnd(); }); }
  }
  function askEl(e) {
    const p = e.payload || {}, pending = e.status === "pending";
    const done = st => `<div class="result">${esc(st)}</div>`;
    const who = e.subagent ? ` <span class="dim" style="font-weight:400">· subagent: ${esc(e.subagent)}</span>` : "";
    if (p.type === "permission") {
      const what = p.tool === "Bash" ? p.input.command : p.tool === "Edit" || p.tool === "Write" || p.tool === "MultiEdit" ? (p.input.file_path || "") : p.summary || JSON.stringify(p.input, null, 1);
      const preview = p.tool === "Edit" ? `--- ${p.input.file_path}\n` + (p.input.old_string || "").split("\n").map(l => "- " + l).join("\n") + "\n" + (p.input.new_string || "").split("\n").map(l => "+ " + l).join("\n")
        : p.tool === "Write" ? (p.input.content || "").slice(0, 3000) : p.tool === "ApplyPatch" ? p.input.patch : "";
      if (!pending) return null;    // answered: the call itself shows it, done as usual, or failed when denied
      const el = frag(`<div class="ask${pending ? "" : " done"}" data-ask="${esc(e.id)}"${p.grant ? ` data-grant="${esc(JSON.stringify(p.grant))}"` : ""}><h4>${I.q} ${esc(p.tool)} needs your OK${who}</h4>
        ${p.why ? `<div class="why">${p.why.startsWith(OUTSIDE) ? `Outside this chat's access: ${esc(p.why.slice(OUTSIDE.length))}` : `Auto mode asks: ${esc(p.why)}`}</div>` : ""}<div class="what">${esc(what)}</div>${preview && pending ? `<details><summary class="dim" style="font-size:13px;cursor:pointer">Preview</summary><div class="what">${esc(preview)}</div></details>` : ""}
        ${pending ? `<div class="acts"><button class="btn primary sm" data-a="allow">Allow</button>
          <button class="btn danger sm" data-a="deny">Deny</button>
          ${p.grant ? `<button class="grant" data-a="grant">${accessOf(S.meta).access === "folders" ? `Add ${esc(p.grant.shown || tilde(p.grant.folder))} to this chat` : `Let this chat write in ${esc(p.grant.shown || tilde(p.grant.folder))}`}</button>` : ""}
          <input class="note" placeholder="Or deny, and say what to do instead" data-note></div>`
          : done(e.status === "answered" ? (e.answer?.allow ? (e.answer.always ? `Always allowed: ${p.rule}` : "Allowed") : `Denied${e.answer?.message ? ": " + e.answer.message : ""}`) : "Not answered")}</div>`);
      return el;
    }
    if (p.type === "question") {
      // an option like "Something else" / "Other" is the own-words box below it: not shown twice, its hint moved there
      const ownHint = q => { const o = (q.options || []).find(x => OTHER_OPT.test(x.label || ""));
        return `${o?.description ? o.description.replace(/[.\s]+$/, "") : q.multiSelect ? "Add your own answer" : "Or answer in your own words"}, then Enter`; };
      if (!pending) return null;                 // once answered, the AskUserQuestion step shows the answers
      const qs = p.questions || [], paged = pending && qs.length > 1;
      const el = frag(`<div class="ask${pending ? "" : " done"}${paged ? " paged" : ""}" data-ask="${esc(e.id)}"${paged ? ` data-page="0"` : ""}>
        ${qs.length > 1 || who ? `<h4>${I.q} ${qs.length > 1 ? `${qs.length} questions` : "A question"}${who}${paged ? `<span class="qnav-n"></span>` : ""}</h4>` : ""}
        ${paged ? `<div class="qdots">${qs.map((q, i) => `<button class="qdot" data-go="${i}" title="${esc(q.header || q.question)}">${esc(q.header || `${i + 1}`)}</button>`).join("")}</div>` : ""}
        ${qs.map((q, i) => `<div class="qpage" data-p="${i}"><div class="q">${esc(q.question)}${q.multiSelect ? ` <span class="dim" style="font-weight:400">(pick any)</span>` : ""}</div>
          ${pending ? `<div class="opts" data-q="${i}" data-multi="${q.multiSelect ? 1 : ""}">${(q.options || []).filter(o => !OTHER_OPT.test(o.label || "")).map(o => `<button class="opt" aria-pressed="false" data-v="${esc(o.label)}"><span><b>${esc(o.label)}</b>${o.description ? `<span>${esc(o.description)}</span>` : ""}</span></button>`).join("")}
            <div class="own" data-ownbox="${i}" aria-pressed="false"><button type="button" class="own-ck" data-ownck="${i}" aria-label="Send my own answer"></button>
              <input class="note" placeholder="${esc(ownHint(q))}" data-own="${i}" enterkeyhint="send"></div></div>`
          : done(`→ ${(() => { const a = (e.answer || {})[String(i)]; return Array.isArray(a) ? a.join(", ") : a || "no answer"; })()}`)}</div>`).join("")}
        ${paged ? `<div class="acts qnav"><button class="btn sm" data-back>Back</button><span class="grow"></span>
            <button class="btn sm" data-next>Next</button><button class="btn primary sm" data-a="answer">Submit answers</button></div>`
          : pending ? `<div class="acts" style="margin-top:6px"><button class="btn primary sm" data-a="answer">Answer</button></div>` : ""}</div>`);
      if (paged) qPage(el, 0);
      return el;
    }
    if (p.type === "plan") {
      const el = frag(`<div class="ask${pending ? "" : " done"}" data-ask="${esc(e.id)}"><h4>${I.list} The plan${who}</h4><div class="plan md"></div>
        ${pending ? `<div class="acts"><button class="btn primary sm" data-a="plan-auto">Approve, run it automatically</button><button class="btn sm" data-a="plan-default">Approve, ask first</button><button class="btn danger sm" data-a="plan-no">Keep planning</button>
          <input class="note" placeholder="What should change in the plan?" data-note></div>` : done(e.answer?.approve ? `Approved (${MODES[e.answer.mode] || e.answer.mode})` : `Not approved${e.answer?.message ? ": " + e.answer.message : ""}`)}</div>`);
      el.querySelector(".plan").innerHTML = mdRender(p.plan || "");
      return el;
    }
    return null;
  }
  // several questions: one page each, with Back/Next and the dots to jump; Submit sends them all
  // your own words count when their box is ticked (typing ticks it; its tick turns it off and on, keeping the words)
  const ownWords = (box, i) => box.querySelector(`[data-ownbox="${i}"]`)?.getAttribute("aria-pressed") === "true" ? box.querySelector(`[data-own="${i}"]`).value.trim() : "";
  const qAnswered = (box, i) => !!(ownWords(box, i) || box.querySelector(`.opts[data-q="${i}"] .opt[aria-pressed="true"]`));
  function qPage(box, n) {
    const pages = box.querySelectorAll(".qpage"), last = pages.length - 1;
    n = Math.max(0, Math.min(last, n));
    box.dataset.page = n;
    pages.forEach((p, i) => p.hidden = i !== n);
    box.querySelectorAll(".qdot").forEach((d, i) => { d.classList.toggle("on", i === n); d.classList.toggle("ok", qAnswered(box, i)); });
    box.querySelector(".qnav-n").textContent = `${n + 1} of ${pages.length}`;
    box.querySelector("[data-back]").disabled = n === 0;
    box.querySelector("[data-next]").hidden = n === last;
    box.querySelector('[data-a="answer"]').hidden = n !== last;
  }
  async function answerAsk(el, a) {
    const id = el.dataset.ask, note = el.querySelector("[data-note]")?.value.trim() || "";
    let answer;
    if (a === "allow") answer = { allow: true };
    else if (a === "grant") answer = { allow: true, grant: JSON.parse(el.dataset.grant || "null") };
    else if (a === "deny") answer = { allow: false, message: note };
    else if (a === "answer") {
      answer = {};
      el.querySelectorAll(".opts").forEach(o => {
        const i = o.dataset.q, own = ownWords(el, i);
        const picked = [...o.querySelectorAll('.opt[aria-pressed="true"]')].map(b => b.dataset.v);
        // several picks keep the typed words too, as one more answer; one pick or words: whichever was given
        answer[i] = o.dataset.multi ? (own ? [...picked, own] : picked) : own || picked[0] || "";
      });
    } else if (a.startsWith("plan-")) {
      answer = a === "plan-no" ? { approve: false, message: note } : { approve: true, mode: { "plan-auto": "auto", "plan-default": "default" }[a] };
    }
    el.querySelectorAll("button, input").forEach(x => x.disabled = true);
    // answered: what it was saying (most often the question itself, read out) stops, and what it says next is heard
    if (live.on) live.turnStarted(); else if (tts.on || tts.playing) tts.stop();
    try { await api(`/agent/api/sessions/${S.id}/answer`, { ask_id: id, answer }); } catch (x) { toast(x.message); el.querySelectorAll("button, input").forEach(b => b.disabled = false); }
  }

  // ---------- the reply being written ----------
  function draftBox() {
    let d = $("#ag-draft");
    if (!d) { d = document.createElement("div"); d.id = "ag-draft"; d.className = "turn"; $("#ag-log").insertBefore(d, $("#ag-log .working")); }
    return d;
  }
  function draftStart(i, b) {
    const d = draftBox();
    let el;
    if (b.type === "thinking") { el = thinkEl(b.thinking || "", true); el.hidden = !(b.thinking || "").trim(); }
    else if (b.type === "text") { el = frag(`<div class="msg md"></div>`); el._text = b.text || ""; el._shown = 0; }
    else if (b.type === "tool_use") { el = toolCard({ id: b.id, name: b.name, input: {} }); if (b.name === "Thinking") { el._grp = "draft"; } else { el.querySelector(".ts").textContent = "…"; S.cards.delete(b.id); el._json = b.partial_input || ""; el._grp = "draft"; if (b.id) { toolBegan.set(b.id, toolBegan.get(b.id) || Date.now()); setStatus(el, "run"); } } }
    else return;
    S.draft.set(i, { el, b: { ...b } });
    if (b.type === "text") setPhase("writing"); else if (b.type === "tool_use") setPhase("calling a tool");
    else if (b.type === "thinking" && !el.hidden) setPhase("thinking");
    d.append(el);
    if (b.type === "text" && el._text) paint(i);
    drawBusy();
    scrollEnd();
  }
  function setPhase(p) { if (S.phase !== p) { S.phase = p; drawBusy(); } }
  function draftDelta(i, type, text) {
    const x = S.draft.get(i); if (!x) return;
    if (type === "thinking") { const tb = x.el.querySelector(".tb"); if (tb.lastChild) tb.lastChild.appendData(text); else tb.textContent = text; thinkLatest(x.el); if (x.el.hidden && tb.textContent.trim()) { x.el.hidden = false; setPhase("thinking"); } if (x.el.open && !tb._q) { tb._q = 1; requestAnimationFrame(() => { tb._q = 0; tb.scrollTop = tb.scrollHeight; }); } }
    else if (type === "text") { x.el._text += text; paint(i); }
    else if (type === "input") {
      if (x.el.classList.contains("think-switch")) return;
      x.el._json += text;
      const m = x.el._json.match(/"(?:command|file_path|pattern|url|query|description|path)"\s*:\s*"((?:[^"\\]|\\.)*)/);
      const ts = x.el.querySelector(".ts");
      if (m && ts) ts.textContent = m[1].replace(/\\n/g, " ").replace(/\\"/g, '"');
      growing(x.el);
    }
    scrollEnd();
  }
  let painting = new Set(), paintQueued = false;
  function paint(i) {             // markdown at most once a frame, however fast the tokens come
    painting.add(i);
    if (paintQueued) return;
    paintQueued = true;
    requestAnimationFrame(() => {
      paintQueued = false;
      for (const j of painting) { const x = S.draft.get(j); if (x && x.b.type === "text") { x.el.innerHTML = mdRender(x.el._text); window.BRich?.live?.(x.el); fresh(x.el); } }   // only text: the slot may hold a newer step by now
      painting.clear();
      scrollEnd();
    });
  }
  /* the stream's new words fade in where they land, at once (nothing held back): markdown is drawn again each frame, so
     the text past what was shown last frame is wrapped as it is drawn */
  function fresh(el) {
    const now = performance.now(), nodes = [], walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    let total = 0, t;
    while ((t = walk.nextNode())) { nodes.push([t, total]); total += t.data.length; }
    // where each frame's new text began and when: a fade goes on across the redraws (each frame draws it all again)
    const marks = (el._marks || []).filter(m => now - m.t < FADE);
    if (total > (el._shown || 0)) marks.push({ at: el._shown || 0, t: now });
    el._shown = total; el._marks = marks;
    if (!marks.length) return;
    const from = marks[0].at, cuts = [...new Set(marks.map(m => m.at))].sort((a, b) => a - b);
    for (const [node, start] of nodes) {
      const end = start + node.data.length;
      if (end <= from || node.parentNode?.closest?.("pre, .katex, svg")) continue;
      let cur = node, pos = start;
      for (const c of [...cuts.filter(a => a > pos && a < end), end]) {
        const piece = cur, rest = c < end ? cur.splitText(c - pos) : null;
        const m = marks.findLast(x => x.at <= pos);
        if (m && piece.data.trim()) {
          const sp = document.createElement("span"); sp.className = "fresh"; sp.style.animationDelay = `${Math.round(m.t - now)}ms`;
          piece.replaceWith(sp); sp.append(piece);
        }
        if (!rest) break;
        cur = rest; pos = c;
      }
    }
  }
  const FADE = 350;
  /* a file being written: its size, growing as the model writes it (Write's content, Edit's new text) */
  function growing(el) {
    if (!/^(Write|Edit|MultiEdit|ApplyPatch|NotebookEdit)$/.test(el.dataset.name || "")) return;
    const j = el._json, at = j.search(/"(?:content|new_string|new_source|patch)"\s*:\s*"/);
    if (at < 0) return;
    const raw = j.slice(j.indexOf('"', j.indexOf(":", at)) + 1);
    const lines = (raw.match(/\\n/g) || []).length + 1, chars = raw.length - (raw.match(/\\./g) || []).length;
    const tm = el.querySelector(".tm");
    if (tm && !tm._q) { tm._q = 1; requestAnimationFrame(() => { tm._q = 0; tm.textContent = `${lines.toLocaleString()} lines · ${fmtSize(chars)}`; }); }
  }
  const fmtSize = n => n < 1000 ? `${n} B` : n < 1e6 ? `${(n / 1000).toFixed(n < 1e4 ? 1 : 0)} KB` : `${(n / 1e6).toFixed(1)} MB`;
  function clearDraft() {          // the saved reply replaces it: the thinking you opened stays open there
    S.keepOpen = [...($("#ag-draft")?.querySelectorAll(".think") || [])].map(t => t.open);
    for (const t of $("#ag-draft")?.querySelectorAll(".tool:not(.stepsum)") || []) if (t.querySelector(":scope > .tbody")?.hidden === false) openCards.add(t.dataset.id);
    $("#ag-draft")?.remove(); S.draft.clear(); painting.clear(); drawBusy();
  }

  // ---------- scrolling: follow the end unless the user scrolled up ----------
  let stick = true;
  const log = $("#ag-log");
  // only the user's own scrolling lets go of the end: the page's (content growing, swapped, anchored) never does
  let userScroll = 0, touching = false, lastTop = 0, lastHeight = 0;
  const touched = () => { userScroll = Date.now(); };
  const userBusy = () => touching || dragging || Date.now() - userScroll < 600;
  ["wheel", "touchmove"].forEach(k => log.addEventListener(k, touched, { passive: true }));
  // a finger on the chat: nothing moves it under the finger, nor while the scroll it flicked still glides
  log.addEventListener("touchstart", () => { touching = true; touched(); }, { passive: true });
  addEventListener("touchend", () => { if (touching) { touching = false; touched(); } }, { passive: true });
  addEventListener("touchcancel", () => { if (touching) { touching = false; touched(); } }, { passive: true });
  let dragging = false;                         // the scrollbar, held
  log.addEventListener("pointerdown", e => { if (e.target === log && e.offsetX > log.clientWidth) { dragging = true; touched(); } });
  addEventListener("pointerup", () => { dragging = false; });
  log.addEventListener("keydown", e => { if (["ArrowUp", "ArrowDown", "PageUp", "PageDown", "Home", "End", " "].includes(e.key)) touched(); });
  // over an embedded frame (a YouTube player) the wheel goes to the frame and never reaches the chat, yet the chat still
  // scrolls: any scroll while the pointer is there is the user's, or the chat would pull itself back down against them
  let overFrame = false;
  log.addEventListener("pointerover", e => { if (e.target.tagName === "IFRAME") overFrame = true; });
  log.addEventListener("pointerout", e => { if (e.target.tagName === "IFRAME") { overFrame = false; touched(); } });
  log.addEventListener("scroll", trimPad, { passive: true });
  log.addEventListener("scroll", () => { if (S.held?.length && log.scrollTop < 2 * log.clientHeight) requestAnimationFrame(() => drawHeld()); }, { passive: true });
  log.addEventListener("scroll", () => {
    if (overFrame) touched();
    const gap = log.scrollHeight - log.scrollTop - log.clientHeight, atEnd = gap < 80;
    // up only when the page stayed the same height: content shrinking at the end pulls the scroll up by itself
    const up = log.scrollTop < lastTop - 1 && log.scrollHeight >= lastHeight;
    lastTop = log.scrollTop; lastHeight = log.scrollHeight;
    if (userBusy()) {
      touched();                               // a glide after the finger lifts is still the user's
      // the user's scroll follows the end only if it lands there: up, or down short of the end, is reading
      stick = !up && atEnd;
    }
    else if (atEnd) stick = true;
    else if (stick) scrollEnd();               // pushed off the end by the page itself: back down
    jumpShow();
  }, { passive: true });
  // the arrow is for being away from the end: never shown at the end itself, whatever led there
  const jumpShow = () => { $("#ag-jump").hidden = stick || log.scrollHeight - log.scrollTop - log.clientHeight < 8 || log.scrollHeight <= log.clientHeight; };
  let scrollQueued = false, scrollLater = 0;
  function scrollEnd(force) {     // once a frame, however many pieces arrive in it
    if (force) { stick = true; touching = false; userScroll = 0; }
    if (!stick || scrollQueued) return;
    if (userBusy()) {             // the user's hand is on it: catch up once they let go
      clearTimeout(scrollLater); scrollLater = setTimeout(() => scrollEnd(), 300);
      return;
    }
    scrollQueued = true;
    // following the end: room held for a closed fold isn't needed (it would only scroll the chat up into empty space)
    requestAnimationFrame(() => { scrollQueued = false; if (stick && !userBusy()) { setPad(0); log.scrollTop = log.scrollHeight; } });
  }
  $("#ag-jump").onclick = () => scrollEnd(true);
  // opening or closing a step is reading, not following: the line clicked stays where it is and the step opens downward
  log.addEventListener("click", e => {
    const h = e.target.closest(".tool > .th, summary");
    if (!h || !log.contains(h) || e.target.closest("button, a") !== h && e.target.closest("button, a")) return;   // a copy button inside isn't opening it
    const top = h.getBoundingClientRect().top;
    stick = false; touched();
    requestAnimationFrame(() => { log.scrollTop += h.getBoundingClientRect().top - top; });
  }, true);
  // whatever grows in the log (a reply laid out, a card opened, an image loaded) keeps the end in view while following
  const grown = new ResizeObserver(() => { if (stick) scrollEnd(); else requestAnimationFrame(jumpShow); });
  new MutationObserver(ms => { for (const m of ms) for (const n of m.addedNodes) if (n.nodeType === 1) grown.observe(n); })
    .observe(log, { childList: true });
  [...log.children].forEach(n => grown.observe(n));
  // the dock under the log growing (a queued message, the task list) pushes the conversation up by as much, so its end
  // isn't left behind the dock; shrinking gives the room back
  let dockH = 0;
  new ResizeObserver(([e]) => {
    const h = e.borderBoxSize?.[0]?.blockSize ?? e.target.offsetHeight, d = h - dockH;
    dockH = h;
    if (!d) return;
    log.scrollTop += d;                           // at once, in step with the dock: at the end, it stays at the end
  }).observe(document.querySelector("#view-agent .dock") || $("#ag-queued").parentElement);

  // ---------- the files the session made ----------
  /* Worked out from the log itself: each successful Write, Edit, MultiEdit and ApplyPatch, with the diff it returned
     (so a file's lines added and removed add up over the session). Opening one fetches it from the agent. */
  const F = { list: [], view: null, raw: false, queued: false, disk: null, timer: 0, tabs: [] };
  /* tabs: each file opened keeps its own pane, drawn once, so going back to it is instant and a page keeps its state;
     the list of files is a pane too */
  function pane(path) {
    const body = $("#ag-fp-body");
    let p = [...body.children].find(x => x._path === path);
    if (!p) { p = document.createElement("div"); p.className = "fpane"; p._path = path; body.append(p); }
    for (const x of body.children) x.hidden = x !== p;
    return p;
  }
  function dropTab(path) {
    const i = F.tabs.indexOf(path); if (i < 0) return;
    F.tabs.splice(i, 1);
    [...$("#ag-fp-body").children].find(x => x._path === path)?.remove();
    if (F.view && F.view.path === path) {
      const next = F.tabs[Math.min(i, F.tabs.length - 1)];
      if (next) openFile(next, "tab"); else { F.view = null; drawFiles(); }
    }
    drawTabs();
  }
  function drawTabs() {
    const t = $("#ag-ft-row");
    $("#ag-fp-tabs").hidden = !F.tabs.length;
    t.innerHTML = F.tabs.map(p => { const n = p.split("/").pop(), on = F.view && F.view.path === p;
      return `<div class="ft${on ? " on" : ""}" role="presentation"><button class="ft-n" role="tab" aria-selected="${!!on}" data-tab="${esc(p)}" title="${esc(p)}">${esc(n)}</button><button class="ft-x" data-untab="${esc(p)}" title="Close ${esc(n)}" aria-label="Close ${esc(n)}">${I.x}</button></div>`; }).join("");
    t.querySelector(".ft.on")?.scrollIntoView({ block: "nearest", inline: "nearest" });
    tabArrows(); saveTabs();
  }
  // the tabs a chat had open, and which was in front, come back after a reload: kept in this browser, per chat
  const tabKey = () => `agent.tabs.${S.id}`;
  function saveTabs() {
    if (!S.id || F.restored !== S.id) return;          // not before this chat's own were put back
    try { localStorage.setItem(tabKey(), JSON.stringify({ tabs: F.tabs, on: F.view ? F.view.path : F.front || null })); } catch (_) {}
  }
  function restoreTabs() {
    if (!S.id || F.restored === S.id) return;
    F.restored = S.id;
    let v = null; try { v = JSON.parse(localStorage.getItem(tabKey()) || "null"); } catch (_) {}
    if (!v || !Array.isArray(v.tabs)) return;
    const ok = p => F.list.some(f => f.path === p && f.how !== "deleted");
    F.tabs = v.tabs.filter(ok);
    F.front = v.on && ok(v.on) ? v.on : null;       // shown once the panel is drawn
    drawTabs();
  }
  // more tabs than fit: arrows at the sides scroll them, and so does the mouse wheel over them
  function tabArrows() {
    const t = $("#ag-ft-row"), over = t.scrollWidth > t.clientWidth + 1;
    $("#ag-fp-tabs .ft-arrow.l").hidden = !over || t.scrollLeft <= 1;
    $("#ag-fp-tabs .ft-arrow.r").hidden = !over || t.scrollLeft + t.clientWidth >= t.scrollWidth - 1;
  }
  $("#ag-ft-row").addEventListener("scroll", tabArrows, { passive: true });
  $("#ag-ft-row").addEventListener("wheel", e => {
    if (Math.abs(e.deltaY) <= Math.abs(e.deltaX)) return;
    e.preventDefault(); $("#ag-ft-row").scrollLeft += e.deltaY; tabArrows();
  }, { passive: false });
  new ResizeObserver(tabArrows).observe($("#ag-ft-row"));
  const filesOpen = () => { try { return localStorage.getItem("agent.files") !== "closed"; } catch (_) { return true; } };
  function collectFiles() {
    const calls = new Map(), files = new Map();
    for (const e of S.events) {
      if (e.kind === "assistant") for (const b of e.content || []) if (b.type === "tool_use") calls.set(b.id, b);
      if (e.kind !== "tool_result" || e.is_error) continue;
      const call = calls.get(e.tool_use_id);
      if (!call || !["Write", "Edit", "MultiEdit", "ApplyPatch"].includes(call.name)) continue;
      const diff = (e.display || {}).diff || "";
      let cur = null;
      const touch = (path, how) => {
        const f = files.get(path) || { path, how, add: 0, del: 0, t: e.t };
        if (how === "new" && f.how !== "new" && !files.has(path)) f.how = "new";
        if (how === "deleted") f.how = "deleted"; else if (f.how === "deleted") f.how = "edited";
        f.t = e.t; files.set(path, f); return f;
      };
      const lines = diff.split("\n");
      for (let i = 0; i < lines.length; i++) {
        const l = lines[i];
        if (l.startsWith("--- ")) {
          const plus = lines[i + 1] || "", from = l.slice(4).replace(/^a\//, ""), to = plus.slice(4).replace(/^b\//, "");
          const gone = to === "/dev/null", fresh = from === "/dev/null" || /^@@ -0,0 /.test(lines[i + 2] || "");
          cur = touch(gone ? from : to, gone ? "deleted" : fresh ? "new" : "edited");
          i++;
        } else if (cur && l[0] === "+") cur.add++;
        else if (cur && l[0] === "-") cur.del++;
      }
      if (!diff && call.input && call.input.file_path) touch(call.input.file_path, call.name === "Write" ? "new" : "edited");
    }
    if (F.disk) {
      const disk = new Map(F.disk.map(d => [d.path, d]));
      for (const f of files.values()) { const d = disk.get(f.path); if (d && !d.exists) f.how = "deleted"; }
      for (const d of F.disk) if (d.extra && !files.has(d.path)) files.set(d.path, { path: d.path, how: "new", add: 0, del: 0, made: true });
    }
    return [...files.values()];
  }
  function checkDisk(soon) {              // where the files stand on disk: a command may have made, changed or deleted them
    clearTimeout(F.timer);
    const id = S.id;
    const pre = soon && F.pre?.id === id ? F.pre.p : null; F.pre = null;
    F.timer = setTimeout(async () => {
      try {
        const r = (pre && await pre) || await api(`/agent/api/sessions/${encodeURIComponent(id)}/files`);
        if (id !== S.id) return;
        F.disk = r.files;
        const before = F.list.length;
        F.list = collectFiles();
        restoreTabs();
        for (const t of [...F.tabs]) if (!F.list.some(f => f.path === t && f.how !== "deleted")) dropTab(t);
        if (F.view) openFile(F.view.path, true);
        drawFiles(before === 0 && F.list.length > 0);
        if (F.front) { const p = F.front; F.front = null; if (root.classList.contains("files-open") && !F.view) openFile(p, "tab"); }
      } catch (_) {}
    }, soon ? 0 : 400);
  }
  function filesChanged(e) {
    checkDisk();
    if (F.queued) return;
    F.queued = true;
    requestAnimationFrame(() => {
      F.queued = false;
      const before = F.list.length;
      F.list = collectFiles();
      if (F.view && e && F.list.some(f => f.path === F.view.path)) openFile(F.view.path, true);   // it changed: fresh
      drawFiles(before === 0 && F.list.length > 0);   // listed only: a file opens when you pick it, never by itself
    });
  }
  // a file opening the Files panel: the sessions sidebar steps aside for it (wide screens; an open panel leaves it be)
  function roomForFiles() { if (wide() && !root.classList.contains("side-hidden")) sideHidden(true); }
  function showFile(path) {
    if (!root.classList.contains("files-open")) { roomForFiles(); root.classList.add("files-open"); try { localStorage.setItem("agent.files", "open"); } catch (_) {} }
    F.view = { path }; drawFiles();
    openFile(path);
  }
  function linkFiles() {                  // a file's name in a reply (`charts.html`) opens it
    const by = new Map();
    for (const f of F.list) if (f.how !== "deleted") { by.set(f.path, f.path); by.set(f.path.split("/").pop(), f.path); }
    $("#ag-log").querySelectorAll(".md code:not(pre code)").forEach(c => {
      const path = by.get(c.textContent.trim());
      if (path) { c.classList.add("flink"); c.dataset.file = path; c.title = "Open in Files"; }
    });
  }
  $("#ag-log").addEventListener("click", e => {
    const c = e.target.closest("code.flink"); if (!c) return;
    showFile(c.dataset.file);
  });
  function common(paths) {
    if (!paths.length) return "";
    const parts = paths.map(p => p.split("/").slice(0, -1));
    const out = [];
    for (let i = 0; i < parts[0].length; i++) { if (parts.every(x => x[i] === parts[0][i])) out.push(parts[0][i]); else break; }
    return out.join("/");
  }
  function drawFiles(first) {
    linkFiles();
    const n = F.list.length, panel = $("#ag-files");
    if (F.disk || !S.id) {                 // a chat's count is set once, when the disk says what is there: no flicker as chats switch
      $("#ag-files-btn").hidden = !n;
      $("#ag-files-n").textContent = F.list.filter(f => f.how !== "deleted").length || "";
    }
    const show = n > 0 && root.classList.contains("files-open");   // opened by you (the Files button, a file's name), never by a new file
    const was = panel.hidden;
    panel.hidden = !(n > 0 && root.classList.contains("files-open"));
    if (was && !panel.hidden && !first) slide(panel, "right", true);   // opened (not the page's first draw): it slides in
    $("#ag-files-btn").setAttribute("aria-pressed", String(!panel.hidden));
    if (panel.hidden) {                  // closed: its pages go too, so one the agent made can't go on playing sounds unseen
      if ($("#ag-fp-body").querySelector("iframe")) $("#ag-fp-body").innerHTML = "";
      return;
    }
    if (F.view) return;                  // the viewer draws itself
    const base = common(F.list.map(f => f.path));
    const where = S.meta.sandbox ? base : base.replace(info.home || "\u0000", "~");
    $("#ag-fp-head").innerHTML = `<b>Files</b><span class="dim" title="${esc(base)}">${esc(where || "/")}</span><span class="grow"></span>
      <button class="ib" data-f="zip" title="Download all (.zip)" aria-label="Download all"><svg viewBox="0 0 16 16"><path d="M8 2v8m0 0-3-3m3 3 3-3M3 13h10"/></svg></button>
      <button class="ib" data-f="close" title="Close" aria-label="Close the files">${I.x}</button>`;
    const order = [...F.list].sort((a, b) => a.path.localeCompare(b.path));
    drawTabs();
    pane(null).innerHTML = `<div class="fl">${order.map(f => {
      const rel = base ? f.path.slice(base.length + 1) : f.path, name = rel.split("/").pop(), dir = rel.slice(0, -name.length);
      return `<div class="fr"><button class="fi ${f.how}" data-open="${esc(f.path)}" ${f.how === "deleted" ? "disabled" : ""} title="${esc(f.path)}">
        <span class="fh">${f.how === "new" ? "A" : f.how === "deleted" ? "D" : "M"}</span>
        <span class="fn"><span class="dir">${esc(dir)}</span>${esc(name)}</span>
        <span class="fc">${f.add ? `<i class="a">+${f.add}</i>` : ""}${f.del ? `<i class="d">−${f.del}</i>` : ""}</span></button>${f.how === "deleted" ? "" :
        `<button class="ib fdl" data-dl="${esc(f.path)}" title="Download ${esc(name)}" aria-label="Download ${esc(name)}"><svg viewBox="0 0 16 16"><path d="M8 2v8m0 0-3-3m3 3 3-3M3 13h10"/></svg></button>`}</div>`;
    }).join("")}</div>`;
  }
  const viewUrl = path => `/agent/api/sessions/${encodeURIComponent(S.id)}/view${path.split("/").map(encodeURIComponent).join("/")}?t=${Date.now()}`;
  const fileUrl = (path, dl) => `/agent/api/sessions/${encodeURIComponent(S.id)}/file?path=${encodeURIComponent(path)}${dl ? "&download=1" : ""}`;
  window.BRich?.setImgUrl?.(p => fileUrl(p));   // a card's picture: a file in this chat's folder
  window.BUI?.setSend(async text => {           // a button, choice or form in a reply: sent as your message; a draft you were typing stays
    const draft = input.value; input.value = text; await send(); if (draft && !input.value) { input.value = draft; grow(); }
  });
  async function fetchBlob(url) {
    const r = await fetch(url, { headers: hdrs(false) });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || `HTTP ${r.status}`);
    return r.blob();
  }
  async function save(url, name) {
    try {
      const b = await fetchBlob(url), u = URL.createObjectURL(b);
      Object.assign(document.createElement("a"), { href: u, download: name }).click();
      setTimeout(() => URL.revokeObjectURL(u), 4000);
    } catch (x) { toast(x.message); }
  }
  async function openFile(path, quiet) {
    if (quiet === true) {                 // refreshes come in bursts as the agent works: one, once it settles
      clearTimeout(F.rt); F.rt = setTimeout(() => F.view && F.view.path === path && openFile(path, "now"), 300); return;
    }
    const name = path.split("/").pop(), md = /\.(md|markdown)$/i.test(name), img = /\.(png|jpe?g|gif|webp|avif|bmp|svg)$/i.test(name),
      html = /\.html?$/i.test(name), pdf = /\.pdf$/i.test(name);
    if (!F.tabs.includes(path)) F.tabs.push(path);
    const body = pane(path);
    const prev = quiet ? body._text : undefined;     // a refresh, or a tab come back to, redraws only what changed
    F.view = { path, text: body._text };
    drawTabs();
    $("#ag-fp-head").innerHTML = `<button class="ib" data-f="back" title="All files" aria-label="All files"><svg viewBox="0 0 16 16"><path d="M10 3 5 8l5 5"/></svg></button>
      <b class="vn" title="${esc(path)}">${esc(name)}</b><span class="grow"></span>
      ${html && !key() ? `<a class="ib" href="${esc(viewUrl(path))}" target="_blank" rel="noopener noreferrer" title="Open in a new tab" aria-label="Open in a new tab"><svg viewBox="0 0 16 16"><path d="M9 2.5h4.5V7M13.5 2.5 7.5 8.5M12 9.5v3.2c0 .5-.4.8-.8.8H3.3c-.5 0-.8-.3-.8-.8V4.8c0-.4.3-.8.8-.8h3.2"/></svg></a>` : ""}
      ${html && !F.raw ? conButton(path) : ""}
      ${html ? `<button class="ib" data-f="reload" title="Reload the page" aria-label="Reload the page"><svg viewBox="0 0 16 16"><path d="M13 8a5 5 0 1 1-1.5-3.6M13 2.5v3h-3"/></svg></button>` : ""}
      ${md || html ? `<button class="ib" data-f="raw" aria-pressed="${F.raw}" title="${F.raw ? "Show the preview" : "Show the source"}" aria-label="${F.raw ? "Show the preview" : "Show the source"}">${F.raw
        ? `<svg viewBox="0 0 16 16"><path d="M1.5 8S4 3.5 8 3.5 14.5 8 14.5 8 12 12.5 8 12.5 1.5 8 1.5 8z"/><circle cx="8" cy="8" r="2"/></svg>`
        : `<svg viewBox="0 0 16 16"><path d="m5.5 4.5-3.5 3.5 3.5 3.5M10.5 4.5l3.5 3.5-3.5 3.5"/></svg>`}</button>` : ""}
      ${img || pdf ? "" : `<button class="ib" data-f="copy" title="Copy" aria-label="Copy"><svg viewBox="0 0 16 16"><rect x="5" y="5" width="8.5" height="8.5" rx="1.5"/><path d="M3 10.5V3.8A1.3 1.3 0 0 1 4.3 2.5H10"/></svg></button>`}
      <button class="ib" data-f="dl" title="Download" aria-label="Download"><svg viewBox="0 0 16 16"><path d="M8 2v8m0 0-3-3m3 3 3-3M3 13h10"/></svg></button>
      <button class="ib" data-f="close" title="Close" aria-label="Close the files">${I.x}</button>`;
    if (!quiet || !body.firstChild) body.innerHTML = `<p class="dim fp-msg">Loading…</p>`;
    try {
      const b = await fetchBlob(fileUrl(path));
      if (!F.view || F.view.path !== path) return;
      const top = body.scrollTop;
      if (pdf) {                         // the browser's own PDF viewer, from the bytes as a PDF (whatever type they came as)
        if (quiet && body.querySelector(".fv-pdf") && body._size === b.size) return; body._size = b.size;
        const u = URL.createObjectURL(new Blob([b], { type: "application/pdf" }));
        body.innerHTML = `<iframe class="fv-pdf" src="${u}" title="${esc(name)}"></iframe>`; body._text = F.view.text = null;
      } else if (img) { if (quiet && body.querySelector(".fv-img") && body._size === b.size) return; body._size = b.size;
        const u = URL.createObjectURL(b); body.innerHTML = `<div class="fv-img"><img src="${u}" alt="${esc(name)}"></div>`; body._text = F.view.text = null; }
      else {
        const text = await b.text();
        if (prev !== undefined && text === prev && body.firstElementChild && !body.querySelector(":scope > .fp-msg")) return;   // the same: a page isn't reloaded
        body._text = F.view.text = text;
        if (/\u0000/.test(text.slice(0, 4000))) body.innerHTML = `<p class="dim fp-msg">A binary file (${num(b.size)} bytes): download it to open it.</p>`;
        else if (md && !F.raw) { body.innerHTML = `<div class="fv-md md">${mdRender(text)}</div>`; decorate(body); }
        // a page the agent made, drawn as it is: in a frame with no origin of its own ("allow-scripts" without
        // "allow-same-origin"), so its scripts run but reach nothing of this page, the agent's API or the key. It loads
        // from its address in the session's folder, so the styles, scripts and pictures it links to by a relative path
        // load too. With a key the frame can't send it, so the page is given as text (its own files inline only)
        else if (html && !F.raw) {
          body.innerHTML = `<iframe class="fv-html" sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox allow-forms allow-modals allow-downloads" referrerpolicy="no-referrer" title="${esc(name)}"></iframe>`;
          const fr = body.querySelector("iframe");
          fr.name = "__basalt_store=" + pageStore.get(path);   // what the page saved before (web/pagestore.js reads it)
          fr._store = pageStore.key(path); fr._path = path; F.cons[path] = [];
          if (key() || window.BDemo?.on) fr.srcdoc = await pageStore.inline(text);   // demo mode: its files live in the page
          else fr.src = viewUrl(path);
        }
        else body.innerHTML = `<pre class="fv-code">${esc(text.length > 400000 ? text.slice(0, 400000) + "\n…" : text)}</pre>`;
      }
      if (quiet) body.scrollTop = top; else body.scrollTop = 0;
      if (html) drawCon();
    } catch (x) { body.innerHTML = `<p class="dim fp-msg">${esc(x.message)}</p>`; body._text = undefined; }
  }
  /* a page's own storage in the Files panel: its frame has no origin (so no localStorage of its own), and web/pagestore.js
     stands in for it there; what the page saves comes here and is kept on this device, per chat and file */
  const pageStore = {
    key: path => `ag-page:${S.id}:${path}`,
    get(path) { try { return localStorage.getItem(this.key(path)) || "{}"; } catch (_) { return "{}"; } },
    js: null,
    async inline(text) {                    // a page given as text: the stand-in goes in it as the server puts it in a served one
      this.js = this.js || await fetch("/agent/pagestore.js").then(r => r.text()).catch(() => "");
      const tag = `<script>${this.js.replace(/<\/script/gi, "<\\/script")}<\/script>`;
      const m = text.slice(0, 4096).match(/<head\b[^>]*>|<html\b[^>]*>|<!doctype[^>]*>/i);
      return m ? text.slice(0, m.index + m[0].length) + tag + text.slice(m.index + m[0].length) : tag + text;
    },
  };
  /* a page's errors and warnings (web/pagestore.js sends them): counted on the head's console button, listed under it */
  F.cons = {}; F.conShut = new Set();     // pages whose list was closed by hand: not opened again till they reload
  const CON_ICON = `<svg viewBox="0 0 16 16"><path d="M8 1.8 14.6 13.5H1.4Z"/><path d="M8 6.2v3.4M8 11.6v.1"/></svg>`;
  function conButton(path) {          // shown only once the page has an error or a warning: each counted, in its colour
    const log = F.cons[path] || [], err = log.filter(x => x.level === "error").length, warn = log.length - err;
    if (!log.length) return `<span class="fv-con-slot" hidden></span>`;
    const what = [err && `${err} error${err > 1 ? "s" : ""}`, warn && `${warn} warning${warn > 1 ? "s" : ""}`].filter(Boolean).join(", ");
    const n = k => k > 99 ? "99+" : k;
    return `<button class="ib fv-con${err ? " err" : " warn"}" data-f="console" aria-pressed="${!!F.conOpen}" title="Console: ${what}" aria-label="Console: ${what}">${CON_ICON}<span class="fv-n">${err ? `<i class="e">${n(err)}</i>` : ""}${warn ? `<i class="w">${n(warn)}</i>` : ""}</span></button>`;
  }
  function drawCon() {
    if (!F.view) return;
    const path = F.view.path, b = $("#ag-fp-head :is(.fv-con, .fv-con-slot)");
    if (b) b.outerHTML = conButton(path);
    const body = pane(path);
    let box = body.querySelector(":scope > .fv-conlist");
    // nothing to list (no button either): no list, even when it was open before the page reloaded clean
    if (!F.conOpen || !body.querySelector("iframe.fv-html") || !(F.cons[path] || []).length) { box?.remove(); body.classList.remove("has-con"); return; }
    if (!box) { box = document.createElement("div"); box.className = "fv-conlist"; body.append(box); }
    body.classList.add("has-con");
    const log = F.cons[path] || [];
    box.innerHTML = `<div class="fv-conhead"><b>Console</b><span class="dim">${log.length ? `${log.length} message${log.length > 1 ? "s" : ""}` : "No errors or warnings"}</span><span class="grow"></span>${log.length ? `<button class="btn q sm" data-f="consend" title="Send these messages to the agent, to fix">Send to chat</button><button class="btn q sm" data-f="conclear">Clear</button>` : ""}</div>
      ${log.map(x => `<div class="fv-cl ${x.level}"><span>${x.level === "error" ? "Error" : "Warning"}</span><pre>${esc(x.text)}</pre></div>`).join("")}`;
    box.scrollTop = box.scrollHeight;
  }
  addEventListener("message", e => {
    const c = e.data && typeof e.data === "object" && e.data.basaltConsole;
    if (!c || typeof c !== "object") return;
    const fr = [...document.querySelectorAll("iframe.fv-html")].find(f => f.contentWindow === e.source);
    if (!fr || !fr._path) return;
    if (c.level === "reset") { F.cons[fr._path] = []; F.conShut.delete(fr._path); }
    else if (c.level === "error" || c.level === "warn") {
      (F.cons[fr._path] ||= []).push({ level: c.level, text: String(c.text || "").slice(0, 3000) });
      // an error opens the list by itself, unless it was closed since this page loaded (warnings only count)
      if (c.level === "error" && !F.conOpen && !F.conShut.has(fr._path)) F.conOpen = true;
    }
    // a burst (a page failing several ways as it loads) is drawn once it settles, all together, not line by line
    // (at most a quarter second after the first: a page erroring on every frame still updates)
    if (F.view && F.view.path === fr._path && !F.conT) F.conT = setTimeout(() => { F.conT = 0; drawCon(); }, 250);
  });
  addEventListener("message", e => {
    const d = e.data; if (!d || typeof d !== "object" || !d.basaltStore || typeof d.basaltStore !== "object") return;
    const fr = [...document.querySelectorAll("iframe.fv-html")].find(f => f.contentWindow === e.source);
    if (!fr || !fr._store) return;            // only a page the panel is showing, into its own slot
    const json = JSON.stringify(d.basaltStore);
    if (json.length > 1_000_000) return;      // a page's store, not a dump: kept small
    try { localStorage.setItem(fr._store, json); } catch (_) {}
  });
  /* the Files panel's width: dragged from its left edge, kept for next time; double-click goes back to the default */
  const FW = { min: 280, chat: 360 };
  function setFilesWidth(w) {
    const panel = $("#ag-files");
    if (w == null) { panel.style.width = ""; try { localStorage.removeItem("agent.filesWidth"); } catch (_) {} return; }
    const room = panel.parentElement.getBoundingClientRect().width - FW.chat;
    w = Math.round(Math.max(FW.min, Math.min(w, room)));
    panel.style.width = `${w}px`;
    try { localStorage.setItem("agent.filesWidth", w); } catch (_) {}
  }
  try { const w = +localStorage.getItem("agent.filesWidth"); if (w) $("#ag-files").style.width = `${w}px`; } catch (_) {}
  const SW = { min: 200, max: 480 };                 // the sidebar's width, dragged like the Files panel's
  function setSideWidth(w) {
    if (w == null) { root.style.removeProperty("--side"); try { localStorage.removeItem("agent.sideWidth"); } catch (_) {} return; }
    w = Math.round(Math.max(SW.min, Math.min(w, SW.max, innerWidth - 420)));
    root.style.setProperty("--side", `${w}px`);
    try { localStorage.setItem("agent.sideWidth", w); } catch (_) {}
  }
  try { const w = +localStorage.getItem("agent.sideWidth"); if (w) root.style.setProperty("--side", `${w}px`); } catch (_) {}
  {
    const g = $("#ag-side-grip");
    g.addEventListener("pointerdown", e => {
      if (innerWidth <= 860) return;
      e.preventDefault(); g.setPointerCapture(e.pointerId);
      const left = $("#ag-side").getBoundingClientRect().left;
      root.classList.add("resizing", "resizing-side");
      const move = ev => setSideWidth(ev.clientX - left);
      const up = () => { root.classList.remove("resizing", "resizing-side"); g.removeEventListener("pointermove", move); g.removeEventListener("pointerup", up); g.removeEventListener("pointercancel", up); };
      g.addEventListener("pointermove", move); g.addEventListener("pointerup", up); g.addEventListener("pointercancel", up);
    });
    g.addEventListener("dblclick", () => setSideWidth(null));
    g.addEventListener("keydown", e => {
      const step = e.shiftKey ? 80 : 20, w = $("#ag-side").getBoundingClientRect().width;
      if (e.key === "ArrowRight") { e.preventDefault(); setSideWidth(w + step); }
      else if (e.key === "ArrowLeft") { e.preventDefault(); setSideWidth(w - step); }
    });
  }
  {
    const g = $("#ag-fp-grip");
    g.addEventListener("pointerdown", e => {
      if (innerWidth <= 860) return;
      e.preventDefault(); g.setPointerCapture(e.pointerId);
      const right = $("#ag-files").getBoundingClientRect().right;
      root.classList.add("resizing");
      const move = ev => setFilesWidth(right - ev.clientX);
      const up = () => { root.classList.remove("resizing"); g.removeEventListener("pointermove", move); g.removeEventListener("pointerup", up); g.removeEventListener("pointercancel", up); };
      g.addEventListener("pointermove", move); g.addEventListener("pointerup", up); g.addEventListener("pointercancel", up);
    });
    g.addEventListener("dblclick", () => setFilesWidth(null));
    g.addEventListener("keydown", e => {
      const step = e.shiftKey ? 80 : 20, w = $("#ag-files").getBoundingClientRect().width;
      if (e.key === "ArrowLeft") { e.preventDefault(); setFilesWidth(w + step); }
      else if (e.key === "ArrowRight") { e.preventDefault(); setFilesWidth(w - step); }
    });
  }
  $("#ag-files-btn").onclick = () => {
    const open = !root.classList.contains("files-open");
    const fp = $("#ag-files");
    if (fp._closing) { fp._closing = false; slide(fp, "right", true); return; }   // clicked again mid-close: it comes back
    if (!open && !fp.hidden) {             // closing: slide out first, then hide
      fp._closing = true;
      slide(fp, "right", false, () => { fp._closing = false; root.classList.remove("files-open"); try { localStorage.setItem("agent.files", "closed"); } catch (_) {} F.view = null; drawFiles(); });
      return;
    }
    root.classList.toggle("files-open", open);
    try { localStorage.setItem("agent.files", open ? "open" : "closed"); } catch (_) {}
    if (!open) F.view = null;
    drawFiles();
  };
  $("#ag-files").addEventListener("click", e => {
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.open) { openFile(b.dataset.open, F.tabs.includes(b.dataset.open) ? "tab" : undefined); return; }
    if (b.dataset.tab) { openFile(b.dataset.tab, "tab"); return; }
    if (b.dataset.tabscroll) { const t = $("#ag-ft-row"); t.scrollBy({ left: +b.dataset.tabscroll * t.clientWidth * 0.7, behavior: "smooth" }); setTimeout(tabArrows, 400); return; }
    if (b.dataset.untab) { dropTab(b.dataset.untab); return; }
    if (b.dataset.dl) { save(fileUrl(b.dataset.dl, true), b.dataset.dl.split("/").pop()); return; }
    switch (b.dataset.f) {
      case "close": $("#ag-files-btn").click(); break;
      case "back": F.view = null; drawFiles(); break;
      case "reload": if (F.view) openFile(F.view.path); break;
      case "console": F.conOpen = !F.conOpen; if (F.view) F.conShut[F.conOpen ? "delete" : "add"](F.view.path); drawCon(); break;
      case "conclear": if (F.view) { F.cons[F.view.path] = []; F.conOpen = false; drawCon(); } break;   // its button goes too
      case "consend": if (F.view && S.id) {   // sent at once as a message of its own: the message box keeps what is typed in it
        const log = F.cons[F.view.path] || [];
        if (!log.length) break;
        const body = log.map(x => `${x.level === "error" ? "Error" : "Warning"}: ${x.text}`).join("\n").slice(0, 12000).replace(/```/g, "ˋˋˋ");
        const fence = "```";
        const text = `The page ${F.view.path} shows ${log.length === 1 ? "this console message" : `these ${log.length} console messages`}:\n\n${fence}\n${body}\n${fence}\n\nPlease fix ${log.length === 1 ? "it" : "them"}.`;
        sfx.play("send"); stick = true;
        api(`/agent/api/sessions/${S.id}/message`, { text }).then(() => toast("Sent to the chat"), x => toast(x.message));
      } break;
      case "zip": save(`/agent/api/sessions/${encodeURIComponent(S.id)}/files.zip`, `${(S.meta.title || "files").replace(/[^\w.-]+/g, "-").slice(0, 60)}.zip`); break;
      case "dl": save(fileUrl(F.view.path, true), F.view.path.split("/").pop()); break;
      case "copy": if (F.view.text != null) copy(F.view.text).then(() => copied(b)); break;
      case "raw": F.raw = !F.raw; openFile(F.view.path); break;
    }
  });
  // a file named in the conversation opens in the panel: the path on a tool card
  $("#ag-log").addEventListener("dblclick", e => {
    const c = e.target.closest(".tool"); if (!c) return;
    const p = c._input && c._input.file_path;
    if (p && F.list.some(f => f.path === p)) { if (!root.classList.contains("files-open")) roomForFiles(); root.classList.add("files-open"); openFile(p); drawFiles(); }
  });

  // ---------- todos ----------
  // the step you're on, counted from 1: the done ones and the one under way (1/3 at the start, 3/3 on the last)
  const todoStep = t => t.filter(x => x.status === "completed" || x.status === "cancelled").length + (t.some(x => x.status === "in_progress") ? 1 : 0);
  function drawTodos(todos) {
    const open = (todos || []).some(t => t.status !== "completed" && t.status !== "cancelled");
    $("#ag-todos").hidden = !todos || !todos.length || !open;  // a finished list goes away; the step cards in the chat keep it
    $("#ag-todos").classList.toggle("all-done", !open);
    if ($("#ag-todos").hidden) return;
    // a header that folds the list to one line (the step under way). A new list starts folded, out of the way; opened,
    // it stays open till another list takes its place
    const now = todos.find(t => t.status === "in_progress") || todos.find(t => t.status === "pending");
    const key = `${S.id}|${todos.length}|${todos[0]?.content || ""}`;
    const shut = !todosOpen.has(key);
    $("#ag-todos").classList.toggle("shut", shut);
    const was = $("#ag-todos .todo-head .bar i")?.style.width;    // the fill grows from where it was, not from nothing
    $("#ag-todos").innerHTML = `<button type="button" class="todo-head" aria-expanded="${!shut}" title="${shut ? "Show the list" : "Fold the list"}">
      <svg class="chev" viewBox="0 0 16 16"><path d="m4.5 6 3.5 3.5L11.5 6"/></svg><b>Tasks</b><span class="cnt">${todoStep(todos)}/${todos.length}</span>${open ? "" : `<span class="fin">✓ Done</span>`}
      <span class="cur">${shut && open && now ? esc(now.status === "in_progress" && now.activeForm ? now.activeForm : now.content) : ""}</span>
      <span class="bar"><i style="width:${Math.round(100 * todoStep(todos) / todos.length)}%"></i></span></button>${shut ? "" : todoList(todos)}`;
    const fill = $("#ag-todos .todo-head .bar i"), to = fill.style.width;
    // a redraw keeps the sheen and the shine where they were in their sweep: no restart, no jump
    $("#ag-todos").style.setProperty("--todo-t", `${-(performance.now() % 2400)}ms`);
    $("#ag-todos").style.setProperty("--shim-t", `${-(performance.now() % 1800)}ms`);
    if (was && was !== to) { fill.style.width = was; fill.getBoundingClientRect(); fill.style.width = to; }
    $("#ag-todos .todo-head").onclick = () => { if (shut) todosOpen.add(key); else todosOpen.delete(key); drawTodos(todos); };
  }
  const todosOpen = new Set();                 // the lists opened by a click, by chat and list

  // ---------- the composer ----------
  let atts = [];
  const input = $("#ag-input");

  // ---------- quote: select text in the chat, Quote puts it in your message as a "> " quote ----------
  function quoted(text) {             // a sent message with its "> " lines shown as a quote block
    const out = []; let q = [];
    const flush = () => { if (q.length) out.push(`<span class="uq">${q.map(esc).join("\n")}</span>`); q = []; };
    for (const l of String(text || "").split("\n")) {
      if (/^> ?/.test(l)) q.push(l.replace(/^> ?/, ""));
      else if (!l.trim() && q.length) flush();              // the blank line after a quote: its margin stands in for it
      else { flush(); out.push(esc(l)); }
    }
    flush();
    return out.join("\n").replace(/<\/span>\n/g, "</span>");
  }
  // with Speak aloud beside it: reads just the selected words, its message's speaker button showing stop meanwhile
  const qBtn = document.createElement("div");
  qBtn.className = "quote-btn"; qBtn.hidden = true;
  qBtn.innerHTML = `<button type="button" data-q="quote"><svg viewBox="0 0 16 16"><path d="M3 4h4v4H5c0 1.5.6 2.5 2 3M9 4h4v4h-2c0 1.5.6 2.5 2 3"/></svg>Quote</button>`
    + `<button type="button" data-q="speak">${I_SPEAK}Speak aloud</button>`;
  document.body.append(qBtn);
  let qText = "", qTimer = 0, qSpk = null;
  function speakerOf(node) {          // the speaker button of the message the selection is in
    const el = node?.nodeType === 1 ? node : node?.parentElement;
    const um = el?.closest(".msg.user"); if (um) return um.querySelector("[data-tts]");
    const turn = el?.closest(".turn"); if (!turn) return null;
    return [...turn.querySelectorAll(".meta-line [data-tts]")].find(b => el.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING) || null;
  }
  function quoteSpot() {
    const sel = getSelection();
    const log = $("#ag-log");
    if (!sel || sel.isCollapsed || !sel.rangeCount || !log.contains(sel.anchorNode) || !log.contains(sel.focusNode)) { qBtn.hidden = true; return; }
    qText = sel.toString().replace(/\n{3,}/g, "\n\n").trim(); qSpk = speakerOf(sel.anchorNode);
    if (!qText) { qBtn.hidden = true; return; }
    const r = sel.getRangeAt(0).getBoundingClientRect();
    if (!r.width && !r.height) { qBtn.hidden = true; return; }
    qBtn.hidden = false;
    const touch = matchMedia("(pointer: coarse)").matches;   // a phone's own copy menu sits above the selection: go below it
    const w = qBtn.offsetWidth, h = qBtn.offsetHeight;
    let top = touch ? r.bottom + 10 : r.top - h - 8;
    if (top < 8) top = r.bottom + 8;
    if (top + h > innerHeight - 8) top = Math.max(8, r.top - h - 8);
    qBtn.style.top = `${top}px`;
    qBtn.style.left = `${Math.min(Math.max(8, r.left + r.width / 2 - w / 2), innerWidth - w - 8)}px`;
  }
  document.addEventListener("selectionchange", () => { clearTimeout(qTimer); qTimer = setTimeout(quoteSpot, 120); });
  $("#ag-log").addEventListener("scroll", () => { qBtn.hidden = true; }, { passive: true });
  qBtn.addEventListener("pointerdown", e => e.preventDefault());   // keep the selection while clicking
  // quoted passages, each with its own reply: cards above the box, sent in order as "> " lines, the reply under each,
  // then what is in the box
  let quotes = [];                    // [{text, reply}]
  const qGrow = ta => { ta.style.height = "auto"; ta.style.height = Math.min(ta.scrollHeight, innerHeight * .25) + "px"; };
  function drawQuotes(focus = -1) {
    const box = $("#ag-quotes");
    box.hidden = !quotes.length;
    box.innerHTML = quotes.map((q, i) => `<div class="qcard"><div class="qt">${esc(q.text)}</div><button type="button" class="ib" data-unquote="${i}" aria-label="Remove this quote" title="Remove"><svg viewBox="0 0 16 16"><path d="m4.5 4.5 7 7M11.5 4.5l-7 7"/></svg></button><textarea class="qr" rows="1" data-qr="${i}" placeholder="Reply to this…" aria-label="Your reply to this quote">${esc(q.reply)}</textarea></div>`).join("");
    box.querySelectorAll(".qr").forEach(qGrow);
    const f = box.querySelector(`[data-qr="${focus}"]`);
    if (f) { f.focus(); f.setSelectionRange(f.value.length, f.value.length); }
    sendState();
  }
  $("#ag-quotes").addEventListener("click", e => {
    const b = e.target.closest("[data-unquote]"); if (!b) return;
    quotes.splice(+b.dataset.unquote, 1); drawQuotes(); input.focus();
  });
  $("#ag-quotes").addEventListener("input", e => {
    const t = e.target.closest("[data-qr]"); if (!t) return;
    quotes[+t.dataset.qr].reply = t.value; qGrow(t); sendState();
  });
  $("#ag-quotes").addEventListener("keydown", e => {    // Enter sends from a reply too (Shift+Enter: a new line)
    if (!e.target.closest("[data-qr]") || e.key !== "Enter" || e.shiftKey || e.isComposing) return;
    e.preventDefault(); send();
  });
  const withQuotes = text => quotes.length
    ? quotes.map(q => q.text.split("\n").map(l => l.trim() ? `> ${l}` : ">").join("\n") + (q.reply.trim() ? "\n\n" + q.reply.trim() : ""))
        .join("\n\n") + (text.trim() ? "\n\n" + text : "")
    : text;
  qBtn.addEventListener("click", e => {
    const k = e.target.closest("[data-q]")?.dataset.q; if (!k) return;
    if (k === "speak") {
      qBtn.hidden = true; getSelection().removeAllRanges();
      if (!tts.ok) return toast("The voice isn't installed on this machine (~/.basalt/voice)");
      return tts.say(qText.split(/\n+/).map(l => l.trim()).filter(Boolean).map(l => /[.!?:;؟]$/.test(l) ? l : l + ".").join(" "), qSpk);
    }
    quotes.push({ text: qText, reply: "" });
    qBtn.hidden = true;
    getSelection().removeAllRanges();
    drawQuotes(quotes.length - 1);                // straight into its reply
  });
  function grow() { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, innerHeight * .4) + "px"; sendState(); slashMenu(); }
  input.addEventListener("input", grow);
  // the suggestion by touch: the first tap opens the box to type, a second tap on it (still empty) takes the suggestion
  let tapFocused = false;
  input.addEventListener("pointerdown", () => { tapFocused = document.activeElement === input; });
  input.addEventListener("click", () => {
    if (tapFocused && !input.value && input.placeholder && S.meta.suggest && !S.busy) {
      input.value = S.meta.suggest; input.setSelectionRange(input.value.length, input.value.length);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    }
  });
  /* Up and Down walk through what you sent in this chat, as a terminal does: only from the first line going up (or the last
     going down), so moving through a long message still works; Down past the newest gives back what you were writing */
  const hist = { at: -1, draft: "", shown: null };
  function recall(dir) {
    const sent = S.events.filter(x => x.kind === "user" && typeof x.text === "string" && x.text.trim()).map(x => x.text);
    if (!sent.length) return false;
    const v = input.value, start = input.selectionStart, end = input.selectionEnd;
    if (start !== end) return false;
    if (hist.at >= 0 && v !== hist.shown) hist.at = -1;                 // edited since: a new start
    if (dir < 0 ? v.slice(0, start).includes("\n") : v.slice(end).includes("\n")) return false;   // not on the edge line
    if (hist.at < 0) { if (dir > 0) return false; hist.draft = v; hist.at = sent.length; }
    const to = hist.at + dir;
    if (to < 0) return true;                                            // the oldest: stays
    hist.at = to;
    hist.shown = to >= sent.length ? null : sent[to];
    input.value = hist.shown ?? hist.draft;
    if (to >= sent.length) hist.at = -1;
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.setSelectionRange(input.value.length, input.value.length);
    return true;
  }
  input.addEventListener("keydown", e => {
    if (e.key === "ArrowRight" && !input.value && input.placeholder && S.meta.suggest && !S.busy) {
      e.preventDefault();                       // the suggestion becomes your text, to send or change
      input.value = S.meta.suggest; input.setSelectionRange(input.value.length, input.value.length);
      input.dispatchEvent(new Event("input", { bubbles: true }));
      return;
    }
    const menu = $("#ag-slash");
    if (!menu.hidden && ["ArrowDown", "ArrowUp", "Tab", "Enter"].includes(e.key)) {
      const items = [...menu.querySelectorAll("button")];
      let i = items.findIndex(b => b.getAttribute("aria-selected") === "true");
      if (e.key === "ArrowDown") i = (i + 1) % items.length;
      else if (e.key === "ArrowUp") i = (i - 1 + items.length) % items.length;
      else { e.preventDefault(); (items[i] || items[0])?.click(); return; }
      e.preventDefault(); items.forEach((b, j) => b.setAttribute("aria-selected", j === i)); items[i]?.scrollIntoView({ block: "nearest" });
      return;
    }
    if ((e.key === "ArrowUp" || e.key === "ArrowDown") && !e.shiftKey && !e.altKey && !e.metaKey && !e.ctrlKey && !e.isComposing && recall(e.key === "ArrowUp" ? -1 : 1)) { e.preventDefault(); return; }
    // ⌘/Ctrl+Enter while it works: steer now, as the queue's arrow does (what you typed goes in first, then all of it now)
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && !e.isComposing && S.busy) { e.preventDefault(); steerNow(); return; }
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !touch) { e.preventDefault(); send(); }
    else if (e.key === "Tab" && e.shiftKey) { e.preventDefault(); cycleMode(); }
    else if (e.key === "Escape" && S.busy && !live.on) { stopTurn(); }   // live: Esc ends live mode, the turn goes on
  });
  async function steerNow() {
    const sid = S.id;
    if (input.value.trim()) await send();
    if (S.id !== sid || !S.busy) return;
    $("#ag-queued [data-steer]")?.classList.add("busy");
    api(`/agent/api/sessions/${encodeURIComponent(sid)}/steer`, {}).then(r => { if (!r.ok) toast("Nothing to steer with: the agent already has it"); }).catch(x => toast(x.message));
  }
  $("#ag-composer").addEventListener("submit", e => {
    e.preventDefault(); voice.rec?.abort(); send();
  });
  $("#ag-stop").onclick = () => stopTurn();
  // not "stop": that is the view's own (below), which shuts this page's streams when it hides, and a second function of the
  // same name would replace this one
  // Stop: the button spins till the turn has ended (drawBusy clears it), no words
  async function stopTurn() {
    if (!S.id) return;
    const b = $("#ag-stop"); b.classList.add("stopping"); b.setAttribute("aria-label", "Stopping");
    try { await api(`/agent/api/sessions/${S.id}/stop`, {}); } catch (x) { toast(x.message); stopDone(); }
  }
  function stopDone() { const b = $("#ag-stop"); b.classList.remove("stopping"); b.setAttribute("aria-label", "Stop"); }

  const COMMANDS = [
    ["/goal", "Keep working until a goal is met (checked after every turn)", "GOAL"],
    ["/research", "Research a question: subagents search and read, then a report with sources", "QUESTION"],
    ["/btw", "A side question: answered from this chat without changing it", "QUESTION"],
    ["/compact", "Summarize the conversation to free context", "[focus]"],
    ["/clear", "A new session in the same folder"],
    ["/new", "A new session (pick a folder)"],
    ["/plan", "Plan mode: investigate and propose before changing anything"],
    ["/rename", "Rename this session", "TITLE"],
    ["/stop", "Stop the agent"],
    ["/export", "Copy this conversation as Markdown"],
    ["/help", "What the agent can do, and the keys"],
  ];
  function slashMenu() {
    const v = input.value;
    const m = $("#ag-slash");
    if (!/^\/\S*$/.test(v)) { m.hidden = true; return; }
    const hits = COMMANDS.filter(c => c[0].startsWith(v));
    m.hidden = !hits.length;
    m.innerHTML = `<div class="menu-list">${hits.map((c, i) => `<button type="button" data-cmd="${c[0]}" aria-selected="${i === 0}"><b>${c[0]}</b><span>${esc(c[1])}</span></button>`).join("")}</div>`;
    // just above the message box (over the task list, if one shows), and no taller than the room up to the chat's title
    // bar: on a phone with the keyboard up that is a few lines, and the list scrolls
    const box = $("#ag-composer").getBoundingClientRect(), dock = m.parentElement.getBoundingClientRect();
    const ch = document.querySelector(".ag .chat-head"), head = ch && ch.offsetHeight ? ch.getBoundingClientRect().bottom : 0;
    m.style.bottom = `${Math.round(dock.bottom - box.top + 6)}px`;
    m.firstElementChild.style.maxHeight = `${Math.max(110, Math.round(box.top - Math.max(head, 0) - 14))}px`;
  }
  $("#ag-slash").addEventListener("click", e => {
    const b = e.target.closest("[data-cmd]"); if (!b) return;
    const c = COMMANDS.find(x => x[0] === b.dataset.cmd);
    input.value = c[0] + (c[2] ? " " : "");
    $("#ag-slash").hidden = true;
    if (!c[2]) send(); else input.focus();
  });
  async function command(text, held = []) {
    const [cmd, ...rest] = text.trim().split(/\s+/);
    let arg = rest.join(" ");
    if (cmd === "/btw" && arg && held.length) { const q = quotes; quotes = held; arg = withQuotes(arg); quotes = q; }
    switch (cmd) {
      case "/btw": {
        if (!arg) { toast("Ask it after the command: /btw what does this do?"); return true; }
        const id = "b" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
        const el = btwEl({ id, question: arg }, true);
        (document.querySelector("#ag-draft") ? $("#ag-log").insertBefore(el, document.querySelector("#ag-draft")) : $("#ag-log").append(el));
        stick = true; scrollEnd(true);
        try { await api(`/agent/api/sessions/${S.id}/btw`, { text: arg, id }); }
        catch (x) { const a = el.querySelector?.(".btw-a") || document.querySelector(`#ag-log .btw[data-btw="${CSS.escape(id)}"] .btw-a`); if (a) { a.classList.add("err"); a.textContent = `Couldn't ask: ${x.message}`; } }
        return true;
      }
      case "/compact": await api(`/agent/api/sessions/${S.id}/compact`, { focus: arg }); return true;
      case "/clear": setWhere(accessOf(S.meta)); open(null, true); return true;   // the start page, set to this chat's place: the chat is made when you send
      case "/new": newDialog(); return true;
      case "/plan": await setMode("plan"); return true;
      case "/goal":
        if (!arg || arg === "stop") { await api(`/agent/api/sessions/${S.id}/goal`, { stop: true }); return true; }
        stick = true; await api(`/agent/api/sessions/${S.id}/goal`, { text: arg }); return true;
      case "/research":
        if (!arg) { toast("Ask it after the command: /research which heat pumps work below -20 °C?"); return true; }
        stick = true; await api(`/agent/api/sessions/${S.id}/research`, { text: arg }); return true;
      case "/rename": if (arg) await api(`/agent/api/sessions/${S.id}/settings`, { title: arg }); return true;
      case "/stop": await stopTurn(); return true;
      case "/export": await copy(exportMd()); return true;
      case "/help": helpDialog(); return true;
    }
    return false;
  }
  /* your message's actions: copy it; retry or edit it, which take the chat back to just before it and send it again */
  async function resend(seq, text, images) {
    const later = S.events.filter(x => x.kind === "user" && x.seq > seq).length;
    if (later && !confirm(`This takes the chat back to this message: the ${later} message${later > 1 ? "s" : ""} after it and the agent's replies go. Files it changed stay as they are.`)) return false;
    try {
      await api(`/agent/api/sessions/${S.id}/rewind`, { seq });
      stick = true;
      await api(`/agent/api/sessions/${S.id}/message`, { text, images, voice: voice.speak() && !live.on, live: live.on });
      return true;
    } catch (x) { toast(x.message); return false; }
  }
  $("#ag-log").addEventListener("click", ev => { const b = ev.target.closest("[data-react-pick]"); if (b) reactPicker(b); });
  function fullImg(src) {                       // a picture in the chat, over everything; a click or Esc closes it
    const ov = document.createElement("div");
    ov.className = "uimg-full"; ov.innerHTML = `<img src="${esc(src)}" alt="">`;
    const close = () => { ov.remove(); removeEventListener("keydown", esc_); };
    const esc_ = k => { if (k.key === "Escape") close(); };
    ov.onclick = close; addEventListener("keydown", esc_);
    document.body.append(ov);
  }
  $("#ag-log").addEventListener("click", ev => { const im = ev.target.closest(".rimg img"); if (im) fullImg(im.src); });
  $("#ag-log").addEventListener("click", ev => {          // a file sent in a reply: opens in Files (its download link downloads)
    const c = ev.target.closest(".att.doc"); if (c && !ev.target.closest(".att-dl")) showFile(c.dataset.path);
  });
  $("#ag-log").addEventListener("keydown", ev => { const c = ev.target.closest?.(".att.doc"); if (c && (ev.key === "Enter" || ev.key === " ")) { ev.preventDefault(); showFile(c.dataset.path); } });
  $("#ag-log").addEventListener("error", ev => {          // sound or video that isn't there: said so, not a dead player
    const m = ev.target; if (!(m instanceof HTMLMediaElement) || !m.closest(".att")) return;
    m.closest(".att").classList.add("miss"); m.replaceWith(Object.assign(document.createElement("span"), { className: "att-miss", textContent: "File not found" }));
  }, true);
  $("#ag-log").addEventListener("click", ev => {      // a screenshot the agent got, or a card's picture: full screen
    const im = ev.target.closest(".tool .img img, .card .ci img, .u-cimg img, figure.u-img img"); if (!im) return;
    ev.stopPropagation();
    const ov = document.createElement("div");
    ov.className = "uimg-full"; ov.innerHTML = `<img src="${im.src}" alt="">`;
    const close = () => { ov.remove(); removeEventListener("keydown", esc_); };
    const esc_ = k => { if (k.key === "Escape") close(); };
    ov.onclick = close; addEventListener("keydown", esc_);
    document.body.append(ov);
  });
  $("#ag-log").addEventListener("click", ev => {      // a picture you sent: its saved copy in Files, or (older messages) full screen
    const im = ev.target.closest(".msg.user img.uimg"); if (!im) return;
    if (im.dataset.path) { fullImg(im.src); return; }
    const ov = document.createElement("div");
    ov.className = "uimg-full"; ov.innerHTML = `<img src="${im.src}" alt="">`;
    const close = () => { ov.remove(); removeEventListener("keydown", esc_); };
    const esc_ = k => { if (k.key === "Escape") close(); };
    ov.onclick = close; addEventListener("keydown", esc_);
    document.body.append(ov);
  });
  $("#ag-log").addEventListener("click", ev => {      // a file sent with a message opens in Files, a new tab with Cmd/Ctrl
    const f = ev.target.closest(".ufile"); if (!f || ev.metaKey || ev.ctrlKey || ev.shiftKey) return;
    ev.preventDefault(); showFile(f.title);
  });
  $("#ag-log").addEventListener("error", ev => {           // a picture that isn't there: say so, in its place
    const im = ev.target; if (!(im instanceof HTMLImageElement) || !im.closest(".rimg")) return;
    im.closest(".rimg").outerHTML = `<span class="rimg-miss">[picture not found: ${esc(im.dataset.img || "")}]</span>`;
  }, true);
  // a reply read aloud by Kokoro on this machine (POST /agent/api/tts, harness/voice.py): its voice and speed from
  // Settings › Voice (kept on this device), shared with live voice
  // Kokoro's English voices, best first in each group (its own grades); the name says who you'll hear
  const KOKORO_GROUPS = {
    "American women": { af_heart: "Heart · warm", af_bella: "Bella · bright", af_nicole: "Nicole · soft, close", af_aoede: "Aoede", af_kore: "Kore",
      af_sarah: "Sarah", af_nova: "Nova", af_alloy: "Alloy", af_sky: "Sky", af_jessica: "Jessica", af_river: "River" },
    "American men": { am_michael: "Michael", am_fenrir: "Fenrir · deep", am_puck: "Puck · lively", am_echo: "Echo", am_eric: "Eric",
      am_liam: "Liam", am_onyx: "Onyx · low", am_adam: "Adam", am_santa: "Santa" },
    "British women": { bf_emma: "Emma", bf_isabella: "Isabella", bf_alice: "Alice", bf_lily: "Lily" },
    "British men": { bm_george: "George", bm_fable: "Fable", bm_lewis: "Lewis", bm_daniel: "Daniel" },
  };
  const KOKORO = Object.assign({}, ...Object.values(KOKORO_GROUPS));
  const tts = {
    on: null, playing: false, gen: 0, src: null, ok: true,
    voiceName: () => { const v = localStorage.getItem("ag-live-voice"); return KOKORO[v] ? v : "af_heart"; },
    rate() { return +localStorage.getItem("ag-rate") || 1; },
    // pictures aren't read: an image, its caption, and the source line under it ("*BuzzFeed*"); a line left empty goes
    unpic(d) {
      d.querySelectorAll(".rimg, figure").forEach(r => {
        let n = r.nextSibling; while (n && n.nodeType === 3 && !n.data.trim()) n = n.nextSibling;
        if (n?.nodeName === "BR") { const b = n; n = n.nextSibling; while (n && n.nodeType === 3 && !n.data.trim()) n = n.nextSibling; b.remove(); }
        if (n && /^(EM|I|SMALL|SUB)$/.test(n.nodeName)) n.remove();
        r.remove();
      });
      d.querySelectorAll("img").forEach(i => i.remove());
      d.querySelectorAll("p").forEach(x => { if (!x.textContent.trim()) x.remove(); });
      return d;
    },
    plain(md) {                                // what a listener needs: words, not code or link addresses
      const d = document.createElement("div"); d.innerHTML = mdRender(md); this.unpic(d);
      d.querySelectorAll("pre").forEach(p => p.replaceWith(" (code block) "));
      d.querySelectorAll(".katex, .math").forEach(m => m.replaceWith(" (formula) "));
      d.querySelectorAll("li, p, h1, h2, h3, h4, tr").forEach(x => x.append(/[.!?:;]\s*$/.test(x.textContent) ? " " : ". "));   // a pause at each line
      return d.textContent.replace(/\s+/g, " ").trim();
    },
    // a reply read aloud: the spoken line the agent wrote for it (voice mode), else its key details picked here at once
    // (no model call), unless Settings › Voice says everything; a short reply is read as it is
    read(md, btn, done) {
      const said = (md || "").match(SAY), line = said && said[1].trim();
      if (line && localStorage.getItem("ag-read") !== "all") return this.say(line, btn, done);   // the agent's own spoken version
      const full = this.plain(md);
      if (localStorage.getItem("ag-read") === "all" || full.length < 320) return this.say(full, btn, done);
      this.say(this.gist(md) || full.split(/(?<=[.!?])\s+/).slice(0, 3).join(" "), btn, done);
    },
    // the key details of a long reply: its opening point, the lead of each of the first list's items (their bold words,
    // or the words before a colon or dash), and a closing question or next step; code, formulas and tables are left out
    gist(md) {
      const d = document.createElement("div"); d.innerHTML = mdRender(md); this.unpic(d);
      d.querySelectorAll("pre, .katex, .math, table, img, hr, details").forEach(x => x.remove());
      const words = el => el.textContent.replace(/\s+/g, " ").trim();
      const sents = t => t.match(/[^.!?]+(?:[.!?]+["')\]]*|$)/g)?.map(x => x.trim()).filter(Boolean) || [];
      const clip = (t, n) => { const w = t.split(" "); return w.length > n ? w.slice(0, n).join(" ").replace(/[,;:—–-]+$/, "") + "…" : t; };
      const end = t => /[.!?…]$/.test(t) ? t : t.replace(/[\s:;,—–-]+$/, "") + ".";
      const blocks = [...d.children].filter(b => words(b));
      const paras = blocks.filter(b => /^(P|BLOCKQUOTE)$/.test(b.tagName));
      const out = [];
      if (blocks[0] && /^H[1-3]$/.test(blocks[0].tagName)) out.push(words(blocks[0]));   // a titled reply: its title
      if (paras[0]) out.push(...sents(words(paras[0])).slice(0, 2).map(t => clip(t, 30)));
      // a long document in sections says what they are, rather than reading one section's list
      const hs = blocks.filter((b, i) => i && /^H[2-4]$/.test(b.tagName)), top = Math.min(...hs.map(b => +b.tagName[1]));
      const heads = hs.filter(b => +b.tagName[1] === top).map(b => words(b).replace(/^\d+[.)]\s*/, ""));
      const list = heads.length < 3 && blocks.find(b => /^(UL|OL)$/.test(b.tagName));
      if (heads.length >= 3) {
        const named = heads.slice(0, 4).map(h => h.toLowerCase());
        out.push(`It covers ${named.join(", ")}${heads.length > 4 ? `, and ${heads.length - 4} more` : ""}.`);
      }
      if (list) {
        const items = [...list.children].filter(li => li.tagName === "LI");
        for (const li of items.slice(0, 4)) {
          const lead = li.firstElementChild && /^(STRONG|B)$/.test(li.firstElementChild.tagName) && li.textContent.trim().startsWith(words(li.firstElementChild)) ? words(li.firstElementChild) : "";
          const c = li.cloneNode(true); c.querySelectorAll("ul, ol").forEach(x => x.remove());
          const own = words(c).split(/\s[—–-]\s|:\s/)[0];
          const t = (lead || own).replace(/[:.]+$/, "");
          if (t) out.push(end(clip(t, 14)));
        }
        if (items.length > 4) out.push(`And ${items.length - 4} more.`);
      }
      const last = paras.at(-1);
      if (last && last !== paras[0]) {
        const ss = sents(words(last)), q = ss.filter(t => /\?$/.test(t)).pop();
        out.push(clip(q || ss[0], 30));
      }
      let text = out.map(end).join(" ");
      if (text.length > 600) text = sents(text).reduce((a, t) => (a + " " + t).length > 600 ? a : (a + " " + t).trim(), "");
      return text;
    },
    // voice mode: what it says between its steps, read as each step begins (the thinking sound pauses while it speaks:
    // hum.want); one after another, and cut short by the reply
    steps: [], spoken: new Set(),
    step(seq, md) {
      if (this.spoken.has(seq)) return;
      this.spoken.add(seq);
      const text = this.plain(md);
      if (!text) return;
      if (this.on || this.playing) this.steps.push(text); else this.stepSay(text);
    },
    stepSay(text) { this.say(text, null, () => { const next = this.steps.shift(); if (next) this.stepSay(next); }); },
    stop() {
      this.gen++; this.waiting = null; this.playing = false;
      try { this.src?.stop(); } catch (_) {} this.src = null;
      if (this.live) { const l = this.live; this.live = null; try { l.ws.close(); } catch (_) {} l.srcs.forEach(x => { try { x.onended = null; x.stop(); } catch (_) {} }); }
      if (this.on) { this.on.classList.remove("speaking"); this.on.innerHTML = I_SPEAK; this.on.title = "Read aloud"; } this.on = null;
      setTimeout(() => { hum.sync(); awake.sync(); });
    },
    // a sentence or so at a time: the next is made while one plays, so it reads without gaps
    clip(text, speed) {
      text = text.replace(MOOD_RE, (_, m) => { this.mood = m.toLowerCase(); return ""; });
      const c = cvoice.of(this.mood);
      return fetch("/agent/api/tts", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text, voice: live.engine() === "cbox" ? c.voice : this.voiceName(), speed, engine: live.engine(), lang: langOf(text, this.base), ex: c.ex, mood: c.mood }) })
        .then(r => { if (!r.ok) throw new Error("the voice isn't running"); return r.arrayBuffer(); })
        .then(b => hum.ctx.decodeAudioData(b));
    },
    // true once every line has been said (or it was stopped); false when the stream couldn't start, to read another way
    stream(todo, gen) {
      return new Promise(ok => {
        let ws; try { ws = new WebSocket(location.origin.replace(/^http/, "ws") + "/agent/api/voice/ws?speak=1"); } catch (_) { return ok(false); }
        ws.binaryType = "arraybuffer";
        const l = this.live = { ws, srcs: [] }, ctx = hum.ctx;
        let started = false, nextAt = 0, ended = 0, sent = false, settled = false;
        const finish = v => { if (settled) return; settled = true; clearTimeout(wait); if (this.live === l) this.live = null; try { ws.close(); } catch (_) {} ok(v); };
        const wait = setTimeout(() => finish(started), 4000);   // the voice didn't come up in time: the other way
        const maybeDone = () => { if (ended === todo.length && !l.srcs.length) finish(true); };
        const go = () => {
          if (sent || gen !== this.gen) return; sent = true; clearTimeout(wait);
          todo.forEach((t, i) => {
            const text = t.replace(MOOD_RE, (_, m) => { this.mood = m.toLowerCase(); return ""; }), c = cvoice.of(this.mood);
            ws.send(JSON.stringify({ type: "say", id: "r" + i, text, lang: langOf(text, this.base), ...c }));
          });
        };
        ws.onmessage = e => {
          if (gen !== this.gen) return finish(true);
          if (typeof e.data !== "string") {
            const pcm = new Int16Array(e.data); if (!pcm.length) return;
            started = true;
            const buf = ctx.createBuffer(1, pcm.length, 24000), ch = buf.getChannelData(0);
            for (let i = 0; i < pcm.length; i++) ch[i] = pcm[i] / 32768;
            const src = ctx.createBufferSource(); src.buffer = buf; src.connect(ctx.destination);
            const at = Math.max(ctx.currentTime + .05, nextAt); nextAt = at + buf.duration;
            l.srcs.push(src); src.onended = () => { l.srcs = l.srcs.filter(x => x !== src); maybeDone(); };
            src.start(at); return;
          }
          const m = JSON.parse(e.data);
          if ((m.type === "hello" && m.speak) || m.type === "speak_ready") go();
          else if (m.type === "say_end") { if (!m.ok && !started) return finish(false); ended++; maybeDone(); }
        };
        ws.onerror = ws.onclose = () => finish(started || gen !== this.gen);
      });
    },
    async say(text, btn, done) {
      this.stop();
      const gen = this.gen;
      hum.unlock();
      if (!hum.ctx) return toast("This browser can't play audio");
      const bits = []; this.mood = undefined;  // a sentence ends at . ! ? followed by a space: never inside 3.8M or a version
      for (const sent of (text || "").split(/(?<=[.!?:;؟。！？])\s*(?=\S)(?<=\s|[؟。！？])/)) for (let i = 0; i < sent.length; i += 300) bits.push(sent.slice(i, i + 300));
      const todo = bits.map(t => t.trim()).filter(t => /[\p{L}\p{N}]/u.test(t));
      this.base = langOf(latinOnly(todo.join(" ")));             // each line keeps the message's language unless plainly another
      if (!todo.length) return;
      if (btn) { this.on = btn; btn.classList.add("speaking"); btn.innerHTML = I_STOP; btn.title = "Stop reading"; }
      this.playing = true; setTimeout(() => { hum.sync(); awake.sync(); });
      // the expressive voice streams: its sound plays as it's made (live voice's socket), the first words in well under
      // a second, not after each whole sentence is made; the other voice, or no stream, reads a sentence at a time
      if (live.engine() === "cbox" && await this.stream(todo, gen)) { if (gen === this.gen) { this.stop(); if (done) done(); } return; }
      if (gen !== this.gen) return;
      const speed = this.rate(), made = [];
      const make = k => made[k] ||= this.clip(todo[k], speed);
      try {
        for (let k = 0; k < todo.length; k++) {
          const buf = await make(k);
          if (k + 1 < todo.length) make(k + 1);
          if (gen !== this.gen) return;
          await new Promise(ok => {
            const s = this.src = hum.ctx.createBufferSource(); s.buffer = buf; s.connect(hum.ctx.destination);
            s.onended = ok; s.start();
          });
          if (gen !== this.gen) return;
        }
      } catch (x) { if (gen === this.gen) toast("Couldn't read it aloud: " + x.message); this.stop(); return; }
      if (gen !== this.gen) return;
      this.src = null; this.stop(); if (done) done();
    },
  };
  api("/agent/api/tts/warm", { engine: localStorage.getItem("ag-engine") === "kokoro" ? "kokoro" : "cbox" }).then(r => { tts.ok = !!r.available; }).catch(() => {});   // starts the voice now, not at the first reply
  $("#ag-log").addEventListener("click", ev => {
    const b = ev.target.closest("[data-tts]"); if (!b) return;
    if (!tts.ok) return toast("The voice isn't installed on this machine (~/.basalt/voice)");
    if (tts.on === b) return tts.stop();
    const seq = +b.dataset.tts, parts = [], at = S.events.findIndex(x => x.seq === seq);
    if (S.events[at]?.kind === "user") return tts.say(tts.plain(S.events[at].text || ""), b);   // your own message
    tts.read(replyText(at), b);
  });
  // where a reply begins: your message, or something else that set the agent going without one (a reaction, a
  // background task ending), so reading or copying a reply never runs on into the one before it
  function turnStart(x) { return x.kind === "user" || x.kind === "react" || (x.kind === "note" && !!x.background && x.background !== "nudge"); }   // a nudge comes mid-turn
  function replyText(at, skip) {               // what the agent wrote, from event `at` back to your last message
    const parts = [];
    for (let i = at; i >= 0; i--) {
      const x = S.events[i];
      if (turnStart(x)) break;
      if (x.kind === "assistant" && !skip?.has(x.seq)) parts.unshift(...(x.content || []).filter(c => c.type === "text" && c.text).map(c => c.text.trim()));
    }
    return parts.join("\n\n");
  }
  // voice mode, by the browser's own speech: replies read aloud as each turn ends (Settings › Voice), and the mic,
  // which writes what you say into the message box; hands-free, it sends when you pause and listens again after a reply
  /* hearing on this machine (POST /agent/api/stt: harness/stt_worker.py, speech detection, then Whisper on the GPU), for
     live voice and dictation. The microphone goes in pieces of 100 ms (16 kHz, 16-bit); each answer carries what was
     heard: start, partial (so far), final (once you pause), end (speech with no words). */
  const ear = {
    async ready() {                            // up now? (asking also starts it, for next time)
      try { const r = await api("/agent/api/stt/warm", {}); return !!(r.available && r.ready && !r.failed); } catch (_) { return false; }
    },
    // ctx + source: where the microphone comes from; onEvent(e); paused(): drop the audio (muted); onFail(): it went away
    async open(ctx, source, { onEvent, paused = () => false, onFail = () => {}, speak = false, meter = false, sens = micSens() }) {
      ctx.__cap ||= ctx.audioWorklet.addModule(URL.createObjectURL(new Blob([`class P extends AudioWorkletProcessor {
        process(i) { const c = i[0] && i[0][0]; if (c) this.port.postMessage(c.slice(0)); return true; } }
        registerProcessor("lv-cap", P);`], { type: "application/javascript" })));
      await ctx.__cap;
      const node = new AudioWorkletNode(ctx, "lv-cap"), sink = ctx.createGain(); sink.gain.value = 0;
      node.connect(sink); sink.connect(ctx.destination); source.connect(node);
      const h = { id: Math.random().toString(36).slice(2), reset: true, q: [], busy: false, open: true };
      // the socket (harness/voice_ws.py): the microphone up and what was heard down at once; else a request every 100 ms
      const ws = h.ws = await ear.socket(e => {
        if (e.type === "finished") h.done?.();
        else if (e.type === "error") { if (h.open) { h.close(); onFail(); } }
        else onEvent(e);
      }, () => { if (h.open) { h.close(); onFail(); } }, speak, `&sens=${sens}${meter ? "&meter=1" : ""}`);
      if (ws) onEvent(ws.hello);
      const step = ctx.sampleRate / 16000; let pos = 0, out = new Int16Array(1600), n = 0;
      const b64 = parts => {
        const all = new Int16Array(parts.reduce((a, p) => a + p.length, 0)); let o = 0; for (const p of parts) { all.set(p, o); o += p.length; }
        const b = new Uint8Array(all.buffer); let bin = ""; for (let i = 0; i < b.length; i += 8192) bin += String.fromCharCode(...b.subarray(i, i + 8192));
        return btoa(bin);
      };
      const send = async (flush = false) => {
        if (ws) {
          if (paused() && !flush) { h.q = []; h.reset = true; return; }
          if (h.reset) { ws.send('{"type":"reset"}'); h.reset = false; }
          for (const p of h.q) ws.send(p);
          h.q = [];
          if (flush) { await new Promise(ok => { h.done = ok; ws.send('{"type":"finish"}'); setTimeout(ok, 3000); }); ws.close(); }
          return;
        }
        if (h.busy && !flush) return;
        while (h.busy) await new Promise(ok => setTimeout(ok, 20));
        if (!flush && (!h.q.length || !h.open)) return;
        if (paused() && !flush) { h.q = []; h.reset = true; return; }   // nothing heard while muted
        const parts = h.q; h.q = []; h.busy = true;
        try {
          const r = await api("/agent/api/stt", { id: h.id, pcm: b64(parts), reset: h.reset, flush, ...(h.reset ? { sens, meter } : {}) });
          h.reset = false;
          for (const e of r.events || []) onEvent(e);
        } catch (_) { if (h.open) { h.close(); onFail(); } }
        finally { h.busy = false; if (h.q.length && h.open) send(); }
      };
      node.port.onmessage = e => {                // to 16 kHz, 16-bit: what the speech models take
        const x = e.data;
        for (; pos < x.length; pos += step) {
          const k = Math.floor(pos), f = pos - k, v = k + 1 < x.length ? x[k] * (1 - f) + x[k + 1] * f : x[k];
          out[n++] = Math.max(-32768, Math.min(32767, v * 32767));
          if (n === out.length) { h.q.push(out); out = new Int16Array(1600); n = 0; send(); }
        }
        pos -= x.length;
      };
      h.close = () => {
        h.open = false;
        try { node.port.onmessage = null; source.disconnect(node); node.disconnect(); } catch (_) {}
        if (ws && !h.finishing) { ws.onclose = null; try { ws.close(); } catch (_) {} }
      };
      h.finish = async () => {                    // the end of it: what is being said comes back now, not after a pause
        if (!h.open) return;
        if (n) { h.q.push(out.slice(0, n)); n = 0; }
        h.finishing = true; h.close(); await send(true);
      };
      return h;
    },
    // a socket to the hearing, or null (none through a key, or it didn't open in 2 s: the requests do instead)
    socket(onMsg, onLost, speak, extra = "") {
      if (key() || !("WebSocket" in window)) return Promise.resolve(null);
      return new Promise(ok => {
        let ws, opened = false;
        try { ws = new WebSocket(location.origin.replace(/^http/, "ws") + "/agent/api/voice/ws" + `?langs=${sttLangs() === "any" ? "" : sttLangs()}` + (speak ? "&speak=1" : "") + extra); } catch (_) { return ok(null); }
        ws.binaryType = "arraybuffer";
        const t = setTimeout(() => { if (!opened) { ws.onclose = null; try { ws.close(); } catch (_) {} ok(null); } }, 2000);
        ws.onmessage = m => {
          if (m.data instanceof ArrayBuffer) return onMsg({ type: "pcm", data: m.data });   // the voice's sound
          let e; try { e = JSON.parse(m.data); } catch (_) { return; }
          if (e.type === "hello" && !opened) { opened = true; ws.hello = e; clearTimeout(t); ok(ws); return; }
          onMsg(e);
        };
        ws.onclose = () => { clearTimeout(t); if (!opened) ok(null); else onLost(); };
      });
    },
  };
  /* live voice: the sentence being said, lit in the reply as it's heard. Found by its letters and numbers alone (what's
     said has no Markdown, marks or punctuation to match), from where the last one was found on; drawn as a CSS
     highlight over the text, so nothing on the page changes, and put back as the streaming reply is drawn again */
  const spoken = {
    text: "", from: 0, turn: null, timer: 0,
    nodes() {
      const turn = [...$("#ag-log").querySelectorAll(":scope > .turn, :scope > #ag-draft")].pop();
      if (turn !== this.turn) { this.turn = turn; this.from = 0; }
      const out = [];
      for (const md of turn ? turn.querySelectorAll(".msg.md") : []) {
        const w = document.createTreeWalker(md, NodeFilter.SHOW_TEXT, { acceptNode: n => n.parentElement.closest(".hk-top, pre, .katex, .rimg") ? 2 : 1 });
        for (let n; (n = w.nextNode());) out.push(n);
      }
      return out;
    },
    find(text) {
      const want = text.normalize("NFC").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "");
      if (!want) return null;
      let flat = "", map = [];
      for (const n of this.nodes()) for (let i = 0; i < n.data.length; i++) {
        const c = n.data[i].toLowerCase();
        if (/[\p{L}\p{N}]/u.test(c)) { flat += c; map.push([n, i]); }
      }
      let at = flat.indexOf(want, this.from); if (at < 0) at = flat.indexOf(want);
      if (at < 0) return null;
      const a = map[at], b = map[at + want.length - 1], r = document.createRange();
      r.setStart(a[0], a[1]); r.setEnd(b[0], b[1] + 1);
      return { r, end: at + want.length };
    },
    paint() {
      if (!window.CSS?.highlights || !this.text) return;
      const f = this.find(this.text);
      if (f) { this.from = Math.max(0, f.end - 1); CSS.highlights.set("ag-spoken", new Highlight(f.r)); }
    },
    show(text) {
      this.text = text; this.paint();
      clearInterval(this.timer); this.timer = setInterval(() => this.paint(), 250);   // the reply is redrawn as it streams
    },
    done(text) { if (text === this.text) this.clear(); },
    clear() { this.text = ""; clearInterval(this.timer); this.timer = 0; window.CSS?.highlights?.delete("ag-spoken"); },
  };
  const voice = {
    R: window.SpeechRecognition || window.webkitSpeechRecognition,
    rec: null, heard: "", sent: false,
    speak: () => false,                        // replies read aloud as they finish: gone, live voice does it (the button still reads one)
    hands: () => localStorage.getItem("ag-hands") === "1",
    turnEnded() {                              // the chat on screen finished a turn
      if (!this.speak() || S.meta.waiting) return;
      if (live.on) { tts.steps = []; tts.spoken.clear(); return; }   // live voice already said it, as it was written
      const md = replyText(S.events.length - 1, tts.spoken);   // what its steps said was read as they went
      tts.steps = []; tts.spoken.clear();
      // the speaker under this reply turns into its stop button while it reads, as when you tap it
      const lastA = [...S.events].reverse().find(x => x.kind === "assistant");
      const btn = lastA ? [...$("#ag-log").querySelectorAll(".meta-line [data-tts]")].find(b => +b.dataset.tts >= lastA.seq)
        || [...$("#ag-log").querySelectorAll(".meta-line [data-tts]")].pop() : null;
      if (md.trim()) tts.read(md, btn || null, () => { if (this.hands() && !this.rec && !input.value.trim()) this.listen(); });
    },
    prime() {                                  // iOS plays without a tap only once the page's audio was started from one
      if (this.speak()) hum.unlock();
    },
    async listen() {
      if (this.rec) return this.rec.stop();
      if (this.starting) return;
      this.starting = true;
      const here = await ear.ready().finally(() => { this.starting = false; });
      if (here) return this.listenHere();
      this.listenBrowser();
    },
    // dictation heard on this machine (Whisper): the words fill the box as you talk; tap again to stop (hands-free: a pause sends)
    async listenHere() {
      tts.stop(); this.prime();
      const lead = () => input.value.replace(/\s*$/, m => input.value ? " " : "");
      let base = lead(), said = "", now = "", ctx, stream, h, ended = false, quiet = false, wrote = input.value;
      const show = () => {
        if (quiet) return;                         // sent: what's still heard doesn't come back into the empty box
        if (input.value !== wrote) { base = lead(); said = ""; }   // sent (Enter), cleared or edited since: go on from what's there
        input.value = base + [said, now].filter(Boolean).join(" "); wrote = input.value; grow();
      };
      const end = async send => {
        if (ended) return; ended = true;
        try { await h?.finish(); } catch (_) {}
        stream?.getTracks().forEach(t => t.stop()); try { await ctx?.close(); } catch (_) {}
        this.rec = null; drawMic(); sfx.play("unlisten");
        if (send && said && input.value.trim()) $("#ag-composer").requestSubmit();
      };
      // the mic button (and anything that stops dictation) ends it; abort (Send, a page that hides) ends it without sending
      this.rec = { stop: () => end(this.hands()), abort: () => { quiet = true; end(false); } };
      drawMic(); sfx.unlock(); sfx.play("listen");
      try {
        stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
        ctx = new (window.AudioContext || window.webkitAudioContext)(); await ctx.resume();
        h = await ear.open(ctx, ctx.createMediaStreamSource(stream), {
          onEvent: e => {
            if (e.type === "partial") { now = e.text; show(); }
            else if (e.type === "final") { said = [said, e.text].filter(Boolean).join(" "); now = ""; show(); if (this.hands()) end(true); }
            else if (e.type === "end") { now = ""; show(); }
          },
          onFail: () => { toast("Dictation stopped: the hearing went away"); end(false); } });
        if (ended) h.close();
      } catch (x) {
        toast(/denied|not allowed|permission/i.test(String(x && (x.name + x.message))) ? "The microphone is blocked for this page: allow it in the browser's site settings" : "Dictation failed: " + (x.message || x));
        end(false);
      }
    },
    listenBrowser() {
      if (!this.R) return toast("This browser can't take dictation");
      tts.stop(); this.prime();
      const lead = () => input.value.replace(/\s*$/, m => input.value ? " " : "");
      const r = this.rec = new this.R();
      let base = lead(), wrote = input.value, from = 0;
      r.lang = navigator.language || "en-US"; r.interimResults = true;
      r.continuous = !this.hands();           // hands-free: it ends at a pause, and sends
      this.heard = "";
      r.onresult = ev => {
        if (input.value !== wrote) {          // sent (Enter), cleared or edited since: go on from what's there, without the old words
          base = lead(); from = 0; for (const x of ev.results) if (x.isFinal) from++;
        }
        let fin = "", mid = "";
        [...ev.results].slice(from).forEach(x => x.isFinal ? (fin += x[0].transcript) : (mid += x[0].transcript));
        this.heard = (fin + mid).trim();
        input.value = base + this.heard; wrote = input.value; grow();
      };
      r.onerror = ev => {
        if (ev.error === "not-allowed" || ev.error === "service-not-allowed") toast("The microphone is blocked for this page: allow it in the browser's site settings");
        else if (ev.error !== "no-speech" && ev.error !== "aborted") toast("Dictation stopped: " + ev.error);
      };
      r.onend = () => {
        this.rec = null; drawMic(); sfx.play("unlisten");
        if (this.hands() && this.heard && input.value.trim()) $("#ag-composer").requestSubmit();
      };
      try { r.start(); } catch (x) { this.rec = null; return toast(x.message); }
      sfx.unlock(); sfx.play("listen");
      drawMic();
    },
  };
  /* Live voice: a full-screen conversation. The browser's recognition hears you until you pause; the words go as a live
     message (agent: thinking off, a spoken reply); the reply is spoken sentence by sentence as it streams, by Kokoro
     (POST /agent/api/tts, harness/voice.py), and then it listens again. Speaking over it, or tapping the orb, cuts it off.
     The microphone's level (with echo cancellation) moves the orb and notices you speaking over a reply. */
  const live = {
    on: false, state: "", rec: null, heard: "", buf: "", fence: false, ended: false,
    lines: new Map(), lineN: 0, cb: false, carry: "", mood: undefined, nextAt: 0, cur: null,   // the expressive voice's lines
    quietAt: 0, ctx: null, mic: null, micAn: null, outAn: null, chain: Promise.resolve(), making: Promise.resolve(), playing: [], pending: 0, gen: 0, raf: 0,
    loud: 0, floor: 0.01, el: null, last: "",
    voiceName: () => tts.voiceName(),
    async start() {
      if (!voice.R) return toast("This browser can't hear speech");
      if (this.on) return;
      this.on = true; this.isMuted = false; this.cb = false; tts.stop(); hum.unlock(); hum.sync(); sfx.play("listen");
      awake.sync();
      try { this.ctx ||= new (window.AudioContext || window.webkitAudioContext)(); await this.ctx.resume(); } catch (_) {}
      this.outAn = this.ctx.createAnalyser(); this.outAn.fftSize = 1024; this.outAn.smoothingTimeConstant = .6; this.outAn.connect(this.ctx.destination);
      this.outGain = this.ctx.createGain(); this.outGain.connect(this.outAn);   // its voice goes through here: ducked while you might be cutting in
      this.draw();
      api("/agent/api/tts/warm", { engine: this.engine() }).catch(() => {});
      try {
        this.mic = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
        const src = this.micSrc = this.ctx.createMediaStreamSource(this.mic);
        this.micAn = this.ctx.createAnalyser(); this.micAn.fftSize = 1024; this.micAn.smoothingTimeConstant = .6; src.connect(this.micAn);
      } catch (_) { this.mic = null; }            // no level meter: tapping the orb still interrupts
      this.loop();
      this.listen();
      this.tryHearing();
      if (S.busy) {                            // joined mid-turn (after a reload): the rest of the reply is spoken, from its next sentence
        this.buf = ""; this.fence = false; this.cmt = false; this.ended = false; this.hush = false; this.started = true; this.joining = true;
        this.set("thinking");
      }
    },
    stop() {
      if (!this.on) return;
      sfx.play("unlisten");                    // while still live: sounds "in live voice" still play
      this.on = false; this.gen++; spoken.clear();
      awake.sync();
      try { this.rec?.abort(); } catch (_) {}
      this.rec = null; this.cut();
      this.mic?.getTracks().forEach(t => t.stop()); this.mic = null; this.micAn = null;
      this.stopHearing(); this.draft("");
      cancelAnimationFrame(this.raf); this.close(this.el); this.el = null; root.classList.remove("living"); this.isMuted = false; sendState(); drawBusy(); drawMic(); hum.sync();
    },
    // the orb's panel folds away as it came, the chat growing down into its place, not removed in one frame
    close(el) {
      if (!el) return;
      if (calm.matches || !el.offsetHeight) return el.remove();
      el.style.overflow = "hidden"; el.style.pointerEvents = "none";
      const a = el.animate([{ height: `${el.offsetHeight}px`, opacity: 1, transform: "none" },
        { height: "0px", paddingBottom: "0px", opacity: 0, transform: "translateY(8px)" }], { duration: 260, easing: "cubic-bezier(.4,0,.2,1)", fill: "forwards" });
      a.onfinish = a.oncancel = () => el.remove();
    },
    draw() {
      const el = this.el = document.createElement("div");
      el.className = "live-v"; el.setAttribute("role", "region"); el.setAttribute("aria-label", "Live voice");
      el.innerHTML = `<div class="lv-top"><span class="lv-state" aria-live="polite"></span></div>
        <button class="lv-orb" type="button" aria-label="Interrupt"><span class="lv-aura"></span><span class="lv-ring"></span><span class="lv-waves"></span>${LOGO_SPIN}</button>
`;
      $("#ag-todos").before(el); root.classList.add("living"); sendState(); drawMic();   // above the dock (tasks, queued, the box stay joined): the talk stays in view above
      el.addEventListener("keydown", e => { if (e.key === "Escape") this.stop(); });
      // each stone gets its own band of the voice, and moves out along its own direction from the ember
      const svg = el.querySelector(".lv-orb .logo-spin");
      svg.insertAdjacentHTML("afterbegin", `<defs><radialGradient id="lv-ember" cx="40%" cy="35%" r="75%"><stop offset="0" stop-color="#FFD2A8"/>
        <stop offset=".45" stop-color="#F2662B"/><stop offset="1" stop-color="#9C3512"/></radialGradient></defs>`);
      this.stones = [...svg.querySelectorAll(".ls")];
      for (const p of this.stones) { const b = p.getBBox(), dx = b.x + b.width / 2 - 32, dy = b.y + b.height / 2 - 32, n = Math.hypot(dx, dy) || 1;
        p.style.setProperty("--dx", (dx / n).toFixed(3)); p.style.setProperty("--dy", (dy / n).toFixed(3)); }
      el.querySelector(".lv-orb").onclick = () => this.interrupt();
      el.addEventListener("keydown", e => { if (e.key === "Escape") this.stop(); });
    },
    // live: the message box's mic button mutes and unmutes you
    mute() {
      const m = !this.isMuted; this.isMuted = m; drawMic(); sfx.play(m ? "unlisten" : "listen");
      if (m) { const r = this.rec; this.rec = null; if (r) { r.onresult = r.onend = null; try { r.abort(); } catch (_) {} } this.set("muted"); }
      else if (!this.speaking() && !S.busy) this.listen(); else this.listen(true);
    },
    muted() { return this.on && this.isMuted; },
    set(state, said) {
      if (this.state !== state) { this.state = state; setTimeout(() => hum.sync()); }   // the thinking sound follows the orb
      this.state = state;
      if (!this.el) return;
      this.el.dataset.state = state;
      this.el.querySelector(".lv-state").textContent = { listening: "Listening", thinking: "Thinking", speaking: "Speaking", muted: "Microphone off" }[state] || "";
      if (state === "listening" && said !== undefined) this.draft(said);
    },
    // your words as you say them, in the message box (a new chat has no chat on screen yet), after anything you'd typed
    // there; gone from it once they're sent (say), and what you'd typed is left as it was
    draft(t) {
      if (this.wrote == null || input.value !== this.wrote) this.base = input.value;   // typed by you: kept, ahead of it
      const b = this.base || "", v = t ? (b.trim() ? b.replace(/\s*$/, " ") + t : t) : b;
      if (input.value !== v) { input.value = v; grow(); }
      this.wrote = t ? v : null;
      if (t) input.scrollTop = input.scrollHeight;
    },
    speaking() { return this.pending > 0 || this.playing.length > 0; },
    // over: listening while it thinks or talks, for you speaking over it (its own voice, heard back, doesn't count)
    listen(over = false) {
      if (this.on && this.hearing) { if (!over && !this.muted()) this.set("listening"); return; }   // this machine hears
      if (!this.on || this.muted() || this.rec) return;
      const r = this.rec = new voice.R();
      r.lang = navigator.language || "en-US"; r.interimResults = true; r.continuous = false;
      this.heard = ""; if (!over) this.set("listening", "");
      r.onresult = ev => {
        let t = ""; for (const x of ev.results) t += x[0].transcript;
        t = t.trim();
        const over = this.speaking() || S.busy, tail = performance.now() - this.quietAt < 3000;   // the recognizer lags the voice by a second or so
        const you = this.mine(t);
        if (over || tail) {
          if (!you.you) { this.heard = ""; return; }        // only its own voice, heard back
          if (over) this.interrupt(true);                   // you, over it: it stops, and this goes on as your next message
        }
        if (over || tail) t = you.text;
        this.heard = t; this.set("listening", t);
      };
      r.onerror = ev => { if (ev.error === "not-allowed" || ev.error === "service-not-allowed") { toast("The microphone is blocked for this page"); this.stop(); } };
      r.onend = () => {
        if (this.rec === r) this.rec = null;
        if (!this.on) return;
        if (this.heard) this.say(this.heard);
        else if (this.speaking() || S.busy) setTimeout(() => this.speaking() || S.busy ? this.listen(true) : this.maybeListen(), 100);
        else if (this.state === "listening") setTimeout(() => this.listen(), 150);   // a pause with no words: listen on
      };
      try { r.start(); } catch (_) { this.rec = null; }
    },
    // what it said lately, to tell its own voice (heard back through the speakers) from yours
    recent: [],
    // its own voice, heard back through the speakers, comes as runs of the reply's words in the reply's order (now and then
    // one misheard). Those are marked by word pairs the reply has; what's left at the ends is cut, and the rest is you.
    mine(t) {
      const norm = w => w.toLowerCase().replace(/[^\p{L}\p{N}']/gu, "");
      const said = this.recent.join(" ").replace(/%/g, " percent").replace(/°/g, " degrees ").split(/[\s:,.;!?()—–-]+/).map(norm).filter(Boolean);
      const toks = t.split(/\s+/).filter(Boolean), w = toks.map(norm);
      // a short answer is you, even when the reply used the word: echo comes back as runs of its sentence, not one "yes"
      if (/^(yes|yeah|yep|yup|no|nope|nah|okay|ok|sure|right|correct|exactly|go on|go ahead|thanks|thank you|please|got it)\W*$/i.test(t.trim())) return { you: true, text: t.trim() };
      // its own voice comes back as a run of the reply's words in the reply's order (read aloud, numbers and units change
      // shape: "60°F" is "60 degrees F"). A run is 3 words or more, one misheard word allowed inside; words of yours that
      // the reply also used somewhere ("tell me about") are not a run, so they stay yours.
      const unit = x => /^(degrees?|percent|f|c|am|pm|a|o|oh)$/.test(x), num = x => /\d/.test(x);
      const eq = (a, b) => a === b || (num(a) && num(b)) || (unit(a) && unit(b)) || (num(a) && unit(b)) || (unit(a) && num(b));
      const run = i => {                      // the longest stretch from w[i] that the reply has, in order
        let best = 0;
        for (let j = 0; j < said.length; j++) {
          if (!eq(w[i], said[j])) continue;
          let k = 1, miss = 0;
          while (i + k < w.length && j + k < said.length) {
            if (eq(w[i + k], said[j + k])) k++;
            else if (!miss && i + k + 1 < w.length && eq(w[i + k + 1], said[j + k + 1] ?? "")) { miss = 1; k++; }
            else break;
          }
          best = Math.max(best, k);
        }
        return best;
      };
      const e = new Array(w.length).fill(false);
      for (let i = 0; i < w.length;) { const k = run(i); if (k >= 3) { e.fill(true, i, i + k); i += k; } else i++; }
      if (w.length && w.length < 3 && w.every(x => said.includes(x) || num(x) || unit(x))) e.fill(true);   // a lone scrap of it
      let a = 0, b = w.length; while (a < b && e[a]) a++; while (b > a && e[b - 1]) b--;
      const text = toks.slice(a, b).join(" ");
      if (/^(stop|wait|hold on|pause|hang on|hey|excuse me)\b/i.test(text)) return { you: true, text };   // a cue to stop
      const fresh = w.filter((x, i) => !e[i] && x.length > 1).length;
      return { you: fresh >= 2 || (fresh >= 1 && w.length <= 3), text };
    },

    async say(text) {
      this.set("thinking", text); this.last = text;
      this.buf = ""; this.fence = false; this.cmt = false; this.ended = false; this.started = false; this.hush = false; this.gen++;
      this.recent = this.recent.slice(-6);    // the last reply's tail can still come back while this one starts
      try {
        if (!S.id) {
          const w = accessOf(where);
          await newSession({ ...w, mode: $("#ag-mode").value, effort: $("#ag-effort").value, style: $("#ag-style").value });
          stick = true;
        }
        if (S.busy) {                          // it's still working: your words steer the turn under way, never stop it
          this.hush = true; this.steering = true;   // what it says from here is spoken once it has taken them in (onQueued)
          await api(`/agent/api/sessions/${S.id}/message`, { text, live: true, voice: false });
          await api(`/agent/api/sessions/${encodeURIComponent(S.id)}/steer`, {}).catch(() => {});
        } else await api(`/agent/api/sessions/${S.id}/message`, { text, live: true, voice: false });
        this.draft(""); this.listen(true);     // it's in the chat now: out of the message box
      } catch (x) { toast(x.message); this.set("listening", ""); this.listen(); }
    },
    // reply text as it streams: whole sentences go to the voice; code blocks are never read out
    feed(t) {
      if (this.hush) return;                  // a reply you cut off: its last words, still arriving, are not said
      if (this.joining) {                     // joined mid-sentence: start at the next one
        const m = /[.!?…:]["'”’)\]]*\s+|\n+/.exec(t); if (!m) return;
        t = t.slice(m.index + m[0].length); this.joining = false;
      }
      if (this.state === "thinking") this.set("thinking", this.last);
      this.buf += t;
      for (;;) {
        if (this.fence) { const j = this.buf.indexOf("```"); if (j < 0) return; this.buf = this.buf.slice(j + 3).replace(/^[^\n]*\n?/, ""); this.fence = false; this.cmt = false; continue; }
        // a hidden comment (<!--say: ...-->, the written reply's spoken version): never said, all of it, however it streams in
        if (this.cmt) { const j = this.buf.indexOf("-->"); if (j < 0) { this.buf = this.buf.slice(-2); return; } this.buf = this.buf.slice(j + 3); this.cmt = false; continue; }
        const c = this.buf.indexOf("<!--");
        if (c >= 0 && !/[.!?…:]["'”’)\]]*\s+|[؟。！？]|\n/.test(this.buf.slice(0, c)) && (this.buf.indexOf("```") < 0 || c < this.buf.indexOf("```"))) {
          this.queue(this.buf.slice(0, c)); this.buf = this.buf.slice(c + 4); this.cmt = true; continue;
        }
        const f = this.buf.indexOf("```");
        const m = /[.!?…:](?=["'”’)\]]*(\s|$))["'”’)\]]*\s+|[؟。！？]+["'”’)\]]*\s*|\n+/.exec(f >= 0 ? this.buf.slice(0, f) : this.buf);   // Arabic and CJK ends too
        if (m) { this.queue(this.buf.slice(0, m.index + m[0].length)); this.buf = this.buf.slice(m.index + m[0].length); continue; }
        if (f >= 0) { this.queue(this.buf.slice(0, f)); this.buf = this.buf.slice(f + 3); this.fence = true; continue; }
        if (!this.started) { const k = Math.max(this.buf.indexOf(", ", 20), this.buf.indexOf("، ", 20)); if (k > 0) { this.queue(this.buf.slice(0, k + 1)); this.buf = this.buf.slice(k + 2); continue; } }   // speak sooner: the first phrase on its own
        if (this.buf.length > 180) { const k = this.buf.lastIndexOf(", ", 180); if (k > 40) { this.queue(this.buf.slice(0, k + 1)); this.buf = this.buf.slice(k + 2); continue; } }
        return;
      }
    },
    flush(final, done = false) {
      if (!final && !done && S.busy && !/[.!?…:]["'”’)\]]*\s*$/.test(this.buf)) return;   // mid-turn, an unfinished phrase waits for more
      if (!this.cmt) this.buf = this.buf.replace(/<(!(-(-)?)?)?$/, "");   // a comment's first characters, the rest yet to come
      if (!this.fence && !this.cmt && this.buf.trim()) this.queue(this.buf, final); else if (final && this.carry) this.queue("", true);
      this.buf = ""; this.fence = false; this.cmt = false;
    },
    clean: t => t.replace(/`([^`]*)`/g, "$1").replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1").replace(/https?:\/\/\S+/g, "a link")
      .replace(/<!--[\s\S]*?(-->|$)/g, "").replace(/^\s*(#+|>|[-*+]|\d+[.)])\s+/gm, "").replace(/[*_~#|]/g, "").replace(/\s+/g, " ").trim(),
    queue(raw, last = false) {
      if (this.hush) return;
      raw = raw.replace(MOOD_RE, (_, m) => { this.mood = m.toLowerCase(); return ""; });   // [excited]: how it's said, never said
      let text = this.clean(raw);
      const say = this.cb && this.earH?.ws?.readyState === 1;
      if (say) {                               // the expressive voice: short lines go with the next (alone, it may run on)
        if (this.carry) text = (this.carry + " " + text).trim();
        if (text.length < 40 && !last) { this.carry = text; return; }
        this.carry = "";
      }
      if (!text || !/[\p{L}\p{N}]/u.test(text)) return;
      this.started = true; this.recent.push(text);                // all of this reply that was said or queued: what an echo can be
      if (say) return this.sayLine(text);
      this.kokoro(text);
    },
    engine: () => localStorage.getItem("ag-engine") === "kokoro" ? "kokoro" : "cbox",
    // a line for the expressive voice (harness/cbox.py, over the socket): its sound comes back in pieces as it's made,
    // each played straight after the last; its language from its words, its feeling from the last mood tag
    sayLine(text) {
      // a line in two scripts ("Well done! مبروك") goes as one line per script, each in its own language
      const runs = text.match(/[\u0590-\u06FF\u3040-\u30FF\uAC00-\uD7AF\u4E00-\u9FFF\u0400-\u04FF\u0370-\u03FF\u0900-\u097F][^A-Za-z]*|[^\u0590-\u06FF\u3040-\u30FF\uAC00-\uD7AF\u4E00-\u9FFF\u0400-\u04FF\u0370-\u03FF\u0900-\u097F]+/g) || [text];
      const parts = []; for (const r of runs) { if (parts.length && !/[\p{L}\p{N}]/u.test(r)) parts[parts.length - 1] += r; else parts.push(r); }
      if (parts.length > 1) return parts.map(x => x.trim()).filter(x => /[\p{L}\p{N}]/u.test(x)).forEach(x => this.sayOne(x));
      this.sayOne(text);
    },
    sayOne(text) {
      if (this.saidGen !== this.gen) { this.saidGen = this.gen; this.said = ""; }
      this.said = (this.said + " " + text).slice(-2000);   // this turn so far: its language is each line's to keep
      const id = this.gen + "-" + (++this.lineN), lang = langOf(text, langOf(latinOnly(this.said)));
      this.lines.set(id, { text, gen: this.gen, live: 0, done: false, heard: false });
      this.pending++;
      this.earH.ws.send(JSON.stringify({ type: "say", id, text, lang, ...cvoice.of(this.mood) }));
    },
    voiceEvent(e) {
      if (e.type === "hello" || e.type === "speak_ready") { if (e.type === "speak_ready" || e.speak) this.cb = live.engine() === "cbox"; return; }
      if (e.type === "say_start") { this.cur = this.lines.get(e.id) || null; return; }
      if (e.type === "pcm") {
        const ln = this.cur; if (!ln || ln.gen !== this.gen || !this.on) return;
        const pcm = new Int16Array(e.data), n = pcm.length; if (!n) return;
        const buf = this.ctx.createBuffer(1, n, 24000), ch = buf.getChannelData(0);
        for (let i = 0; i < n; i++) ch[i] = pcm[i] / 32768;
        const src = this.ctx.createBufferSource(); src.buffer = buf; src.connect(this.outGain);
        const at = Math.max(this.ctx.currentTime + .03, this.nextAt || 0); this.nextAt = at + buf.duration;
        if (!ln.heard) setTimeout(() => { if (this.on && ln.gen === this.gen) spoken.show(ln.text); }, Math.max(0, (at - this.ctx.currentTime) * 1000));   // lit as its sound starts
        ln.live++; ln.heard = true; this.playing.push(src);
        if (this.state !== "speaking") this.set("speaking", ln.text);
        if (!this.rec) this.listen(true);
        src.onended = () => {
          this.playing = this.playing.filter(x => x !== src); ln.live--;
          if (!this.playing.length) this.quietAt = performance.now();
          this.lineDone(ln);
        };
        src.start(at);
        return;
      }
      if (e.type === "say_end") {
        const ln = this.lines.get(e.id); if (!ln) return;
        ln.done = true; this.cur = null;
        if (!e.ok && !ln.heard && ln.gen === this.gen) { this.cb = false; this.lines.delete(e.id); this.pending--; this.kokoro(ln.text); return; }   // it couldn't: the other voice says it
        this.lineDone(ln);
      }
    },
    lineDone(ln) {
      if (!ln.done || ln.live > 0) return;
      spoken.done(ln.text);
      for (const [k, v] of this.lines) if (v === ln) { this.lines.delete(k); this.pending = Math.max(0, this.pending - 1); }
      this.maybeListen();
    },
    kokoro(text) {
      const gen = this.gen, now = () => gen === this.gen && this.on;
      this.pending++;
      // made one at a time, the next while this one plays: a cut wastes at most the one being made
      const got = this.making = this.making.then(() => !now() ? null :
        fetch("/agent/api/tts", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text, voice: this.voiceName(), speed: tts.rate() }) })
          .then(r => r.ok ? r.arrayBuffer() : Promise.reject(new Error("voice " + r.status)))
          .then(b => now() ? this.ctx.decodeAudioData(b) : null)).catch(() => null);
      this.chain = this.chain.then(() => got).then(buf => buf && now() ? this.play(buf, text) : null)
        .catch(() => {}).finally(() => { this.pending--; this.maybeListen(); });
    },
    play(buf, text) {
      return new Promise(done => {
        const src = this.ctx.createBufferSource(); src.buffer = buf; src.connect(this.outGain);
        this.playing.push(src); this.set("speaking", text); spoken.show(text);
        if (!this.rec) this.listen(true);
        src.onended = () => { this.playing = this.playing.filter(x => x !== src); if (!this.playing.length) this.quietAt = performance.now(); spoken.done(text); done(); };
        src.start();
      });
    },
    cut() {                                   // stop speaking now, and drop what was queued
      this.gen++; this.buf = ""; this.fence = false; this.cmt = false; this.carry = ""; this.nextAt = 0; this.cur = null; spoken.clear();
      if (this.lines.size) { this.pending = Math.max(0, this.pending - this.lines.size); this.lines.clear(); try { this.earH?.ws?.send('{"type":"hush"}'); } catch (_) {} }
      for (const s of this.playing) { try { s.onended = null; s.stop(); } catch (_) {} }
      if (this.playing.length) this.quietAt = performance.now();
      this.duck(false);
      this.playing = []; this.chain = Promise.resolve(); this.making = Promise.resolve();
    },
    interrupt(byVoice) {
      if (!this.on) return;
      const was = this.speaking() || S.busy;
      this.cut(); this.pending = 0; this.hush = true;   // quiet now; the turn goes on, and what you say next steers it
      if (!byVoice && !was && this.state === "listening") return;
      this.ended = true;
      if (!byVoice && this.rec) { const r = this.rec; this.rec = null; r.onresult = r.onend = null; try { r.abort(); } catch (_) {} }   // a tap: start clean
      if (this.rec) this.set("listening", this.heard); else this.listen();
    },
    // a new turn began (your words, a typed message, anything): its reply is spoken, whatever cut the last one off
    turnStarted() {
      this.steering = false; this.joining = false; this.mood = undefined;
      if (this.speaking()) this.cut();
      this.buf = ""; this.fence = false; this.cmt = false; this.ended = false; this.started = false; this.hush = false;
      this.set("thinking");
    },
    onQueued(ev) {                             // the queue emptied: the agent took your words in, and what follows is for them
      if (!this.on || !this.steering || ev.count) return;
      this.steering = false;
      this.buf = ""; this.fence = false; this.cmt = false; this.ended = false; this.started = false; this.hush = false;
    },
    turnEnded() { this.flush(true); this.ended = true; this.maybeListen(); },
    maybeListen() {
      if (!(this.on && this.ended && !this.speaking() && !S.busy)) return;
      if (this.rec) this.set("listening", this.heard); else this.listen();   // the listener that ran over the reply carries on
    },
    loop() {                                  // the orb follows whoever is talking (loudness alone can't tell you from its own voice)
      const level = an => { if (!an) return 0; const d = new Float32Array(an.fftSize); an.getFloatTimeDomainData(d); let q = 0; for (const v of d) q += v * v; return Math.sqrt(q / d.length); };
      const sm = new Array(6).fill(0); let prev = 0, lastWave = 0;
      const tick = () => {
        if (!this.on) return;
        const talking = this.speaking(), an = talking ? this.outAn : this.state === "listening" ? this.micAn : null;
        const v = Math.min(1, an ? level(an) * (talking ? 3 : 4) : 0);
        this.el?.style.setProperty("--lv", v.toFixed(3));
        // six bands, spaced the way hearing is (about 120 Hz to 5 kHz), one per stone
        if (an && this.stones) {
          const f = new Uint8Array(an.frequencyBinCount); an.getByteFrequencyData(f);
          const hz = this.ctx.sampleRate / 2 / f.length;
          for (let k = 0; k < 6; k++) {
            const lo = Math.floor(120 * Math.pow(42, k / 6) / hz), hi = Math.max(lo + 1, Math.floor(120 * Math.pow(42, (k + 1) / 6) / hz));
            let m = 0; for (let x = lo; x < hi && x < f.length; x++) m = Math.max(m, f[x]);
            const t = Math.max(0, (m - 90) / 140);
            sm[k] += (t - sm[k]) * (t > sm[k] ? .5 : .12);
          }
        } else for (let k = 0; k < 6; k++) sm[k] *= .88;
        this.stones?.forEach((p, k) => p.style.setProperty("--b", sm[(k * 2) % 6 + (k >= 3 ? 1 : 0)].toFixed(3)));   // neighbours get bands apart
        // a ripple on each fresh swell of the voice
        const now = performance.now();
        if (an && v > .22 && v > prev * 1.25 && now - lastWave > 320) { lastWave = now; this.wave(talking); }
        prev = prev * .85 + v * .15;
        this.raf = requestAnimationFrame(tick);
      };
      tick();
    },
    // hearing on this machine (harness/stt_worker.py: speech detection, then Whisper on the GPU), from the microphone the
    // browser echo-cancels, so its own voice mostly doesn't reach it. Until it's up, or if it fails, the browser's
    // recognizer hears instead. The audio goes in pieces of 100 ms; each answer carries what was heard.
    async tryHearing() {
      for (let i = 0; i < 30 && this.on; i++) {
        let r = null; try { r = await api("/agent/api/stt/warm", {}); } catch (_) {}
        if (!r?.available || r.failed) return;
        if (r.ready) return this.mic && this.on && this.startHearing();
        await new Promise(ok => setTimeout(ok, 1000));
      }
    },
    async startHearing() {
      try {
        this.earH = await ear.open(this.ctx, this.micSrc, { speak: live.engine() === "cbox",
          onEvent: e => /^(hello|speak_ready|say_start|say_end|pcm)$/.test(e.type) ? this.voiceEvent(e) : this.heardEvent(e), paused: () => this.muted(),
          onFail: () => { this.stopHearing(); if (this.on && !this.speaking() && !S.busy) this.listen(); } });   // back to the browser's
        if (!this.on) return this.stopHearing();
        this.hearing = true;
        if (this.rec) { const r = this.rec; this.rec = null; r.onresult = r.onend = null; try { r.abort(); } catch (_) {} }
        if (this.state === "listening") this.draft("");
      } catch (_) { this.stopHearing(); }
    },
    stopHearing() { this.earH?.close(); this.earH = null; this.hearing = false; this.barge = false; },
    heardEvent(e) {
      if (!this.on || this.muted()) return;
      const over = this.speaking() || S.busy || performance.now() - this.quietAt < 1500;
      if (e.type === "start") {
        this.uttOver = over;                            // spoken over its voice: words that are its own are trimmed
        if (this.speaking()) { this.barge = true; this.duck(true); }   // maybe you: quieter at once, cut once words show it is
        else if (!over) { this.set("listening"); this.draft("…"); }
        return;
      }
      const t = this.uttOver ? this.mine(e.text || "") : { you: !!e.text, text: e.text || "" };
      if (e.type === "partial") {
        if (this.barge) { if (!t.you) return; this.barge = false; this.interrupt(true); }
        else if (S.busy && this.uttOver && t.you && !this.speaking()) this.interrupt(true);   // over its thinking
        if (t.text && (t.you || !this.uttOver)) this.draft(t.text);
      } else if (e.type === "final") {
        if (this.barge) { this.barge = false; if (!t.you) { this.duck(false); return; } this.interrupt(true); }
        if (!t.text || (this.uttOver && !t.you)) { this.draft(""); return; }
        if (S.busy) { this.interrupt(true); }
        this.say(t.text);
      } else if (e.type === "end") {
        if (this.barge) { this.barge = false; this.duck(false); }
        if (this.state === "listening") this.draft("");
      }
    },
    duck(on) { try { this.outGain?.gain.setTargetAtTime(on ? .25 : 1, this.ctx.currentTime, .04); } catch (_) {} },
    wave(its) {
      const box = this.el?.querySelector(".lv-waves"); if (!box || box.childElementCount > 5) return;
      box.insertAdjacentHTML("beforeend", `<svg class="lv-wave${its ? " its" : ""}" viewBox="0 0 100 100"><polygon points="50,4 89.8,27 89.8,73 50,96 10.2,73 10.2,27"/></svg>`);
      const w = box.lastElementChild; w.addEventListener("animationend", () => w.remove());
    },
  };
  // after a reload, sound needs your first touch of the page (the browser's rule): any tap or key, not only the mic,
  // so the thinking sound of a turn still under way comes back at once; and tried at load (some browsers allow it)
  { const go = () => { if (!sfx.on()) return; hum.unlock(); hum.sync(); if (hum.ctx?.state === "running") ["pointerdown", "keydown"].forEach(k => removeEventListener(k, go, true)); };
    ["pointerdown", "keydown"].forEach(k => addEventListener(k, go, true));
    setTimeout(go, 1500); }
  if (voice.R) { $("#ag-live").dataset.ok = "1"; $("#ag-live").onclick = () => live.on ? live.stop() : live.start(); sendState(); }
  // the thinking sound, in voice mode: a soft swell every couple of seconds while the agent works, so you hear it's on it
  // without looking; made here by the page (Web Audio), quiet, and silent while a reply is read or a question waits
  var hum = {
    ctx: null, timer: null,
    unlock() {                                 // a tap made it allowed (iOS): the context exists from then on
      try { this.ctx ||= new (window.AudioContext || window.webkitAudioContext)(); this.ctx.resume?.(); } catch (_) {}
    },
    want: () => live.on ? live.state === "thinking" && !live.speaking() && !live.testing   // live: while the orb thinks
      : sfx.on() && S.busy && !S.meta.waiting && !tts.on && !tts.playing,
    // the thinking sounds to choose from (Settings › Voice): each a short phrase, repeated every `every` seconds
    styles: {
      breath:  { name: "Breath",  every: 2.2 },
      pulse:   { name: "Pulse",   every: 1.6 },
      shimmer: { name: "Shimmer", every: 2.6 },
      drift:   { name: "Drift",   every: 3.2 },
      tick:    { name: "Tick",    every: 1.0 },
      pop:     { name: "Pop",     every: 1.1 },
      bubbles: { name: "Bubbles", every: 1.9 },
      tap:     { name: "Tap",     every: 1.03, file: "/agent/sounds/thinking-tap.m4a" },   // a recording: its own pace
      off:     { name: "None",    every: 0 },
    },
    style() { const k = localStorage.getItem("ag-hum"); return this.styles[k] ? k : "breath"; },
    previewing: null, pvTimer: null,
    preview(style) {                           // Settings: the sound on a loop, as it would play, until it's stopped
      this.stopPreview();
      const every = this.styles[style]?.every; if (!every) return;
      this.previewing = style; this.swell(style);
      this.pvTimer = setInterval(() => this.swell(style), every * 1000);
    },
    stopPreview() { clearInterval(this.pvTimer); this.pvTimer = null; this.previewing = null; },
    sync() {
      const every = this.styles[this.style()].every;
      if (every && this.want() && this.ctx) {
        if (!this.timer || this.every !== every) {
          clearInterval(this.timer); this.every = every;
          this.swell(); this.timer = setInterval(() => this.want() ? this.swell() : this.sync(), every * 1000);
        }
      } else if (this.timer) { clearInterval(this.timer); this.timer = null; }
    },
    pop(at, f, vol = 1) {                      // a bubble: a sine that leaps up an octave in a few ms and dies at once
      const c = this.ctx, t = c.currentTime + at, o = c.createOscillator(), g = c.createGain();
      o.type = "sine"; o.frequency.setValueAtTime(f, t); o.frequency.exponentialRampToValueAtTime(f * 2.2, t + .045);
      g.gain.setValueAtTime(0, t); g.gain.linearRampToValueAtTime(.11 * vol, t + .006); g.gain.exponentialRampToValueAtTime(.0001, t + .09);
      o.connect(g).connect(c.destination); o.start(t); o.stop(t + .12);
    },
    bufs: {},
    sample(style) {                            // a recorded sound, fetched and decoded once, then played from memory
      const st = this.styles[style], c = this.ctx; if (!st?.file || !c) return;
      const b = this.bufs[style];
      if (b instanceof AudioBuffer) {
        const src = c.createBufferSource(), g = c.createGain();
        src.buffer = b; g.gain.value = .45; src.connect(g).connect(c.destination); src.start();
        return;
      }
      if (b) return;                           // still loading: the next beat plays it
      this.bufs[style] = fetch(st.file).then(r => r.arrayBuffer()).then(a => new Promise((ok, no) => c.decodeAudioData(a, ok, no)))
        .then(buf => { this.bufs[style] = buf; if (this.previewing === style || (this.timer && this.style() === style)) this.sample(style); },
              () => { delete this.bufs[style]; });
    },
    tone(f, at, len, vol, wave = "sine", glide = 1.006, attack = .5) {   // one note: in over `attack`, out by `len`
      const c = this.ctx, t = c.currentTime + at, o = c.createOscillator(), g = c.createGain();
      o.type = wave; o.frequency.setValueAtTime(f, t); o.frequency.linearRampToValueAtTime(f * glide, t + len);
      g.gain.setValueAtTime(0, t); g.gain.linearRampToValueAtTime(vol, t + attack); g.gain.exponentialRampToValueAtTime(.0001, t + len);
      o.connect(g).connect(c.destination); o.start(t); o.stop(t + len + .05);
    },
    swell(style) {
      const c = this.ctx; if (!c || c.state !== "running") return;
      window.__sfx?.push("hum");
      switch (style || this.style()) {
        case "breath":                         // a soft chord, in slowly and out slower: a breath, not a beep
          for (const [f, g] of [[440, 1], [659.25, .55], [880, .18]]) this.tone(f, 0, 1.9, .045 * g);
          break;
        case "pulse":                          // a low heartbeat: two soft thumps
          this.tone(110, 0, .35, .09, "sine", .8, .02); this.tone(110, .22, .4, .06, "sine", .8, .02);
          break;
        case "shimmer":                        // a little high sparkle, rising
          [1318.51, 1567.98, 1975.53, 2349.32].forEach((f, i) => this.tone(f, i * .11, .9, .018, "sine", 1.003, .03));
          break;
        case "drift":                          // a low, slow wash that leans up and back
          this.tone(196, 0, 3, .05, "sine", 1.02, 1.2); this.tone(293.66, .3, 2.8, .03, "triangle", .99, 1.2);
          break;
        case "pop":                            // a soft bubble pop, now and then a pair, never quite on the beat
          this.pop(0, 520 + Math.random() * 140);
          if (Math.random() < .35) this.pop(.14 + Math.random() * .08, 640 + Math.random() * 160, .7);
          break;
        case "bubbles":                        // a little cluster of pops, rising like bubbles
          [0, .12, .21, .36].forEach((at, i) => Math.random() < .85 && this.pop(at + Math.random() * .04, 420 + i * 120 + Math.random() * 60, .55 + i * .1));
          break;
        case "tap":                            // the user's own recording, cleaned up (harness/web/sounds)
          this.sample("tap");
          break;
        case "tick":                           // a quiet clock
          this.tone(1800, 0, .05, .03, "square", 1, .002);
          break;
      }
    },
  };
  // sound effects for the moments that matter when you aren't looking: sent, mic on and off, done, needs you, error.
  // Played with Voice on, or always if Settings › Voice says so; every one made here (Web Audio), short and quiet
  var sfx = {
    on: () => localStorage.getItem("ag-sfx") === "always" || (localStorage.getItem("ag-sfx") !== "off" && live.on),
    unlock() { if (this.on()) hum.unlock(); },
    // each: [frequency Hz, start s, length s, loudness] notes, and a wave shape
    // sets to choose from in Settings › Voice: each the same moments, a different character
    sets: {
      soft: { name: "Soft", wave: "sine", sounds: {
        send: [[523.25, 0, .09, .5], [783.99, .06, .16, .4]],
        listen: [[659.25, 0, .08, .45], [987.77, .07, .14, .4]],
        unlisten: [[987.77, 0, .08, .35], [659.25, .07, .14, .3]],
        done: [[783.99, 0, .35, .4], [1046.5, .12, .6, .35]],
        ask: [[880, 0, .14, .45], [1108.73, .12, .14, .45], [1318.51, .24, .45, .4]],
        error: [[311.13, 0, .2, .5], [233.08, .16, .4, .45]] } },
      glass: { name: "Glass", wave: "sine", shimmer: true, sounds: {
        send: [[1318.51, 0, .25, .35]],
        listen: [[1567.98, 0, .18, .3], [2093, .08, .3, .25]],
        unlisten: [[2093, 0, .18, .25], [1567.98, .08, .3, .25]],
        done: [[1046.5, 0, .8, .35], [1567.98, .15, .9, .3], [2093, .3, 1.1, .2]],
        ask: [[1760, 0, .5, .35], [1760, .25, .7, .3]],
        error: [[880, 0, .3, .35], [830.61, .02, .5, .35]] } },
      retro: { name: "Retro", wave: "square", sounds: {
        send: [[660, 0, .05, .3], [990, .05, .07, .3]],
        listen: [[440, 0, .05, .3], [880, .06, .08, .3]],
        unlisten: [[880, 0, .05, .25], [440, .06, .08, .25]],
        done: [[523.25, 0, .07, .3], [659.25, .08, .07, .3], [783.99, .16, .07, .3], [1046.5, .24, .18, .3]],
        ask: [[987.77, 0, .08, .3], [0, .1, 0, 0], [987.77, .16, .08, .3]],
        error: [[196, 0, .12, .35], [146.83, .13, .25, .35]] } },
      wood: { name: "Wood", wave: "triangle", pluck: true, sounds: {
        send: [[392, 0, .12, .7]],
        listen: [[523.25, 0, .1, .6], [698.46, .07, .14, .6]],
        unlisten: [[698.46, 0, .1, .5], [523.25, .07, .14, .5]],
        done: [[440, 0, .2, .6], [659.25, .1, .35, .55]],
        ask: [[587.33, 0, .12, .65], [587.33, .14, .12, .65], [880, .28, .3, .6]],
        error: [[220, 0, .25, .7], [164.81, .18, .4, .65]] } },
    },
    labels: { send: "Sent", listen: "Mic on", unlisten: "Mic off", done: "Reply done", ask: "Needs you", error: "Error" },
    set() { return this.sets[localStorage.getItem("ag-sfx-set")] || this.sets.soft; },
    play(name, force, set) {
      if (!force && !this.on()) return;
      const c = hum.ctx, kit = set || this.set(), notes = kit.sounds[name]; if (!c || c.state !== "running" || !notes) return;
      const t0 = c.currentTime + .01;
      for (const [f, at, len, vol] of notes) {
        if (!f) continue;
        const o = c.createOscillator(), g = c.createGain(), t = t0 + at;
        o.type = kit.wave; o.frequency.setValueAtTime(f, t);
        if (kit.shimmer) o.detune.setValueAtTime(6, t);
        if (kit.pluck) o.frequency.exponentialRampToValueAtTime(f * .985, t + len);
        g.gain.setValueAtTime(0, t);
        g.gain.linearRampToValueAtTime(.09 * vol * (kit.wave === "square" ? .45 : 1), t + (kit.pluck ? .004 : .012));
        g.gain.exponentialRampToValueAtTime(.0001, t + len);
        o.connect(g).connect(c.destination); o.start(t); o.stop(t + len + .05);
      }
      window.__sfx?.push(name);
    },
  };
  function quiet() {                           // another chat on screen: what this one was saying, or hearing, stops
    try { tts.stop(); voice.rec?.abort(); hum.stopPreview(); if (hum.timer) { clearInterval(hum.timer); hum.timer = null; } }
    catch (_) {}                               // the first open, before these exist: nothing is playing yet
  }
  function drawMic() {
    const m = $("#ag-mic"), on = !!voice.rec, lv = typeof live !== "undefined" && live.on;
    m.classList.toggle("listening", lv ? !live.isMuted : on); m.classList.toggle("hands", voice.hands() && !lv && !on);
    m.classList.toggle("muted", lv && live.isMuted); m.setAttribute("aria-pressed", String(lv && !!live.isMuted));
    awake.sync();
    m.title = lv ? (live.isMuted ? "Unmute" : "Mute the microphone") : on ? "Stop listening" : voice.hands() ? "Talk (hands-free: sends when you pause)" : "Talk: speak your message";
  }
  localStorage.removeItem("ag-speak");
  if (voice.R || navigator.mediaDevices?.getUserMedia) { $("#ag-mic").hidden = false; $("#ag-mic").onclick = () => live.on ? live.mute() : voice.listen(); drawMic(); }
  // a reply's copy: the text of every message the agent wrote since your message, steps left out
  $("#ag-log").addEventListener("click", async ev => {
    const b = ev.target.closest("[data-rc]"); if (!b) return;
    const seq = +b.dataset.rc, parts = [];
    for (let i = S.events.findIndex(x => x.seq === seq); i >= 0; i--) {
      const x = S.events[i];
      if (turnStart(x)) break;
      if (x.kind === "assistant") parts.unshift(...(x.content || []).filter(c => c.type === "text" && c.text).map(c => c.text.trim()));
    }
    await copy(unsaid(parts.join("\n\n"))); copied(b);
  });
  $("#ag-log").addEventListener("click", async ev => {
    const b = ev.target.closest(".msg.user [data-ma]"); if (!b) return;
    const m = b.closest(".msg.user"), seq = +m.dataset.seq, e = S.events.find(x => x.seq === seq);
    if (!e) return;
    const images = (e.images || []).map(im => ({ media_type: im.media_type, data: im.data }));
    const act = b.dataset.ma;
    if (act === "copy") { await copy(e.text || ""); copied(b); return; }
    if (act === "branch") {                      // a new chat with the history before this message; its text in the box
      try {
        const r = await api(`/agent/api/sessions/${S.id}/branch`, { seq });
        await open(r.session, true);
        input.value = r.text; grow(); input.focus();
      } catch (x) { toast(x.message); }
      return;
    }
    if (S.busy) { toast("The agent is working: stop it first"); return; }
    if (act === "retry") { resend(seq, e.text || "", images); return; }
    if (act === "edit") {                        // in place: the bubble becomes a box to change it in
      const bub = m.querySelector(".bubble");
      m.classList.add("editing");
      bub.innerHTML = `<textarea rows="1" aria-label="Edit your message"></textarea><div class="eb"><button class="btn ghost" data-ec="cancel">Cancel</button><button class="btn" data-ec="send">Send</button></div>`;
      const ta = bub.querySelector("textarea"); ta.value = e.text || "";
      const fit = () => { ta.style.height = "auto"; ta.style.height = Math.min(ta.scrollHeight, 360) + "px"; };
      fit(); ta.oninput = fit; ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length);
      const done = () => { m.replaceWith(render(e)); };
      const go = async () => { const t = ta.value; if (!t.trim() && !images.length) return; if (!(await resend(seq, t, images))) return; };
      bub.querySelector("[data-ec=cancel]").onclick = done;
      bub.querySelector("[data-ec=send]").onclick = go;
      ta.onkeydown = k => { if (k.key === "Escape") done(); else if (k.key === "Enter" && !k.shiftKey && !k.isComposing) { k.preventDefault(); go(); } };
    }
  });
  async function send() {
    const typed = input.value, held = quotes;
    let text = withQuotes(typed);
    // every way of sending (Enter, the button, dictation) wakes the page's sound on this tap, then plays "Sent"
    tts.stop(); hum.stopPreview(); voice.prime(); sfx.unlock();
    if (!text.trim() && !atts.length) return;
    sfx.play("send");
    quotes = []; drawQuotes();
    const back = () => { if (!quotes.length) { quotes = held; drawQuotes(); } };   // a failed send puts the quotes back
    askNotify();                                 // the first send asks once whether it may notify
    if (!S.id) {                                 // the start page: the session starts with this message
      const goal = text.match(/^\/goal\s+([\s\S]+)/), research = text.match(/^\/research\s+([\s\S]+)/);
      if (text.startsWith("/") && !goal && !research) {   // a command on the start page: those that need no chat yet work
        const [cmd, ...rest] = text.trim().split(/\s+/), arg = rest.join(" ");
        if (cmd === "/plan") {                   // the new chat starts in plan mode; with words after it, they start it
          $("#ag-mode").value = "plan"; $("#ag-mode-pick").dataset.v = "plan"; S.meta.mode = "plan";
          if (!arg) { input.value = ""; grow(); toast("Plan mode: your first message starts the chat in it"); return; }
          text = arg;
        } else if (["/help", "/new", "/clear"].includes(cmd)) { input.value = ""; grow(); await command(cmd); return; }
        else { toast(`${cmd} works in a chat that has started: send a message first`); return; }
      }
      const { images, files } = outgoing(atts), heldAtts = atts;
      const w = accessOf(where);
      input.value = ""; atts = []; drawAtts(); grow();
      try {
        await newSession({ ...w, mode: $("#ag-mode").value, effort: $("#ag-effort").value, style: $("#ag-style").value });
        stick = true;
        if (goal) await api(`/agent/api/sessions/${S.id}/goal`, { text: goal[1].trim() });   // a chat that starts with its goal
        else if (research) await api(`/agent/api/sessions/${S.id}/research`, { text: research[1].trim() });
        else await api(`/agent/api/sessions/${S.id}/message`, { text, images, files, voice: voice.speak() && !live.on, live: live.on }   /* typed in live mode: answered to be spoken */);
      } catch (x) {               // the chat may exist by now (only its message failed): the words and pictures come back either way
        toast(x.message); input.value = typed; atts = heldAtts; drawAtts(); back(); grow();
      }
      return;
    }
    if (typed.trimStart().startsWith("/") && !atts.length) {   // a command typed under quotes: they go with it (/btw)
      try { if (await command(typed, held)) { input.value = ""; grow(); return; } } catch (x) { toast(x.message); back(); return; }
    }
    const { images, files } = outgoing(atts), heldAtts = atts;
    input.value = ""; atts = []; drawAtts(); grow();
    stick = true;
    try { await api(`/agent/api/sessions/${S.id}/message`, { text, images, files, voice: voice.speak() && !live.on, live: live.on }   /* typed in live mode: answered to be spoken */); }
    catch (x) { toast(x.message); input.value = typed; atts = heldAtts; drawAtts(); back(); grow(); }
  }
  function cycleMode() { const i = MODE_ORDER.indexOf(S.meta.mode === "acceptEdits" ? "auto" : S.meta.mode || "default"); setMode(MODE_ORDER[(i + 1) % MODE_ORDER.length]); }
  /* the permission mode last picked carries to new sessions; plan mode is for one task, so it doesn't */
  function lastMode() { try { const m = localStorage.getItem("agent.mode"); return m === "acceptEdits" ? "auto" : m && MODES[m] && m !== "plan" ? m : "auto"; } catch (_) { return "auto"; } }
  async function setMode(m) { if (m !== "plan") try { localStorage.setItem("agent.mode", m); } catch (_) {}
    if (!S.id) { S.meta.mode = m; return; } try { await api(`/agent/api/sessions/${S.id}/settings`, { mode: m }); } catch (x) { toast(x.message); } }
  $("#ag-mode").onchange = e => { $("#ag-mode-pick").dataset.v = e.target.value; setMode(e.target.value); };
  function showStyle(v) { v = ["caveman", "ponytail", "both"].includes(v) ? v : ""; $("#ag-style").value = v; $("#ag-style-pick").dataset.v = v; lockStyle(); }
  // the style is set when a chat starts: switched on mid-chat, the model keeps the length of its own earlier replies
  function lockStyle() {
    const box = $("#ag-style-pick"), on = !!S.id && (!!S.meta.branched_from || S.events.some(x => x.kind === "user"));   // a branch keeps its chat's
    box.dataset.locked = on ? "1" : "";
  }
  $("#ag-style").onchange = e => (($("#ag-style-pick").dataset.v = e.target.value), localStorage.setItem("agent.style", e.target.value), !S.id || api(`/agent/api/sessions/${S.id}/settings`, { style: e.target.value || null }).catch(x => toast(x.message)));
  $("#ag-effort").onchange = e => (($("#ag-effort-pick").dataset.v = e.target.value), localStorage.setItem("agent.effort", e.target.value), !S.id || api(`/agent/api/sessions/${S.id}/settings`, { effort: e.target.value || null }).catch(x => toast(x.message)));
  $("#ag-title").addEventListener("change", e => api(`/agent/api/sessions/${S.id}/settings`, { title: e.target.value.trim() || null }).catch(x => toast(x.message)));
  $("#ag-title").addEventListener("keydown", e => { if (e.key === "Enter") e.target.blur(); });

  // images: attach, paste, drop
  /* Pictures the model can see go as pictures; every other file (PDF, text, code, anything) is saved where the agent can
     read it and the message says where (harness/server.py save_uploads). One message carries up to 28 MB: the request
     limit, less its base64. */
  const SEEN = /^image\/(png|jpeg|gif|webp)$/;
  /* a file's chip: a badge with its kind (PDF, MD, ZIP…), then its name over its kind and size */
  function fileFace(name, size) {
    const ext = (/\.([a-z0-9]{1,5})$/i.exec(name || "") || [, ""])[1].toUpperCase();
    return `<span class="fb${ext === "PDF" ? " pdf" : ""}">${ext ? esc(ext.slice(0, 4)) : I.file || ""}</span><span class="fmeta"><span class="an">${esc(name)}</span><span class="as">${ext ? esc(ext) + " · " : ""}${fsize(size)}</span></span>`;
  }
  function fsize(n) { return n < 1024 ? `${n} B` : n < 1048576 ? `${Math.round(n / 1024)} KB` : `${(n / 1048576).toFixed(1)} MB`; }
  function addFiles(files) {
    for (const f of files) {
      const used = atts.reduce((n, a) => n + a.size, 0);
      if (used + f.size > 28e6) { toast(`${f.name || "That file"} doesn't fit: up to 28 MB a message`); continue; }
      const r = new FileReader();
      r.onload = () => {
        const url = String(r.result), image = SEEN.test(f.type);
        atts.push({ kind: image ? "image" : "file", type: f.type, name: f.name || (image ? "pasted image" : "pasted file"),
                    size: f.size, data: url.split(",")[1], url: image ? url : "" });
        drawAtts(); drawBusy();
      };
      r.readAsDataURL(f);
    }
  }
  const outgoing = list => ({ images: list.filter(a => a.kind === "image").map(a => ({ media_type: a.type, data: a.data })),
                              files: list.filter(a => a.kind === "file").map(a => ({ name: a.name, type: a.type, data: a.data })) });
  function drawAtts() {
    $("#ag-atts").hidden = !atts.length;
    queueMicrotask(() => drawBusy());
    $("#ag-atts").innerHTML = atts.map((a, i) => a.kind === "image"
      ? `<div class="att"><img src="${a.url}" alt=""><button type="button" data-rm="${i}" aria-label="Remove">×</button></div>`
      : `<div class="att file" title="${esc(a.name)}">${fileFace(a.name, a.size)}<button type="button" data-rm="${i}" aria-label="Remove">×</button></div>`).join("");
  }
  $("#ag-atts").onclick = e => { const b = e.target.closest("[data-rm]"); if (b) { atts.splice(+b.dataset.rm, 1); drawAtts(); drawBusy(); } };
  $("#ag-attach").onclick = () => $("#ag-file").click();
  $("#ag-file").onchange = e => { addFiles(e.target.files); e.target.value = ""; };
  input.addEventListener("paste", e => {      // files, or a picture copied on a phone (offered as an item, not a file)
    const cd = e.clipboardData; if (!cd) return;
    let fs = [...(cd.files || [])];
    if (!fs.length) fs = [...(cd.items || [])].filter(it => it.kind === "file").map(it => it.getAsFile()).filter(Boolean);
    if (fs.length) { e.preventDefault(); addFiles(fs); }
  });
  $("#ag-chat").addEventListener("dragover", e => e.preventDefault());
  $("#ag-chat").addEventListener("drop", e => { e.preventDefault(); addFiles(e.dataTransfer.files); });

  // ---------- clicks in the conversation ----------
  $("#ag-log").addEventListener("click", e => {
    const link = e.target.closest(".ag-open");
    if (link) { e.preventDefault(); open(link.dataset.sub, true); return; }
    const th = e.target.closest(".tool:not(.perm):not(.stepsum) > .th");
    if (th) {
      const c = th.parentElement, body = c.querySelector(":scope > .tbody");
      if (!body) return;                             // a card with nothing to open (a background command)
      body.hidden = !body.hidden; th.setAttribute("aria-expanded", String(!body.hidden));
      if (!body.hidden && c.dataset.name === "Agent") {
        if (c.dataset.session) agentSteps(c);
        else if (!body.querySelector(".ag-steps")) body.insertAdjacentHTML("afterbegin", `<div class="ag-steps"><div class="asb"><div class="dim">Starting…</div></div></div>`);
      }
      return;
    }
    const sub = e.target.closest("[data-sub]");
    if (sub) { open(sub.dataset.sub, true); return; }
    const ck = e.target.closest(".ask [data-ownck]");
    if (ck && !ck.disabled) {                        // your own answer's tick: on and off, the words stay
      const own = ck.closest(".own"), input = own.querySelector("[data-own]"), opts = own.closest(".opts");
      if (!input.value.trim()) { input.focus(); return; }
      const on = own.getAttribute("aria-pressed") !== "true";
      own.setAttribute("aria-pressed", on);
      if (on && !opts.dataset.multi) opts.querySelectorAll(".opt").forEach(b => b.setAttribute("aria-pressed", "false"));
      const pg = own.closest(".ask.paged"); if (pg) qPage(pg, +pg.dataset.page);
      return;
    }
    const opt = e.target.closest(".ask .opt");
    if (opt && !opt.disabled) {
      const box = opt.parentElement;
      if (!box.dataset.multi) {
        box.querySelectorAll(".opt").forEach(b => b.setAttribute("aria-pressed", b === opt));
        box.querySelector(".own")?.setAttribute("aria-pressed", "false");   // one choice: the option, not your words (kept in the box)
      }
      else opt.setAttribute("aria-pressed", opt.getAttribute("aria-pressed") !== "true");
      const ask = opt.closest(".ask.paged");
      if (ask) {                                     // a single pick moves on to the next question
        const n = +ask.dataset.page;
        if (!box.dataset.multi && n < ask.querySelectorAll(".qpage").length - 1) setTimeout(() => qPage(ask, n + 1), 220);
        else qPage(ask, n);
      }
      return;
    }
    const nav = e.target.closest(".ask.paged [data-back], .ask.paged [data-next], .ask.paged [data-go]");
    if (nav && !nav.disabled) {
      const ask = nav.closest(".ask"), n = +ask.dataset.page;
      qPage(ask, nav.dataset.go != null ? +nav.dataset.go : nav.hasAttribute("data-back") ? n - 1 : n + 1);
      ask.querySelector(".qpage:not([hidden]) [data-own]")?.focus({ preventScroll: true });
      return;
    }
    const a = e.target.closest(".ask [data-a]");
    if (a) answerAsk(a.closest(".ask"), a.dataset.a);
  });
  /* messages sent while the agent works: each shown as you wrote it, waiting above the box until its next step */
  function drawQueued(ev) {
    const q = $("#ag-queued"), texts = ev.texts || [];
    q.hidden = !ev.count;
    if (!ev.count) { q.innerHTML = ""; return; }
    const items = texts.length ? texts : Array(ev.count).fill("");
    const steer = `<button class="ib qd-steer" data-steer title="Steer now: stop the reply being written and go on from ${ev.count > 1 ? "these" : "this"} now (${/Mac|iP/.test(navigator.platform) ? "⌘" : "Ctrl"}+Enter)" aria-label="Steer now"><svg viewBox="0 0 20 20"><path d="M10 16V4m0 0-5 5m5-5 5 5"/></svg></button>`;   // the send arrow, small: send it now
    // compact: one line a message, each with edit and cancel; steer (all of them, now) on the first
    q.innerHTML = items.map((t, i) => `<div class="qd-r"><svg class="qd-clock" viewBox="0 0 16 16" aria-label="Waiting for the agent's next step"><title>Waiting for the agent's next step</title><circle cx="8" cy="8" r="6"/><path d="M8 4.8V8l2.2 1.4"/></svg>
        <div class="qd-m">${t ? esc(t) : "A message"}</div>
        ${t ? `<button class="ib" data-qedit="${i}" title="Edit: back into the box" aria-label="Edit"><svg viewBox="0 0 16 16"><path d="M11 2.5 13.5 5 6 12.5H3.5V10z"/></svg></button>
        <button class="ib" data-qcancel="${i}" title="Cancel: don't send it" aria-label="Cancel">${I.x}</button>` : ""}${i === 0 ? steer : `<span class="qd-pad"></span>`}</div>`).join("");
  }
  $("#ag-queued").addEventListener("click", e => {
    const q = e.target.closest("[data-qedit], [data-qcancel]");
    if (q) {
      const editing = q.dataset.qedit != null;
      q.disabled = true;
      api(`/agent/api/sessions/${encodeURIComponent(S.id)}/unqueue`, { index: +(editing ? q.dataset.qedit : q.dataset.qcancel) }).then(r => {
        if (!r.ok) { toast("Too late: the agent already has it"); return; }
        if (editing) { input.value = r.text + (input.value ? "\n" + input.value : ""); grow(); input.focus(); input.setSelectionRange(r.text.length, r.text.length); }
      }).catch(x => toast(x.message));
      return;
    }
    const b = e.target.closest("[data-steer]"); if (!b) return;
    b.disabled = true; b.classList.add("busy");
    api(`/agent/api/sessions/${encodeURIComponent(S.id)}/steer`, {}).then(r => { if (!r.ok) toast("Nothing to steer with: the agent already has it"); }).catch(x => toast(x.message));
  });
  $("#ag-log").addEventListener("input", e => {          // typing ticks your own answer; with one choice, it replaces a picked option
    if (e.target.matches(".ask [data-own]")) {
      const on = !!e.target.value.trim(), opts = e.target.closest(".opts");
      e.target.closest(".own").setAttribute("aria-pressed", on);
      if (on && !opts.dataset.multi) opts.querySelectorAll(".opt").forEach(b => b.setAttribute("aria-pressed", "false"));
    }
    const pg = e.target.closest(".ask.paged");
    if (pg && e.target.matches("[data-own]")) qPage(pg, +pg.dataset.page);
  });
  $("#ag-log").addEventListener("keydown", e => {
    if (e.key === "Enter" && !e.isComposing && e.target.matches(".ask [data-own]") && e.target.value.trim()) {
      e.preventDefault();
      const box = e.target.closest(".ask"), owns = [...box.querySelectorAll("[data-own]")];
      if (box.classList.contains("paged")) {
        const n = +box.dataset.page, last = owns.length - 1;
        if (n < last) { qPage(box, n + 1); box.querySelector(".qpage:not([hidden]) [data-own]")?.focus({ preventScroll: true }); }
        else answerAsk(box, "answer");
        return;
      }
      const next = owns.slice(owns.indexOf(e.target) + 1).find(o => !o.value.trim() &&
        !o.closest(".opts").querySelector('.opt[aria-pressed="true"]'));
      if (next) next.focus(); else answerAsk(box, "answer");   // several questions: on to the next unanswered one
      return;
    }
    if (e.key === "Enter" && e.target.matches(".ask [data-note]") && e.target.value.trim()) {
      const box = e.target.closest(".ask");
      answerAsk(box, box.querySelector('[data-a="plan-no"]') ? "plan-no" : "deny");
    }
  });

  // ---------- what fills the context ----------
  const kfmt = n => n >= 1e6 ? `${(n / 1e6).toFixed(n >= 1e7 ? 0 : 1)}M` : n >= 1000 ? `${(n / 1000).toFixed(n >= 1e5 ? 0 : 1)}K` : String(n);
  const ago = t => { const s = Date.now() / 1000 - t; return s < 60 ? "just now" : s < 3600 ? `${Math.round(s / 60)} min ago` : s < 86400 ? `${Math.round(s / 3600)} h ago` : `${Math.round(s / 86400)} d ago`; };
  function contextPanel(anchor) {
    document.querySelector(".pop")?.remove();
    const m = document.createElement("div");
    m.className = "pop ctxp"; m.setAttribute("role", "dialog"); m.setAttribute("aria-label", "Context");
    // at once: what the header already knows (the total), and lines that shimmer where the parts will go
    const used = S.meta.context_used || 0, max = ctxMax(S.meta.model);
    m.innerHTML = `<div class="cx-h"><b>Context</b><span class="dim">${esc(S.meta.model || "")}</span></div>
      <div class="cx-top"><b>${max ? Math.round(100 * used / max) : 0}% used</b><span class="dim">${num(used)} / ${max ? kfmt(max) : "?"}</span></div>
      <div class="cx-bar"><i style="width:${max ? 100 * used / max : 0}%;background:#4c8ef7"></i></div>
      <div class="cx-skel">${[72, 55, 64, 40, 58, 48].map(w => `<span style="width:${w}%"></span>`).join("")}</div><p class="dim cx-msg" hidden></p>`;
    m._anchor = anchor;
    root.append(m);
    placeCtx(m);
    setTimeout(() => document.addEventListener("click", function off(e) { if (!m.contains(e.target) && !anchor.contains(e.target)) { m.remove(); document.removeEventListener("click", off); } }), 0);
    fillContext(m);
  }
  function placeCtx(m) { const r = m._anchor.getBoundingClientRect(); m.style.top = `${r.bottom + 8}px`; m.style.right = `${Math.max(8, innerWidth - r.right)}px`; }
  // while it is open it follows the session: recounted a moment after each change (one count at a time)
  let ctxTimer = 0, ctxBusy = false, ctxAgain = false;
  function contextChanged() {
    if (!root.querySelector(".ctxp")) return;
    clearTimeout(ctxTimer);
    ctxTimer = setTimeout(() => { const m = root.querySelector(".ctxp"); if (m) fillContext(m); }, 700);
  }
  /* while a reply streams, the open popup's total and bar grow with it (about 4 characters a token), till the saved
     reply is counted properly */
  let ctxStream = 0, ctxLiveQ = 0;
  function ctxLive(text) {
    ctxStream += (text || "").length / 4;
    const m = root.querySelector(".ctxp");
    if (!m || !m._d || ctxLiveQ) return;
    ctxLiveQ = requestAnimationFrame(() => {
      ctxLiveQ = 0;
      const d = m._d, max = d.max || 0, total = Math.round(d.total + ctxStream);
      const top = m.querySelector(".cx-top");
      if (top) top.innerHTML = `<b>${max ? Math.round(100 * total / max) : 0}% used</b><span class="dim">${num(total)} / ${max ? kfmt(max) : "?"}</span>`;
      const first = m.querySelector(".cx-bar i");             // Messages, the first part of the bar
      if (first && max && d.messages) first.style.width = `${100 * (d.messages + ctxStream) / max}%`;
    });
  }
  async function fillContext(m) {
    if (ctxBusy) { ctxAgain = true; return; }
    ctxBusy = true;
    const id = S.id;
    let d;
    try { d = await api(`/agent/api/sessions/${encodeURIComponent(id)}/context`); }
    catch (x) { const e = m.querySelector(".cx-msg"); if (e) { e.hidden = false; e.textContent = x.message; m.querySelector(".cx-skel")?.remove(); } return; }
    finally { ctxBusy = false; if (ctxAgain) { ctxAgain = false; setTimeout(() => m.isConnected && fillContext(m), 0); } }
    if (!m.isConnected || id !== S.id) return;
    m._d = d; ctxStream = 0;
    const opened = new Set([...m.querySelectorAll(".cx-d[open]")].map(x => x.dataset.k)), top = m.scrollTop;
    if (m.contains(document.activeElement) && document.activeElement.tagName === "SELECT") return;   // not under an open picker
    const max = d.max || 0, at = d.compact_at === "off" ? 0 : (parseFloat(d.compact_at) || d.default_compact_at);
    const buffer = max && at ? Math.round(max * (1 - at)) : 0;
    const free = Math.max(0, max - d.total - buffer);
    const pct = n => max ? `${(100 * n / max).toFixed(1)}%` : "";
    const rows = [
      ["Messages", d.messages, "#4c8ef7"],
      ["Project instructions", d.instructions, "#e0773a"],
      ["Tools", d.tools, "#3fae8f"],
      ["System prompt", d.system, "#9a9aa2"],
      ["Skills", d.skills, "#b9b9c0"],
    ].filter(r => r[1] > 0);
    const bar = rows.map(([, n, c]) => `<i style="width:${max ? 100 * n / max : 0}%;background:${c}"></i>`).join("") +
      (buffer ? `<i style="width:${100 * buffer / max}%;background:repeating-linear-gradient(45deg,#4a4a52 0 3px,#3a3a40 3px 6px);margin-left:auto"></i>` : "");
    const line = (name, n, color, cls = "") => `<div class="cx-r ${cls}"><span class="sw" style="background:${color}"></span><span class="nm">${esc(name)}</span><span class="tk">${kfmt(n)}</span><span class="pc">${pct(n)}</span></div>`;
    const mp = d.message_parts || {};
    const mparts = [["Your messages", mp.user], ["Images", mp.images], ["Replies", mp.replies], ["Thinking", mp.thinking],
      ["Tool calls", mp.calls], ["Tool results", mp.results], ["Summary of earlier messages", mp.summary]].filter(x => x[1] > 0);
    // the default is one of the percentages, in its place ("" keeps the session on the default)
    const opts = [...new Set([0.5, 0.6, 0.7, 0.9, d.default_compact_at])].sort((a, b) => a - b)
      .map(f => [f === d.default_compact_at ? "" : String(f), `${Math.round(f * 100)}%`]).concat([["off", "Off"]]);
    m.innerHTML = `<div class="cx-h"><b>Context</b><span class="dim">${esc(d.model)}</span></div>
      <div class="cx-top"><b>${max ? Math.round(100 * d.total / max) : 0}% used</b><span class="dim">${num(d.total)} / ${max ? kfmt(max) : "?"}</span></div>
      <div class="cx-bar">${bar}</div>
      <label class="cx-at"><span>Auto-compact at</span><select class="pill sel" id="ag-cx-at">${opts.map(([v, l]) => `<option value="${v}"${String(d.compact_at || "") === v ? " selected" : ""}>${l}</option>`).join("")}</select></label>
      <p class="dim cx-help">Lower summarizes older messages sooner, which keeps replies fast; Off never does, until the model runs out of room.</p>
      ${rows.map(([n, t, c]) => {                 // a part with a breakdown opens in place: tap its row
        const items = { "Messages": mparts, "Tools": (d.tool_rows || []).map(x => [x.name, x.tokens]),
          "Skills": (d.skill_rows || []).map(x => [x.name, x.tokens]), "Project instructions": (d.instruction_rows || []).map(x => [x.name, x.tokens]) }[n] || [];
        if (!items.length) return line(n, t, c);
        const approx = n === "Skills" || n === "Project instructions";
        return `<details class="cx-d cx-rd" data-k="${esc(n)}"${opened.has(n) ? " open" : ""}><summary>${line(n, t, c)}</summary>
          ${items.map(([a, b]) => `<div class="cx-s"><span class="nm" title="${esc(a)}">${esc(a)}</span><span class="tk">${approx ? "~" : ""}${kfmt(b)}</span></div>`).join("")}</details>`;
      }).join("")}
      ${buffer ? line("Auto-compact buffer", buffer, "#4a4a52", "soft") : ""}
      ${line("Free space", free, "#26262b", "soft")}
      ${d.compacted ? `<p class="dim cx-foot">Compacted ${ago(d.compacted)}</p>` : ""}`;
    m.scrollTop = top;
    placeCtx(m);
    m.querySelector("#ag-cx-at").onchange = e => { e.target.blur(); api(`/agent/api/sessions/${encodeURIComponent(id)}/settings`, { compact_at: e.target.value || null })
      .then(() => fillContext(m)).catch(x => toast(x.message)); };
  }
  $("#ag-ctx").onclick = e => { const p = root.querySelector(".ctxp"); if (p) p.remove(); else contextPanel(e.currentTarget); };
  $("#ag-ctx").onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); e.currentTarget.click(); } };

  // ---------- the composer's pickers: a menu of our own over each <select>, which keeps the value ----------
  const PICK_INFO = {
    "ag-mode": { title: "Permissions", d: { default: "Asks before every edit and command",
      auto: "Runs freely; asks before risky steps", bypass: "Never asks; still limited by its access", plan: "Reads only, then proposes a plan" } },
    "ag-effort": { title: "Thinking", d: { "": "The model's default", auto: "It picks how hard to think, message by message", none: "Answers straight away; fastest", minimal: "Barely thinks",
      low: "A quick think first", medium: "Thinks it through", high: "Thinks hard", max: "Thinks longest; slowest" } },
    "ag-style": { title: "Style", d: { "": "Replies and code as usual", caveman: "Terse replies, no filler; code stays whole",
      ponytail: "Writes the least code that works", both: "Terse replies and the least code" } },
  };
  const nativeValue = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value");
  const lvLabel = v => { let l; try { l = levels?.levels?.find(x => x.value === v)?.label; } catch (_) {} return l || v[0].toUpperCase() + v.slice(1); };
  function picker(sel) {
    const box = sel.closest(".pick"), info = PICK_INFO[sel.id];
    const shown = document.createElement("span");
    shown.className = "pv"; box.insertBefore(shown, sel);
    box.tabIndex = 0; box.setAttribute("role", "button"); box.setAttribute("aria-haspopup", "listbox");
    box.setAttribute("aria-label", info.title);
    sel.tabIndex = -1; sel.setAttribute("aria-hidden", "true");
    const paint = () => {
      const lv = sel.id === "ag-effort" && sel.value === "auto" && S.id && S.meta?.auto_effort;   // Auto: the level it's on now
      shown.textContent = (sel.selectedOptions[0]?.text || "") + (lv ? ` · ${lvLabel(lv)}` : "");
    };
    sel._paint = paint;
    Object.defineProperty(sel, "value", { get() { return nativeValue.get.call(this); }, set(v) { nativeValue.set.call(this, v); paint(); } });
    paint();
    const choose = v => { if (v !== sel.value) { sel.value = v; sel.dispatchEvent(new Event("change", { bubbles: true })); } };
    const openMenu = () => {
      if (box.dataset.locked) return;
      if (root.querySelector(".pop.pk")) { root.querySelector(".pop.pk").remove(); return; }
      document.querySelector(".pop")?.remove();
      if (sel.id === "ag-effort") return thinkSlider(sel, box, info, choose);
      const m = document.createElement("div");
      m.className = "pop pk"; m.setAttribute("role", "listbox"); m.setAttribute("aria-label", info.title);
      m.innerHTML = `<div class="pk-h">${esc(info.title)}</div>` + [...sel.options].map((o, i) =>
        `<button role="option" data-v="${esc(o.value)}" aria-selected="${o.value === sel.value}" data-i="${i}">
          <span class="pk-t"><b>${esc(o.text)}</b><span>${esc(info.d[o.value] || "")}</span></span>
          <svg class="pk-ok" viewBox="0 0 16 16"><path d="m3.5 8.5 3 3 6-7"/></svg></button>`).join("");
      root.append(m);
      const r = box.getBoundingClientRect(), up = r.top > innerHeight / 2;
      m.style.left = `${Math.max(8, Math.min(r.left, innerWidth - m.offsetWidth - 8))}px`;
      if (up) m.style.bottom = `${innerHeight - r.top + 6}px`; else m.style.top = `${r.bottom + 6}px`;
      box.setAttribute("aria-expanded", "true");
      const items = [...m.querySelectorAll("[role=option]")];
      (items.find(b => b.getAttribute("aria-selected") === "true") || items[0]).focus();
      const close = refocus => { m.remove(); box.setAttribute("aria-expanded", "false"); document.removeEventListener("click", off, true); if (refocus) box.focus(); };
      const off = e => { if (!m.contains(e.target) && !box.contains(e.target)) close(); };
      setTimeout(() => document.addEventListener("click", off, true), 0);
      m.onclick = e => { const b = e.target.closest("[role=option]"); if (b) { choose(b.dataset.v); close(true); } };
      m.onkeydown = e => {
        const i = items.indexOf(document.activeElement);
        if (e.key === "ArrowDown") { e.preventDefault(); items[(i + 1) % items.length].focus(); }
        else if (e.key === "ArrowUp") { e.preventDefault(); items[(i - 1 + items.length) % items.length].focus(); }
        else if (e.key === "Home") { e.preventDefault(); items[0].focus(); }
        else if (e.key === "End") { e.preventDefault(); items[items.length - 1].focus(); }
        else if (e.key === "Escape" || e.key === "Tab") { e.preventDefault(); close(true); }
      };
    };
    box.addEventListener("click", e => { if (!e.target.closest(".pop")) openMenu(); });
    box.addEventListener("keydown", e => {
      if (e.target !== box) return;
      if (e.key === "Enter" || e.key === " " || e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); openMenu(); }
    });
  }
  /* Thinking as a slider: a stop for each level the model has, off to max, the track warming as it rises; the level's
     line under it; and Default, the model's own choice, as a chip (its level marked on the track) */
  function thinkSlider(sel, box, info, choose) {
    const lv = [...sel.options].filter(o => o.value && o.value !== "auto"), m = document.createElement("div");
    const autoAt = () => lv.findIndex(o => o.text.toLowerCase() === (levels?.auto || "").toLowerCase());
    m.className = "pop pk tks"; m.setAttribute("role", "dialog"); m.setAttribute("aria-label", info.title);
    m.innerHTML = `<div class="tks-h"><span class="pk-h">${esc(info.title)}</span>
        <span class="tks-modes"><button type="button" class="tks-def tks-ai" aria-pressed="false" title="${esc(info.d.auto)}">Auto</button>
        <button type="button" class="tks-def" aria-pressed="false">Default</button></span></div>
      <div class="tks-v"><span></span></div>
      <div class="tks-track" role="slider" tabindex="0" aria-label="${esc(info.title)}" aria-valuemin="0" aria-valuemax="${lv.length - 1}">
        <div class="tks-rail"></div><div class="tks-fill"></div>
        ${lv.map((o, i) => `<span class="tks-tick" style="--x:${i / Math.max(1, lv.length - 1)}" data-i="${i}"></span>`).join("")}
        <span class="tks-auto" hidden></span><span class="tks-thumb"></span></div>
      <div class="tks-labels">${lv.map((o, i) => `<button type="button" data-i="${i}" style="--x:${i / Math.max(1, lv.length - 1)}">${esc(o.text)}</button>`).join("")}</div>`;
    root.append(m);
    const tr = m.querySelector(".tks-track"), def = m.querySelector(".tks-def:not(.tks-ai)"), autoB = m.querySelector(".tks-ai");
    let at = lv.findIndex(o => o.value === sel.value), isDef = at < 0, isAuto = sel.value === "auto";
    const autoNow = () => isAuto && S.id ? lv.findIndex(o => o.value === S.meta?.auto_effort) : -1;   // the level Auto picked for this message
    const draw = () => {
      const i = autoNow() >= 0 ? autoNow() : isDef ? Math.max(0, autoAt()) : at, x = i / Math.max(1, lv.length - 1);
      m.style.setProperty("--v", x); m.classList.toggle("is-def", isDef); m.classList.toggle("is-auto", isAuto);   // Auto: the slider only shows its pick
      tr.setAttribute("aria-disabled", String(isAuto)); tr.tabIndex = isAuto ? -1 : 0;
      m.querySelectorAll(".tks-labels button").forEach(b => { b.disabled = isAuto; });
      def.setAttribute("aria-pressed", String(isDef && !isAuto)); autoB.setAttribute("aria-pressed", String(isAuto));
      m.querySelector(".tks-v span").textContent = isAuto ? (autoNow() >= 0 ? `It chose ${lv[i].text.toLowerCase()} for this message` : info.d.auto) : info.d[lv[i].value] || "";   // the level the handle is on, Default's too
      m.querySelectorAll(".tks-labels button").forEach((b, k) => b.classList.toggle("on", !isDef && k === i));
      m.querySelectorAll(".tks-tick").forEach((t, k) => t.classList.toggle("past", k <= i));
      const a = m.querySelector(".tks-auto"), ai = autoAt(); a.hidden = ai < 0; a.style.setProperty("--x", ai / Math.max(1, lv.length - 1));
      tr.setAttribute("aria-valuenow", i); tr.setAttribute("aria-valuetext", isDef ? `Default (${levels?.auto || ""})` : lv[i].text);
    };
    const set = (i, apply = true) => { i = Math.max(0, Math.min(lv.length - 1, i)); if (!isDef && i === at) return; isDef = isAuto = false; at = i; draw(); if (apply) choose(lv[i].value); };
    const fromX = cx => { const r = tr.getBoundingClientRect(); return Math.round((cx - r.left) / r.width * (lv.length - 1)); };
    tr.onpointerdown = e => {
      if (isAuto) return;
      e.preventDefault(); tr.focus(); tr.setPointerCapture(e.pointerId); m.classList.add("drag"); set(fromX(e.clientX), false);
      tr.onpointermove = ev => set(fromX(ev.clientX), false);
      tr.onpointerup = tr.onpointercancel = () => { tr.onpointermove = tr.onpointerup = tr.onpointercancel = null; m.classList.remove("drag"); if (!isDef) choose(lv[at].value); };
    };
    tr.onkeydown = e => {
      if (isAuto) return;
      const i = isDef ? Math.max(0, autoAt()) : at;
      const k = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1 }[e.key];
      if (k) { e.preventDefault(); if (isDef) { isDef = false; at = -1; } set(i + k); }
      else if (e.key === "Home") { e.preventDefault(); set(0); } else if (e.key === "End") { e.preventDefault(); set(lv.length - 1); }
      else if (e.key === "Escape" || e.key === "Enter") { e.preventDefault(); close(true); }
    };
    m.querySelectorAll(".tks-labels button").forEach(b => b.onclick = () => set(+b.dataset.i));
    def.onclick = () => { if (isDef && !isAuto) return; isDef = true; isAuto = false; at = -1; draw(); choose(""); };
    autoB.onclick = () => {
      if (isAuto) { isAuto = false; isDef = true; at = -1; draw(); return choose(""); }   // Auto again: off, back to the model's default
      isDef = isAuto = true; at = -1; draw(); choose("auto");
    };
    const r = box.getBoundingClientRect(), up = r.top > innerHeight / 2;
    m.style.left = `${Math.max(8, Math.min(r.left, innerWidth - m.offsetWidth - 8))}px`;
    if (up) m.style.bottom = `${innerHeight - r.top + 6}px`; else m.style.top = `${r.bottom + 6}px`;
    box.setAttribute("aria-expanded", "true");
    const close = refocus => { m.remove(); box.setAttribute("aria-expanded", "false"); document.removeEventListener("click", off, true); if (refocus) box.focus(); };
    const off = e => { if (!m.contains(e.target) && !box.contains(e.target)) close(); };
    setTimeout(() => document.addEventListener("click", off, true), 0);
    draw(); requestAnimationFrame(() => m.classList.add("ready")); (isAuto ? autoB : tr).focus();
  }
  picker($("#ag-mode")); picker($("#ag-effort")); picker($("#ag-style"));

  /* Where the session works, beside the other two: in a session its folder (or the sandbox), with a menu to copy
     the path or start again there or elsewhere; on the start page the same choice as the cards above. */
  /* What the chat can reach (harness/access.py): one ladder, Sandbox < Read < Folders < Everything, and for Folders the
     folders it may write in. Older chats and the start page's older choice ({sandbox} or {cwd}) read onto it. */
  const ACCESS = {
    sandbox: { label: "Sandbox", icon: () => I.box, sub: "Sees and writes only its own scratch folder" },
    read: { label: "Read", icon: () => I.eye, sub: "Reads your files; writes only its scratch folder" },
    folders: { label: "Folders", icon: () => I.folder, sub: "Reads your files; writes in the folders you pick" },
    everything: { label: "Everything", icon: () => I.unlock, sub: "Reads and writes anything you can" },
  };
  function accessOf(m) {
    m = m || {};
    if (ACCESS[m.access]) return { access: m.access, folders: m.folders || [] };
    if (m.sandbox || !(m.root || m.cwd)) return { access: "sandbox", folders: [] };
    return { access: "folders", folders: [m.root || m.cwd] };
  }
  function placeOf() { return accessOf(S.id ? S.meta : where); }
  function drawPlace() {
    const p = placeOf(), b = $("#ag-place"), f = p.folders;
    b.querySelector(".pi").innerHTML = ACCESS[p.access].icon();
    // the step first, as on the other steps; for Folders, which folder after it (and how many more)
    b.querySelector(".pv").innerHTML = p.access === "folders" ? `Folders<span class="pf"> · ${esc(base(f[0] || "") || "/")}${f.length > 1 ? ` +${f.length - 1}` : ""}</span>` : ACCESS[p.access].label;
    b.title = p.access === "folders" ? `Access: Folders. Writes in ${f.map(tilde).join(", ")}` : `Access: ${ACCESS[p.access].label}. ${ACCESS[p.access].sub}`;
    // a subagent's access is its chat's: shown, not changed there
    const fixed = !!S.meta?.parent;
    b.classList.toggle("fixed", fixed); b.setAttribute("aria-disabled", String(fixed)); b.tabIndex = fixed ? -1 : 0;
  }
  // a change: on the start page it's kept for the next chat; in a chat it counts from the agent's next step
  async function setAccess(access, folders) {
    const p = placeOf();
    folders = folders || p.folders;
    if (!S.id) { setWhere({ access, folders }); return; }
    try {
      const r = await api(`/agent/api/sessions/${S.id}/settings`, { access, folders });
      setMeta(r.meta || { ...S.meta, access, folders, sandbox: access === "sandbox" });
    } catch (x) { toast(x.message); }
  }
  const pickFolder = (from, done) => newDialog(from || info.home, w => done(w.cwd));
  /* ---- background processes: every session's commands still running (servers, watchers), so one left in an old session
     isn't forgotten; each can be stopped from here ---- */
  let procs = [];
  const procAgo = t => { const s = Math.max(0, Date.now() / 1000 - t); return s < 60 ? "just now" : s < 3600 ? `${Math.round(s / 60)} min` : s < 86400 ? `${Math.round(s / 3600)} h` : `${Math.round(s / 86400)} d`; };
  let agentsNow = [];                 // subagents at work, foreground ones too: their cards show what they're doing
  async function loadProcs() {
    try { const all = (await api("/agent/api/procs")).procs || []; agentsNow = all.filter(p => p.kind === "agent"); procs = all.filter(p => !p.foreground); } catch { return; }
    drawProcs();
  }
  // a session with a service of its own still running (a server, a watcher; its agents' too): a green dot on its row
  function markRunning() {
    const on = $("#ag-sessions")._run || new Set();
    document.querySelectorAll("#ag-sessions .si[data-sid]").forEach(b => {
      const has = on.has(b.dataset.sid), d = b.querySelector(".run-dot");
      if (has && !d) b.querySelector(".t")?.insertAdjacentHTML("afterbegin", `<span class="bg-dot run-dot" title="A service is running"></span>`);
      else if (!has && d) d.remove();
    });
  }
  function drawProcs() {
    $("#ag-sessions")._run = new Set(procs.filter(p => p.kind !== "agent").map(p => p.root)); markRunning();
    $("#ag-bg").hidden = !procs.length;
    $("#ag-bg-n").textContent = procs.length || "";
    const here = procs.filter(p => p.root === S.id);
    $("#ag-bg-here").hidden = !here.length;
    $("#ag-bg-here b").textContent = here.length;
    const pop = root.querySelector(".pop.bgp");
    if (pop && pop._key !== procKey()) fillProcs(pop);        // only on a change: a redraw under a finger loses the tap
    markAgents();
  }
  // an agent working in the background: its card's name keeps shimmering till it's done (one in the foreground already
  // does, as a step under way)
  function markAgents() {
    const live = new Set(agentsNow.map(p => p.session));
    const steps = new Map(agentsNow.map(p => [p.session, p.step]));
    document.querySelectorAll('#ag-log .tool[data-name="Agent"][data-session]').forEach(c => {
      const on = live.has(c.dataset.session), ts = c.querySelector(":scope > .th .ts");
      c.classList.toggle("ag-live", on);
      const th = c.querySelector(":scope > .th"), lg = th?.querySelector(":scope > .live-logo");   // the loader in its icon's place
      if (on && th && !lg) th.insertAdjacentHTML("afterbegin", `<span class="live-logo">${LOGO_SPIN}</span>`);
      else if (!on && lg) lg.remove();
      if (!ts) return;
      if (ts._title == null) ts._title = ts.textContent;           // its task, put back once it's done
      const st = on && steps.get(c.dataset.session);
      ts.textContent = st ? (st.name ? `${TOOL_LABEL[st.name] || st.name} ${summary(st.name, st.input || {})}`.trim() : st.text) : ts._title;
      ts.title = st ? ts._title : "";
    });
  }
  const procKey = () => procs.map(p => p.session + p.id).join();
  function fillProcs(m) {
    m._key = procKey();
    const list = m._only ? procs.filter(p => p.root === S.id) : procs;
    m.innerHTML = `<div class="pk-h bgp-h"><span>${m._only ? "Running in this session" : "Running in the background"}</span>${list.length > 1 ? `<button class="btn ghost bgp-all">Stop all</button>` : ""}</div>`
      + (list.length ? list.map((p, i) => `<div class="bgp-row">
          <div class="bgp-t">${p.kind === "agent" ? `<b class="bgp-ag">Subagent</b> ${esc(p.command)}` : `<code title="${esc(p.command)}">${esc(p.command)}</code>`}
            <span>${m._only ? "" : `<a href="/agent/${esc(p.root)}" data-go="${esc(p.root)}">${esc(p.title)}</a> · `}${p.kind === "agent" ? "working" : esc(p.id)} · started ${esc(procAgo(p.started))}${p.sandbox ? " · sandbox" : ""}</span></div>
          <button class="btn ghost bgp-stop" data-k="${i}">Stop</button></div>`).join("")
      : `<div class="bgp-none">Nothing running.</div>`);
    m.querySelectorAll("[data-go]").forEach(a => a.onclick = e => { e.preventDefault(); m._close(); open(a.dataset.go, true); });
    // a task's row, anywhere but its Stop button, goes to the chat that started it
    m.querySelectorAll(".bgp-row").forEach((r, i) => r.onclick = e => {
      if (e.target.closest("button, a")) return;
      const p = list[i]; m._close();
      if (p?.kind === "agent") open(p.session, true);            // a subagent: its own chat, to watch it work
      else if (p && p.root !== S.id) open(p.root, true);
    });
    const all = m.querySelector(".bgp-all");
    if (all) all.onclick = async () => {
      if (!confirm(`Stop all ${list.length} background tasks${m._only ? " in this session" : ", in every session"}?`)) return;
      all.disabled = true; all.classList.add("stopping"); all.setAttribute("aria-label", "Stopping");
      let n = 0;
      for (const p of list) {
        try { procs = ((await api("/agent/api/procs/kill", { session: p.session, id: p.id, kind: p.kind })).procs || []).filter(x => !x.foreground); n++; } catch (x) { toast(x.message); }
      }
      drawProcs();
    };
    m.querySelectorAll("[data-k]").forEach(b => b.onclick = async () => {
      const p = list[+b.dataset.k];
      b.disabled = true; b.classList.add("stopping"); b.setAttribute("aria-label", "Stopping");
      try { procs = ((await api("/agent/api/procs/kill", { session: p.session, id: p.id, kind: p.kind })).procs || []).filter(x => !x.foreground); }
      catch (x) { toast(x.message); }
      drawProcs();
    });
  }
  /* ---------- the page's own warnings and errors (kept by fork-early.js from the first moment): a ⚠ in the header with
     their count, red once there is an error, opening the list; Clear empties it ---------- */
  function drawCons() {
    const C = window.BTConsole, b = $("#ag-cons"); if (!C || !b) return;
    const n = C.list.reduce((k, x) => k + x.n, 0), err = C.list.some(x => x.level === "error");
    b.hidden = !n; b.classList.toggle("err", err); $("#ag-cons-n").textContent = n > 99 ? "99+" : n || "";
    b.title = `${n} warning${n === 1 ? "" : "s"} and errors on this page`;
    const m = root.querySelector(".pop.consp"); if (m) fillCons(m);
  }
  function fillCons(m) {
    const C = window.BTConsole, list = [...C.list].reverse();
    m.innerHTML = `<div class="cx-h"><b>Page warnings and errors</b><span class="dim">${list.length ? "newest first" : ""}</span></div>
      <div class="cons-list">${list.map(x => `<div class="cons-row ${x.level}"><span class="cons-l">${x.level === "error" ? "Error" : "Warning"}${x.n > 1 ? ` ×${x.n}` : ""}</span>
        <span class="cons-t">${new Date(x.t).toLocaleTimeString([], { hour: "numeric", minute: "2-digit", second: "2-digit" })}${x.where ? ` · ${esc(x.where)}` : ""}</span>
        <pre class="cons-m">${esc(x.msg)}</pre></div>`).join("") || `<p class="dim cx-msg">Nothing logged.</p>`}</div>
      <div class="cons-f"><button type="button" class="btn ghost" data-cons="copy">Copy all</button><button type="button" class="btn ghost" data-cons="clear">Clear</button></div>`;
  }
  function consPanel(anchor) {
    const was = root.querySelector(".pop.consp"); if (was) { was._close(); return; }
    document.querySelector(".pop")?.remove();
    const m = document.createElement("div");
    m.className = "pop consp"; m.setAttribute("role", "dialog"); m.setAttribute("aria-label", "Page warnings and errors"); m._anchor = anchor;
    fillCons(m); root.append(m); placeCtx(m);
    m.onclick = e => {
      const a = e.target.closest("[data-cons]")?.dataset.cons; if (!a) return;
      if (a === "clear") { BTConsole.clear(); m._close(); }
      else navigator.clipboard?.writeText(BTConsole.list.map(x => `[${x.level}${x.n > 1 ? ` x${x.n}` : ""}] ${new Date(x.t).toISOString()} ${x.where} ${x.msg}`).join("\n"));
    };
    const off = e => { if (!m.contains(e.target) && !anchor.contains(e.target)) m._close(); };
    m._close = () => { m.remove(); document.removeEventListener("click", off, true); };
    setTimeout(() => document.addEventListener("click", off, true), 0);
  }
  $("#ag-cons").onclick = e => consPanel(e.currentTarget);
  let consQ = 0;                                   // once per burst, and in a background tab too (no animation frames there)
  if (window.BTConsole) { BTConsole.on(() => { clearTimeout(consQ); consQ = setTimeout(drawCons, 50); }); drawCons(); }

  function procsPanel(anchor, only) {
    const was = root.querySelector(".pop.bgp");
    if (was) { was._close(); if (was._anchor === anchor) return; }
    const m = document.createElement("div");
    m.className = "pop pk bgp"; m.setAttribute("role", "dialog"); m._anchor = anchor; m._only = only;
    fillProcs(m); root.append(m);
    const r = anchor.getBoundingClientRect();
    m.style.left = `${Math.max(8, Math.min(r.left, innerWidth - m.offsetWidth - 8))}px`;
    if (r.top > innerHeight / 2) m.style.bottom = `${innerHeight - r.top + 6}px`; else m.style.top = `${r.bottom + 6}px`;
    const off = e => { if (!m.contains(e.target) && !anchor.contains(e.target)) m._close(); };
    m._close = () => { m.remove(); document.removeEventListener("click", off, true); };
    setTimeout(() => document.addEventListener("click", off, true), 0);
    loadProcs();
  }
  $("#ag-bg").onclick = e => procsPanel(e.currentTarget, false);
  $("#ag-bg-here").onclick = e => procsPanel(e.currentTarget, true);

  function popMenu(anchor, title, items) {
    if (root.querySelector(".pop.pk")) { const same = root.querySelector(".pop.pk")._anchor === anchor; root.querySelector(".pop.pk").remove(); if (same) return; }
    document.querySelector(".pop")?.remove();
    const m = document.createElement("div");
    m.className = "pop pk"; m.setAttribute("role", "menu"); m._anchor = anchor;
    const row = (it, i) => `<button role="menuitem" data-i="${i}" aria-selected="${!!it.on}"><span class="pk-ic">${it.icon || ""}</span><span class="pk-t"><b>${esc(it.label)}</b>${it.sub ? `<span>${esc(it.sub)}</span>` : ""}</span>
        <svg class="pk-ok" viewBox="0 0 16 16"><path d="m3.5 8.5 3 3 6-7"/></svg></button>`;
    m.innerHTML = `<div class="pk-h">${esc(title)}</div>` + items.map((it, i) => it.sep ? `<div class="pk-sep"></div>` :
      it.head ? `<div class="pk-h pk-h2">${esc(it.head)}</div>` :
      it.x ? `<div class="pk-row">${row(it, i)}<button role="menuitem" class="pk-x" data-x="${i}" aria-label="${esc(it.x)}" title="${esc(it.x)}">${I.x}</button></div>` : row(it, i)).join("");
    root.append(m);
    const r = anchor.getBoundingClientRect();
    m.style.left = `${Math.max(8, Math.min(r.left, innerWidth - m.offsetWidth - 8))}px`;
    if (r.top > innerHeight / 2) m.style.bottom = `${innerHeight - r.top + 6}px`; else m.style.top = `${r.bottom + 6}px`;
    anchor.setAttribute("aria-expanded", "true");
    const btns = [...m.querySelectorAll("[role=menuitem]")];
    btns[0]?.focus();
    const close = refocus => { m.remove(); anchor.setAttribute("aria-expanded", "false"); document.removeEventListener("click", off, true); if (refocus) anchor.focus(); };
    const off = e => { if (!m.contains(e.target) && !anchor.contains(e.target)) close(); };
    setTimeout(() => document.addEventListener("click", off, true), 0);
    m.onclick = e => {
      const x = e.target.closest("[data-x]");
      if (x) { close(true); items[+x.dataset.x].remove(); return; }
      const b = e.target.closest("[data-i]"); if (b) { close(true); items[+b.dataset.i].run(); }
    };
    m.onkeydown = e => {
      const i = btns.indexOf(document.activeElement);
      if (e.key === "ArrowDown") { e.preventDefault(); btns[(i + 1) % btns.length].focus(); }
      else if (e.key === "ArrowUp") { e.preventDefault(); btns[(i - 1 + btns.length) % btns.length].focus(); }
      else if (e.key === "Escape" || e.key === "Tab") { e.preventDefault(); close(true); }
    };
  }
  $("#ag-place").onclick = e => {
    const p = placeOf(), b = e.currentTarget;
    if (S.meta?.parent) return;                  // a subagent: its chat's access
    const step = k => ({ icon: ACCESS[k].icon(), label: ACCESS[k].label, sub: ACCESS[k].sub, on: p.access === k,
      run: () => k === "folders" && !p.folders.length ? pickFolder(info.home, d => setAccess("folders", [d])) : setAccess(k) });
    const add = d => setAccess(p.access === "folders" || p.access === "everything" ? p.access : "folders", [...p.folders.filter(f => f !== d), d]);
    const folders = p.access === "folders" ? [
      { head: "Folders it writes in" },
      ...p.folders.map((f, i) => ({ icon: I.folder, label: (base(f) || "/") + (i ? "" : " · works here"), sub: tilde(f), run: () => {},
        // the last one too: with no folder left the chat drops to Read (it still reads; it writes only its scratch folder)
        x: `Remove ${base(f)}`, remove: () => { const rest = p.folders.filter(g => g !== f); setAccess(rest.length ? "folders" : "read", rest); } })),
      { icon: I.plus, label: "Add a folder…", run: () => pickFolder(p.folders[0], add) },
    ] : [];
    popMenu(b, "What it can reach", [...["sandbox", "read", "folders", "everything"].map(step), ...(folders.length ? [{ sep: true }, ...folders] : [])]);
  };

  /* The thinking levels the loaded model really has (the agent renders each tier and merges the ones that make the
     same prompt), so a level that only aliases another, or one the model lacks, is never offered. */
  let levels = null;
  function showEffort(v) {
    const sel = $("#ag-effort");
    v = v || "";
    if (levels && v && v !== "auto") v = levels.alias[v] || (levels.levels.some(l => l.value === v) ? v : "");
    if (![...sel.options].some(o => o.value === v)) v = "";
    sel.value = v; $("#ag-effort-pick").dataset.v = v;
  }
  async function loadLevels() {
    try {
      const r = await api("/agent/api/thinking");
      if (!r.levels || !r.levels.length) return;
      levels = r;
      const sel = $("#ag-effort");
      sel.innerHTML = `<option value="">${esc(r.auto || "Default")}</option><option value="auto">Auto</option>` +   // Default shows as the level it is
        r.levels.map(l => `<option value="${esc(l.value)}">${esc(l.label)}</option>`).join("");
      showEffort(S.id ? S.meta.effort : localStorage.getItem("agent.effort"));
      $("#ag-effort-pick").hidden = r.levels.length < 2 && r.auto === "Off";       // a model that cannot think
    } catch (_) {}
  }
  $("#ag-effort-pick").addEventListener("pointerdown", loadLevels);   // the model may have changed meanwhile
  loadLevels();

  // ---------- menus and dialogs ----------
  function menu(anchor, items) {
    const open_ = document.querySelector(".pop");
    open_?.remove();
    if (open_ && open_._anchor === anchor) return;             // a second click on its button closes it
    const m = document.createElement("div");
    m.className = "pop menu-list"; m._anchor = anchor;
    m.innerHTML = items.map(([label, , cls, ico], i) => `<button data-i="${i}" class="${cls || ""}">${ico ? `<svg class="mi" viewBox="0 0 16 16" aria-hidden="true"><path d="${ico}"/></svg>` : ""}${esc(label)}</button>`).join("");
    root.append(m);
    const r = anchor.getBoundingClientRect();
    m.style.top = `${r.bottom + 6}px`; m.style.right = `${Math.max(8, innerWidth - r.right)}px`;
    m.onclick = e => { const b = e.target.closest("[data-i]"); if (b) { m.remove(); items[+b.dataset.i][1](); } };
    setTimeout(() => document.addEventListener("click", function off(e) { if (!m.contains(e.target)) { m.remove(); document.removeEventListener("click", off); } }), 0);
  }
  $("#ag-more").onclick = e => menu(e.currentTarget, [
    ["New title", async () => {
      const t = $("#ag-title"), was = t.value; t.value = "Naming…";
      try { const r = await api(`/agent/api/sessions/${S.id}/retitle`, {}); if (!r.ok) { t.value = was; toast("Couldn't make a title"); } else t.value = r.title; }
      catch (x) { t.value = was; toast(x.message); }
    }, "", "M3 12.5h3l7-7-3-3-7 7zM9 4.5l3 3M2 14.5h12"],
    ["Copy as Markdown", () => command("/export"), "", "M5.5 5.5V3.2c0-.4.3-.7.7-.7h6.6c.4 0 .7.3.7.7v6.6c0 .4-.3.7-.7.7h-2.3M3.2 5.5h6.6c.4 0 .7.3.7.7v6.6c0 .4-.3.7-.7.7H3.2c-.4 0-.7-.3-.7-.7V6.2c0-.4.3-.7.7-.7z"],
    ["New session in this folder", () => command("/clear"), "", "M2 4.2c0-.6.5-1 1-1h3.2l1.4 1.6H13c.6 0 1 .4 1 1v6.8c0 .6-.4 1-1 1H3c-.5 0-1-.4-1-1zM8 7.4v4M6 9.4h4"],
    ["Archive", () => api(`/agent/api/sessions/${S.id}/settings`, { archived: true }).then(() => open(null, true)), "", "M2 3h12v3H2zM3 6v7h10V6M6.5 8.8h3"],
    ["Delete", () => { if (confirm("Delete this session and its log? This cannot be undone.")) api(`/agent/api/sessions/${S.id}/delete`, {}).then(() => { sessions = sessions.filter(s => s.id !== S.id); open(null, true); }).catch(x => toast(x.message)); }, "danger", "M2.5 4h11M6 4V2.5h4V4M4 4l.7 9.5h6.6L12 4M6.8 6.5v4.5M9.2 6.5v4.5"],
  ]);
  // ---------- settings: memory and permission rules ----------
  let setTab = "memory", memEdit = null;           // memEdit: "project :: name" of the open note, or "new"
  // ---------- daydream: what the agent made in its free time (harness/daydream.py) ----------
  /* A row atop the chat list while it daydreams (with Stop) or when it has made something you haven't seen; the shelf on
     the start page; and a piece opened in its own viewer: the thing itself (a page played in place, a sound, a picture),
     its note, the chat it came from, and what you think of it. */
  const DD = { pieces: [], now: {}, settings: {} };
  async function loadDream() {
    try { Object.assign(DD, await api("/agent/api/daydream")); } catch (_) { return; }
    drawDream();
  }
  const made = p => /^(data|blob):/.test(p || "");    // demo mode's pieces (web/demo.js): drawn and made in the page
  const ddFile = (id, p) => made(p) ? p : `/agent/api/sessions/${encodeURIComponent(id)}/file?path=${encodeURIComponent(p)}`;
  const ddView = (id, p) => made(p) ? p : `/agent/api/sessions/${encodeURIComponent(id)}/view${p.split("/").map(encodeURIComponent).join("/")}`;
  const ddKind = p => /^data:image\//.test(p) ? "picture" : /^blob:/.test(p) ? "page" : /\.(html?|svg)$/i.test(p) ? "page" : /\.(wav|mp3|ogg|flac|m4a|opus)$/i.test(p) ? "sound" : /\.(png|jpe?g|gif|webp)$/i.test(p) ? "picture" : "file";
  const ddAgo = t => { const m = Math.round((Date.now() / 1000 - t) / 60); return m < 60 ? `${m || 1} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} d ago`; };
  const ddHeading = p => {                        // the shelf's heading, from when its newest piece was made
    if (!p) return "While you were away, I made…";
    const at = new Date(p.at * 1000), now = new Date(), h = at.getHours(), m = (now - at) / 60000;
    const day = x => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
    const days = Math.round((day(now) - day(at)) / 864e5);
    if ((h < 6 || h >= 23) && m < 14 * 60 && now.getHours() >= 6 && now.getHours() < 12) return "While you slept, I made…";
    if (m < 90) return "While you were away, I made…";
    if (days === 0) return h < 12 ? "This morning, I made…" : h < 17 ? "This afternoon, I made…" : "This evening, I made…";
    if (days === 1) return h >= 18 ? "Last night, I made…" : "Yesterday, I made…";
    if (days < 7) return `On ${at.toLocaleDateString(undefined, { weekday: "long" })}, I made…`;
    return "A while back, I made…";
  };
  function drawDream() {
    const row = $("#ag-dream"), fresh = DD.pieces.filter(p => !p.seen);
    const live = !!DD.now?.running, nav = $("#ag-dreams");   // running: the Daydreams row itself says so, with its Stop
    nav.classList.toggle("live", live);
    nav.title = live ? "It's making something while you're away. Click to peek in" : "What it made while you were away";
    nav.querySelector(".dd-name").textContent = live ? "Daydreaming" : "Daydreams";
    // something new: the row names it under its label (the count stays on the badge), no separate box
    nav.querySelector(".dd-doing").textContent = "";   // a plain row like the rest: running shows its dot, something new its count
    nav.classList.toggle("fresh", !live && !!fresh.length);
    if (!live && fresh.length) nav.title = fresh.length === 1 ? "It made you something: open it" : "It made you some things: see them";
    row.hidden = true;
    const sh = $("#ag-shelf");
    sh.hidden = !DD.pieces.length;
    const more = DD.pieces.length > 3;                 // three: the ones not opened yet first, then the newest; the rest in the gallery
    const first = [...DD.pieces.filter(p => !p.seen), ...DD.pieces.filter(p => p.seen)].slice(0, 3);
    sh.innerHTML = DD.pieces.length ? `<h2>${esc(ddHeading(DD.pieces[0]))}${more ? `<button class="dd-all" data-dd-all>See all</button>` : ""}</h2><div class="dd-cards">${first.map(p => ddCard(p)).join("")}</div>` : "";
    const n = $("#ag-dreams-n"); n.hidden = !fresh.length;
    n.textContent = fresh.length || ""; n.classList.remove("on");
  }
  /* the Daydreams button: everything it ever made (the put away and faded too), newest first, with what it is doing */
  async function dreamsDialog() {
    try { Object.assign(DD, await api("/agent/api/daydream?all=1")); } catch (x) { return toast(x.message); }
    drawDream();
    const run = DD.now?.running;
    const all = DD.all || [];
    dialog(`<div class="set-head"><h3>Daydreams</h3><span class="dd-head-acts">
        ${run ? `<button class="btn sm" data-dd-stop>Stop</button>` : `<button class="btn sm" data-dd-now>Dream now</button>`}
        <button class="btn sm" data-dd-set>Settings</button></span><button class="ib" data-close aria-label="Close"><svg viewBox="0 0 16 16"><path d="m4 4 8 8M12 4l-8 8"/></svg></button></div>
      <div id="ag-dd-status">${ddStatusHtml(DD)}</div>
      ${all.length ? `<div class="dd-cards dd-gallery">${all.map(p => ddCard(p, !p.shelf)).join("")}</div>`
        : `<p class="dim dd-empty">Nothing yet. Turn it on in Settings, or press Dream now, and it'll make you something from your recent chats.</p>`}`);
    const gal = $("#ag-dlg .dd-gallery");             // two rows in view, the rest scroll: on a short screen the pictures
    const fit = () => {                                 // get shorter, so both rows still fit
      if (!gal?.isConnected) return removeEventListener("resize", fit);
      const at = gal.scrollTop;                          // a picture loading as you scroll refits: where you were is kept
      gal.style.maxHeight = ""; gal.classList.remove("tight"); gal.style.removeProperty("--dd-pic-h");
      const c = [...gal.children]; if (!c.length) return;
      const cols = c.filter(x => x.offsetTop === c[0].offsetTop).length, rows = Math.min(2, Math.ceil(c.length / cols));
      const dlg = $("#ag-dlg"), ds = getComputedStyle(dlg), gap = parseFloat(getComputedStyle(gal).rowGap) || 0;
      gal.style.maxHeight = "0px"; const others = dlg.scrollHeight; gal.style.maxHeight = "";   // all but the cards
      const room = parseFloat(ds.maxHeight) - others - 4;
      const pic = c[0].querySelector(".dd-pic"), rest = c[0].offsetHeight - pic.offsetHeight;
      const h = Math.floor((room - gap * (rows - 1)) / rows - rest);
      if (h < pic.offsetHeight) { gal.classList.add("tight"); gal.style.setProperty("--dd-pic-h", Math.max(36, h) + "px"); }
      if (c.length > cols * 2)                           // from the gallery's top, however far it's scrolled
        gal.style.maxHeight = Math.ceil(c[cols * 2 - 1].getBoundingClientRect().bottom - gal.getBoundingClientRect().top + gal.scrollTop + 4) + "px";
      gal.scrollTop = at;
    };
    if (gal) { requestAnimationFrame(fit); gal.querySelectorAll("img").forEach(i => i.complete || i.addEventListener("load", fit, { once: true })); addEventListener("resize", fit); }
    $("#ag-dlg").classList.add("wide", "dd-dlg");
    $("#ag-dlg").addEventListener("close", () => $("#ag-dlg").classList.remove("wide", "dd-dlg"), { once: true });
    $("#ag-dlg-body").onclick = async e => {
      const c = e.target.closest("[data-dd]"); if (c) return dreamPiece(c.dataset.dd, true);
      const b = e.target.closest("button"); if (!b) return;
      try {
        if (b.dataset.ddSet !== undefined) return settingsDialog("dream");
        if (b.dataset.ddNow !== undefined) { Object.assign(DD, await api("/agent/api/daydream", { act: "now" })); return dreamsDialog(); }
        if (b.dataset.ddStop !== undefined) { Object.assign(DD, await api("/agent/api/daydream", { act: "stop" })); return dreamsDialog(); }
      } catch (x) { toast(x.message); }
    };
  }
  const ddCard = (p, away) => `<button class="dd-card${p.seen ? "" : " fresh"}${away ? " away" : ""}" data-dd="${esc(p.id)}">
        <span class="dd-pic">${p.preview ? `<img src="${esc(ddFile(p.id, p.preview))}" alt="" loading="lazy">` : `<span class="dd-ph">${ddKind(p.main)}</span>`}</span>
        <b title="${esc(p.title)}">${esc(p.title)}</b><span class="dim">${esc(ddAgo(p.at))}</span></button>`;
  function dreamPiece(id, fromAll) {
    const p = DD.pieces.find(x => x.id === id) || (DD.all || []).find(x => x.id === id); if (!p) return;
    const k = ddKind(p.main);
    const stage = k === "page" && p.preview ? (p.main && !key() ? `<a class="dd-shot-link" href="${esc(ddView(p.id, p.main))}" target="_blank" rel="noopener noreferrer" title="Open it in a new tab">` : "")
      + `<img class="dd-shot" src="${esc(ddFile(p.id, p.preview))}" alt="${esc(p.title)}">` + (p.main && !key() ? "</a>" : "")
      : k === "page" ? `<iframe sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox allow-forms allow-modals allow-downloads" referrerpolicy="no-referrer" title="${esc(p.title)}"></iframe>`
      : k === "sound" ? `${p.preview ? `<img src="${esc(ddFile(p.id, p.preview))}" alt="">` : ""}<audio controls src="${esc(ddFile(p.id, p.main))}"></audio>`
      : k === "picture" ? `<img src="${esc(ddFile(p.id, p.main))}" alt="${esc(p.title)}">`
      : `<a class="btn" href="${esc(ddFile(p.id, p.main))}" target="_blank" rel="noopener">Open ${esc(p.main.split("/").pop())}</a>`;
    dialog(`<div class="set-head">${fromAll ? `<button class="ib dd-back" data-dd-back aria-label="Back to Daydreams" title="Back to Daydreams"><svg viewBox="0 0 16 16"><path d="M10 3.5 5.5 8l4.5 4.5"/></svg></button>` : ""}<h3>${esc(p.title)}</h3><span style="flex:1"></span>${p.main && !key() ? `<a class="ib" href="${esc(ddView(p.id, p.main))}" target="_blank" rel="noopener noreferrer" title="Open in a new tab" aria-label="Open in a new tab"><svg viewBox="0 0 16 16"><path d="M9 2.5h4.5V7M13.5 2.5 7.5 8.5M12 9.5v3.2c0 .5-.4.8-.8.8H3.3c-.5 0-.8-.3-.8-.8V4.8c0-.4.3-.8.8-.8h3.2"/></svg></a>` : ""}<button class="ib" data-close aria-label="Close"><svg viewBox="0 0 16 16"><path d="m4 4 8 8M12 4l-8 8"/></svg></button></div>
      <div class="dd-stage ${k}">${stage}</div>
      <div class="dd-note md">${mdRender((p.note || "").replace(/!\[[^\]]*\]\([^)]*\)/g, "").trim())}</div>
      <div class="acts dd-acts" data-dd-piece="${esc(p.id)}">
        <span class="react-slot dd-react">${reactBtn(p.reaction, "data-dd-react")}</span>
        <span class="dim dd-when">${esc(ddAgo(p.at))}${p.unfinished ? " · ran out of time" : ""}</span>
        <span style="flex:1"></span>
        <button class="btn sm ghost" data-dd-dismiss title="Take it off the start page (it stays here in Daydreams)">Hide</button>
        <button class="btn sm" data-dd-keep title="Its chat: every step it took. Added to your chats, to keep working on it together">Chat</button></div>`);
    $("#ag-dlg").classList.add("wide", "dd-dlg");
    $("#ag-dlg").addEventListener("close", () => $("#ag-dlg").classList.remove("wide", "dd-dlg"), { once: true });
    $("#ag-dlg-body").onclick = dreamClick;
    const live = () => {                        // as the Files panel shows a page (showFile): no origin of its own, its storage kept here
      const fr = $("#ag-dlg-body .dd-stage iframe"); if (!fr) return;
      fr.name = "__basalt_store=" + pageStore.get(`dd:${p.id}:${p.main}`); fr._store = pageStore.key(`dd:${p.id}:${p.main}`);
      if (key()) fetchBlob(ddFile(p.id, p.main)).then(b => b.text()).then(t => pageStore.inline(t)).then(h => { fr.srcdoc = h; }).catch(x => toast(x.message));
      else fr.src = ddView(p.id, p.main);
    };
    live();
    if (!p.seen) { p.seen = true; drawDream(); api("/agent/api/daydream", { act: "seen", ids: [p.id] }).catch(() => {}); }
  }
  async function dreamClick(e) {
    if (e.target.closest("[data-dd-back]")) return dreamsDialog();
    const chat = e.target.closest("[data-dd-chat]");
    if (chat) { e.preventDefault(); $("#ag-dlg").close(); return open(chat.dataset.ddChat, true); }
    const b = e.target.closest("button"), box = e.target.closest("[data-dd-piece]"); if (!b || !box) return;
    const id = box.dataset.ddPiece, p = DD.pieces.find(x => x.id === id);
    try {
      if (b.dataset.ddReact !== undefined) {
        return emojiPop(b, p.reaction, async r => {
          const slot = box.querySelector(".dd-react"), was = p.reaction;
          p.reaction = r; slot.innerHTML = reactBtn(r, "data-dd-react");
          try { Object.assign(DD, await api("/agent/api/daydream", { act: "react", id, reaction: r })); drawDream(); }
          catch (x) { p.reaction = was; slot.innerHTML = reactBtn(was, "data-dd-react"); toast(x.message); }
        });
      } else if (b.dataset.ddDismiss !== undefined) {
        Object.assign(DD, await api("/agent/api/daydream", { act: "dismiss", id })); $("#ag-dlg").close();
      } else if (b.dataset.ddKeep !== undefined) {
        const x = await api("/agent/api/daydream", { act: "keep", id }); Object.assign(DD, x); $("#ag-dlg").close();
        open(x.session, true);
      }
      drawDream();
    } catch (x) { toast(x.message); }
  }
  $("#ag-shelf").addEventListener("click", e => { if (e.target.closest("[data-dd-all]")) return dreamsDialog(); const c = e.target.closest("[data-dd]"); if (c) dreamPiece(c.dataset.dd); });
  $("#ag-dream").addEventListener("click", async e => {
    if (e.target.closest("[data-dd-stop]")) {
      try { Object.assign(DD, await api("/agent/api/daydream", { act: "stop" })); drawDream(); } catch (x) { toast(x.message); }
      return;
    }
    if (DD.now?.running) return DD.now.id && open(DD.now.id, true);     // peek in on it while it works
    const fresh = DD.pieces.filter(p => !p.seen);
    if (fresh.length === 1) return dreamPiece(fresh[0].id);
    if (S.id) open(null);
    setTimeout(() => $("#ag-shelf").scrollIntoView({ behavior: "smooth", block: "center" }), 60);
  });
  loadDream();
  setInterval(() => { if (!document.hidden) loadDream(); }, 20000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) loadDream(); });

  // the Settings tabs: key, name, what it is in a line, icon
  const SET_TABS = [
    ["memory", "Memory", "What it remembers about you, across chats", `<path d="M10 3.5c-2.6 0-4.5 1.8-4.5 4.2 0 1.6.8 2.7 1.8 3.5.5.4.7.9.7 1.5v.8h4v-.8c0-.6.2-1.1.7-1.5 1-.8 1.8-1.9 1.8-3.5 0-2.4-1.9-4.2-4.5-4.2zM8.2 16.5h3.6"/>`],
    ["routines", "Routines", "Chats that start by themselves, on a schedule", `<circle cx="10" cy="10" r="6.5"/><path d="M10 6.5V10l2.5 1.5"/>`],
    ["dream", "Daydream", "Small things it makes while you're away", `<path d="M6 15.5h8.2a3.3 3.3 0 0 0 .4-6.6A4.6 4.6 0 0 0 5.8 8.3 3.6 3.6 0 0 0 6 15.5z"/>`],
    ["voice", "Voice", "How it speaks and listens, all on this machine", `<rect x="7.5" y="3" width="5" height="9" rx="2.5"/><path d="M5 9.5a5 5 0 0 0 10 0M10 14.5V17"/>`],
    ["browser", "Browser", "The browser the agent uses for the web", `<circle cx="10" cy="10" r="6.5"/><path d="M3.5 10h13M10 3.5c-2 2-2.8 4.2-2.8 6.5s.8 4.5 2.8 6.5c2-2 2.8-4.2 2.8-6.5S12 5.5 10 3.5z"/>`],
    ["notify", "Notifications", "A ping when a chat finishes or needs you", `<path d="M5.5 13.5V9a4.5 4.5 0 0 1 9 0v4.5l1.2 1.5H4.3zM8.5 16.5a1.6 1.6 0 0 0 3 0"/>`],
    ["chat", "Chat", "How chats show the agent's work", `<path d="M4 5.5A1.5 1.5 0 0 1 5.5 4h9A1.5 1.5 0 0 1 16 5.5v6a1.5 1.5 0 0 1-1.5 1.5H9l-3.5 3v-3h0A1.5 1.5 0 0 1 4 11.5z"/>`],
    ["phone", "Phone", "Open the agent on your other devices", `<rect x="6" y="2.5" width="8" height="15" rx="2"/><path d="M9 14.5h2"/>`],
    ["updates", "Updates", "New versions of Basalt+ on GitHub", `<path d="M15.5 10a5.5 5.5 0 1 1-1.6-3.9M15.5 4v3.5H12"/><path d="M10 7.5V11l2 1.2"/>`],
    ["fails", "Failures", "Tool errors and crashed turns, for fixing the harness", `<path d="M10 3.5 17 16H3z"/><path d="M10 8.5v3.2M10 13.8v.1"/>`],
  ];
  async function settingsDialog(tab) {
    if (tab) setTab = tab;
    let data;
    try { data = setTab === "memory" ? await api("/agent/api/memory") : setTab === "rules" ? await api("/agent/api/permissions")
      : setTab === "routines" ? await api("/agent/api/routines") : setTab === "notify" ? await pushState()
      : setTab === "browser" ? await api("/agent/api/browser") : setTab === "dream" ? await api("/agent/api/daydream")
      : setTab === "fails" ? await api("/agent/api/failures") : setTab === "updates" ? await api("/agent/api/updates") : null; } catch (x) { return toast(x.message); }
    if (setTab === "updates") Object.assign(UPD, data);
    const T = SET_TABS.find(t => t[0] === setTab) || SET_TABS[0];
    const tabs = SET_TABS.map(([k, t, , ic]) =>
      `<button class="set-tab${k === setTab ? " on" : ""}" data-tab="${k}" role="tab" aria-selected="${k === setTab}"><svg viewBox="0 0 20 20" aria-hidden="true">${ic}</svg><span>${t}</span>${k === "fails" && FAILS.fresh ? `<b class="dd-n fail-dot" title="${FAILS.fresh} new"></b>` : ""}${k === "updates" && UPD.behind ? `<b class="dd-n up-dot" title="${UPD.behind} new"></b>` : ""}</button>`).join("");
    dialog(`<div class="set-shell"><nav class="set-nav"><h3>Settings</h3><div class="set-tabs" role="tablist" aria-orientation="vertical">${tabs}</div></nav>
      <section class="set-main"><header class="set-top"><div><h4>${T[1]}</h4><p>${T[2]}</p></div><button class="ib" data-close aria-label="Close"><svg viewBox="0 0 16 16"><path d="m4 4 8 8M12 4l-8 8"/></svg></button></header>
      <div class="set-body">${setTab === "memory" ? memoryHtml(data) : setTab === "rules" ? rulesHtml(data) : setTab === "routines" ? routinesHtml(data.routines) : setTab === "notify" ? notifyHtml(data) : setTab === "browser" ? browserHtml(data) : setTab === "dream" ? dreamHtml(data) : setTab === "voice" ? voiceHtml() : setTab === "chat" ? chatHtml() : setTab === "fails" ? failsHtml(data.failures) : setTab === "updates" ? updatesHtml(data) : phoneHtml()}</div></section></div>`);
    if (setTab === "updates") {
      Object.assign(UPD, data); markUpd();
      const b = $("#ag-up-check"); if (b) b.onclick = async () => {
        b.disabled = true; b.textContent = "Checking…";
        try { Object.assign(UPD, await api("/agent/api/updates", {})); markUpd(); } catch (x) { toast(x.message); }
        if (setTab === "updates" && $("#ag-dlg").open) settingsDialog();
      };
    }
    document.querySelectorAll("#ag-dlg [data-copy]").forEach(b => b.onclick = e => { e.stopPropagation(); copy(b.dataset.copy).then(() => {
      b.classList.add("done"); const t = b.title; b.title = "Copied"; setTimeout(() => { b.classList.remove("done"); b.title = t; }, 1400); }); });
    if (setTab === "fails") failsSeen(data.failures);
    if (setTab === "voice") voiceWire();
    if (setTab === "chat") { $("#ag-steps").onchange = e => { localStorage.setItem("ag-steps", e.target.value); fold(); };
      $("#ag-demo").onchange = e => window.BDemo?.set(e.target.checked); }
    // Browser: the extension's state followed live while the tab is open, so it shows Connected the moment it checks in
    clearInterval(settingsDialog.watch);
    if (setTab === "browser" && data.use === "extension") {
      const was = !!data.extension?.connected;
      settingsDialog.watch = setInterval(async () => {
        if (setTab !== "browser" || !$("#ag-dlg").open) return clearInterval(settingsDialog.watch);
        try { const d = await api("/agent/api/browser"); if (!!d.extension?.connected !== was) settingsDialog(); } catch (_) {}
      }, 2000);
    }
    if (setTab === "phone" && $("#ag-qr")) {
      const link = (info.addresses || [])[0];
      $("#ag-qr").innerHTML = typeof QR !== "undefined" ? QR.svg(link) : "";
    }
    $("#ag-dlg").classList.add("wide", "set-dlg");
    $("#ag-dlg").addEventListener("close", () => { $("#ag-dlg").classList.remove("wide", "set-dlg"); memEdit = null; rtEdit = null; }, { once: true });
    $("#ag-dlg-body").onclick = settingsClick;
  }
  function memNote(n, project) {
    const key = `${project || ""} :: ${n.name}`;
    if (memEdit !== key) return `<button class="mem-note" data-edit="${esc(key)}"><b>${esc(n.name)}</b><span>${esc(n.description || n.text.split("\n")[0])}</span><i>${esc(n.updated || "")}</i></button>`;
    return memForm(n, project);
  }
  function memForm(n, project) {
    return `<form class="mem-form" data-project="${esc(project || "")}" data-was="${esc(n.name || "")}">
      <label>Name<input type="text" name="name" value="${esc(n.name || "")}" placeholder="prefers-short-answers" required></label>
      <label>Description<input type="text" name="description" value="${esc(n.description || "")}" placeholder="One line: what it is about"></label>
      <label>Note<textarea name="text" rows="5" required>${esc(n.text || "")}</textarea></label>
      <div class="acts">${n.name ? `<button type="button" class="btn sm danger" data-del>Delete</button><span style="flex:1"></span>` : ""}<button type="button" class="btn sm" data-cancel>Cancel</button><button class="btn sm primary">Save</button></div></form>`;
  }
  function memoryHtml(d) {
    const group = (title, sub, ns, project) => `<section class="mem-group"><h4>${esc(title)} <span class="dim">${esc(sub)}</span></h4>
      ${ns.map(n => memNote(n, project)).join("") || `<p class="set-note">Nothing yet. It saves notes itself when you correct it or say how you like things.</p>`}</section>`;
    return `${memEdit === "new" ? memForm({}, null) : `<button class="btn sm set-add" data-new>Add a note</button>`}
      ${group("About you", "loaded in every chat", d.global, null)}
      ${d.projects.map(p => group(base(p.folder), `${p.folder} · loaded in chats there`, p.notes, p.folder)).join("")}`;
  }
  /* permission rules (harness/permissions.py): allow lets a call through, ask always asks, deny always refuses (in every
     mode); deny wins over ask over allow */
  const RULE_KINDS = { deny: "Deny", ask: "Ask", allow: "Allow" };
  function rulesHtml(p) {
    const book = k => k === "allow" ? p : (p[k] || {});
    const rows = Object.keys(RULE_KINDS).flatMap(k => [...(book(k).global || []).map(r => [k, r, null]),
      ...Object.entries(book(k).projects || {}).flatMap(([cwd, rs]) => rs.map(r => [k, r, cwd]))]);
    const here = S.meta.sandbox ? "(sandbox)" : S.meta.cwd || "";
    const where = c => c === "(sandbox)" ? "sandbox" : c ? base(c) : "all";
    return `<p class="dim set-intro">Allow runs a tool without asking; Ask always asks; Deny always refuses, in every mode. Deny wins over Ask over Allow.
      Patterns: <code>Bash(npm test:*)</code> (starts with), <code>Bash(rm -rf *)</code>, <code>Read(.env*)</code>, <code>Edit(src/**)</code>, <code>WebFetch(domain:github.com)</code>. Edit covers every edit tool; Read covers Glob and Grep.</p>
      <form class="rule-form"><select name="kind" aria-label="Kind">${Object.entries(RULE_KINDS).map(([k, t]) => `<option value="${k}"${k === "deny" ? " selected" : ""}>${t}</option>`).join("")}</select>
        <input name="rule" placeholder="Read(.env*)" required autocomplete="off" autocapitalize="off" spellcheck="false">
        <select name="project" aria-label="Where"><option value="">All projects</option>${here ? `<option value="${esc(here)}" selected>${esc(where(here))}</option>` : ""}</select>
        <button class="btn sm primary">Add</button></form>
      <div class="rules">${rows.map(([k, r, cwd]) => `<div><b class="rk ${k}">${RULE_KINDS[k]}</b><span title="${esc(cwd || "every project")}">${esc(r)} <span class="dim">${esc(where(cwd))}</span></span><button class="btn sm" data-rm="${esc(r)}" data-kind="${k}" data-cwd="${esc(cwd || "")}">Remove</button></div>`).join("") || `<p class="dim">No rules yet.</p>`}</div>`;
  }
  // ---- routines: a prompt that starts a new chat on a schedule (harness/routines.py) ----
  let rtEdit = null;                               // the id of the routine being edited, or "new"
  const rtWhen = ts => { if (!ts) return ""; const d = new Date(ts * 1000), today = new Date().toDateString() === d.toDateString();
    return (today ? "" : d.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" }) + " ") + d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }); };
  function routinesHtml(rs) {
    const row = r => rtEdit === r.id ? routineForm(r) : `<div class="rt-row${r.enabled ? "" : " off"}">
      <label class="rt-sw" title="${r.enabled ? "On" : "Off"}"><input type="checkbox" data-rt-on="${esc(r.id)}"${r.enabled ? " checked" : ""}><span></span></label>
      <div class="rt-main"><b>${esc(r.name)}</b><span>${esc(r.when)} · ${r.sandbox ? "sandbox" : esc(base(r.cwd))} · ${esc(MODES[r.mode] || r.mode)}</span>
      <span class="dim">${r.proposed ? "Proposed by the agent: turn it on to run it" : r.enabled && r.next ? `Next ${esc(rtWhen(r.next))}` : r.enabled ? "" : "Off"}${r.last_run ? ` · last ran ${esc(rtWhen(r.last_run))}` : ""}${r.last_session ? ` · <a href="/agent/${esc(r.last_session)}" data-rt-open="${esc(r.last_session)}">open its chat</a>` : ""}</span></div>
      <div class="rt-acts"><button class="btn sm" data-rt-run="${esc(r.id)}">Run now</button><button class="ib" data-rt-edit="${esc(r.id)}" aria-label="Edit" title="Edit"><svg viewBox="0 0 16 16"><path d="M3 12.5h3l7-7-3-3-7 7zM9 4.5l3 3"/></svg></button></div></div>`;
    return `${rtEdit === "new" ? routineForm({ repeat: "daily", time: "09:00", sandbox: true, mode: "auto", enabled: true }) : `<button class="btn sm set-add" data-rt-new>Add a routine</button>`}
      <div class="rt-list">${rs.map(row).join("") || `<p class="set-note">None yet. Add one here, or ask the agent to "check X every morning".</p>`}</div>`;
  }
  function routineForm(r) {
    const opt = (v, t, cur) => `<option value="${v}"${v === cur ? " selected" : ""}>${t}</option>`;
    return `<form class="mem-form rt-form" data-rt-id="${esc(r.id || "")}">
      <label>Name<input type="text" name="name" value="${esc(r.name || "")}" placeholder="Morning news check"></label>
      <label>Prompt<textarea name="prompt" rows="4" required placeholder="The whole task: a run sees nothing else">${esc(r.prompt || "")}</textarea></label>
      <div class="rt-grid">
        <label>Repeat<select name="repeat">${[["every", "Every N minutes"], ["daily", "Daily"], ["weekdays", "Weekdays"], ["weekly", "Weekly"], ["once", "Once"]].map(([v, t]) => opt(v, t, r.repeat)).join("")}</select></label>
        <label data-for="every">Minutes<input type="number" name="minutes" min="10" value="${esc(r.minutes || 60)}"></label>
        <label data-for="daily weekdays weekly once">Time<input type="time" name="time" value="${esc(r.time || "09:00")}"></label>
        <label data-for="weekly">Day<select name="day">${["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"].map(d => opt(d, d[0].toUpperCase() + d.slice(1), r.day || "monday")).join("")}</select></label>
        <label data-for="once">Date<input type="date" name="date" value="${esc(r.date || new Date().toISOString().slice(0, 10))}"></label>
        <label>Where<select name="where">${opt("sandbox", "A sandbox", r.sandbox ? "sandbox" : "folder")}${opt("folder", "A folder", r.sandbox ? "sandbox" : "folder")}</select></label>
        <label data-for-where="folder">Folder<input type="text" name="cwd" value="${esc(r.cwd || "")}" placeholder="${esc(info.home || "/home")}/project"></label>
        <label>Permissions<select name="mode">${["default", "auto", "plan"].map(m => opt(m, MODES[m] || m, r.mode)).join("")}</select></label>
      </div>
      <div class="acts">${r.id ? `<button type="button" class="btn sm danger" data-rt-del>Delete</button><span style="flex:1"></span>` : ""}<button type="button" class="btn sm" data-cancel>Cancel</button><button class="btn sm primary">Save</button></div></form>`;
  }
  function rtFormSync(f) {          // show only the fields the chosen repeat and place use
    const rep = f.elements.repeat.value, where = f.elements.where.value;
    f.querySelectorAll("[data-for]").forEach(l => { l.hidden = !l.dataset.for.split(" ").includes(rep); });
    f.querySelectorAll("[data-for-where]").forEach(l => { l.hidden = l.dataset.forWhere !== where; });
  }
  async function routineCard(c, id) {     // the Schedule tool's card: the proposal and a button to turn it on
    const el = document.createElement("div"); el.className = "rt-card"; c._rtCard = el; c.after(el);   // beside the step, not in it: steps fold away
    const draw = r => {
      if (!r) { el.classList.add("off"); el.innerHTML = `<span class="dim">This routine was deleted.</span>`; return; }
      el.innerHTML = `<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="6"/><path d="M8 4.5V8l2.4 1.6"/></svg><span class="rt-t"><b>${esc(r.name)}</b> ${esc(r.when)}</span>`
        + (r.enabled ? `<button type="button" class="btn sm rt-tog">Turn off</button>` : `<button type="button" class="btn sm primary rt-tog">Turn on</button>`)
        + `<button type="button" class="btn sm rt-del">Delete</button><button type="button" class="btn sm rt-set">Routines</button>`;
      el.classList.toggle("off", !r.enabled);
      el.querySelector(".rt-tog").onclick = async () => {
        try { const x = await api("/agent/api/routines/save", { id, enabled: !r.enabled }); draw(x.routines.find(y => y.id === id)); } catch (e) { toast(e.message); }
      };
      el.querySelector(".rt-del").onclick = async () => {
        try { await api("/agent/api/routines/delete", { id }); draw(null); } catch (e) { toast(e.message); }
      };
      el.querySelector(".rt-set").onclick = () => settingsDialog("routines");
    };
    try { draw((await api("/agent/api/routines")).routines.find(r => r.id === id)); } catch (_) { el.remove(); }
  }
  // ---- phone notifications: Web Push to this device (harness/push.py), even with the page closed ----
  const iosTab = () => /iPhone|iPad|iPod/.test(navigator.userAgent) && !navigator.standalone && !matchMedia("(display-mode: standalone)").matches;
  const deviceName = () => { const u = navigator.userAgent;
    return /iPhone/.test(u) ? "iPhone" : /iPad/.test(u) ? "iPad" : /Android/.test(u) ? "Android phone" : /Mac/.test(u) ? "Mac" : /Windows/.test(u) ? "Windows PC" : "This device"; };
  async function pushState() {
    const srv = await api("/agent/api/push");
    let mine = null;
    try { const reg = await worker; const sub = reg && reg.pushManager ? await reg.pushManager.getSubscription() : null; mine = sub ? sub.endpoint : null; } catch (_) {}
    return { ...srv, mine, can: !!(window.isSecureContext && "PushManager" in window && "Notification" in window), perm: "Notification" in window ? Notification.permission : "unsupported" };
  }
  // ---------- settings: voice (Kokoro speaks, Whisper hears, both on this machine; the choices kept on this device) ----------
  // ---------- settings: how the chat shows the agent's work (kept on this device) ----------
  /* when the next daydream starts, in words: [headline, the line under it] (harness/daydream.py Daydreamer.plan) */
  function ddNext(d) {
    const n = d.next || {}, st = d.settings || {}, away = `${st.idle_minutes} min`;
    const t = n.in == null ? "" : n.in < 90 ? "under a minute" : n.in < 5400 ? `${Math.round(n.in / 60)} min` : `${Math.round(n.in / 3600)} h`;
    return ({
      dreaming: ["Daydreaming now", d.now?.doing || "Making something for you"],
      paused: ["Paused", `It carries on once you've been away ${away}${t && n.in > 60 ? `: about ${t} from now` : ""}`],
      off: ["Off", "It only makes something when you press Dream now"],
      done: ["Done for today", `${st.per_day} made today. The next one can start tomorrow`],
      busy: ["Waiting for a quiet moment", `A chat is working. It starts ${away} after things go quiet`],
      waiting: [`Next daydream in ${t}`, `Once you've been away ${away}`],
      resting: [`Next daydream in ${t}`, `Each one waits ${away} after the last`],
      model_busy: ["Waiting for the model", "Something else is using it right now"],
      soon: ["Starting any moment", "You've been away long enough"],
    })[n.state] || ["", ""];
  }
  function ddStatusHtml(d) {
    const [head, sub] = ddNext(d), n = d.next || {}, run = n.state === "dreaming";
    return `<div class="dd-status${run ? " on" : ""}"><span class="dd-ic">${run ? "<i></i><i></i><i></i>" : `<svg viewBox="0 0 20 20"><path d="M6 15.5h8.2a3.3 3.3 0 0 0 .4-6.6A4.6 4.6 0 0 0 5.8 8.3 3.6 3.6 0 0 0 6 15.5z"/></svg>`}</span>
      <span class="dd-st"><b>${esc(head)}</b><span class="dim">${esc(sub)}</span></span>
      ${(run || n.state === "paused") && d.now?.id ? `<a class="btn sm" href="/agent/${esc(d.now.id)}" data-dd-peek="${esc(d.now.id)}" title="Its own chat: every step, live">Peek in</a>` : ""}
      ${n.per_day ? `<span class="dd-left" title="Daydreams it can still start today"><b>${n.left} of ${n.per_day}</b><span class="dim">left today</span></span>` : ""}</div>`;
  }
  function dreamHtml(d) {
    const st = d.settings, row = (label, hint, ctl) => `<div class="vs-row"><div class="vs-l"><b>${label}</b>${hint ? `<span class="dim">${hint}</span>` : ""}</div><div class="vs-c">${ctl}</div></div>`;
    const pick = (k, opts, unit) => `<select data-dd-set="${k}">${[...new Set([...opts, st[k]])].sort((a, b) => a - b).map(v =>
      `<option value="${v}"${v === st[k] ? " selected" : ""}>${unit(v)}</option>`).join("")}</select>`;
    return `<div id="ag-dd-status">${ddStatusHtml(d)}</div>
      <section class="vs-sec">
      ${row("Daydream while I'm away", "A game, tool or chart from your recent chats, made offline in its own sandbox", `<label class="vs-sw"><input type="checkbox" id="ag-dd-on"${st.on ? " checked" : ""}><span></span></label>`)}
      ${row("Start after I've been away", "", pick("idle_minutes", [10, 15, 20, 30, 45, 60, 90, 120, 180], v => v < 60 ? `${v} min` : `${v / 60} h`))}
      ${row("Daydreams a day", "", pick("per_day", [1, 2, 3, 4, 6, 8, 12, 16, 20, 24, 32, 40, 48], v => `${v}`))}
      ${row("Make one now", "", `<button type="button" class="btn sm" id="ag-dd-now"${d.next?.state === "dreaming" ? " disabled" : ""}>Dream now</button>`)}
      </section>`;
  }
  $("#ag-dlg").addEventListener("click", e => {
    const a = e.target.closest("[data-dd-peek]"); if (!a) return;
    e.preventDefault(); e.stopPropagation(); $("#ag-dlg").close(); open(a.dataset.ddPeek, true);
  }, true);
  $("#ag-dlg").addEventListener("change", async e => {
    const k = e.target.dataset?.ddSet; if (!k) return;
    try { Object.assign(DD, await api("/agent/api/daydream", { act: "settings", [k]: +e.target.value })); $("#ag-dd-status").innerHTML = ddStatusHtml(DD); }
    catch (x) { toast(x.message); }
  });
  setInterval(async () => {                      // the status, kept current while the Daydream tab or the gallery is open
    const box = $("#ag-dd-status"); if (!box || !$("#ag-dlg").open || document.hidden) return;
    try { Object.assign(DD, await api("/agent/api/daydream")); box.innerHTML = ddStatusHtml(DD); drawDream(); } catch (_) {}
  }, 15000);
  function chatHtml() {
    const v = localStorage.getItem("ag-steps") || "";
    return `<section class="vs-sec"><h4>Steps</h4><div class="vs-row"><div class="vs-l"><b>While it works</b><span class="dim">One line per step, or folded into a summary</span></div>
      <div class="vs-c"><select id="ag-steps"><option value=""${v ? "" : " selected"}>Shown</option><option value="folded"${v === "folded" ? " selected" : ""}>Folded</option></select></div></div></section>
      <section class="vs-sec"><h4>Demo mode</h4><div class="vs-row"><div class="vs-l"><b>Show made-up chats</b><span class="dim">Fake chats and hidden names, for screenshots. This device only</span></div>
      <div class="vs-c"><label class="vs-sw"><input type="checkbox" id="ag-demo"${window.BDemo?.on ? " checked" : ""}><span></span></label></div></div></section>`;
  }
  function voiceHtml() {
    const row = (label, hint, ctl) => `<div class="vs-row"><div class="vs-l"><b>${label}</b>${hint ? `<span class="dim">${hint}</span>` : ""}</div><div class="vs-c">${ctl}</div></div>`;
    const sw = (id, on) => `<label class="vs-sw"><input type="checkbox" id="${id}"${on ? " checked" : ""}><span></span></label>`;
    const play = `<svg viewBox="0 0 16 16"><path d="M5 3.5v9l7-4.5z"/></svg>`;
    const voices = Object.entries(KOKORO_GROUPS).map(([g, vs]) => `<optgroup label="${g}">${Object.entries(vs).map(([k, t]) =>
      `<option value="${k}"${tts.voiceName() === k ? " selected" : ""}>${esc(t)}</option>`).join("")}</optgroup>`).join("");
    return `<section class="vs-sec"><h4>Voice</h4>
        ${row("Voice source", "", `<select id="ag-engine"><option value="">Chatterbox: feeling, 23 languages</option><option value="kokoro">Kokoro: English, 28 voices</option></select><button type="button" class="vs-try" id="ag-voice-test" title="Try it" aria-label="Try it">${play}</button>`)}
        <div id="ag-cbox-rows"${live.engine() === "kokoro" ? " hidden" : ""}>
        ${row("Voice", "", `<select id="ag-cvoice">${CVOICES.map(([k, t]) => `<option value="${k}"${cvoice.name() === k ? " selected" : ""}>${esc(t)}</option>`).join("")}</select>`)}
        ${row("Expressiveness", "", `<select id="ag-express"><option value="off">Off: even</option><option value="">Normal</option><option value="strong">Strong</option></select>`)}
        </div>
        <div id="ag-kokoro-rows"${live.engine() === "kokoro" ? "" : " hidden"}>
        ${row("Voice", "", `<select id="ag-voice">${voices}</select>`)}
        ${row("Speed", "", `<input type="range" id="ag-rate" min="0.5" max="2" step="0.1" value="${tts.rate()}"><b class="vs-val" id="ag-rate-v">${tts.rate().toFixed(1)}×</b>`)}
        </div>
      </section>
      <section class="vs-sec"><h4>Replies</h4>
        ${voice.R || navigator.mediaDevices ? row("Hands-free", "The mic sends your message when you pause", sw("ag-hands", voice.hands())) : ""}
        ${row("Languages I speak", "", `<select id="ag-langs">${STT_LANGS.map(([k, t]) =>
          `<option value="${k}"${sttLangs() === k ? " selected" : ""}>${t}</option>`).join("")}</select>`)}
        ${navigator.mediaDevices ? `<div class="vs-row vs-col"><div class="vs-l"><b>Mic sensitivity</b><span class="dim">Auto adjusts to your room's background noise</span></div>
          <div class="ms-ctl"><div class="sfx-sets" role="radiogroup"><button type="button" class="sfx-set${micSens() === "auto" ? " on" : ""}" data-ms="auto">Auto</button><button type="button" class="sfx-set${micSens() !== "auto" ? " on" : ""}" data-ms="manual">Manual</button></div>
            <input type="range" id="ag-ms" min="0" max="100" step="5" value="${micSens() === "auto" ? 50 : micSens()}"${micSens() === "auto" ? " hidden" : ""} aria-label="Sensitivity"><span class="dim ms-ends"${micSens() === "auto" ? " hidden" : ""}>less · more</span>
            <button type="button" class="btn ms-test" id="ag-ms-test">Test</button></div>
          <div class="ms-pre" id="ag-ms-pre" hidden><div class="ms-meter"><i class="ms-lv"></i><b class="ms-floor" title="Your room"></b><b class="ms-gate" title="The line: louder speech than this sets it off"></b></div>
            <div class="ms-key dim"><span><b class="k-floor"></b>Room</span><span><b class="k-gate"></b>Line</span><span class="ms-state" id="ag-ms-state">Listening…</span></div>
            <div class="ms-heard" id="ag-ms-heard"></div></div></div>` : ""}
        ${row("Read aloud", "", `<select id="ag-read"><option value="">Key details</option><option value="all">Everything</option></select>`)}
      </section>
      <section class="vs-sec"><h4>Sounds</h4>
        ${row("Sound effects", "", `<select id="ag-sfx"><option value="">In live voice</option><option value="always">Always</option><option value="off">Off</option></select>`)}
        <div class="vs-row vs-col"><div class="vs-l"><b>Sound set</b><span class="dim">Tap a sound to hear it</span></div>
          <div class="sfx-sets" role="radiogroup">${Object.entries(sfx.sets).map(([k, v]) =>
            `<button type="button" class="sfx-set${sfx.set() === v ? " on" : ""}" data-sfx-set="${k}" role="radio" aria-checked="${sfx.set() === v}">${v.name}</button>`).join("")}</div>
          <div class="sfx-list">${Object.entries(sfx.labels).map(([k, t]) =>
            `<button type="button" class="sfx-try" data-sfx-try="${k}" title="Play">${play}${t}</button>`).join("")}</div></div>
        <div class="vs-row vs-col"><div class="vs-l"><b>Thinking sound</b><span class="dim">While the agent works</span></div>
          <div class="sfx-sets" id="ag-hum-sets" role="radiogroup">${Object.entries(hum.styles).sort(([a], [b]) => (b === "off") - (a === "off")).map(([k, v]) =>
            `<button type="button" class="sfx-set${hum.style() === k ? " on" : ""}" data-hum="${k}" role="radio" aria-checked="${hum.style() === k}">${k === "off" ? "" : play}${v.name}</button>`).join("")}</div></div>
      </section>
      <p class="dim vs-foot">${live.engine() === "kokoro" ? "Kokoro" : "Chatterbox"} speaks and Whisper hears, both on this machine: nothing you say or hear leaves it. <span id="ag-hear-state"></span></p>`;
  }
  function voiceWire() {
    const sel = $("#ag-voice"); if (!sel) return;
    const eng = $("#ag-engine"); eng.value = localStorage.getItem("ag-engine") || "";
    eng.onchange = () => {
      localStorage.setItem("ag-engine", eng.value); $("#ag-kokoro-rows").hidden = eng.value !== "kokoro"; $("#ag-cbox-rows").hidden = eng.value === "kokoro";
      api("/agent/api/tts/warm", { engine: live.engine() }).catch(() => {});
    };
    sel.onchange = () => { localStorage.setItem("ag-live-voice", sel.value); tts.say("This is how I'll sound.", null); };
    const cv = $("#ag-cvoice"), xp = $("#ag-express"); xp.value = cvoice.level();
    cv.onchange = () => { localStorage.setItem("ag-cvoice", cv.value); tts.stop(); tts.say("[warm] Hi, this is how I'll sound. مرحبا!", null); };
    xp.onchange = () => { localStorage.setItem("ag-express", xp.value); tts.stop(); tts.say("[excited] Oh wow, that's amazing news! [sad] But I'll miss you.", null); };
    $("#ag-rate").oninput = e => { localStorage.setItem("ag-rate", e.target.value); $("#ag-rate-v").textContent = (+e.target.value).toFixed(1) + "×"; };
    $("#ag-rate").onchange = () => tts.say("This is how fast I'll talk.", null);
    $("#ag-voice-test").onclick = () => tts.on || tts.playing ? tts.stop() : tts.say(live.engine() === "kokoro" ? "Hi! This is how replies and live voice will sound." : "[happy] Hi! This is how I'll sound. مرحبا! Y también hablo español.", null);
    $("#ag-dlg").addEventListener("close", () => tts.stop(), { once: true });
    const hs = $("#ag-hear-state");
    const hear = async (n = 0) => {
      let r = null; try { r = await api("/agent/api/stt/warm", {}); } catch (_) {}
      if (!hs.isConnected) return;
      hs.textContent = !r?.available ? "Whisper isn't installed, so the mic uses the browser's recognition, which may send what you say to its maker."
        : r.failed ? "Whisper failed to start (" + r.failed + "), so the mic uses the browser's recognition."
        : r.ready ? "Whisper is ready." : "Whisper is starting…";
      if (r?.available && !r.ready && !r.failed && n < 30) setTimeout(() => hear(n + 1), 1000);
    };
    hear();
    const rd = $("#ag-read"); rd.value = localStorage.getItem("ag-read") || "";
    rd.onchange = () => localStorage.setItem("ag-read", rd.value);
    const fx = $("#ag-sfx"); fx.value = localStorage.getItem("ag-sfx") || "";
    fx.onchange = () => { localStorage.setItem("ag-sfx", fx.value); hum.unlock(); if (fx.value !== "off") sfx.play("done", true); };
    $(".sfx-sets").onclick = e => {
      const b = e.target.closest("[data-sfx-set]"); if (!b) return;
      localStorage.setItem("ag-sfx-set", b.dataset.sfxSet);
      document.querySelectorAll(".sfx-set").forEach(x => { x.classList.toggle("on", x === b); x.setAttribute("aria-checked", x === b); });
      hum.unlock(); setTimeout(() => sfx.play("done", true), 30);
    };
    $(".sfx-list").onclick = e => {
      const b = e.target.closest("[data-sfx-try]"); if (!b) return;
      hum.unlock();
      setTimeout(() => sfx.play(b.dataset.sfxTry, true), 30);
    };
    const PLAY = `<svg viewBox="0 0 16 16"><path d="M5 3.5v9l7-4.5z"/></svg>`, STOP = `<svg viewBox="0 0 16 16"><rect x="4" y="4" width="8" height="8" rx="1"/></svg>`;
    const drawHum = () => document.querySelectorAll("[data-hum]").forEach(x => {
      const k = x.dataset.hum, play = hum.previewing === k;
      x.classList.toggle("on", hum.style() === k); x.setAttribute("aria-checked", hum.style() === k); x.classList.toggle("playing", play);
      x.innerHTML = (k === "off" ? "" : play ? STOP : PLAY) + esc(hum.styles[k].name);
      x.title = play ? "Stop the preview" : k === "off" ? "No thinking sound" : "Choose and hear it";
    });
    $("#ag-hum-sets").onclick = e => {
      const b = e.target.closest("[data-hum]"); if (!b) return;
      const k = b.dataset.hum;
      if (hum.previewing === k) { hum.stopPreview(); return drawHum(); }
      localStorage.setItem("ag-hum", k);
      hum.unlock(); setTimeout(() => { hum.preview(k); drawHum(); hum.sync(); }, 30);
      drawHum();
    };
    $("#ag-dlg").addEventListener("close", () => hum.stopPreview(), { once: true });
    $(".set-tabs")?.addEventListener("click", () => hum.stopPreview(), { once: true });
    $("#ag-langs").onchange = e => localStorage.setItem("ag-stt-langs", e.target.value);   // the next mic or live start uses it
    micTestWire();
    const h = $("#ag-hands"); if (h) h.onchange = e => {
      localStorage.setItem("ag-hands", e.target.checked ? "1" : "");
      drawMic();
    };
  }
  /* Settings › Voice: the mic's sensitivity, and a test of it: the level as you talk against your room's sound and the line
     speech must cross, with what it then heard written below (the same hearing live voice and dictation use) */
  const MT = { h: null, ctx: null, stream: null };
  async function micTestStop() {
    MT.h?.close(); MT.h = null; MT.stream?.getTracks().forEach(t => t.stop()); MT.stream = null;
    try { await MT.ctx?.close(); } catch (_) {} MT.ctx = null;
    const b = $("#ag-ms-test"); if (b) b.textContent = "Test";
  }
  async function micTestStart() {
    const pre = $("#ag-ms-pre"), st = $("#ag-ms-state"), heard = $("#ag-ms-heard"), btn = $("#ag-ms-test");
    pre.hidden = false; btn.textContent = "Stop"; st.textContent = "Starting…"; heard.innerHTML = "";
    if (!(await ear.ready())) { st.textContent = "The hearing is starting on this machine: try again in a moment"; btn.textContent = "Test"; return; }
    try {
      MT.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
      MT.ctx = new (window.AudioContext || window.webkitAudioContext)(); await MT.ctx.resume();
      const pos = db => `${Math.max(0, Math.min(100, (db + 80) / 70 * 100))}%`;   // -80 dB .. -10 dB across the bar
      let cur = null;
      MT.h = await ear.open(MT.ctx, MT.ctx.createMediaStreamSource(MT.stream), { meter: true, onFail: () => { st.textContent = "The hearing went away"; micTestStop(); },
        onEvent: e => {
          if (e.type === "level") {
            pre.style.setProperty("--lv", pos(e.db)); pre.style.setProperty("--floor", pos(e.floor)); pre.style.setProperty("--gate", pos(e.gate));
            pre.classList.toggle("over", e.db > e.gate); if (!cur) st.textContent = e.db > e.gate ? (e.p > .4 ? "Speech?" : "Loud, not speech") : "Quiet";
          } else if (e.type === "start") {
            cur = document.createElement("div"); cur.className = "ms-line live"; cur.textContent = "Triggered…"; heard.prepend(cur); st.textContent = "Triggered";
          } else if (e.type === "partial" && cur) cur.textContent = e.text;
          else if ((e.type === "final" || e.type === "end") && cur) {
            cur.classList.remove("live");
            if (e.type === "final") cur.textContent = e.text; else { cur.textContent = "Triggered, no words (noise)"; cur.classList.add("noise"); }
            cur = null; while (heard.childElementCount > 6) heard.lastElementChild.remove();
          }
        } });
      st.textContent = "Quiet";
    } catch (x) { st.textContent = /denied|not allowed|permission/i.test(String(x && (x.name + x.message))) ? "The microphone is blocked for this page" : "Couldn't open the mic: " + (x.message || x); btn.textContent = "Test"; }
  }
  function micTestWire() {
    const r = $("#ag-ms"); if (!r) return;
    const restart = () => { if (MT.h) micTestStop().then(micTestStart); };   // the test hears with the new setting
    document.querySelectorAll("[data-ms]").forEach(b => b.onclick = () => {
      const auto = b.dataset.ms === "auto";
      document.querySelectorAll("[data-ms]").forEach(x => x.classList.toggle("on", x === b));
      r.hidden = auto; $(".ms-ends").hidden = auto;
      localStorage.setItem("ag-mic-sens", auto ? "auto" : r.value); restart();
    });
    r.onchange = () => { localStorage.setItem("ag-mic-sens", r.value); restart(); };
    $("#ag-ms-test").onclick = () => MT.h || MT.stream ? micTestStop() : micTestStart();
    $("#ag-dlg").addEventListener("close", micTestStop, { once: true });
    $(".set-tabs")?.addEventListener("click", micTestStop, { once: true });
  }
  function notifyHtml(d) {
    const on = !!d.mine;
    let state;
    if (!d.key) state = `<p class="dim">Push is off on the agent's side: its Python has no <code>cryptography</code> package.</p>`;
    else if (iosTab()) state = `<p>On an iPhone, notifications work only from the home-screen app. In Safari tap <b>Share</b>, then <b>Add to Home Screen</b>, open <b>Agent</b> from your home screen, and come back to this tab there.</p>`;
    else if (!d.can) state = `<p class="dim">This browser can't receive push notifications${window.isSecureContext ? "" : " on a page that isn't https"}.</p>`;
    else if (d.perm === "denied") state = `<p>Notifications are blocked for this site in the browser's settings; allow them there, then come back.</p>`;
    else state = `<div class="nt-row"><span class="nt-dot ${on ? "on" : ""}"></span><span>${on ? "On for this device" : "Off for this device"}</span>
      ${on ? `<button class="btn sm" data-nt="test">Send a test</button><button class="btn sm" data-nt="off">Turn off</button>` : `<button class="btn sm primary" data-nt="on">Turn on</button>`}</div>`;
    const devs = (d.devices || []).map(x => `<div class="nt-dev"><span><b>${esc(x.name || "Device")}</b> <span class="dim">· ${esc(x.host)} · added ${esc(new Date(x.added * 1000).toLocaleDateString())}</span></span><button class="ib" data-nt-rm="${esc(x.id)}" title="Remove" aria-label="Remove">${I.x}</button></div>`).join("");
    return `${state}${devs ? `<h4 class="nt-h">Devices</h4><div class="nt-devs">${devs}</div>` : ""}
      <p class="set-note">Works with the page closed, never for the chat on screen. Sent end-to-end encrypted through your device maker's push service.</p>`;
  }
  async function pushClick(b) {
    const reg = await worker;
    try {
      if (b.dataset.nt === "on") {
        if (await Notification.requestPermission() !== "granted") return settingsDialog();
        const { key } = await api("/agent/api/push");
        const raw = Uint8Array.from(atob(key.replace(/-/g, "+").replace(/_/g, "/")), c => c.charCodeAt(0));
        const sub = (await reg.pushManager.getSubscription()) || await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: raw });
        await api("/agent/api/push/subscribe", { subscription: sub.toJSON(), name: deviceName() });
      } else if (b.dataset.nt === "off") {
        const sub = await reg.pushManager.getSubscription();
        if (sub) { const d = await api("/agent/api/push"); const me = d.devices.find(x => sub.endpoint.includes(x.host)); await sub.unsubscribe(); if (me) await api("/agent/api/push/unsubscribe", { id: me.id }); }
      } else if (b.dataset.nt === "test") {
        const r = await api("/agent/api/push/test", {}); toast(r.sent ? "Sent: it should arrive in a few seconds" : "No devices to send to");
        return;
      } else if (b.dataset.ntRm) {
        await api("/agent/api/push/unsubscribe", { id: b.dataset.ntRm });
      }
    } catch (x) { toast(x.message || String(x)); }
    settingsDialog();
  }
  /* the Browser tool (harness/browser.py): a fresh headless one, or tabs in your own Chrome */
  const BR_IC = {
    fresh: `<rect x="3" y="4" width="14" height="12" rx="2"/><path d="M3 7.5h14M5.5 5.8h.01M7.5 5.8h.01"/>`,
    extension: `<path d="M8 3.5h2.5v2a1.5 1.5 0 0 0 3 0v-2H16v4.5h-2a1.5 1.5 0 0 0 0 3h2v4.5H4V11h2a1.5 1.5 0 0 0 0-3H4V3.5z"/>`,
    chrome: `<circle cx="10" cy="10" r="6.5"/><circle cx="10" cy="10" r="2.5"/><path d="M10 7.5h6M7.8 11.3 4.8 6.2M12.2 11.3l-3 5.2"/>`,
    off: `<circle cx="10" cy="10" r="6.5"/><path d="M5.4 5.4l9.2 9.2"/>`,
  };
  function browserHtml(d) {
    const opt = (v, t, sub) => `<label class="br-opt"><input type="radio" name="br-prof" value="${v}"${d.use === v ? " checked" : ""}>
      <span class="br-ic"><svg viewBox="0 0 20 20">${BR_IC[v]}</svg></span><span><b>${t}</b><span class="dim">${sub}</span></span></label>`;
    const c = d.chrome || {}, x = d.extension || {}, dir = d.ext_dir || "~/basalt/harness/chrome-extension";
    const pill = (kind, t) => `<span class="set-pill ${kind}"><i></i>${t}</span>`;
    const status = d.use === "extension" ? (x.connected ? pill("ok", `Extension connected${x.version ? ` · v${esc(x.version)}` : ""}`)
        : x.stale ? pill("warn", "The extension needs a reload: step 4 below") : pill("warn", "Extension not added yet: follow the steps below"))
      : d.use === "chrome" ? (!c.running ? pill("warn", "Chrome isn't open on this machine")
        : !c.debugging ? pill("warn", "Turn on remote debugging in chrome://inspect/#remote-debugging") : pill("ok", "Connected to Chrome"))
      : d.use === "fresh" ? pill("ok", "Ready") : "";
    const guide = `<section class="set-card"><h5>Add the extension to Chrome</h5><ol class="set-steps">
        <li><b>Open Chrome's extensions page</b><span>Paste this in the address bar. Pages can't open it for you.</span>${copyLine("chrome://extensions")}</li>
        <li><b>Turn on Developer mode</b><span>The switch at the top right of that page.</span></li>
        <li><b>Click Load unpacked and pick this folder</b><span>On another computer, copy the folder there first.</span>${copyLine(dir)}</li>
        <li><b>Open the agent in that Chrome</b><span>It pairs by itself: allow the prompt that shows up on this page. After an update, click the reload arrow on Basalt Agent in the extensions page.</span></li>
      </ol></section>`;
    return `<div class="br-opts">${opt("fresh", "Fresh browser", "Hidden, signed in nowhere")}${opt("extension", "Your Chrome", "Its own tabs, signed in as you")}${d.use === "chrome" ? opt("chrome", "Remote debugging", "The old way: Chrome asks each time") : ""}${opt("off", "Off", "Search and fetch only")}</div>
      ${status}
      ${d.use === "extension" && !x.connected ? guide : `<details class="set-more"><summary>How to add the Chrome extension</summary>${guide}</details>`}
      ${d.use === "extension" ? `<p class="set-note">It works in tabs of its own in the background and closes them when done; your other tabs are never touched. Signed in, it acts as you, so in Ask mode it asks before each step.</p>` : ""}`;
  }
  /* Failures: every tool error and crashed turn the harness logged (harness/failures.py), for fixing the harness by hand.
     The Settings button shows how many came since this device last looked. */
  const FAILS = { fresh: 0 };
  const failAt = () => +localStorage.getItem("ag-fails-seen") || 0;
  async function failsPoll() {
    try {
      const fs = (await api("/agent/api/failures?limit=200")).failures || [];
      FAILS.fresh = fs.filter(f => f.at * 1000 > failAt()).length;
    } catch (_) { return; }
    markUpd();
  }
  function failsSeen(fs) {
    if (fs?.length) localStorage.setItem("ag-fails-seen", String(Math.ceil(fs[0].at * 1000)));
    FAILS.fresh = 0; markUpd();
    document.querySelector('.set-tab[data-tab="fails"] .dd-n')?.remove();   // the new ones stay marked in the list
  }
  setTimeout(failsPoll, 1500); setInterval(failsPoll, 60000);
  /* Updates: the fork on GitHub ahead of this copy (harness/updates.py); the agent fetches every few hours by itself */
  const UPD = { behind: 0 };
  async function updPoll() { try { Object.assign(UPD, await api("/agent/api/updates")); } catch (_) { return; } markUpd(); }
  function markUpd() {             // the dot on the menu button: new failures, or updates waiting
    const n = $("#ag-set-n"); if (!n) return;
    n.hidden = !FAILS.fresh && !UPD.behind;
    n.classList.toggle("up-dot", !FAILS.fresh && !!UPD.behind);
    n.title = [FAILS.fresh ? `${FAILS.fresh} new failure${FAILS.fresh === 1 ? "" : "s"}` : "", UPD.behind ? `${UPD.behind} update${UPD.behind === 1 ? "" : "s"} on GitHub` : ""].filter(Boolean).join(" · ");
  }
  setTimeout(updPoll, 2500); setInterval(() => { if (!document.hidden) updPoll(); }, 30 * 60000);
  function updatesHtml(d) {
    if (!d.ok) return `<p class="set-note">${esc(d.error || "Couldn't look for updates")}.</p>`;
    const ago = t => { if (!t) return "never"; const m = Math.round((Date.now() / 1000 - t) / 60); return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} d ago`; };
    const day = t => new Date(t * 1000).toLocaleDateString([], { month: "short", day: "numeric" });
    const repo = (d.repo || "").replace(/^https:\/\//, "");
    const head = d.behind ? [`${d.behind} update${d.behind === 1 ? "" : "s"} available`, "up"] : d.unknown ? ["Not checked yet", ""] : ["You're up to date", "ok"];
    return `<div class="set-card up-card"><span class="up-ic ${head[1]}"><svg viewBox="0 0 20 20">${d.behind ? `<path d="M10 4v9M6 9.5l4 4 4-4M5 16h10"/>` : `<path d="m5.5 10.5 3 3 6-7"/>`}</svg></span>
        <div class="up-t"><b>${head[0]}</b><span class="set-note"><a href="${esc(d.repo)}" target="_blank" rel="noopener noreferrer">${esc(repo)}</a> · ${esc(d.branch)} · checked ${ago(d.checked)}${d.fetch_error ? ` · <span class="up-err">${esc(d.fetch_error)}</span>` : ""}</span></div>
        <button type="button" class="btn sm" id="ag-up-check">Check now</button></div>
      ${d.behind ? `<section class="set-card"><h5>Update</h5><p class="set-note up-how">Run this on the machine Basalt+ runs on. It pulls the new commits, rebuilds, runs the tests and restarts, and rolls back if anything fails.</p>${copyLine("basalt sync")}<div style="height:12px"></div></section>
      <section class="set-card"><h5>What's new</h5><div class="up-list">${d.commits.map(c => `<div><span>${esc(c.subject)}</span><i>${day(c.at)}</i></div>`).join("")}</div>${d.behind > d.commits.length ? `<p class="set-note">…and ${d.behind - d.commits.length} more</p>` : ""}</section>` : ""}
      ${d.ahead ? `<p class="set-note">This copy has ${d.ahead} commit${d.ahead === 1 ? "" : "s"} that aren't on GitHub yet.</p>` : ""}`;
  }
  /* a Chrome extension asking to connect (harness/server.py, PAIRING): allowed or not here, on whichever device is open */
  let pairShown = "";
  async function pairPoll() {
    let p = null;
    try { p = (await api("/agent/api/extpair")).pairing; } catch (_) { return; }
    let el = document.getElementById("ag-pair");
    if (!p) { el?.remove(); pairShown = ""; return; }
    if (el && pairShown === p.id) return;
    el?.remove(); pairShown = p.id;
    (document.querySelector(".ag") || document.body).insertAdjacentHTML("beforeend", `<div class="ag-pair" id="ag-pair" role="alertdialog" aria-labelledby="ag-pair-t">
      <p id="ag-pair-t"><b>A Chrome extension wants to connect</b></p>
      <p class="dim">Allow it only if you just added or reloaded Basalt Agent in Chrome on this computer. It's the one whose ID in <code>chrome://extensions</code> is <code>${esc(p.id)}</code>.</p>
      <div class="ag-pair-b"><button type="button" class="pri" data-a="1">Allow</button><button type="button" data-a="0">Deny</button></div></div>`);
    el = document.getElementById("ag-pair");
    el.addEventListener("click", async e => {
      const b = e.target.closest("button[data-a]"); if (!b) return;
      el.querySelectorAll("button").forEach(x => x.disabled = true);
      try { await api("/agent/api/extpair", { id: p.id, allow: b.dataset.a === "1" }); } catch (_) {}
      el.remove();
    });
  }
  setTimeout(pairPoll, 1200); setInterval(() => { if (!document.hidden) pairPoll(); }, 6000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) pairPoll(); });
  function failsHtml(fs) {
    fs = fs || []; FAILS.list = fs;
    const was = failAt(), fixed = fs.filter(f => f.fixed).length, open = fs.filter(f => f.fixed === false).length;
    const when = t => { const d = new Date(t * 1000); return d.toDateString() === new Date().toDateString() ? d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : d.toLocaleDateString([], { month: "short", day: "numeric" }) + " " + d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }); };
    const card = f => {
      const st = f.fixed ? ["ok", "Fixed"] : f.fixed === false ? ["bad", "Not fixed"] : ["", f.kind === "turn" ? "Crashed" : "Open"];
      const err = String(f.error || "").replace(/^Error: /, "");
      return `<details class="fl-card${f.at * 1000 > was ? " new" : ""}"><summary>
          <span class="fl-st ${st[0]}">${st[1]}</span><b>${esc(f.kind === "turn" ? "Turn" : f.tool)}</b>
          <span class="fl-what">${esc(f.what || err.split("\n")[0])}</span><i>${when(f.at)}</i></summary>
        <div class="fl-body">
          <div class="fl-err">${esc(err.slice(0, 1200))}</div>
          ${f.then?.length ? `<div class="fl-h">Then</div><ol>${f.then.map(t => `<li>${esc(t)}</li>`).join("")}</ol>` : ""}
          ${f.how ? `<div class="fl-h">Outcome</div><p>${esc(f.how)}</p>` : ""}
          ${f.args && Object.keys(f.args).length ? `<div class="fl-h">Arguments</div><pre>${esc(JSON.stringify(f.args, null, 1))}</pre>` : ""}
          <div class="fl-foot"><a href="/agent/${esc(f.chat)}" data-fl-chat="${esc(f.chat)}">${esc(f.title || "Open the chat")}</a><span>${esc(f.agent)} · ${esc(f.model || "")}</span></div>
        </div></details>`;
    };
    return `${fs.length ? `<div class="fl-top"><span>${fs.length} logged · ${fixed} fixed · ${open} not fixed</span><span class="fl-acts"><button type="button" class="btn sm" data-fl-copy>Copy all</button><button type="button" class="btn sm" data-fl-clear>Clear all</button></span></div>
        <div class="fl-list">${fs.map(card).join("")}</div>` : `<p class="dd-empty dim">Nothing has failed yet.</p>`}`;
  }
  // the whole failure log as plain text, to paste somewhere for fixing the harness
  function failsText(fs) {
    const st = f => f.fixed ? "fixed" : f.fixed === false ? "not fixed" : f.kind === "turn" ? "crashed" : "open";
    return `Basalt+ failure log: ${fs.length} logged\n\n` + fs.map((f, i) => [
      `#${i + 1} ${f.kind === "turn" ? "Turn" : f.tool} (${st(f)}) ${new Date(f.at * 1000).toLocaleString()}`,
      f.what ? `What: ${f.what}` : "",
      `Error: ${String(f.error || "").replace(/^Error: /, "").trim()}`,
      f.args && Object.keys(f.args).length ? `Arguments: ${JSON.stringify(f.args)}` : "",
      f.then?.length ? "Then:\n" + f.then.map((t, j) => `  ${j + 1}. ${t}`).join("\n") : "",
      f.how ? `Outcome: ${f.how}` : "",
      `Chat: ${f.title || ""} (${f.chat}) · ${f.agent || ""} · ${f.model || ""}`,
    ].filter(Boolean).join("\n")).join("\n\n");
  }
  async function settingsClick(e) {
    const flcp = e.target.closest("[data-fl-copy]");
    if (flcp) { await copy(failsText(FAILS.list || [])); copied(flcp, "Copied"); return; }
    const flc = e.target.closest("[data-fl-chat]");
    if (flc) { e.preventDefault(); $("#ag-dlg").close(); return open(flc.dataset.flChat, true); }
    if (e.target.closest("[data-fl-clear]")) {
      if (!confirm("Clear the whole failure log? This can't be undone.")) return;
      try { await api("/agent/api/failures/clear", {}); failsSeen([]); settingsDialog(); } catch (x) { toast(x.message); }
      return;
    }
    const dd = e.target.closest("#ag-dd-on,#ag-dd-now");
    if (dd) {
      try {
        if (dd.id === "ag-dd-on") { const x = await api("/agent/api/daydream", { act: "settings", on: dd.checked }); Object.assign(DD, x); }
        else { const x = await api("/agent/api/daydream", { act: "now" }); Object.assign(DD, x); $("#ag-dlg").close(); }
        drawDream(); if (dd.id === "ag-dd-on") settingsDialog();
      } catch (x) { toast(x.message); }
      return;
    }
    const nb = e.target.closest("[data-nt],[data-nt-rm]"); if (nb) return pushClick(nb);
    if (e.target.matches('input[name="br-prof"]')) {
      try { await api("/agent/api/browser", { use: e.target.value }); settingsDialog(); }
      catch (x) { toast(x.message); }
      return;
    }
    if (e.target.matches("[data-rt-on]")) {
      try { await api("/agent/api/routines/save", { id: e.target.dataset.rtOn, enabled: e.target.checked }); settingsDialog(); } catch (x) { toast(x.message); }
      return;
    }
    const a = e.target.closest("[data-rt-open]");
    if (a) { e.preventDefault(); $("#ag-dlg").close(); open(a.dataset.rtOpen, true); return; }
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.rtNew !== undefined) { rtEdit = "new"; await settingsDialog(); const f = $(".rt-form"); rtFormSync(f); return f.elements.name.focus(); }
    if (b.dataset.rtEdit) { rtEdit = b.dataset.rtEdit; await settingsDialog(); return rtFormSync($(".rt-form")); }
    if (b.dataset.rtRun) {
      try { const x = await api("/agent/api/routines/run", { id: b.dataset.rtRun }); $("#ag-dlg").close(); open(x.session, true); } catch (y) { toast(y.message); }
      return;
    }
    if (b.dataset.rtDel !== undefined) {
      const f = b.closest(".rt-form");
      if (!confirm("Delete this routine? Its past chats stay.")) return;
      try { await api("/agent/api/routines/delete", { id: f.dataset.rtId }); rtEdit = null; settingsDialog(); } catch (x) { toast(x.message); }
      return;
    }
    if (b.dataset.cancel !== undefined && b.closest(".rt-form")) { rtEdit = null; return settingsDialog(); }
    const f = b.closest(".mem-form");
    if (b.dataset.tab) { memEdit = null; return settingsDialog(b.dataset.tab); }
    if (b.dataset.edit) { memEdit = b.dataset.edit; return settingsDialog(); }
    if (b.dataset.new !== undefined) { memEdit = "new"; await settingsDialog(); return $(".mem-form input")?.focus(); }
    if (b.dataset.cancel !== undefined) { memEdit = null; return settingsDialog(); }
    if (b.dataset.rm) { await api("/agent/api/permissions/remove", { rule: b.dataset.rm, project: b.dataset.cwd || null, kind: b.dataset.kind || "allow" }).catch(x => toast(x.message)); return settingsDialog(); }
    if (b.dataset.del !== undefined && f) {
      if (!confirm(`Delete the note ${f.dataset.was}? The agent forgets it.`)) return;
      try { await api("/agent/api/memory/delete", { project: f.dataset.project || null, name: f.dataset.was }); memEdit = null; settingsDialog(); } catch (x) { toast(x.message); }
    }
  }
  $("#ag-dlg").addEventListener("change", e => { const f = e.target.closest(".rt-form"); if (f) rtFormSync(f); });
  $("#ag-dlg").addEventListener("submit", async e => {
    const pf = e.target.closest(".rule-form");
    if (pf) {
      e.preventDefault();
      try { await api("/agent/api/permissions/add", { rule: pf.elements.rule.value.trim(), kind: pf.elements.kind.value, project: pf.elements.project.value || null }); settingsDialog("rules"); }
      catch (x) { toast(x.message); }
      return;
    }
    const rf = e.target.closest(".rt-form");
    if (rf) {
      e.preventDefault();
      const v = n => rf.elements[n].value;
      try {
        await api("/agent/api/routines/save", { id: rf.dataset.rtId || undefined, name: v("name"), prompt: v("prompt"), repeat: v("repeat"),
          minutes: +v("minutes"), time: v("time"), day: v("day"), date: v("date"), sandbox: v("where") === "sandbox", cwd: v("cwd"), mode: v("mode"),
          ...(rf.dataset.rtId ? {} : { enabled: true }) });
        rtEdit = null; settingsDialog();
      } catch (x) { toast(x.message); }
      return;
    }
    const f = e.target.closest(".mem-form"); if (!f) return;
    e.preventDefault();
    try {
      await api("/agent/api/memory/save", { project: f.dataset.project || null, was: f.dataset.was || null,
        name: f.elements.name.value, description: f.elements.description.value, text: f.elements.text.value });
      memEdit = null; settingsDialog();
    } catch (x) { toast(x.message); }
  });
  // the user, bottom of the sidebar: a menu of what applies here (its name kept on the server: /api/profile)
  const meName = () => { try { return localStorage.getItem("agent.you") || ""; } catch (_) { return ""; } };
  const ME_IC = {
    set: `<path d="M15.44 8.67 L17.54 9.01 L17.54 10.99 L15.44 11.33 L14.79 12.91 L16.03 14.63 L14.63 16.03 L12.91 14.79 L11.33 15.44 L10.99 17.54 L9.01 17.54 L8.67 15.44 L7.09 14.79 L5.37 16.03 L3.97 14.63 L5.21 12.91 L4.56 11.33 L2.46 10.99 L2.46 9.01 L4.56 8.67 L5.21 7.09 L3.97 5.37 L5.37 3.97 L7.09 5.21 L8.67 4.56 L9.01 2.46 L10.99 2.46 L11.33 4.56 L12.91 5.21 L14.63 3.97 L16.03 5.37 L14.79 7.09Z"/><circle cx="10" cy="10" r="2.4"/>`,
    memory: `<path d="M10 3.5c-2.6 0-4.5 1.8-4.5 4.2 0 1.6.8 2.7 1.8 3.5.5.4.7.9.7 1.5v.8h4v-.8c0-.6.2-1.1.7-1.5 1-.8 1.8-1.9 1.8-3.5 0-2.4-1.9-4.2-4.5-4.2zM8.3 16h3.4"/>`,
    routines: `<circle cx="10" cy="10" r="6.5"/><path d="M10 6.5V10l2.5 1.5"/>`,
    voice: `<rect x="7.5" y="3" width="5" height="9" rx="2.5"/><path d="M5 9.5a5 5 0 0 0 10 0M10 14.5V17"/>`,
    fails: `<path d="M10 3.5 17 16H3z"/><path d="M10 8.5v3.2M10 13.8v.1"/>`,
    out: `<path d="M8 4H5.5c-.6 0-1 .4-1 1v10c0 .6.4 1 1 1H8M12 6.5 15.5 10 12 13.5M15.5 10H8"/>`,
    usage: `<path d="M3.5 16.5h13M6 13.5V9M10 13.5V5M14 13.5v-6"/>`,
    theme: `<circle cx="10" cy="10" r="6.5"/><path d="M10 3.5a6.5 6.5 0 0 0 0 13z" fill="currentColor"/>`,
  };
  // Usage: lifetime totals, the model server's (every client) and the agent's (from its chats), GET /api/usage
  async function usageDialog() {
    dialog(`<div class="set-head"><h3>Usage</h3><span style="flex:1"></span><button class="ib" data-close aria-label="Close"><svg viewBox="0 0 16 16"><path d="m4 4 8 8M12 4l-8 8"/></svg></button></div><p class="dim">Counting…</p>`);
    $("#ag-dlg").classList.add("wide", "us-dlg");
    $("#ag-dlg").addEventListener("close", () => $("#ag-dlg").classList.remove("wide", "us-dlg"), { once: true });
    let d; try { d = await api("/agent/api/usage"); } catch (x) { toast(x.message); return; }
    const sv = d.server, ag = d.agent;
    const n = v => { v = +v || 0; const a = Math.abs(v); return a >= 1e9 ? (v / 1e9).toFixed(a >= 1e10 ? 1 : 2) + "B" : a >= 1e6 ? (v / 1e6).toFixed(a >= 1e7 ? 1 : 2) + "M" : a >= 1e4 ? (v / 1e3).toFixed(1) + "K" : Math.round(v).toLocaleString(); };
    const by = v => { v = +v || 0; return v >= 1e9 ? (v / 1e9).toFixed(2) + " GB" : v >= 1e6 ? (v / 1e6).toFixed(1) + " MB" : v >= 1e3 ? (v / 1e3).toFixed(1) + " KB" : v + " B"; };
    const dur = s => { s = Math.round(+s || 0); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60); return h >= 24 ? `${Math.floor(h / 24)}d ${h % 24}h` : h ? `${h}h ${m}m` : m ? `${m}m ${s % 60}s` : `${s}s`; };
    const pc = (a, b) => b ? `${Math.round(a / b * 100)}%` : "–";
    const pr = v => "$" + +(+v || 0).toPrecision(3);
    const usd = v => v >= 1000 ? "$" + Math.round(v).toLocaleString() : v > 0 && v < 0.01 ? "<$0.01" : "$" + v.toFixed(2);
    const day = t => t ? new Date(t * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" }) : "–";
    const fresh = sv.prompt - sv.reused, preS = sv.prompt_ms / 1000, genS = sv.decode_ms / 1000;
    const preRate = preS ? fresh / preS : 0, genRate = genS ? sv.written / genS : 0;
    const tile = (v, l, sub = "") => `<div class="us-tile"><b>${v}</b><span>${l}</span>${sub ? `<small>${sub}</small>` : ""}</div>`;
    const row = (l, v, sub = "") => `<div class="us-row"><span>${l}</span><b>${v}</b>${sub ? `<small>${sub}</small>` : ""}</div>`;
    const tools = Object.entries(ag.by_tool || {}), top = tools[0]?.[1] || 1;
    $("#ag-dlg-body").innerHTML = `<div class="set-head"><h3>Usage</h3><span class="dim us-since">since ${day(Math.min(sv.since || Infinity, ag.first || Infinity))}</span><span style="flex:1"></span><button class="ib" data-close aria-label="Close"><svg viewBox="0 0 16 16"><path d="m4 4 8 8M12 4l-8 8"/></svg></button></div>
      <div class="us-tiles">${tile(n(sv.prompt), "tokens in", `${n(fresh)} read fresh`)}${tile(n(sv.written), "tokens out")}${tile(pc(sv.reused, sv.prompt), "from the cache", `${n(sv.reused)} tokens not read again`)}${tile(n(sv.requests), "requests")}${sv.cost != null ? tile(usd(sv.cost), "at API prices", sv.openrouter ? "cheapest OpenRouter provider that keeps no data" : `$${sv.price.cost_input_per_million} in · $${sv.price.cost_output_per_million} out per 1M`) : ""}</div>
      <h4>The model server <small class="dim">every app and chat that used it</small></h4>
      <div class="us-grid">
        ${row("Reading prompts", dur(preS), preRate ? `${n(preRate)} tok/s` : "")}
        ${row("Writing replies", dur(genS), genRate ? `${genRate.toFixed(1)} tok/s` : "")}
        ${row("Time the cache saved", preRate ? dur(sv.reused / preRate) : "–", "at its reading speed")}
        ${row("Tokens per request", n(sv.requests ? sv.prompt / sv.requests : 0), `${n(sv.requests ? sv.written / sv.requests : 0)} out`)}
      </div>
      <div class="us-scroll"><table class="us-models"><thead><tr><th>Model</th><th>Requests</th><th>In</th><th>Cached</th><th>Out</th><th>Speed</th>${sv.cost != null ? `<th title="US dollars per million tokens: input / output / cached input">Price per 1M</th><th>Cost</th>` : ""}</tr></thead><tbody>
        ${sv.models.map(m => `<tr><td>${esc(m.model)}</td><td>${n(m.requests)}</td><td>${n(m.prompt)}</td><td>${pc(m.reused, m.prompt)}</td><td>${n(m.written)}</td><td>${m.decode_ms ? (m.written / (m.decode_ms / 1000)).toFixed(1) + " tok/s" : "–"}</td>${sv.cost != null ? `<td class="us-price">${m.price ? `${pr(m.price.cost_input_per_million)} / ${pr(m.price.cost_output_per_million)} / ${pr(m.price.cost_cache_hit_per_million ?? m.price.cost_input_per_million)}` : "–"}</td>` : ""}${sv.cost != null ? `<td title="${m.price ? esc(`${m.price_from === "console" ? "The console's prices" : "OpenRouter: the cheapest Standard provider that keeps no data"}\n$${+(m.price.cost_input_per_million || 0).toFixed(4)} in · $${+(m.price.cost_output_per_million || 0).toFixed(4)} out${m.price.cost_cache_hit_per_million != null ? ` · $${+m.price.cost_cache_hit_per_million.toFixed(4)} cached` : ""} per 1M`) : "No price"}">${m.cost != null ? usd(m.cost) : "–"}</td>` : ""}</tr>`).join("")}
      </tbody></table></div>
      <h4>The agent <small class="dim">from its chats</small></h4>
      <div class="us-grid">
        ${row("Chats", n(ag.chats), ag.daydreams ? `${n(ag.daydreams)} daydreams` : "")}
        ${row("Messages you sent", n(ag.messages), ag.images ? `${n(ag.images)} images` : "")}
        ${row("Replies", n(ag.replies), `${n(ag.words)} words`)}
        ${row("Thinking", dur(ag.think_s))}
        ${row("Days used", n(ag.active_days), `last ${day(ag.last)}`)}
        ${row("Tokens in / out", `${n(ag.in)} / ${n(ag.out)}`, `${pc(ag.cached, ag.in)} from the cache`)}
        ${row("Tool calls", n(ag.tools), `${pc(ag.tool_errors, ag.tools)} failed`)}
        ${row("Commands run", n(ag.commands), ag.background ? `${n(ag.background)} in the background` : "")}
        ${row("Files read", n(ag.read_files), by(ag.read_bytes))}
        ${row("Repeat reads skipped", n(ag.unchanged_reads), `${by(ag.saved_bytes)} not sent again`)}
        ${row("Files written", n(ag.writes), by(ag.written_bytes))}
        ${row("Edits", n(ag.edits))}
        ${row("Web fetches and searches", n(ag.web))}
        ${row("Browser actions", n(ag.browser))}
        ${row("Subagents", n(ag.subagents))}
        ${row("Longest chat", `${n(ag.longest)} steps`)}
      </div>
      <h4>Tools <small class="dim">calls by tool</small></h4>
      <div class="us-tools">${tools.map(([t, c]) => `<div class="us-bar"><span>${esc(t)}</span><i style="--w:${(c / top * 100).toFixed(1)}%"></i><b>${n(c)}</b></div>`).join("")}</div>`;
  }
  // the menu's head: every model's usage, all time, at the prices set in the console's Pricing and totals dialog
  let USE = null;
  function meUse() {
    const s = USE?.server;
    const n = v => { v = +v || 0; return v >= 1e9 ? (v / 1e9).toFixed(2) + "B" : v >= 1e6 ? (v / 1e6).toFixed(1) + "M" : v >= 1e3 ? (v / 1e3).toFixed(1) + "K" : String(Math.round(v)); };
    const money = v => v >= 1000 ? "$" + Math.round(v).toLocaleString() : "$" + v.toFixed(2);
    const big = s ? (s.cost != null ? money(s.cost) : n(s.prompt)) : "…";
    return `<b class="me-cost">${big}</b><small>${s ? `${n(s.prompt + s.written)} tokens` : "Usage"}</small>`;
  }
  const drawUse = () => {
    const b = $("#ag-me-name"); if (b) b.innerHTML = meUse();
  };
  const loadUse = () => api("/agent/api/usage?server=1").then(d => { USE = d; drawUse(); }).catch(() => {});
  loadUse(); setInterval(loadUse, 60000);
  function drawMe() {
    if (!USE) $("#ag-me-name").innerHTML = meUse();   // the button shows usage, not the name
  }
  drawMe();
  // the name is kept on the server, for every device; this browser keeps a copy, to show it at once
  const meSave = async v => {
    try { v ? localStorage.setItem("agent.you", v) : localStorage.removeItem("agent.you"); } catch (_) {}
    drawMe();
    try { await api("/agent/api/profile", { name: v }); } catch (x) { toast(x.message); }
  };
  (async () => {
    try {
      const r = await api("/agent/api/profile");
      if (r.name) { try { localStorage.setItem("agent.you", r.name); } catch (_) {} drawMe(); }
      else if (meName()) meSave(meName());            // set on this device before the server kept it: share it
    } catch (_) {}
  })();
  // the theme button's look: the theme in use, and what a click turns it to
  const THEMES = [["dark", "Dark", `<path d="M15.5 12.3A6.2 6.2 0 0 1 7.7 4.5 6.2 6.2 0 1 0 15.5 12.3z"/>`],
                  ["light", "Light", `<circle cx="10" cy="10" r="3.2"/><path d="M10 2.6v1.6M10 15.8v1.6M2.6 10h1.6M15.8 10h1.6M4.8 4.8l1.1 1.1M14.1 14.1l1.1 1.1M4.8 15.2l1.1-1.1M14.1 5.9l1.1-1.1"/>`],
                  ["system", "System", `<rect x="3" y="4" width="14" height="9.5" rx="1.5"/><path d="M7.5 16.5h5M10 13.5v3"/>`]];
  function themeIcon() {
    const i = Math.max(0, THEMES.findIndex(t => t[0] === BTForkTheme.pick())), [, name, ic] = THEMES[i];
    const b = document.querySelector(".me-theme-b");
    const tip = `Theme: ${name}. Click for ${THEMES[(i + 1) % THEMES.length][1]}`;
    if (b) { b.title = tip; b.setAttribute("aria-label", tip); }
    else queueMicrotask(() => { const x = document.querySelector(".me-theme-b"); if (x) { x.title = tip; x.setAttribute("aria-label", tip); } });
    return `<svg viewBox="0 0 20 20" aria-hidden="true">${ic}</svg>`;
  }
  function meMenu(open) {
    const m = $("#ag-me-menu"), b = $("#ag-settings");
    if (open === undefined) open = m.hidden;
    m.hidden = !open; b.setAttribute("aria-expanded", open);
    if (!open) return;
    const row = (k, ic, t, extra = "") => `<button role="menuitem" data-me="${k}"><svg viewBox="0 0 20 20">${ME_IC[ic]}</svg>${t}${extra}</button>`;
    m.innerHTML = row("usage", "usage", "Usage") + row("voice", "voice", "Voice") + row("memory", "memory", "Memory") + row("routines", "routines", "Routines")
      + (FAILS.fresh ? row("fails", "fails", "Failures", `<b class="dd-n fail-dot" title="${FAILS.fresh} new"></b>`) : "")   // only when new: all of them are in Settings > Failures
      + `<hr><div class="me-last">` + row("set", "set", "Settings", UPD.behind ? `<b class="dd-n up-dot" title="${UPD.behind} update${UPD.behind === 1 ? "" : "s"} on GitHub"></b>` : "")
      + (window.BTForkTheme ? `<button class="me-theme-b" data-me="theme" aria-label="Theme">${themeIcon()}</button>` : "") + `</div>`
      + (key() ? `<hr>` + row("out", "out", "Sign out on this device") : "");
  }
  $("#ag-settings").onclick = e => { e.stopPropagation(); meMenu(); };
  $("#ag-me-menu").addEventListener("click", e => {
    e.stopPropagation();
    const it = e.target.closest("[data-me]"); if (!it) return;
    const k = it.dataset.me;
    if (k === "theme") {                            // the theme (fork-early.js), kept per browser: one button, Dark, Light, System in turn
      const next = THEMES[(THEMES.findIndex(t => t[0] === BTForkTheme.pick()) + 1) % THEMES.length][0];
      try { localStorage.setItem("basalt.theme", next); } catch (_) {}
      BTForkTheme.apply();
      it.innerHTML = themeIcon();
      return;
    }
    meMenu(false);
    if (k === "usage") usageDialog();
    else if (k === "set") settingsDialog(UPD.behind ? "updates" : undefined);
    else if (k === "out") { try { sessionStorage.removeItem("basalt.key"); localStorage.removeItem("basalt.agent.key"); } catch (_) {} location.reload(); }
    else settingsDialog(k);
  });
  $("#ag-me-menu").addEventListener("keydown", e => { if (e.key === "Enter" && e.target.dataset?.me === "usage") e.target.click(); });
  document.addEventListener("click", e => { if (!e.target.closest(".me-wrap")) meMenu(false); });
  document.addEventListener("keydown", e => { if (e.key === "Escape" && !$("#ag-me-menu").hidden) { meMenu(false); $("#ag-settings").focus(); } });

  // ---------- Artifacts: every file the agent made, in every chat, to look through without finding the chat first ----------
  const ART = { list: null, q: "", kind: "all" };
  const artKinds = [["all", "All"], ["page", "Pages"], ["doc", "Documents"], ["image", "Images"], ["code", "Code"], ["data", "Data"], ["media", "Media"]];
  const artUrl = (a, how) => `/agent/api/sessions/${encodeURIComponent(a.sid)}/${how === "view" ? `view${a.path.split("/").map(encodeURIComponent).join("/")}` : `file?path=${encodeURIComponent(a.path)}${how === "dl" ? "&download=1" : ""}`}`;
  const artIcon = k => ({ page: "◧", doc: "≣", image: "▣", code: "</>", data: "▦", media: "♪" })[k] || "•";
  async function artifactsDialog() {
    dialog(`<div class="set-head"><h3>Artifacts</h3><button class="ib" data-close aria-label="Close"><svg viewBox="0 0 16 16"><path d="m4 4 8 8M12 4l-8 8"/></svg></button></div>
      <div class="art-bar"><input type="search" id="art-q" placeholder="Search by name or chat" value="${esc(ART.q)}" autocomplete="off"><div class="art-kinds" role="tablist"></div></div>
      <div class="art-grid" id="art-grid"><div class="art-empty">Loading…</div></div>`);
    $("#ag-dlg").classList.add("arts");
    $("#ag-dlg").addEventListener("close", () => $("#ag-dlg").classList.remove("arts"), { once: true });
    $("#art-q").oninput = e => { ART.q = e.target.value; drawArts(); };
    try { ART.list = (await api("/agent/api/artifacts")).artifacts; } catch (x) { $("#art-grid").innerHTML = `<div class="art-empty">${esc(x.message)}</div>`; return; }
    drawArts();
  }
  function drawArts() {
    const all = (ART.list || []).filter(a => a.exists);
    const counts = all.reduce((m, a) => (m[a.kind] = (m[a.kind] || 0) + 1, m), {});
    $(".art-kinds").innerHTML = artKinds.filter(([k]) => k === "all" || counts[k]).map(([k, t]) =>
      `<button class="art-k${ART.kind === k ? " on" : ""}" data-k="${k}">${t} <span>${k === "all" ? all.length : counts[k]}</span></button>`).join("");
    $(".art-kinds").querySelectorAll("button").forEach(b => b.onclick = () => { ART.kind = b.dataset.k; drawArts(); });
    const q = ART.q.trim().toLowerCase();
    const shown = all.filter(a => (ART.kind === "all" || a.kind === ART.kind) && (!q || a.name.toLowerCase().includes(q) || a.chat.toLowerCase().includes(q))).slice(0, 300);
    const grid = $("#art-grid");
    if (!shown.length) { grid.innerHTML = `<div class="art-empty">${all.length ? "Nothing matches." : "Nothing yet: files the agent writes in any chat show up here."}</div>`; return; }
    grid.innerHTML = shown.map((a, i) => `<button class="art" data-i="${i}" title="${esc(a.path)}">
      <div class="art-pv ${a.kind}">${a.kind === "image" ? `<img src="${esc(artUrl(a))}" alt="" loading="lazy">` : `<span class="art-ic">${artIcon(a.kind)}</span>`}</div>
      <div class="art-meta"><b>${esc(a.name)}</b><span>${esc(a.chat)}</span><small>${ago(a.t)}${a.edits > 1 ? ` · ${a.edits} edits` : ""}</small></div></button>`).join("");
    // previews as they scroll into view: a page drawn small, the start of a text file
    const io = new IntersectionObserver(es => es.forEach(e => {
      if (!e.isIntersecting) return; io.unobserve(e.target);
      const a = shown[+e.target.dataset.i], pv = e.target.querySelector(".art-pv");
      if (a.kind === "page") {                    // a still picture of the page: no scripts run, nothing plays or starts
        fetch(artUrl(a)).then(r => r.ok ? r.text() : "").then(t => {
          if (!t.trim()) return;
          const base = `<base href="${esc(new URL(artUrl(a, "view"), location.href).href)}"><style>html,body{overflow:hidden!important;scrollbar-width:none}</style>`;
          const fr = document.createElement("iframe");
          fr.tabIndex = -1; fr.setAttribute("sandbox", ""); fr.setAttribute("aria-hidden", "true"); fr.title = "";
          fr.setAttribute("allow", "autoplay 'none'; microphone 'none'; camera 'none'");
          fr.srcdoc = /<head[^>]*>/i.test(t) ? t.replace(/<head[^>]*>/i, m => m + base) : base + t;
          fr.onload = () => fr.classList.add("ready");   // shown once drawn: no white box first
          pv.append(fr);
        }).catch(() => {});
      }
      else if ((a.kind === "doc" || a.kind === "code" || a.kind === "data") && a.size < 400000 && !/\.(pdf|docx|xlsx|db)$/i.test(a.name))
        fetch(artUrl(a)).then(r => r.ok ? r.text() : "").then(t => { if (t.trim()) pv.innerHTML = `<pre>${esc(t.slice(0, 900))}</pre>`; }).catch(() => {});
    }), { root: grid, rootMargin: "200px" });
    grid.querySelectorAll(".art").forEach(el => {
      io.observe(el);
      el.onclick = async () => {                     // its chat, with the file open in Files
        const a = shown[+el.dataset.i];
        $("#ag-dlg").close();
        if (S.id !== a.sid) { open(a.sid); try { await F.pre?.p; } catch (_) {} }
        setTimeout(() => showFile(a.path), 250);
      };
    });
  }
  $("#ag-arts").onclick = () => artifactsDialog();
  /* ---------- the agent's browser, live (harness/browser_live.py): a floating panel with its page refreshed a few
     times a second; "Take over" hands the page to the user (clicks, typing, scrolling go to it) and the agent's
     browser steps wait until "Hand back" ---------- */
  var LB = { sid: null, el: null, timer: 0, url: null, held: false, busy: false, again: false };   // var: open() may run before this line
  async function lbCheck() {                         // is a browser open in this chat? (cheap: no screenshot)
    const b = $("#ag-lb-btn"); if (!S.id) { b.hidden = true; return; }
    try { const r = await api(`/agent/api/sessions/${S.id}/browser`); b.hidden = !r.open; b.classList.toggle("on", !!LB.el);
      if (!r.open && LB.el) lbClose(); pvSync(r.open); pvPlace(); lbTabs(r.tabs); } catch (_) { b.hidden = true; pvSync(false); }
  }
  /* the agent's tabs, when it has more than one: a strip under the viewer's bar, the one it's in marked; tapped while
     you have control, the browser goes to that tab */
  function lbTabs(tabs) {
    const m = LB.el; if (!m) return;
    let st = m.querySelector(".lb-tabs");
    if (!tabs || tabs.length < 2) { st?.remove(); return; }
    if (!st) { st = frag(`<div class="lb-tabs" role="tablist"></div>`); m.querySelector(".lb-bar").after(st);
      st.onclick = e => { const b = e.target.closest("[data-tab]"); if (!b || b.classList.contains("on")) return;
        if (!LB.held) return toast("Take over to switch tabs");
        lbAct("tab", { n: +b.dataset.tab }).then(() => { lbCheck(); lbFrame(true); }); }; }
    const host = u => { try { return new URL(u).hostname.replace(/^www\./, ""); } catch (_) { return u || "New tab"; } };
    const html = tabs.map((t, i) => `<button type="button" role="tab" class="lb-tab${t.current ? " on" : ""}" aria-selected="${t.current}" data-tab="${i + 1}" title="${esc(t.title || t.url)}"><span>${esc(t.title || host(t.url))}</span></button>`).join("");
    if (st._html !== html) { st.innerHTML = st._html = html; }
  }
  /* while the chat has a browser open, a small live picture of it under the Browser button; a tap opens the viewer */
  var PV = { el: null, sid: null, seen: 0, url: null, timer: 0, busy: false };
  function pvSync(open) {
    const want = !!(S.id && open && !LB.el);          // whenever the Browser button shows, the viewer itself not open
    if (!want) {
      if (PV.el) { clearTimeout(PV.timer); PV.el.remove(); PV.el = null; if (PV.url) URL.revokeObjectURL(PV.url); PV.url = null; }
      return;
    }
    if (PV.el && PV.sid === S.id) return;
    pvSync(false);
    PV.sid = S.id; PV.seen = 0;
    const el = PV.el = frag(`<button type="button" class="bpv" title="The agent's browser: tap to watch or take over" aria-label="The agent's browser, live"><img alt=""></button>`);
    el.onclick = e => { if (el._dragged) { el._dragged = false; e.preventDefault(); return; } pvSync(false); lbOpen(); };
    pvDrag(el);
    root.append(el); pvPlace();
    pvFrame();
  }
  async function pvFrame() {
    clearTimeout(PV.timer); const el = PV.el; if (!el || PV.busy) return;
    if (document.hidden) { PV.timer = setTimeout(pvFrame, 1000); return; }
    PV.busy = true;
    let wait = 1000;
    try {
      const w = Math.round(300 * Math.min(devicePixelRatio || 1, 2));
      const r = await fetch(`/agent/api/sessions/${PV.sid}/browser/frame?w=${w}&seen=${PV.seen}`, { headers: key() ? { Authorization: "Bearer " + key() } : {} });
      if (r.status === 404) { PV.busy = false; return pvSync(false); }
      if (r.ok && PV.el === el) {
        const u = URL.createObjectURL(await r.blob()), img = el.querySelector("img");
        img.onload = () => { if (PV.url) URL.revokeObjectURL(PV.url); PV.url = u; el.classList.add("ready"); };
        img.src = u;
        PV.seen = +r.headers.get("X-Frame") || 0;
        wait = 400;                                       // a small picture: a few a second is plenty
      }
    } catch (_) {}
    PV.busy = false;
    if (PV.el === el) PV.timer = setTimeout(pvFrame, wait);
  }
  // moved out of the way by a drag (a tap still opens the viewer), and kept there on this device: its distance from the
  // window's right edge and top, held inside the window as it changes size
  function pvDrag(el) {
    let st = null;
    el.addEventListener("pointerdown", e => {
      if (e.button) return;
      const r = el.getBoundingClientRect();
      st = { x: e.clientX, y: e.clientY, l: r.left, t: r.top, on: false };
    });
    addEventListener("pointermove", e => {           // the whole window: a fast drag leaves the preview at once
      if (!st) return;
      const dx = e.clientX - st.x, dy = e.clientY - st.y;
      if (!st.on && Math.hypot(dx, dy) < 6) return;
      if (!st.on) { st.on = true; el.classList.add("moving"); }
      const l = Math.max(4, Math.min(innerWidth - el.offsetWidth - 4, st.l + dx)), t = Math.max(4, Math.min(innerHeight - el.offsetHeight - 4, st.t + dy));
      el.style.left = `${l}px`; el.style.right = "auto"; el.style.top = `${t}px`;
      e.preventDefault();
    });
    const end = () => {
      if (!st) return;
      if (st.on) {
        el._dragged = true; el.classList.remove("moving"); setTimeout(() => { el._dragged = false; });   // only the click right after
        const r = el.getBoundingClientRect();
        localStorage.setItem("ag-bpv-at", JSON.stringify({ right: Math.round(innerWidth - r.right), top: Math.round(r.top) }));
      }
      st = null;
    };
    addEventListener("pointerup", end); addEventListener("pointercancel", end);
    addEventListener("click", e => { if (el._dragged) { el._dragged = false; e.stopPropagation(); e.preventDefault(); } }, true);   // the click a drag ends with
  }
  function pvPlace() {                               // just under the Browser button, at the page's right edge, or where it was moved
    const el = PV.el, b = $("#ag-lb-btn"); if (!el || el.classList.contains("moving")) return;
    let at = null; try { at = JSON.parse(localStorage.getItem("ag-bpv-at") || "null"); } catch (_) {}
    if (at) {
      el.style.visibility = ""; el.style.left = "";
      el.style.right = `${Math.max(4, Math.min(innerWidth - el.offsetWidth - 4, at.right))}px`;
      el.style.top = `${Math.max(4, Math.min(innerHeight - el.offsetHeight - 4, at.top))}px`;
      return;
    }
    const r = b.getBoundingClientRect();
    if (b.hidden || !r.width) { el.style.visibility = "hidden"; return; }
    el.style.visibility = "";
    el.style.top = `${Math.round(r.bottom + 6)}px`;
    el.style.left = ""; el.style.right = "12px";      // against the page's right edge
  }
  addEventListener("resize", pvPlace);
  setInterval(pvPlace, 1000);                         // the header can change under it (a menu, the title's length)
  /* the viewer moved by its bar (not its buttons), out of the chat's way, and kept there on this device: its distance from
     the window's right and bottom edges, held inside the window; expanded, it fills the window as before */
  function lbPlace() {
    const m = LB.el; if (!m) return;
    let at = null; try { at = JSON.parse(localStorage.getItem("ag-lb-at") || "null"); } catch (_) {}
    if (m.classList.contains("big") || !at) { m.style.left = m.style.top = m.style.right = m.style.bottom = ""; return; }
    m.style.left = m.style.top = "";
    m.style.right = `${Math.max(4, Math.min(innerWidth - m.offsetWidth - 4, at.right))}px`;
    m.style.bottom = `${Math.max(4, Math.min(innerHeight - m.offsetHeight - 4, at.bottom))}px`;
  }
  addEventListener("resize", lbPlace);
  function lbMove(m) {
    const bar = m.querySelector(".lb-bar"); let st = null;
    bar.addEventListener("pointerdown", e => {
      if (e.button || e.target.closest("button") || m.classList.contains("big")) return;
      const r = m.getBoundingClientRect(); st = { x: e.clientX, y: e.clientY, l: r.left, t: r.top, on: false };
    });
    const move = e => {
      if (!st || LB.el !== m) return;
      const dx = e.clientX - st.x, dy = e.clientY - st.y;
      if (!st.on && Math.hypot(dx, dy) < 5) return;
      if (!st.on) { st.on = true; m.classList.add("moving"); }
      const l = Math.max(4, Math.min(innerWidth - m.offsetWidth - 4, st.l + dx)), t = Math.max(4, Math.min(innerHeight - m.offsetHeight - 4, st.t + dy));
      m.style.right = m.style.bottom = "auto"; m.style.left = `${l}px`; m.style.top = `${t}px`;
      e.preventDefault();
    };
    const end = () => {
      if (!st) return;
      if (st.on) {
        m.classList.remove("moving");
        const r = m.getBoundingClientRect();
        localStorage.setItem("ag-lb-at", JSON.stringify({ right: Math.round(innerWidth - r.right), bottom: Math.round(innerHeight - r.bottom) }));
        lbPlace();
      }
      st = null;
    };
    addEventListener("pointermove", move); addEventListener("pointerup", end); addEventListener("pointercancel", end);
    m._unmove = () => { removeEventListener("pointermove", move); removeEventListener("pointerup", end); removeEventListener("pointercancel", end); };
  }
  /* resized from its top-left corner (it's held by its right and bottom edges): the width changes and the height
     follows the page's own shape; kept on this device */
  function lbSize(m) {
    const h = m.querySelector(".lb-size"); let st = null;
    const w0 = +localStorage.getItem("ag-lb-w") || 0;
    if (w0) m.style.width = `${Math.min(w0, innerWidth - 16)}px`;
    h.addEventListener("pointerdown", e => {
      if (e.button || m.classList.contains("big")) return;
      e.preventDefault(); e.stopPropagation();
      const r = m.getBoundingClientRect();
      // pinned where it is now, by its right and bottom edges, so the corner follows the pointer
      m.style.left = m.style.top = "";
      m.style.right = `${Math.round(innerWidth - r.right)}px`; m.style.bottom = `${Math.round(innerHeight - r.bottom)}px`;
      st = { x: e.clientX, w: r.width, right: innerWidth - r.right, bottom: innerHeight - r.bottom };
      m.classList.add("sizing");
    });
    const move = e => {
      if (!st || LB.el !== m) return;
      const w = Math.max(300, Math.min(innerWidth - st.right - 8, st.w + (st.x - e.clientX)));
      m.style.width = `${Math.round(w)}px`;
      if (m.getBoundingClientRect().top < 8) m.style.width = `${Math.round(w - (8 - m.getBoundingClientRect().top) * 1.4)}px`;   // not past the top
      e.preventDefault();
    };
    const end = () => {
      if (!st) return;
      st = null; m.classList.remove("sizing");
      localStorage.setItem("ag-lb-w", String(Math.round(m.getBoundingClientRect().width)));
      const r = m.getBoundingClientRect();
      localStorage.setItem("ag-lb-at", JSON.stringify({ right: Math.round(innerWidth - r.right), bottom: Math.round(innerHeight - r.bottom) }));
      lbFrame(true);                                  // a frame drawn for the new size
    };
    addEventListener("pointermove", move); addEventListener("pointerup", end); addEventListener("pointercancel", end);
    const un = m._unmove; m._unmove = () => { un?.(); removeEventListener("pointermove", move); removeEventListener("pointerup", end); removeEventListener("pointercancel", end); };
  }
  function lbBig(on) {                               // over everything, as a picture opens; still live, still takes over
    const m = LB.el; if (!m) return;
    m.classList.toggle("big", on); lbPlace();
    const b = m.querySelector("[data-lb=big]");
    b.title = b.ariaLabel = on ? "Make it small again" : "Expand";
    b.innerHTML = on ? `<svg viewBox="0 0 16 16"><path d="M13.5 6.5h-4v-4M2.5 9.5h4v4M9.5 6.5 14 2M6.5 9.5 2 14"/></svg>`
                     : `<svg viewBox="0 0 16 16"><path d="M9.5 2.5h4v4M6.5 13.5h-4v-4M13.5 2.5 9 7M2.5 13.5 7 9"/></svg>`;
    if (on && !LB.back) {
      const bd = LB.back = document.createElement("div"); bd.className = "lb-back"; bd.onclick = () => lbBig(false);
      root.append(bd);
      LB.esc = e => { if (e.key === "Escape" && !LB.held) lbBig(false); }; addEventListener("keydown", LB.esc);
    } else if (!on && LB.back) { LB.back.remove(); LB.back = null; removeEventListener("keydown", LB.esc); }
    lbFrame(true);                                    // the next frame at the new size
  }
  function lbClose() { if (LB.back) lbBig(false); clearTimeout(LB.timer); if (LB.held) lbAct("release"); const was = !!LB.el; LB.el?._unmove?.(); LB.el?.remove(); LB.el = null; LB.held = false; $("#ag-lb-btn").classList.remove("on"); if (was) setTimeout(() => lbCheck(), 200); }   // the small preview back
  let lbQ = Promise.resolve();                       // one at a time, in order: a click, then the letters typed after it
  function lbAct(act, extra = {}) { return (lbQ = lbQ.then(() => lbSend(act, extra))); }
  async function lbSend(act, extra) {
    try { const r = await api(`/agent/api/sessions/${LB.sid}/browser`, { act, ...extra }); if (!r.ok) toast(r.error || "The browser didn't take it"); else if ("held" in r) lbHeld(r.held); }
    catch (x) { toast(x.message); }
    lbFrame(true);
  }
  function lbHeld(on) {
    LB.held = on; const m = LB.el; if (!m) return;
    m.classList.toggle("held", on);
    m.querySelector("[data-lb=hold]").textContent = on ? "Hand back" : "Take over";
    m.querySelector(".lb-note").textContent = on ? "You have the browser: the agent waits until you hand it back" : "Watching the agent's browser";
    if (on) m.querySelector(".lb-screen").focus();
  }
  async function lbFrame(now) {
    clearTimeout(LB.timer); const m = LB.el; if (!m) return;
    if (LB.busy) { LB.again = true; return; }          // one request at a time: the next goes the moment this one lands
    if (!now && document.hidden) { LB.timer = setTimeout(lbFrame, 1000); return; }
    LB.busy = true;
    try {
      const w = Math.round((m.querySelector(".lb-screen").clientWidth || 560) * Math.min(devicePixelRatio || 1, 2));
      const r = await fetch(`/agent/api/sessions/${LB.sid}/browser/frame?w=${w}&seen=${LB.seen || 0}`, { headers: key() ? { Authorization: "Bearer " + key() } : {} });
      if (r.status === 404) { LB.busy = false; lbClose(); lbCheck(); return; }   // not left "busy": the next viewer would wait forever
      if (r.ok) {
        const u = URL.createObjectURL(await r.blob()), img = m.querySelector(".lb-screen img");
        img.onload = () => { if (LB.url) URL.revokeObjectURL(LB.url); LB.url = u; m.classList.add("ready");
          if (img.naturalWidth) m.querySelector(".lb-screen").style.aspectRatio = `${img.naturalWidth} / ${img.naturalHeight}`; };   // the page's own shape
        img.src = u;
        const d = v => { try { return decodeURIComponent(v || ""); } catch (_) { return v || ""; } };
        m.querySelector(".lb-url").textContent = d(r.headers.get("X-Url")).replace(/^https?:\/\//, "") || "about:blank";
        m.querySelector(".lb-url").title = d(r.headers.get("X-Title"));
        const held = r.headers.get("X-Held") === "1"; if (held !== LB.held) lbHeld(held);
        LB.seen = +r.headers.get("X-Frame") || 0;     // the server holds the next request until a newer frame
      }
    } catch (_) {}
    LB.busy = false;
    if (LB.again) { LB.again = false; return lbFrame(true); }
    if (LB.el) LB.timer = setTimeout(lbFrame, 30);      // back to back: about as fast as the page can be captured
  }
  function lbOpen() {
    if (LB.el) return lbClose();
    LB.sid = S.id; LB.seen = 0; LB.busy = false; LB.again = false;   // a new viewer: nothing of an old one's in flight
    const m = LB.el = document.createElement("div");
    m.className = "lb-pop"; m.setAttribute("role", "dialog"); m.setAttribute("aria-label", "The agent's browser");
    m.innerHTML = `<div class="lb-bar"><button class="ib" data-lb="back" title="Back" aria-label="Back"><svg viewBox="0 0 16 16"><path d="M10 3.5 5.5 8l4.5 4.5"/></svg></button>
        <span class="lb-url"></span><button class="btn sm" data-lb="hold">Take over</button>
        <span class="lb-tools"><button class="ib" data-lb="big" title="Expand" aria-label="Expand"><svg viewBox="0 0 16 16"><path d="M9.5 2.5h4v4M6.5 13.5h-4v-4M13.5 2.5 9 7M2.5 13.5 7 9"/></svg></button><button class="ib" data-lb="close" title="Close" aria-label="Close"><svg viewBox="0 0 16 16"><path d="m4 4 8 8M12 4l-8 8"/></svg></button></span></div>
      <div class="lb-screen" tabindex="0"><img alt="The agent's browser"><span class="lb-spin">${LOGO_SPIN}</span></div><div class="lb-note">Watching the agent's browser</div>`;
    m.append(frag(`<span class="lb-size" title="Drag to resize" aria-hidden="true"></span>`));
    root.append(m); $("#ag-lb-btn").classList.add("on");
    lbMove(m); lbSize(m); lbPlace(); lbCheck();   // its tabs at once
    const scr = m.querySelector(".lb-screen"), img = scr.querySelector("img");
    m.querySelector(".lb-bar").onclick = e => {
      const b = e.target.closest("[data-lb]")?.dataset.lb;
      if (b === "big") lbBig(!m.classList.contains("big")); else if (b === "close") lbClose(); else if (b === "hold") lbAct(LB.held ? "release" : "hold"); else if (b === "back") { if (!LB.held) return toast("Take over first"); lbAct("back"); }
    };
    // a press and release in one spot on the frame: a click at that point of the page (not the click event, which a
    // phone's browser may not send for a picture)
    let down = null;
    img.addEventListener("pointerdown", e => { if (!e.button) down = { x: e.clientX, y: e.clientY }; });
    img.addEventListener("pointerup", e => {
      if (!down || Math.hypot(e.clientX - down.x, e.clientY - down.y) > 8) { down = null; return; }
      down = null; lbTap(e);
    });
    const lbTap = e => {
      if (!LB.held) return toast("Take over to click in it");
      const r = img.getBoundingClientRect(), k = Math.min(r.width / (img.naturalWidth || r.width), r.height / (img.naturalHeight || r.height));
      const w = (img.naturalWidth || r.width) * k, h = (img.naturalHeight || r.height) * k;   // the page as drawn (contain)
      const x = (e.clientX - r.left - (r.width - w) / 2) / w, y = (e.clientY - r.top - (r.height - h) / 2) / h;
      if (x < 0 || y < 0 || x > 1 || y > 1) return;   // the bars around it
      lbAct("click", { x, y });
    };
    let wheel = 0, wt = 0;
    scr.onwheel = e => { if (!LB.held) return; e.preventDefault(); wheel += e.deltaY; clearTimeout(wt); wt = setTimeout(() => { lbAct("scroll", { dy: wheel }); wheel = 0; }, 120); };
    let buf = "", bt = 0;                             // typed letters go as text, in a burst; the other keys as keys
    const flush = () => { if (buf) { lbAct("text", { text: buf }); buf = ""; } };
    scr.onkeydown = e => {
      if (!LB.held) return;
      if (e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) { e.preventDefault(); buf += e.key; clearTimeout(bt); bt = setTimeout(flush, 150); return; }
      const named = { Enter: 1, Backspace: 1, Tab: 1, Escape: 1, ArrowUp: 1, ArrowDown: 1, ArrowLeft: 1, ArrowRight: 1, Delete: 1, Home: 1, End: 1, PageUp: 1, PageDown: 1 };
      if (named[e.key] || ((e.ctrlKey || e.metaKey) && e.key.length === 1)) {
        e.preventDefault(); flush();
        lbAct("key", { keys: [(e.ctrlKey || e.metaKey) && "ctrl", e.shiftKey && e.key.length > 1 && "shift", e.key].filter(Boolean).join("+") });
      }
    };
    lbFrame(true);
  }
  $("#ag-lb-btn").onclick = () => lbOpen();
  setInterval(() => { if (!document.hidden) lbCheck(); }, 4000);
  $("#ag-dreams").onclick = async e => {
    if (DD.now?.running && DD.now.id) return open(DD.now.id, true);     // peek in on it while it works
    const fresh = DD.pieces.filter(p => !p.seen);
    if (fresh.length === 1) return dreamPiece(fresh[0].id);
    dreamsDialog();
  };
  function helpDialog() {
    dialog(`<h3>Basalt+ Agent</h3><div class="md" style="font-size:14px">${mdRender(`The agent reads, searches and edits files, runs commands (also in the background), searches and fetches the web, plans, keeps a todo list and hands work to subagents. It works in the session's folder, or in a sandbox.

**Modes**: *Ask first* asks before edits and commands; *Accept edits* edits freely and asks before commands; *Auto* asks nothing; *Plan* only investigates, then proposes a plan.

**Keys**: Enter sends, Shift+Enter adds a line, Esc stops, / for commands.

Messages sent while it works join at its next step. Reloading the page, or opening it on another device, shows the session exactly where it is.

**Commands**: ${COMMANDS.map(c => "`" + c[0] + "`").join(" ")}`)}</div><div class="acts"><button class="btn" data-close>Close</button></div>`);
  }
  function exportMd() {
    const out = [`# ${S.meta.title || "Session"}`, ""];
    for (const e of S.events) {
      if (e.kind === "user") out.push(`**You:** ${e.text}`, "");
      else if (e.kind === "assistant") for (const b of e.content || []) {
        if (b.type === "text" && b.text) out.push(unsaid(b.text), "");
        else if (b.type === "tool_use") out.push(`> ${b.name}: ${summary(b.name, b.input)}`, "");
      }
    }
    return out.join("\n");
  }
  const COPY_IC = `<svg viewBox="0 0 16 16"><rect x="5.5" y="5.5" width="8" height="8" rx="1.5"/><path d="M10.5 3.5v-.5c0-.8-.7-1.5-1.5-1.5H4c-.8 0-1.5.7-1.5 1.5v5c0 .8.7 1.5 1.5 1.5h.5"/></svg>`;
  const copyLine = v => `<div class="set-code"><code>${esc(v)}</code><button type="button" class="ib" data-copy="${esc(v)}" title="Copy" aria-label="Copy ${esc(v)}">${COPY_IC}</button></div>`;
  function phoneHtml() {
    const links = info.addresses || [];
    if (!links.length) return `<p class="set-note">This machine has no Tailscale address, so other devices can't reach it.</p>`;
    return `<div class="set-card ph-card">${`<div class="qr" id="ag-qr"></div>`}<div class="ph-t"><b>Scan with your phone's camera</b>
        <span class="set-note">Or open a link below on any device in your tailnet${info.key_required ? ". It asks for the Basalt API key" : ""}.</span>
        ${links.map(copyLine).join("")}</div></div>`;
  }

  // ---------- the sidebar ----------
  $("#ag-sessions").addEventListener("click", e => {
    const b = e.target.closest("[data-sid]"); if (!b) return;
    const q = $("#ag-filter").value.trim();
    if (q && b.classList.contains("found")) { if (b.dataset.sid !== S.id) open(b.dataset.sid, true); findGo(b.dataset.sid, q, +b.dataset.nth); }
    else { window.CSS?.highlights?.delete("ag-find"); window.CSS?.highlights?.delete("ag-find-cur"); open(b.dataset.sid, true); }
  });
  $("#ag-filter").addEventListener("input", () => { picked = null; findInChats(); drawSessions(); });
  $("#ag-filter").addEventListener("keydown", e => {
    const rows = [...$("#ag-sessions").querySelectorAll("[data-sid]")];
    const at = rows.findIndex(r => r.dataset.sid === picked);
    const go = i => {
      picked = rows.length ? rows[(i + rows.length) % rows.length].dataset.sid : null;
      rows.forEach(r => r.classList.toggle("kb", r.dataset.sid === picked));
      rows.find(r => r.dataset.sid === picked)?.scrollIntoView({ block: "nearest" });
    };
    if (e.key === "ArrowDown") { e.preventDefault(); go(at < 0 ? 0 : at + 1); }
    else if (e.key === "ArrowUp") { e.preventDefault(); go(at < 0 ? rows.length - 1 : at - 1); }
    else if (e.key === "Enter") {
      e.preventDefault();
      if (!picked && matchMedia("(pointer: coarse)").matches) { e.target.blur(); return; }   // a phone: Enter puts the keyboard away, the results stay
      const id = picked || rows[0]?.dataset.sid;
      if (id) { picked = null; e.target.value = ""; e.target.blur(); open(id, true); }
    } else if (e.key === "Escape") { picked = null; e.target.value = ""; drawSessions(); e.target.blur(); }
  });
  $("#ag-filter").addEventListener("blur", () => { picked = null; $("#ag-sessions").querySelectorAll(".kb").forEach(r => r.classList.remove("kb")); });
  $("#ag-new").onclick = () => open(null, true);           // the start page: a folder, or a sandbox
  $("#ag-starts").addEventListener("click", e => {
    const b = e.target.closest("button"); if (!b) return;
    if (b.hasAttribute("data-sandbox")) setWhere({ access: "sandbox", folders: accessOf(where).folders });
    else if (b.hasAttribute("data-open-folder")) pickFolder(accessOf(where).folders[0], d => setWhere({ access: "folders", folders: [d] }));
  });
  /* on a wide screen the sidebar can be hidden (and stays so); the ☰ button brings it back. On a narrow one it slides over */
  const wide = () => innerWidth > 860;
  /* a side panel slides in or out from its edge. Beside the chat, its margin goes from minus its width to nothing, so
     the chat narrows or widens with it; over the chat (a narrow screen), it slides across. Under reduced motion, at once */
  const calm = matchMedia("(prefers-reduced-motion: reduce)");
  function slide(el, edge, show, done) {
    if (el._slide) { el._slide.onfinish = null; el._slide.cancel(); el._slide = null; }   // a quick second click wins
    if (calm.matches || !el.offsetWidth) { done && done(); return; }
    const w = el.offsetWidth, over = /absolute|fixed/.test(getComputedStyle(el).position);
    const out = over ? { transform: `translateX(${edge === "left" ? -100 : 100}%)` } : { [edge === "left" ? "marginLeft" : "marginRight"]: `-${w}px`, opacity: .4 };
    const at = over ? { transform: "none" } : { [edge === "left" ? "marginLeft" : "marginRight"]: "0px", opacity: 1 };
    const a = el.animate(show ? [out, at] : [at, out], { duration: 240, easing: "cubic-bezier(.2,.7,.2,1)", fill: show ? "none" : "forwards" });
    el._slide = a;
    a.onfinish = () => { el._slide = null; done && done(); if (!show) a.cancel(); };
  }
  function sideHidden(on) {
    const side = document.querySelector(".ag .side");
    if (on && side && !root.classList.contains("side-hidden") && !side._closing) {
      side._closing = true; slide(side, "left", false, () => { side._closing = false; sideHidden2(true); }); return;
    }
    if (!on && side && side._closing) { side._closing = false; slide(side, "left", true); return; }   // reopened mid-close
    sideHidden2(on);
    if (!on && side) slide(side, "left", true);
  }
  function sideToggle() {          // mid-close counts as hidden: the click brings it back
    const side = document.querySelector(".ag .side");
    sideHidden(!(root.classList.contains("side-hidden") || (side && side._closing)));
  }
  function sideHidden2(on) {
    root.classList.toggle("side-hidden", on);
    try { localStorage.setItem("agent.side", on ? "hidden" : "shown"); } catch (_) {}
    menuTitle();
  }
  function menuTitle() {
    const t = !wide() ? "Sessions" : root.classList.contains("side-hidden") ? "Show the sidebar (Ctrl B)" : "Hide the sidebar (Ctrl B)";
    $("#ag-menu").title = t; $("#ag-menu").setAttribute("aria-label", t);
  }
  addEventListener("resize", menuTitle);
  try { if (localStorage.getItem("agent.side") === "hidden") root.classList.add("side-hidden"); } catch (_) {}
  menuTitle();
  document.addEventListener("keydown", e => {
    if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "b" && active && wide()) {
      e.preventDefault(); sideToggle();
    }
  });
  // wide: the sidebar shown or hidden (Ctrl B too); narrow: it slides in over the chat
  $("#ag-load-retry").onclick = () => { S.tries?.lines.push("Try again tapped"); S.stream?.kick(); };
  $("#ag-menu").onclick = () => { if (wide()) { sideToggle(); return; } root.classList.add("side-open"); $("#ag-scrim").hidden = false; };
  $("#ag-scrim").onclick = () => { root.classList.remove("side-open"); $("#ag-scrim").hidden = true; };
  document.addEventListener("keydown", e => {
    if (!active) return;
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); $("#ag-filter").focus(); }
  });
  // a phone back from sleep: the streams reconnect at once rather than at their next timeout
  document.addEventListener("visibilitychange", () => { if (active && !document.hidden) { S.stream?.kick(); listStream?.kick(); } });

  // ---------- start and stop ----------
  let active = false, loaded = null, ready = null;
  /* the page shows the view once it has drawn the real thing (the session list, and the open session's log), so a
     reload goes from blank to whole, never through half-drawn states */
  function drawn() { if (ready) { const f = ready; ready = null; requestAnimationFrame(() => requestAnimationFrame(f)); } }
  async function start(done) {
    active = true;
    setTimeout(focusInput, 80);
    requestAnimationFrame(() => S.id ? lava.dim() : lava.on());
    ready = done || null;
    if (ready) setTimeout(drawn, 1200);
    if (!loaded) loaded = api("/agent/api/info").then(x => {
      info = x;
      if (info.models_error) toast("Basalt+ is not answering: " + info.models_error);
      if (S.id) setMeta(S.meta); else drawStarts();       // the parts that needed it: model names, the home folder
    }, x => toast(x.message));
    if (!listStream) followList();                         // all at once: the list, the session and the info
    loadProcs();
    // every 5 s; every 2 s while an agent works, so its card keeps up with its steps
    let procAt = 0;
    if (!procTimer) procTimer = setInterval(() => { if (active && !document.hidden && (agentsNow.length || Date.now() - procAt > 4900)) { procAt = Date.now(); loadProcs(); } }, 2000);
    if (!infoTimer) infoTimer = setInterval(() => {       // a model reloaded with another context shows it
      if (!active || document.hidden) return;
      api("/agent/api/info").then(x => { info = x; if (S.id) setMeta(S.meta); }, () => {});
    }, 30000);
    routeFromPath();
    fit();
  }
  function stop() {               // the view hides: no streams while nobody looks; the agent keeps working
    active = false;
    if (live.on) live.stop();     // live voice is a conversation on this page: another page ends it (mic and speech)
    fit();
    lava.off();
    listStream?.stop(); listStream = null;
    S.stream?.stop(); S.stream = null;
    root.querySelector(".pop")?.remove();
    if ($("#ag-dlg").open) $("#ag-dlg").close();
  }
  // phones: the view is sized to the part of the screen really visible (the browser's visual viewport), kept current. When
  // the keyboard opens the view shrinks so the box sits just above it; when it closes the view grows back. iOS may leave
  // that visible part shifted after the keyboard goes (with the page's own scroll still 0): it is put back to the top.
  // which chat is on screen, told to the agent every 20 seconds: it sends no phone notification for that one
  let viewingId = null;
  function viewingTick() {
    const now = active && !document.hidden && S.id ? S.id : null;
    if (viewingId && viewingId !== now) api(`/agent/api/sessions/${viewingId}/viewing`, { on: false }).catch(() => {});
    if (now) api(`/agent/api/sessions/${now}/viewing`, { on: true }).catch(() => {});
    viewingId = now;
  }
  setInterval(viewingTick, 20000);
  document.addEventListener("visibilitychange", viewingTick);
  const vv = window.visualViewport;
  let fitT = 0;
  function fit() {
    if (!vv) return;
    const de = document.documentElement;
    if (!active || innerWidth > 860) { de.style.removeProperty("--ag-vh"); return; }
    de.style.setProperty("--ag-vh", Math.round(vv.height) + "px");
    cancelAnimationFrame(fitT);
    fitT = requestAnimationFrame(() => { if (vv.offsetTop > 0 || scrollY > 0) scrollTo(0, 0); });
  }
  vv?.addEventListener("resize", fit);
  vv?.addEventListener("scroll", fit);
  addEventListener("scroll", fit, { passive: true });
  addEventListener("resize", fit);
  document.addEventListener("focusout", () => setTimeout(fit, 60));
  return { start, stop, route: () => { if (active) routeFromPath(); } };
  }

  let app = null;
  return {
    mount(el) { el.classList.add("ag"); el.innerHTML = TEMPLATE; app = boot(el); },
    start(done) { return app && app.start(done); },
    stop() { app && app.stop(); },
    route() { app && app.route(); },
  };
})();
