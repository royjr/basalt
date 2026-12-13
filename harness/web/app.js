"use strict";
/* Basalt+ Agent, the web app. One page: the sessions on the left, the conversation on the right.

   A session is followed over one server-sent event stream (/api/sessions/ID/stream?after=N): the log after event N,
   then a snapshot of what is under way (the reply being written, the output of running commands), then everything as
   it happens. The page keeps the number of the last event it has, so a reload, a phone that slept or a dropped
   connection picks up exactly where it was: nothing is lost and nothing shows twice. */
(function () {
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
  const TOOL_ICON = { Read: "file", Write: "edit", Edit: "edit", MultiEdit: "edit", ApplyPatch: "edit", Glob: "search", Grep: "search",
    Bash: "term", BashOutput: "term", KillShell: "term", Wait: "pause", WebFetch: "globe", WebSearch: "globe", Task: "agent",
    TodoWrite: "list", AskUserQuestion: "q", ExitPlanMode: "list", Skill: "gear", Cd: "folder", Worktree: "folder",
    SessionSearch: "search", SessionRead: "file", RenameSession: "edit" };
  const MODES = { default: "Ask first", acceptEdits: "Accept edits", auto: "Auto", plan: "Plan" };
  const MODE_ORDER = ["default", "acceptEdits", "auto", "plan"];

  // ---------- the key and the API ----------
  (function takeKey() {
    const m = location.hash.match(/key=([\w-]+)/);
    if (m) {
      try { localStorage.setItem("agent.key", m[1]); } catch (_) {}
      history.replaceState(null, "", location.pathname + location.search);
    }
  })();
  const key = () => { try { return localStorage.getItem("agent.key") || ""; } catch (_) { return ""; } };
  const hdrs = (json) => ({ ...(json ? { "Content-Type": "application/json" } : {}), ...(key() ? { Authorization: `Bearer ${key()}` } : {}) });
  async function api(path, body, method) {
    const r = await fetch(path, { method: method || (body === undefined ? "GET" : "POST"), headers: hdrs(body !== undefined),
      body: body === undefined ? undefined : JSON.stringify(body) });
    if (r.status === 401) { askKey(); throw new Error("this device needs the key"); }
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || `HTTP ${r.status}`);
    return j;
  }
  function askKey() {
    if ($("#dlg").open) return;
    dialog(`<h3>Pair this device</h3>
      <p class="dim" style="margin:0">This agent asks other devices for a key (it was started with <code>--require-key</code>). Open the pairing link from the machine running Basalt+ (its <b>Open on another device</b> button), or paste the key from <code>~/.basalt/agent/key</code>.</p>
      <input type="text" id="k" placeholder="Key" autocomplete="off" spellcheck="false">
      <div class="acts"><button class="btn primary" id="k-ok">Connect</button></div>`);
    $("#k-ok").onclick = () => { try { localStorage.setItem("agent.key", $("#k").value.trim()); } catch (_) {} location.reload(); };
  }

  /* A server-sent event stream over fetch (so the key can go in a header), reconnecting by itself: `url()` is asked
     again for each attempt, so a session stream resumes after the last event it has. */
  function stream(url, onEvent, onState) {
    let stopped = false, ctrl = null, tries = 0;
    async function run() {
      while (!stopped) {
        ctrl = new AbortController();
        try {
          const r = await fetch(url(), { headers: hdrs(false), signal: ctrl.signal, cache: "no-store" });
          if (r.status === 401) { askKey(); return; }
          if (!r.ok || !r.body) throw new Error(`HTTP ${r.status}`);
          tries = 0;
          onState && onState(true);
          const rd = r.body.getReader(), dec = new TextDecoder();
          let buf = "";
          for (;;) {
            const { value, done } = await rd.read();
            if (done) break;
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
        }
        if (stopped) return;
        onState && onState(false);
        tries++;
        await new Promise(r => setTimeout(r, Math.min(4000, 300 * tries)));
      }
    }
    run();
    return { stop() { stopped = true; ctrl && ctrl.abort(); }, kick() { ctrl && ctrl.abort(); } };
  }

  // ---------- state ----------
  let info = { models: [] }, sessions = [], current = null, listStream = null;
  // the session on screen
  const S = { id: null, meta: {}, events: [], last: -1, els: new Map(), cards: new Map(), draft: new Map(), live: {}, stream: null, busy: false };

  // ---------- markdown ----------
  let md = null;
  function mdRender(text) {
    if (!md && typeof marked !== "undefined") {
      md = new marked.Marked({ gfm: true, breaks: false });
      md.use({ renderer: { html(t) { return esc(t.text || t.raw || ""); },
        link(t) { const href = esc(t.href || ""); const safe = /^(https?:|mailto:|#|\/)/i.test(t.href || "");
          return safe ? `<a href="${href}" target="_blank" rel="noopener noreferrer">${this.parser.parseInline(t.tokens)}</a>` : this.parser.parseInline(t.tokens); },
        image(t) { return esc(`[image: ${t.text || t.href}]`); } } });
    }
    if (!md) return `<p>${esc(text).replace(/\n/g, "<br>")}</p>`;
    try { return md.parse(text || ""); } catch (_) { return `<p>${esc(text)}</p>`; }
  }
  function decorate(el) {
    el.querySelectorAll("pre").forEach(pre => {
      if (pre.querySelector(".copy")) return;
      const b = document.createElement("button");
      b.className = "copy"; b.textContent = "Copy"; b.type = "button";
      b.onclick = () => copy(pre.innerText.replace(/Copy$/, "")).then(() => { b.textContent = "Copied"; setTimeout(() => b.textContent = "Copy", 1200); });
      pre.append(b);
    });
  }
  async function copy(text) {
    try { await navigator.clipboard.writeText(text); return true; }
    catch (_) { const t = document.createElement("textarea"); t.value = text; document.body.append(t); t.select(); document.execCommand("copy"); t.remove(); return true; }
  }
  function toast(msg) {
    const t = $("#toast"); t.textContent = msg; t.hidden = false;
    clearTimeout(toast.t); toast.t = setTimeout(() => t.hidden = true, 2600);
  }
  function dialog(html) { $("#dlg-body").innerHTML = html; if (!$("#dlg").open) $("#dlg").showModal(); }
  $("#dlg").addEventListener("click", e => { if (e.target === $("#dlg") || e.target.closest("[data-close]")) $("#dlg").close(); });

  // ---------- the top bar ----------
  function drawNav() {
    const b = `${location.protocol}//${location.hostname}:8080/`;
    $("#nav").innerHTML = `<a href="${b}">Console</a><a href="${b}api-monitor">Requests</a><a href="${b}models">Models</a><a href="./" aria-current="page">Agent</a>`;
  }

  // ---------- the session list ----------
  function drawSessions() {
    const f = $("#filter").value.trim().toLowerCase();
    const list = sessions.filter(s => !s.archived && (!f || `${s.title} ${s.cwd} ${s.preview}`.toLowerCase().includes(f)));
    const groups = new Map();
    for (const s of list) {
      const g = s.sandbox ? "Sandbox" : s.cwd || "?";
      if (!groups.has(g)) groups.set(g, []);
      groups.get(g).push(s);
    }
    const dot = s => s.state !== "idle" ? (s.waiting ? "wait" : "busy") : "";
    $("#sessions").innerHTML = [...groups].map(([g, ss]) => `<div class="grp" title="${esc(g)}">${g === "Sandbox" ? "Sandbox" : `<span>${esc(base(g))}</span>`}</div>` +
      ss.map(s => `<button class="si" data-sid="${esc(s.id)}" aria-current="${s.id === S.id}">
        <span class="dot ${dot(s)}"></span><span class="b"><span class="t">${esc(s.title || "New session")}</span>
        <span class="p">${esc(s.waiting ? "Waiting for you" : s.state !== "idle" ? "Working…" : s.preview || "")}</span></span></button>`).join("")).join("")
      || `<p class="dim" style="padding:10px;font-size:13px">${f ? "No session matches." : "No sessions yet."}</p>`;
  }
  function followList() {
    listStream = stream(() => "api/stream", ev => {
      if (ev.kind === "hello") sessions = ev.sessions;
      else if (ev.kind === "session") {
        const i = sessions.findIndex(s => s.id === ev.session.id);
        if (i >= 0) sessions[i] = ev.session; else sessions.unshift(ev.session);
        sessions.sort((a, b) => (b.updated || 0) - (a.updated || 0));
      } else if (ev.kind === "deleted") sessions = sessions.filter(s => s.id !== ev.id);
      drawSessions();
      if (!S.id) drawStarts();
    }, ok => { $("#conn").hidden = ok; $("#conn").textContent = ok ? "" : "reconnecting…"; });
  }

  // ---------- welcome and new sessions ----------
  function recentFolders() {
    const seen = new Set(), out = [];
    for (const s of sessions) if (!s.sandbox && s.cwd && !seen.has(s.cwd)) { seen.add(s.cwd); out.push(s.cwd); }
    return out;
  }
  function drawStarts() {
    const rec = recentFolders().slice(0, 4);
    $("#starts").innerHTML = rec.map(f => `<button class="start" data-start="${esc(f)}"><span class="ic">${I.folder}</span><span style="min-width:0"><b>${esc(base(f))}</b><span>${esc(f)}</span></span></button>`).join("")
      + `<button class="start" data-open-folder><span class="ic">${I.folder}</span><span><b>Open a folder…</b><span>Work in a project on this machine</span></span></button>
         <button class="start" data-sandbox><span class="ic">${I.box}</span><span><b>Sandbox</b><span>A scratch workspace, isolated from the rest of the machine</span></span></button>`;
  }
  async function newSession(opts) {
    const model = opts.model || localStorage.getItem("agent.model") || "";
    const { session } = await api("api/sessions", { cwd: opts.cwd, sandbox: !!opts.sandbox, mode: opts.mode || localStorage.getItem("agent.mode") || "default", model: model || null });
    if (!sessions.some(s => s.id === session.id)) sessions.unshift(session);
    open(session.id, true);
    setTimeout(() => $("#input").focus(), 50);
  }
  function newDialog(startPath) {
    let path = startPath || recentFolders()[0] || info.home, sandbox = false;
    dialog(`<h3>New session</h3>
      <div class="seg"><button data-k="folder" aria-pressed="true">Folder</button><button data-k="sandbox" aria-pressed="false">Sandbox</button></div>
      <div id="nd-folder" style="display:flex;flex-direction:column;gap:10px;min-height:0">
        <div class="recent">${recentFolders().slice(0, 8).map(f => `<button data-go="${esc(f)}" title="${esc(f)}">${esc(base(f))}</button>`).join("")}</div>
        <div class="fs"><div class="fs-path"><button class="ib" data-up title="Up">↑</button><input id="nd-path" spellcheck="false"></div><div class="fs-list" id="nd-list"></div></div>
      </div>
      <p id="nd-sandbox" class="dim" hidden style="margin:0">An empty folder only this session uses, seen as <code>/work</code>. Commands run isolated from the rest of the machine; the network works.</p>
      <div class="row"><label style="flex:1">Mode<select id="nd-mode">${MODE_ORDER.map(m => `<option value="${m}">${MODES[m]}</option>`).join("")}</select></label>
        <label style="flex:1.4">Model<select id="nd-model">${modelOptions()}</select></label></div>
      <div class="acts"><button class="btn" data-close>Cancel</button><button class="btn primary" id="nd-go">Start</button></div>`);
    $("#nd-mode").value = localStorage.getItem("agent.mode") || "default";
    $("#nd-model").value = localStorage.getItem("agent.model") || "";
    const load = async p => {
      try {
        const r = await api(`api/fs?path=${encodeURIComponent(p)}`);
        path = r.path; $("#nd-path").value = r.path;
        $("#nd-list").innerHTML = (r.git ? `<p class="dim" style="font-size:12px;margin:8px 12px">git repository</p>` : "") +
          r.dirs.map(d => `<button data-dir="${esc(d)}">${I.folder}${esc(d)}</button>`).join("") || `<p class="dim" style="margin:12px">No folders inside.</p>`;
      } catch (e) { toast(e.message); }
    };
    load(path);
    const body = $("#dlg-body");
    body.onclick = e => {
      const t = e.target.closest("button"); if (!t) return;
      if (t.dataset.k) { sandbox = t.dataset.k === "sandbox"; body.querySelectorAll(".seg button").forEach(b => b.setAttribute("aria-pressed", b === t));
        $("#nd-folder").hidden = sandbox; $("#nd-sandbox").hidden = !sandbox; }
      else if (t.dataset.dir) load(path.replace(/\/$/, "") + "/" + t.dataset.dir);
      else if (t.dataset.go) load(t.dataset.go);
      else if (t.hasAttribute("data-up")) load(path.replace(/\/[^/]+\/?$/, "") || "/");
      else if (t.id === "nd-go") {
        localStorage.setItem("agent.mode", $("#nd-mode").value); localStorage.setItem("agent.model", $("#nd-model").value);
        $("#dlg").close();
        newSession({ cwd: path, sandbox, mode: $("#nd-mode").value, model: $("#nd-model").value }).catch(x => toast(x.message));
      }
    };
    $("#nd-path").onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); load(e.target.value); } };
  }
  function modelOptions(sel) {
    return `<option value="">${esc(info.models.length ? "Default model" : "No models")}</option>` +
      info.models.map(m => `<option value="${esc(m.id)}"${m.id === sel ? " selected" : ""}>${esc(m.id)}</option>`).join("");
  }

  // ---------- opening a session ----------
  function open(id, push) {
    if (S.stream) S.stream.stop();
    Object.assign(S, { id, meta: {}, events: [], last: -1, since: 0, busy: false, live: {} });
    S.els = new Map(); S.cards = new Map(); S.draft = new Map();
    $("#log").innerHTML = "";
    $("#welcome").hidden = !!id; $("#chat").hidden = !id;
    if (push !== false) history.pushState(null, "", id ? `/s/${id}` : "/");
    document.body.classList.remove("side-open"); $("#scrim").hidden = true;
    drawSessions();
    if (!id) { document.title = "Basalt+ Agent"; drawStarts(); return; }
    stick = true;
    S.stream = stream(() => `api/sessions/${id}/stream?after=${S.last}${S.since ? `&since=${S.since}` : ""}`, onEvent,
      ok => { $("#conn").hidden = ok; $("#conn").textContent = ok ? "" : "reconnecting…"; });
  }
  function routeFromPath() {
    const m = location.pathname.match(/\/s\/([\w-]+)$/);
    open(m ? m[1] : null, false);
  }

  // ---------- events ----------
  function onEvent(ev) {
    switch (ev.kind) {
      case "hello":
        if (ev.reset || (S.last >= 0 && ev.events.length && ev.events[0].seq !== S.last + 1)) {   // the log is not the one we had
          $("#log").innerHTML = ""; S.events = []; S.els.clear(); S.cards.clear(); S.last = -1;
        }
        S.since = ev.now;
        setMeta(ev.meta);
        for (const c of ev.changed || []) { const e = S.events.find(x => x.seq === c.seq); if (e) { Object.assign(e, c); redraw(e); } }
        for (const e of ev.events) addEvent(e);
        clearDraft();
        S.live = ev.live.outputs || {};
        for (const [id, text] of Object.entries(S.live)) liveOutput(id, text, true);
        ev.live.draft.forEach((b, i) => draftStart(b._index ?? i, b));
        S.busy = ev.busy;
        drawBusy();
        scrollEnd(true);
        return;
      case "meta": setMeta(ev.meta); return;
      case "update": {
        const e = S.events.find(x => x.seq === ev.seq);
        if (e) { Object.assign(e, ev.data); redraw(e); }
        return;
      }
      case "block_start": draftStart(ev.index, ev.block); return;
      case "delta": draftDelta(ev.index, ev.type, ev.text); return;
      case "block_stop": return;
      case "draft_clear": clearDraft(); return;
      case "tool_start": { const c = S.cards.get(ev.id); if (c) setStatus(c, "run"); return; }
      case "tool_output": liveOutput(ev.id, ev.text); return;
      case "tool_done": return;
      case "queued": $("#queued").hidden = !ev.count; $("#queued").textContent = ev.count ? `${ev.count} message${ev.count > 1 ? "s" : ""} queued: the agent reads ${ev.count > 1 ? "them" : "it"} at its next step` : ""; return;
      case "subagent": { const c = S.cards.get(ev.id); if (c) c.dataset.session = ev.session; return; }
      default:
        if (typeof ev.seq === "number") addEvent(ev);
    }
  }
  function setMeta(m) {
    S.meta = m || {};
    const busy = S.meta.state && S.meta.state !== "idle";
    S.busy = busy;
    if (document.activeElement !== $("#title")) $("#title").value = S.meta.title || "New session";
    document.title = `${S.meta.title || "Session"} · Basalt+ Agent`;
    $("#where").textContent = S.meta.sandbox ? "sandbox · /work" : (S.meta.cwd || "").replace(info.home, "~");
    $("#state").textContent = S.meta.waiting ? "waiting for you" : busy ? ({ thinking: "thinking", tools: "running tools", compacting: "compacting" }[S.meta.state] || S.meta.state) : "";
    $("#state").className = "state" + (S.meta.waiting ? " wait" : "");
    const mode = S.meta.mode || "default";
    $("#mode").textContent = MODES[mode]; $("#mode").dataset.m = mode;
    $("#model").innerHTML = modelOptions(S.meta.model || "");
    $("#effort").value = S.meta.effort || "";
    drawTodos(S.meta.todos);
    const used = S.meta.context_used || 0, max = ctxMax(S.meta.model);
    const pct = max ? Math.min(100, used * 100 / max) : 0;
    $("#ctx").hidden = !used;
    $("#ctx .bar i").style.width = pct + "%";
    $("#ctx .n").textContent = used >= 1000 ? `${Math.round(used / 1000)}k` : used;
    $("#ctx").classList.toggle("hi", pct > 70);
    $("#ctx").title = max ? `${num(used)} of ${num(max)} tokens of context (${pct.toFixed(0)}%); it is summarized near the limit` : `${num(used)} tokens of context`;
    drawBusy();
  }
  function ctxMax(model) {
    const m = info.models.find(x => x.id === model) || info.models.find(x => x.status?.value === "loaded") || {};
    return m.context_length || (m.meta && m.meta.n_ctx) || 0;
  }
  function drawBusy() {
    if (!S.busy) $("#log").querySelectorAll(".tool .st.run").forEach(st => setStatus(st.closest(".tool"), "stop"));  // cut off
    $("#stop").hidden = !S.busy;
    $("#send").hidden = S.busy && !$("#input").value.trim() && !atts.length;
    let w = $("#log .working");
    const show = S.busy && !S.draft.size && !S.meta.waiting;
    if (show && !w) { w = document.createElement("div"); w.className = "working"; $("#log").append(w); }
    if (w) {
      if (!show) w.remove();
      else { w.innerHTML = `<span class="spin"></span>${esc({ tools: "Running tools…", compacting: "Summarizing the conversation…" }[S.meta.state] || "Thinking…")}`; $("#log").append(w); }
    }
    drawSessions();
  }

  function addEvent(e) {
    if (e.seq <= S.last && S.events.some(x => x.seq === e.seq)) return;
    S.last = Math.max(S.last, e.seq);
    S.events.push(e);
    const el = render(e);
    if (el) {
      S.els.set(e.seq, el);
      const w = $("#log .working");
      $("#log").insertBefore(el, $("#draft") || w || null);
    }
    scrollEnd();
  }
  function redraw(e) {
    const old = S.els.get(e.seq);
    if (!old) return;
    if (e.kind === "assistant") return;
    const el = render(e);
    if (el) { old.replaceWith(el); S.els.set(e.seq, el); } else old.remove();
  }
  function frag(html) { const d = document.createElement("div"); d.innerHTML = html.trim(); return d.firstElementChild; }

  function render(e) {
    switch (e.kind) {
      case "user": {
        const imgs = (e.images || []).map(im => `<img src="data:${esc(im.media_type)};base64,${im.data}" alt="">`).join("");
        return frag(`<div class="msg user"><div class="bubble">${imgs}${esc(e.text)}</div></div>`);
      }
      case "assistant": {
        const box = document.createElement("div");
        box.className = "turn";
        for (const b of e.content || []) {
          if (b.type === "thinking" && b.thinking) box.append(thinkEl(b.thinking, false));
          else if (b.type === "text" && b.text) { const m = frag(`<div class="msg md">${mdRender(b.text)}</div>`); decorate(m); box.append(m); }
          else if (b.type === "tool_use") box.append(toolCard(b));
        }
        if (e.stop_reason === "end_turn" || e.stop_reason === "max_tokens") {
          const t = e.timings || {}, u = e.usage || {};
          const bits = [e.model, t.predicted_per_second ? `${Math.round(t.predicted_per_second)} tok/s` : "", u.output_tokens ? `${num(u.output_tokens)} out` : ""].filter(Boolean);
          if (bits.length) box.append(frag(`<div class="meta-line">${esc(bits.join(" · "))}</div>`));
        }
        return box;
      }
      case "tool_result": {
        const c = S.cards.get(e.tool_use_id);
        if (c) fillCard(c, e);
        return null;
      }
      case "ask": return askEl(e);
      case "note": return frag(`<div class="note-line${e.background ? " bg" : ""}">${esc(e.background ? (e.background === "proc" ? "background process finished" : "subagent finished") : e.text)}</div>`);
      case "error": return frag(`<div class="error"><b>Something went wrong.</b> ${esc(e.message)}${e.trace ? `<details><summary class="dim">Details</summary><pre>${esc(e.trace)}</pre></details>` : ""}</div>`);
      case "compact": { const d = frag(`<details class="compact"><summary>The conversation above was summarized to free context</summary><div class="md"></div></details>`); d.querySelector(".md").innerHTML = mdRender(e.summary); return d; }
      case "proc": return frag(`<div class="proc"><span class="ps ${esc(e.state)}">${e.state === "running" ? "● running" : e.state === "lost" ? "○ lost" : `○ exited ${e.exit ?? ""}`}</span><code title="${esc(e.command)}">${esc(e.command)}</code><span class="pid">${esc(e.id)}</span></div>`);
      default: return null;
    }
  }
  function thinkEl(text, live) {
    const d = document.createElement("details");
    d.className = "think" + (live ? " live" : "");
    d.innerHTML = `<summary><span class="lbl">${live ? "Thinking" : "Thought"}</span></summary><div class="tb"></div>`;
    d.querySelector(".tb").textContent = text;
    return d;
  }

  // ---------- tool cards ----------
  function summary(name, inp) {
    inp = inp || {};
    const p = s => String(s || "").replace(S.meta.cwd ? S.meta.cwd + "/" : "\u0000", "");
    switch (name) {
      case "Read": return p(inp.file_path) + (inp.offset ? ` :${inp.offset}` : "");
      case "Write": case "Edit": case "MultiEdit": return p(inp.file_path);
      case "ApplyPatch": return ((inp.patch || "").match(/^\*\*\* (?:Add|Delete|Update) File: .+$/gm) || []).map(l => p(l.replace(/^\*\*\* \w+ File: /, ""))).join(", ");
      case "Bash": return inp.description || inp.command || "";
      case "Glob": return inp.pattern + (inp.path ? ` in ${p(inp.path)}` : "");
      case "Grep": return inp.pattern + (inp.path ? ` in ${p(inp.path)}` : "") + (inp.glob ? ` (${inp.glob})` : "");
      case "WebFetch": return inp.url || "";
      case "WebSearch": return inp.query || "";
      case "Task": return inp.description || "";
      case "BashOutput": return inp.bash_id || "";
      case "KillShell": return inp.shell_id || "";
      case "TodoWrite": { const t = inp.todos || []; return `${t.filter(x => x.status === "completed").length}/${t.length} done`; }
      case "AskUserQuestion": return (inp.questions || [])[0]?.question || "";
      case "Skill": return inp.name || "";
      case "Cd": return inp.path || "";
      default: return Object.values(inp).filter(v => typeof v === "string").join(" ").slice(0, 200);
    }
  }
  function toolCard(b) {
    const c = document.createElement("div");
    c.className = "tool"; c.dataset.id = b.id; c.dataset.name = b.name;
    c.innerHTML = `<button class="th" type="button" aria-expanded="false"><span class="st run"></span><span class="tic">${I[TOOL_ICON[b.name] || "gear"]}</span>
      <span class="tn">${esc(b.name)}</span><span class="ts">${esc(summary(b.name, b.input))}</span><span class="tm"></span></button><div class="tbody" hidden></div>`;
    c._input = b.input || {};
    S.cards.set(b.id, c);
    const body = c.querySelector(".tbody");
    if (b.name === "Bash" && c._input.command) body.innerHTML = `<div class="cmd">${esc(c._input.command)}</div>`;
    if (b.name === "TodoWrite") { body.innerHTML = todoList(c._input.todos); body.hidden = false; }
    const pending = S.live[b.id];
    if (pending) liveOutput(b.id, pending, true);
    return c;
  }
  function setStatus(c, st) {
    const s = c.querySelector(".st");
    s.className = "st " + st;
    s.innerHTML = st === "ok" ? I.check : st === "err" || st === "stop" ? I.x : st === "wait" ? I.pause : "";
    s.title = { ok: "Done", err: "Failed", stop: "Did not finish", wait: "Not run", run: "Running" }[st] || "";
  }
  function liveOutput(id, text, replace) {
    const c = S.cards.get(id);
    if (!c) { S.live[id] = (replace ? "" : S.live[id] || "") + text; return; }
    const body = c.querySelector(".tbody");
    let pre = body.querySelector("pre.live");
    if (!pre) { pre = document.createElement("pre"); pre.className = "out live"; body.append(pre); }
    pre.textContent = replace ? text : (pre.textContent + text).slice(-60000);
    body.hidden = false; c.querySelector(".th").setAttribute("aria-expanded", "true");
    pre.scrollTop = pre.scrollHeight;
    scrollEnd();
  }
  function diffHtml(d) {
    return `<div class="diff">${d.split("\n").map(l => `<div class="${l.startsWith("+++") || l.startsWith("---") ? "f" : l[0] === "+" ? "a" : l[0] === "-" ? "d" : l.startsWith("@@") ? "h" : ""}">${esc(l) || " "}</div>`).join("")}</div>`;
  }
  function diffCount(d) { let a = 0, r = 0; for (const l of d.split("\n")) { if (l[0] === "+" && !l.startsWith("+++")) a++; else if (l[0] === "-" && !l.startsWith("---")) r++; } return `+${a} −${r}`; }
  function todoList(todos) {
    return `<ul class="todo-list">${(todos || []).map(t => `<li class="${t.status === "completed" ? "done" : t.status === "in_progress" ? "now" : ""}">
      <span class="ck">${t.status === "completed" ? "✓" : t.status === "in_progress" ? "▸" : t.status === "cancelled" ? "×" : "○"}</span><span>${esc(t.status === "in_progress" && t.activeForm ? t.activeForm : t.content)}</span></li>`).join("")}</ul>`;
  }
  function textOf(content) {
    if (typeof content === "string") return content;
    if (Array.isArray(content)) return content.filter(b => b.type === "text").map(b => b.text).join("\n");
    return "";
  }
  function fillCard(c, e) {
    const d = e.display || {}, name = c.dataset.name, body = c.querySelector(".tbody");
    setStatus(c, d.denied ? "wait" : e.is_error ? "err" : "ok");
    const meta = [];
    if (d.seconds >= 1) meta.push(`${d.seconds < 10 ? d.seconds.toFixed(1) : Math.round(d.seconds)}s`);
    if (name === "Bash" && d.exit) meta.push(`exit ${d.exit}`);
    if (d.background && name === "Bash") meta.push("background");
    if (d.lines != null && name === "Read") meta.push(`${num(d.lines)} lines`);
    if (d.count != null) meta.push(`${num(d.count)}`);
    if (d.matches != null) meta.push(`${num(d.matches)} matches`);
    if (d.diff) meta.push(diffCount(d.diff));
    if (d.results != null) meta.push(`${d.results} results`);
    c.querySelector(".tm").textContent = meta.join(" · ");
    body.querySelector("pre.live")?.remove();
    const text = textOf(e.content);
    let html = "";
    if (d.diff) html = diffHtml(d.diff);
    else if (name === "TodoWrite") html = todoList(c._input.todos);
    else if (name === "Task" && !e.is_error) html = `<div class="sub md">${mdRender(text.replace(/\n\n\[subagent [\w-]+;[^\]]*\]$/, ""))}</div>${d.session ? `<div class="sub"><a data-sub="${esc(d.session)}">Open the subagent's session</a></div>` : ""}`;
    else if (Array.isArray(e.content) && e.content.some(b => b.type === "image")) html = `<div class="img">${e.content.filter(b => b.type === "image").map(b => `<img src="data:${esc(b.source.media_type)};base64,${b.source.data}" alt="">`).join("")}</div>`;
    else if (name === "WebSearch" && !e.is_error) html = `<div class="sub md">${mdRender(text)}</div>`;
    else html = `<pre class="out${e.is_error ? " err" : ""}">${esc(text.length > 40000 ? text.slice(0, 40000) + "\n…" : text)}</pre>`;
    const cmd = name === "Bash" && c._input.command ? `<div class="cmd">${esc(c._input.command)}</div>` : "";
    body.innerHTML = cmd + html;
    decorate(body);
    const open = e.is_error || name === "TodoWrite" || (name === "Task" && !e.is_error) || (d.diff && !touch && d.diff.split("\n").length < 40);
    body.hidden = !open;
    c.querySelector(".th").setAttribute("aria-expanded", String(open));
  }

  // ---------- prompts: permission, questions, the plan ----------
  function askEl(e) {
    const p = e.payload || {}, pending = e.status === "pending";
    const done = st => `<div class="result">${esc(st)}</div>`;
    const who = e.subagent ? ` <span class="dim" style="font-weight:400">· subagent: ${esc(e.subagent)}</span>` : "";
    if (p.type === "permission") {
      const what = p.tool === "Bash" ? p.input.command : p.tool === "Edit" || p.tool === "Write" || p.tool === "MultiEdit" ? (p.input.file_path || "") : p.summary || JSON.stringify(p.input, null, 1);
      const preview = p.tool === "Edit" ? `--- ${p.input.file_path}\n` + (p.input.old_string || "").split("\n").map(l => "- " + l).join("\n") + "\n" + (p.input.new_string || "").split("\n").map(l => "+ " + l).join("\n")
        : p.tool === "Write" ? (p.input.content || "").slice(0, 3000) : p.tool === "ApplyPatch" ? p.input.patch : "";
      const el = frag(`<div class="ask${pending ? "" : " done"}" data-ask="${esc(e.id)}"><h4>${I.q} ${esc(p.tool)} needs your OK${who}</h4>
        <div class="what">${esc(what)}</div>${preview && pending ? `<details><summary class="dim" style="font-size:13px;cursor:pointer">Preview</summary><div class="what">${esc(preview)}</div></details>` : ""}
        ${pending ? `<div class="acts"><button class="btn primary sm" data-a="allow">Allow</button>
          ${p.rule ? `<button class="btn sm" data-a="always" title="Allow ${esc(p.rule)} in this project from now on">Always allow <code style="font-size:11px">${esc(p.rule)}</code></button>` : ""}
          <button class="btn sm" data-a="mode" title="Allow this, and stop asking about edits">Allow, accept edits</button>
          <button class="btn danger sm" data-a="deny">Deny</button>
          <input class="note" placeholder="Or tell the agent what to do instead, and deny" data-note></div>`
          : done(e.status === "answered" ? (e.answer?.allow ? (e.answer.always ? `Always allowed: ${p.rule}` : "Allowed") : `Denied${e.answer?.message ? ": " + e.answer.message : ""}`) : "Not answered")}</div>`);
      return el;
    }
    if (p.type === "question") {
      const qs = p.questions || [];
      const el = frag(`<div class="ask${pending ? "" : " done"}" data-ask="${esc(e.id)}"><h4>${I.q} A question for you${who}</h4>
        ${qs.map((q, i) => `<div class="q">${esc(q.question)}${q.multiSelect ? ` <span class="dim" style="font-weight:400">(any number)</span>` : ""}</div>
          ${pending ? `<div class="opts" data-q="${i}" data-multi="${q.multiSelect ? 1 : ""}">${(q.options || []).map(o => `<button class="opt" aria-pressed="false" data-v="${esc(o.label)}"><span><b>${esc(o.label)}</b>${o.description ? `<span>${esc(o.description)}</span>` : ""}</span></button>`).join("")}
            <input class="note" placeholder="Or answer in your own words" data-own="${i}"></div>`
          : done(`→ ${(() => { const a = (e.answer || {})[String(i)]; return Array.isArray(a) ? a.join(", ") : a || "no answer"; })()}`)}`).join("")}
        ${pending ? `<div class="acts" style="margin-top:6px"><button class="btn primary sm" data-a="answer">Answer</button></div>` : ""}</div>`);
      return el;
    }
    if (p.type === "plan") {
      const el = frag(`<div class="ask${pending ? "" : " done"}" data-ask="${esc(e.id)}"><h4>${I.list} The plan${who}</h4><div class="plan md"></div>
        ${pending ? `<div class="acts"><button class="btn primary sm" data-a="plan-auto">Approve, run it automatically</button><button class="btn sm" data-a="plan-edits">Approve, accept edits</button>
          <button class="btn sm" data-a="plan-default">Approve, ask first</button><button class="btn danger sm" data-a="plan-no">Keep planning</button>
          <input class="note" placeholder="What should change in the plan?" data-note></div>` : done(e.answer?.approve ? `Approved (${MODES[e.answer.mode] || e.answer.mode})` : `Not approved${e.answer?.message ? ": " + e.answer.message : ""}`)}</div>`);
      el.querySelector(".plan").innerHTML = mdRender(p.plan || "");
      return el;
    }
    return null;
  }
  async function answerAsk(el, a) {
    const id = el.dataset.ask, note = el.querySelector("[data-note]")?.value.trim() || "";
    let answer;
    if (a === "allow") answer = { allow: true };
    else if (a === "always") answer = { allow: true, always: true };
    else if (a === "mode") answer = { allow: true, mode: "acceptEdits" };
    else if (a === "deny") answer = { allow: false, message: note };
    else if (a === "answer") {
      answer = {};
      el.querySelectorAll(".opts").forEach(o => {
        const i = o.dataset.q, own = el.querySelector(`[data-own="${i}"]`).value.trim();
        const picked = [...o.querySelectorAll('.opt[aria-pressed="true"]')].map(b => b.dataset.v);
        answer[i] = own || (o.dataset.multi ? picked : picked[0]) || "";
      });
    } else if (a.startsWith("plan-")) {
      answer = a === "plan-no" ? { approve: false, message: note } : { approve: true, mode: { "plan-auto": "auto", "plan-edits": "acceptEdits", "plan-default": "default" }[a] };
    }
    el.querySelectorAll("button, input").forEach(x => x.disabled = true);
    try { await api(`api/sessions/${S.id}/answer`, { ask_id: id, answer }); } catch (x) { toast(x.message); el.querySelectorAll("button, input").forEach(b => b.disabled = false); }
  }

  // ---------- the reply being written ----------
  function draftBox() {
    let d = $("#draft");
    if (!d) { d = document.createElement("div"); d.id = "draft"; d.className = "turn"; $("#log").insertBefore(d, $("#log .working")); }
    return d;
  }
  function draftStart(i, b) {
    const d = draftBox();
    let el;
    if (b.type === "thinking") { el = thinkEl(b.thinking || "", true); }
    else if (b.type === "text") { el = frag(`<div class="msg md cursor"></div>`); el._text = b.text || ""; }
    else if (b.type === "tool_use") { el = toolCard({ id: b.id, name: b.name, input: {} }); el.querySelector(".ts").textContent = "…"; S.cards.delete(b.id); el._json = b.partial_input || ""; }
    else return;
    S.draft.set(i, { el, b: { ...b } });
    d.append(el);
    if (b.type === "text" && el._text) paint(i);
    drawBusy();
    scrollEnd();
  }
  function draftDelta(i, type, text) {
    const x = S.draft.get(i); if (!x) return;
    if (type === "thinking") { const tb = x.el.querySelector(".tb"); tb.textContent += text; if (x.el.open) tb.scrollTop = tb.scrollHeight; }
    else if (type === "text") { x.el._text += text; paint(i); }
    else if (type === "input") {
      x.el._json += text;
      const m = x.el._json.match(/"(?:command|file_path|pattern|url|query|description|path)"\s*:\s*"((?:[^"\\]|\\.)*)/);
      if (m) x.el.querySelector(".ts").textContent = m[1].replace(/\\n/g, " ").replace(/\\"/g, '"');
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
      for (const j of painting) { const x = S.draft.get(j); if (x) x.el.innerHTML = mdRender(x.el._text); }
      painting.clear();
      scrollEnd();
    });
  }
  function clearDraft() { $("#draft")?.remove(); S.draft.clear(); drawBusy(); }

  // ---------- scrolling: follow the end unless the user scrolled up ----------
  let stick = true;
  const log = $("#log");
  log.addEventListener("scroll", () => {
    stick = log.scrollHeight - log.scrollTop - log.clientHeight < 80;
    $("#jump").hidden = stick;
  }, { passive: true });
  function scrollEnd(force) {
    if (force) stick = true;
    if (stick) requestAnimationFrame(() => { log.scrollTop = log.scrollHeight; });
  }
  $("#jump").onclick = () => scrollEnd(true);

  // ---------- todos ----------
  function drawTodos(todos) {
    const open = (todos || []).some(t => t.status !== "completed" && t.status !== "cancelled");
    $("#todos").hidden = !todos || !todos.length || !open;
    if (!$("#todos").hidden) $("#todos").innerHTML = todoList(todos);
  }

  // ---------- the composer ----------
  let atts = [];
  const input = $("#input");
  function grow() { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, innerHeight * .4) + "px"; drawBusy(); slashMenu(); }
  input.addEventListener("input", grow);
  input.addEventListener("keydown", e => {
    const menu = $("#slash");
    if (!menu.hidden && ["ArrowDown", "ArrowUp", "Tab", "Enter"].includes(e.key)) {
      const items = [...menu.querySelectorAll("button")];
      let i = items.findIndex(b => b.getAttribute("aria-selected") === "true");
      if (e.key === "ArrowDown") i = (i + 1) % items.length;
      else if (e.key === "ArrowUp") i = (i - 1 + items.length) % items.length;
      else { e.preventDefault(); (items[i] || items[0])?.click(); return; }
      e.preventDefault(); items.forEach((b, j) => b.setAttribute("aria-selected", j === i));
      return;
    }
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !touch) { e.preventDefault(); send(); }
    else if (e.key === "Tab" && e.shiftKey) { e.preventDefault(); cycleMode(); }
    else if (e.key === "Escape" && S.busy) { stop(); }
  });
  $("#composer").addEventListener("submit", e => { e.preventDefault(); send(); });
  $("#stop").onclick = () => stop();
  async function stop() { if (S.id) { try { await api(`api/sessions/${S.id}/stop`, {}); toast("Stopping…"); } catch (x) { toast(x.message); } } }

  const COMMANDS = [
    ["/compact", "Summarize the conversation to free context", "[focus]"],
    ["/clear", "A new session in the same folder"],
    ["/new", "A new session (pick a folder)"],
    ["/mode", "Permission mode: default, acceptEdits, auto or plan", "MODE"],
    ["/plan", "Plan mode: investigate and propose before changing anything"],
    ["/model", "Use another model", "NAME"],
    ["/rename", "Rename this session", "TITLE"],
    ["/stop", "Stop the agent"],
    ["/permissions", "The rules that allow tools without asking"],
    ["/export", "Copy this conversation as Markdown"],
    ["/help", "What the agent can do, and the keys"],
  ];
  function slashMenu() {
    const v = input.value;
    const m = $("#slash");
    if (!/^\/\S*$/.test(v)) { m.hidden = true; return; }
    const hits = COMMANDS.filter(c => c[0].startsWith(v));
    m.hidden = !hits.length;
    m.innerHTML = `<div class="menu-list">${hits.map((c, i) => `<button type="button" data-cmd="${c[0]}" aria-selected="${i === 0}"><b>${c[0]}</b><span>${esc(c[1])}</span></button>`).join("")}</div>`;
  }
  $("#slash").addEventListener("click", e => {
    const b = e.target.closest("[data-cmd]"); if (!b) return;
    const c = COMMANDS.find(x => x[0] === b.dataset.cmd);
    input.value = c[0] + (c[2] ? " " : "");
    $("#slash").hidden = true;
    if (!c[2]) send(); else input.focus();
  });
  async function command(text) {
    const [cmd, ...rest] = text.trim().split(/\s+/), arg = rest.join(" ");
    switch (cmd) {
      case "/compact": await api(`api/sessions/${S.id}/compact`, { focus: arg }); toast("Summarizing…"); return true;
      case "/clear": newSession({ cwd: S.meta.sandbox ? "" : S.meta.cwd, sandbox: S.meta.sandbox, mode: S.meta.mode, model: S.meta.model }); return true;
      case "/new": newDialog(); return true;
      case "/plan": await setMode("plan"); return true;
      case "/mode": if (MODES[arg]) await setMode(arg); else toast("Modes: " + MODE_ORDER.join(", ")); return true;
      case "/model": { const m = info.models.find(x => x.id.toLowerCase().includes(arg.toLowerCase())); if (m) { await api(`api/sessions/${S.id}/settings`, { model: m.id }); toast(`Model: ${m.id}`); } else toast("Models: " + info.models.map(x => x.id).join(", ")); return true; }
      case "/rename": if (arg) await api(`api/sessions/${S.id}/settings`, { title: arg }); return true;
      case "/stop": await stop(); return true;
      case "/permissions": permissionsDialog(); return true;
      case "/export": await copy(exportMd()); toast("Copied the conversation as Markdown"); return true;
      case "/help": helpDialog(); return true;
    }
    return false;
  }
  async function send() {
    const text = input.value;
    if (!S.id || (!text.trim() && !atts.length)) return;
    if (text.startsWith("/") && !atts.length) {
      try { if (await command(text)) { input.value = ""; grow(); return; } } catch (x) { toast(x.message); return; }
    }
    const images = atts.map(a => ({ media_type: a.type, data: a.data }));
    input.value = ""; atts = []; drawAtts(); grow();
    stick = true;
    try { await api(`api/sessions/${S.id}/message`, { text, images }); }
    catch (x) { toast(x.message); input.value = text; grow(); }
  }
  function cycleMode() { const i = MODE_ORDER.indexOf(S.meta.mode || "default"); setMode(MODE_ORDER[(i + 1) % MODE_ORDER.length]); }
  async function setMode(m) { try { await api(`api/sessions/${S.id}/settings`, { mode: m }); localStorage.setItem("agent.mode", m); } catch (x) { toast(x.message); } }
  $("#mode").onclick = () => cycleMode();
  $("#model").onchange = e => { localStorage.setItem("agent.model", e.target.value); api(`api/sessions/${S.id}/settings`, { model: e.target.value || null }).catch(x => toast(x.message)); };
  $("#effort").onchange = e => api(`api/sessions/${S.id}/settings`, { effort: e.target.value || null }).catch(x => toast(x.message));
  $("#title").addEventListener("change", e => api(`api/sessions/${S.id}/settings`, { title: e.target.value.trim() || null }).catch(x => toast(x.message)));
  $("#title").addEventListener("keydown", e => { if (e.key === "Enter") e.target.blur(); });

  // images: attach, paste, drop
  function addFiles(files) {
    for (const f of files) {
      if (!f.type.startsWith("image/")) continue;
      if (f.size > 15e6) { toast("Images up to 15 MB"); continue; }
      const r = new FileReader();
      r.onload = () => { atts.push({ type: f.type, data: String(r.result).split(",")[1], url: r.result }); drawAtts(); drawBusy(); };
      r.readAsDataURL(f);
    }
  }
  function drawAtts() {
    $("#atts").hidden = !atts.length;
    $("#atts").innerHTML = atts.map((a, i) => `<div class="att"><img src="${a.url}" alt=""><button type="button" data-rm="${i}" aria-label="Remove">×</button></div>`).join("");
  }
  $("#atts").onclick = e => { const b = e.target.closest("[data-rm]"); if (b) { atts.splice(+b.dataset.rm, 1); drawAtts(); drawBusy(); } };
  $("#attach").onclick = () => $("#file").click();
  $("#file").onchange = e => { addFiles(e.target.files); e.target.value = ""; };
  input.addEventListener("paste", e => { const fs = [...(e.clipboardData?.files || [])]; if (fs.length) { e.preventDefault(); addFiles(fs); } });
  $("#chat").addEventListener("dragover", e => e.preventDefault());
  $("#chat").addEventListener("drop", e => { e.preventDefault(); addFiles(e.dataTransfer.files); });

  // ---------- clicks in the conversation ----------
  $("#log").addEventListener("click", e => {
    const th = e.target.closest(".tool > .th");
    if (th) { const body = th.nextElementSibling; body.hidden = !body.hidden; th.setAttribute("aria-expanded", String(!body.hidden)); return; }
    const sub = e.target.closest("[data-sub]");
    if (sub) { open(sub.dataset.sub, true); return; }
    const opt = e.target.closest(".ask .opt");
    if (opt && !opt.disabled) {
      const box = opt.parentElement;
      if (!box.dataset.multi) box.querySelectorAll(".opt").forEach(b => b.setAttribute("aria-pressed", b === opt));
      else opt.setAttribute("aria-pressed", opt.getAttribute("aria-pressed") !== "true");
      return;
    }
    const a = e.target.closest(".ask [data-a]");
    if (a) answerAsk(a.closest(".ask"), a.dataset.a);
  });
  $("#log").addEventListener("keydown", e => {
    if (e.key === "Enter" && e.target.matches(".ask [data-note]") && e.target.value.trim()) {
      const box = e.target.closest(".ask");
      answerAsk(box, box.querySelector('[data-a="plan-no"]') ? "plan-no" : "deny");
    }
  });

  // ---------- menus and dialogs ----------
  function menu(anchor, items) {
    document.querySelector(".pop")?.remove();
    const m = document.createElement("div");
    m.className = "pop menu-list";
    m.innerHTML = items.map(([label, , cls], i) => `<button data-i="${i}" class="${cls || ""}">${esc(label)}</button>`).join("");
    document.body.append(m);
    const r = anchor.getBoundingClientRect();
    m.style.top = `${r.bottom + 6}px`; m.style.right = `${Math.max(8, innerWidth - r.right)}px`;
    m.onclick = e => { const b = e.target.closest("[data-i]"); if (b) { m.remove(); items[+b.dataset.i][1](); } };
    setTimeout(() => document.addEventListener("click", function off(e) { if (!m.contains(e.target)) { m.remove(); document.removeEventListener("click", off); } }), 0);
  }
  $("#more").onclick = e => menu(e.currentTarget, [
    ["Summarize the conversation (/compact)", () => command("/compact")],
    ["Copy as Markdown", () => command("/export")],
    ["Permission rules", () => permissionsDialog()],
    ["New session in this folder", () => command("/clear")],
    ["Archive", () => api(`api/sessions/${S.id}/settings`, { archived: true }).then(() => open(null, true))],
    ["Delete…", () => { if (confirm("Delete this session and its log? This cannot be undone.")) api(`api/sessions/${S.id}`, undefined, "DELETE").then(() => { sessions = sessions.filter(s => s.id !== S.id); open(null, true); }).catch(x => toast(x.message)); }, "danger"],
  ]);
  async function permissionsDialog() {
    let p;
    try { p = await api("api/permissions"); } catch (x) { return toast(x.message); }
    const rows = [...(p.global || []).map(r => [r, null]), ...Object.entries(p.projects || {}).flatMap(([cwd, rs]) => rs.map(r => [r, cwd]))];
    dialog(`<h3>Permission rules</h3><p class="dim" style="margin:0;font-size:13px">Tools these rules name run without asking. "Always allow" on a prompt adds one.</p>
      <div class="rules">${rows.map(([r, cwd]) => `<div><span title="${esc(cwd || "every project")}">${esc(r)} <span class="dim">${esc(cwd ? base(cwd) : "all")}</span></span><button class="btn sm" data-rm="${esc(r)}" data-cwd="${esc(cwd || "")}">Remove</button></div>`).join("") || `<p class="dim">No rules yet.</p>`}</div>
      <div class="acts"><button class="btn" data-close>Close</button></div>`);
    $("#dlg-body").onclick = async e => {
      const b = e.target.closest("[data-rm]"); if (!b) return;
      await api("api/permissions/remove", { rule: b.dataset.rm, project: b.dataset.cwd || null }); permissionsDialog();
    };
  }
  function helpDialog() {
    dialog(`<h3>Basalt+ Agent</h3><div class="md" style="font-size:14px">${mdRender(`The agent reads, searches and edits files, runs commands (also in the background), searches and fetches the web, plans, keeps a todo list and hands work to subagents. It works in the session's folder, or in a sandbox.

**Modes** (Shift+Tab): *Ask first* asks before edits and commands; *Accept edits* edits freely and asks before commands; *Auto* asks nothing; *Plan* only investigates, then proposes a plan.

**Keys**: Enter sends, Shift+Enter adds a line, Esc stops, Shift+Tab changes the mode, / for commands.

Messages sent while it works join at its next step. Reloading the page, or opening it on another device, shows the session exactly where it is.

**Commands**: ${COMMANDS.map(c => "`" + c[0] + "`").join(" ")}`)}</div><div class="acts"><button class="btn" data-close>Close</button></div>`);
  }
  function exportMd() {
    const out = [`# ${S.meta.title || "Session"}`, ""];
    for (const e of S.events) {
      if (e.kind === "user") out.push(`**You:** ${e.text}`, "");
      else if (e.kind === "assistant") for (const b of e.content || []) {
        if (b.type === "text" && b.text) out.push(b.text, "");
        else if (b.type === "tool_use") out.push(`> ${b.name}: ${summary(b.name, b.input)}`, "");
      }
    }
    return out.join("\n");
  }
  $("#pair").onclick = async () => {
    const k = info.key_required ? info.key : "";
    const links = (info.addresses || []).map(a => `${a}/` + (k ? `#key=${k}` : ""));
    const need = info.key_required && !k;
    dialog(`<h3>Open on another device</h3>
      ${need ? `<p class="dim">Open this from the machine running Basalt+ to see the pairing link.</p><div class="acts"><button class="btn" data-close>Close</button></div>`
      : `<p class="dim" style="margin:0">${k ? "Scan with your phone, or open the link on a device in your tailnet. It pairs that device once; keep the link private."
          : "Scan with your phone, or open the link on any device in your tailnet: Tailscale lets it in, no pairing needed."}</p>
      <div class="qr" id="qr"></div>${links.map(l => `<div class="pair-link">${esc(l)}</div>`).join("") || `<p class="dim">No address found.</p>`}
      <div class="acts"><button class="btn" id="pair-copy">Copy link</button><button class="btn" data-close>Close</button></div>`}`);
    if (!need && links[0]) {
      $("#qr").innerHTML = typeof QR !== "undefined" ? QR.svg(links[0]) : "";
      $("#qr").hidden = typeof QR === "undefined";
      $("#pair-copy").onclick = () => copy(links[0]).then(() => toast("Copied"));
    }
  };

  // ---------- the sidebar ----------
  $("#sessions").addEventListener("click", e => { const b = e.target.closest("[data-sid]"); if (b) open(b.dataset.sid, true); });
  $("#filter").addEventListener("input", drawSessions);
  $("#new").onclick = () => newDialog();
  $("#starts").addEventListener("click", e => {
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.start) newSession({ cwd: b.dataset.start }).catch(x => toast(x.message));
    else if (b.hasAttribute("data-open-folder")) newDialog();
    else if (b.hasAttribute("data-sandbox")) newSession({ sandbox: true }).catch(x => toast(x.message));
  });
  $("#menu").onclick = () => { document.body.classList.add("side-open"); $("#scrim").hidden = false; };
  $("#scrim").onclick = () => { document.body.classList.remove("side-open"); $("#scrim").hidden = true; };
  window.addEventListener("popstate", routeFromPath);
  document.addEventListener("keydown", e => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); $("#filter").focus(); }
  });
  // a phone back from sleep: the streams reconnect at once rather than at their next timeout
  document.addEventListener("visibilitychange", () => { if (!document.hidden) { S.stream?.kick(); listStream?.kick(); } });

  // ---------- start ----------
  async function start() {
    drawNav();
    try { info = await api("api/info"); } catch (x) { if (!/key/.test(x.message)) toast(x.message); }
    if (info.models_error) toast("Basalt+ is not answering: " + info.models_error);
    followList();
    routeFromPath();
    if ("serviceWorker" in navigator && location.protocol === "https:") navigator.serviceWorker.register("sw.js").catch(() => {});
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();
