"use strict";
/* The Models page (FORK.md): what is in the models folder with what each file's header says, per-model settings, the
   downloads under way (basalt-ctl.sh's background downloader, shared with the terminal), and Basalt files on Hugging Face.
   The data comes from serve/fork/models_page.py; the API key, when the server has one, is the Console's (BTLock).
   A view of the Console's shell beside Console and Requests (fork.js switches to it): FMModels.mount(el) once, then
   start() when it is shown and stop() when it is hidden. */
const FMModels = (function () {
  const TEMPLATE = `<div class="fm">
  <div class="fm-banner" id="banner" hidden></div>
  <section id="downloads-sec" hidden>
    <h2 class="fm-h">Downloads <span class="dim">· they carry on when this page or the terminal closes</span></h2>
    <div id="downloads"></div>
  </section>
  <section>
    <h2 class="fm-h">On this machine <span class="dim" id="folder"></span></h2>
    <div id="installed" class="fm-cards"><p class="dim">Loading…</p></div>
  </section>
  <section>
    <h2 class="fm-h">Get models</h2>
    <div class="fm-tabs fm-hubbar" id="hub-tabs">
      <span class="fm-seg" role="group" aria-label="Which models"><button data-tab="official" aria-pressed="true" title="Basalt's own uploads">Official</button><button data-tab="all" title="Every Basalt model on Hugging Face">All</button></span>
      <form id="hub-search"><svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="9" cy="9" r="5.5"/><path d="m13 13 3.5 3.5"/></svg><input type="search" name="q" placeholder="Search models, or owner/repo" aria-label="Search Hugging Face"></form>
      <label class="fm-sort"><select id="hub-sort" aria-label="Sort">
        <option value="trending">Trending</option><option value="likes">Most likes</option>
        <option value="downloads">Most downloads</option><option value="created">Recently created</option>
        <option value="updated">Recently updated</option><option value="params_desc">Most parameters</option>
        <option value="params_asc">Least parameters</option><option value="fastest">Fastest on your GPU</option></select></label>
    </div>
    <div id="hub"></div>
  </section>
<dialog class="fm-dlg" id="dlg"><div id="dlg-body"></div></dialog></div>`;
  const $ = s => document.querySelector(s);
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const gb = n => `${((n || 0) / 1e9).toFixed(1)} GB`;
  const sz = n => n >= 1e9 ? gb(n) : n >= 1e6 ? `${(n / 1e6).toFixed(0)} MB` : `${Math.ceil((n || 0) / 1e3)} kB`;
  const num = n => n == null ? "" : Number(n).toLocaleString("en");
  const ctx = n => !n ? "" : n >= 1048576 && n % 1048576 === 0 ? `${n / 1048576}M` : n >= 1024 && n % 1024 === 0 ? `${n / 1024}k` : num(n);
  const mins = s => s == null ? "" : s < 90 ? `${Math.max(1, Math.round(s))}s` : s < 5400 ? `${Math.round(s / 60)}m` : `${(s / 3600).toFixed(1)}h`;
  const key = () => typeof BTLock !== "undefined" ? BTLock.key() : (() => { try { return sessionStorage.getItem("basalt.key") || ""; } catch (_) { return ""; } })();
  const hdrs = () => ({ "Content-Type": "application/json", ...(key() ? { Authorization: `Bearer ${key()}` } : {}) });

  async function api(path, body) {
    const r = await fetch(path, body === undefined ? { headers: hdrs() } : { method: "POST", headers: hdrs(), body: JSON.stringify(body) });
    if (r.status === 401) { if (typeof BTLock !== "undefined") BTLock.show(!!key()); else askKey(); throw new Error("API key required"); }
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error?.message || j.message || `HTTP ${r.status}`);
    return j;
  }
  function askKey() {
    if ($("#dlg").open) return;
    dialog(`<h3>API key</h3><p class="dim">This server asks for its key.</p>
      <input id="k" type="password" autocomplete="off" class="fm-in" style="width:100%">
      <div class="fm-row-btns"><button class="btn" value="ok" id="k-ok">Connect</button></div>`);
    $("#k-ok").onclick = () => { try { sessionStorage.setItem("basalt.key", $("#k").value.trim()); } catch (_) {} setTimeout(refresh, 50); };
  }
  function dialog(html) { $("#dlg-body").innerHTML = html; $("#dlg").showModal(); }
  function banner(html, kind = "") { const b = $("#banner"); b.className = `fm-banner ${kind}`; b.innerHTML = html; b.hidden = !html; }

  // the agent page's demo mode (harness/web/demo.js), for screenshots: the home folder's name hidden here too
  const demo = (() => { try { return localStorage.getItem("ag-demo") === "1"; } catch (_) { return false; } })();
  let data = null, loaded = {}, updates = {}, open = new Set(), shown = new Set(), timer = null, running = false, host = null, first = true;

  /* icon buttons: the card's and the lists' actions, each named by its tooltip (and for screen readers) */
  const BTN_ICON = {
    info: '<circle cx="10" cy="10" r="7"/><path d="M10 9v5M10 6.2v.1"/>',
    tune: '<path d="M4 6h7M15 6h1M4 14h1M9 14h7"/><circle cx="13" cy="6" r="2"/><circle cx="7" cy="14" r="2"/>',
    down: '<path d="M10 3.5v9m0 0-3.5-3.5M10 12.5l3.5-3.5M4.5 16.5h11"/>',
    x: '<path d="m6 6 8 8m0-8-8 8"/>',
    play: '<path d="M7 5.5v9l7-4.5z"/>',
    back: '<path d="m12 5-5 5 5 5"/>',
    link: '<path d="M11 4h5v5M16 4l-7 7M14 11.5V15a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h3.5"/>',
    star: '<path d="m10 3 2.1 4.4 4.8.6-3.5 3.3.9 4.7L10 13.7 5.7 16l.9-4.7L3.1 8l4.8-.6z"/>',
  };
  const ib = (icon, label, attrs, cls = "") => `<button class="fm-ib ${cls}" ${attrs} title="${label}" aria-label="${label}"><svg viewBox="0 0 20 20">${BTN_ICON[icon]}</svg></button>`;

  /* ---- downloads ---- */
  function drawDownloads() {
    const ds = data.downloads;
    $("#downloads-sec").hidden = !ds.length;
    $("#downloads").innerHTML = ds.map(d => {
      const pct = d.size ? Math.floor(d.bytes * 100 / d.size) : 100;
      const name = esc(d.path.split("/").pop());
      if (d.state === "done") return `<div class="fm-dl done"><span class="fm-dot ok"></span><b>${name}</b><span class="dim">saved ${mins(d.ago)} ago · ${d.served ? "ready to use" : d.refused ? `not served: ${esc(d.refused)}` : "getting it ready…"}</span></div>`;
      const what = d.state === "running" ? `${gb(d.bytes)} / ${gb(d.size)} · ${(d.rate / 1e6).toFixed(0)} MB/s${d.eta ? ` · ~${mins(d.eta)} left` : ""}`
        : d.state === "verifying" ? "checking the SHA-256 against Hugging Face…"
        : d.state === "interrupted" ? `stopped at ${gb(d.bytes)} of ${gb(d.size)}`
        : `failed: ${esc(d.error)}`;
      const btns = d.state === "running" || d.state === "verifying"
        ? ib("x", "Cancel", `data-cancel="${esc(d.id)}"`)
        : ib("play", "Resume", `data-resume="${esc(d.id)}"`) + ib("x", "Cancel", `data-cancel="${esc(d.id)}"`);
      return `<div class="fm-dl ${d.state}"><div class="fm-dl-top"><b>${name}</b><span class="dim">${esc(d.repo)}</span><span class="fm-grow"></span>
        <span class="fm-pct">${pct}%</span>${btns}</div>
        <div class="fm-bar"><i style="width:${pct}%"></i></div><div class="dim fm-small">${what}</div></div>`;
    }).join("");
  }

  /* ---- installed models ---- */
  const BADGE = { "vision": "Vision", "MTP drafter": "MTP", "DFlash 2 drafter": "DFlash 2", "int8 dense layers": "int8 dense",
                  "int8 output head": "int8 head", "FP8 hyper-connections": "FP8 HC", "8-bit hyper-connections": "8-bit HC" };
  /* a card's title: the model's own name, unless another model here has the same one; then its file's name */
  function title(m) {
    const n = m.summary?.name;
    if (!n || data.models.some(x => x !== m && x.summary?.name === n)) return m.file.split("/").pop().replace(/\.basalt$/, "");
    return n;
  }
  function modelId(m) { return m.settings.alias || m.file.replace(/\.basalt$/, ""); }
  function drawInstalled() {
    const mc = data.machine, gpu = mc.gpu ? `${mc.gpu.replace(/^NVIDIA\s+(GeForce\s+)?/i, "")} ${gb(mc.gpu_bytes)} · ${gb(mc.ram_bytes)} RAM · ` : "";
    $("#folder").textContent = `· ${gpu}${data.folder} · ${gb(data.free)} free`;
    if (!data.models.length) { $("#installed").innerHTML = `<p class="dim">No models yet: get one below.</p>`; return; }
    $("#installed").innerHTML = [...data.models].sort((a, b) => title(a).localeCompare(title(b), undefined, { numeric: true, sensitivity: "base" })).map(m => {   // by name, as shown
      const by = m.origin ? m.origin.repo.split("/")[0] : m.file.includes("/") ? m.file.split("/")[0] : "";
      const s = m.summary || {}, id = modelId(m), st = loaded[id] || "", up = updates[m.file];
      return card(m, by, s, id, st, up);
    }).join("");
  }
  function factsOf(s) {
    return [
        ["Family", [s.architecture, s.license && `licence ${s.license}`].filter(Boolean).join(" · ")],
        ["Based on", [s.base_model, s.base_org].filter(Boolean).join(" · ")],
        ["Shape", [s.layers && `${s.layers} layers`, s.experts && `${s.experts} experts, ${s.experts_used} active`, s.embedding && `width ${num(s.embedding)}`].filter(Boolean).join(" · ")],
        ["Context", s.context_length && `${ctx(s.context_length)} tokens max`],
        ["Quant", [s.quant?.experts && `experts ${s.quant.experts}`, s.quant?.dense && `dense ${s.quant.dense}`].filter(Boolean).join(" · ")],
        ["Sampling", Object.entries(s.sampling || {}).map(([k, v]) => `${k} ${v}`).join(", ")],
        ["Vocabulary", s.vocab && num(s.vocab)],
      ].filter(f => f[1]);
  }
  function card(m, by, s, id, st, up) {
      return `<article class="fm-card" data-file="${esc(m.file)}" data-details="${esc(m.file)}" tabindex="0" title="Info and settings">
        <div class="fm-head"><div class="fm-card-top"><span class="fm-dot ${st === "loaded" ? "ok" : st === "loading" ? "warn" : ""}" title="${esc(st || "not running")}"></span>
          <div class="fm-title"><b>${by ? `<span class="fm-by" title="${esc(m.origin ? m.origin.repo + " on Hugging Face" : "its folder")}">${esc(by)}</span><span class="fm-sl">/</span>` : ""}${esc(title(m))}</b><span class="dim fm-small">${esc(by && id.startsWith(by + "/") ? id.slice(by.length + 1) : id)}</span></div></div>
          <span class="fm-grow"></span>
          <div class="fm-acts">${ib("star", m.default ? "The default model" : "Make this the default model", `data-default="${esc(m.file)}" aria-pressed="${!!m.default}"`, m.default ? "on" : "")}${up ? ib("down", "Update: a newer upload of this file is on Hugging Face", `data-update="${esc(m.file)}"`, "hot") : ""}</div></div>

        <div class="fm-badges fm-meta">${(s.abilities || []).map(a => `<span class="fm-badge" title="${esc(a.note || "")}${a.bytes ? ` · ${gb(a.bytes)}` : ""}">${esc(BADGE[a.name] || a.name)}</span>`).join("")}<span class="fm-grow"></span>${fitMark(m.fit)}<span class="fm-size">${gb(m.bytes)}</span></div>
        ${m.error ? `<p class="fm-err">${esc(m.error)}</p>` : ""}
        ${s.note ? `<p class="dim fm-small">${esc(s.note)}</p>` : ""}
      </article>`;
  }
  /* a model's popup: what its file says and its settings, in one place (a click on its card) */
  function modelDialog(file) {
    const m = data.models.find(x => x.file === file); if (!m) return;
    const s = m.summary || {}, id = modelId(m), by = m.origin ? m.origin.repo.split("/")[0] : m.file.includes("/") ? m.file.split("/")[0] : "";
    dialog(`<div class="fm-dlg-head"><div class="fm-title"><h3>${by ? `<span class="fm-by">${esc(by)}</span><span class="fm-sl">/</span>` : ""}${esc(title(m))}</h3><span class="dim fm-small">${esc(m.file)} · ${gb(m.bytes)} · ${esc(fitText(m.fit))}</span></div>
        <span class="fm-grow"></span>${m.origin ? `<a class="fm-ib" href="https://huggingface.co/${esc(m.origin.repo)}" target="_blank" rel="noopener" title="${esc(m.origin.repo)} on Hugging Face" aria-label="${esc(m.origin.repo)} on Hugging Face"><svg viewBox="0 0 20 20">${BTN_ICON.link}</svg></a>` : ""}${ib("info", "About this model: its file's header", `data-header="${esc(m.file)}"`)}<button class="btn q sm" data-close>Close</button></div>
      ${s.note ? `<p class="dim fm-small">${esc(s.note)}</p>` : ""}
      <h4>Settings</h4>${settingsForm(m)}`);
  }
  /* community speeds (serve/fork/community.py): the median of the runs people submitted to basaltllm.com */
  const kfmt = n => n >= 10000 ? `${Math.round(n / 1000)}K` : n >= 1000 ? `${(n / 1000).toFixed(1)}K` : num(n);
  function speedTip(sp) {
    return `${sp.model}${sp.quant ? ` ${sp.quant}` : ""}: median of ${sp.runs} community run${sp.runs > 1 ? "s" : ""} ${sp.same_gpu ? `on ${sp.gpu}` : "on other GPUs (none on yours yet)"}`
      + ` · decode ${num(sp.decode)} tok/s${sp.prefill ? ` · prefill ${num(sp.prefill)} tok/s at 16K` : ""} · from basaltllm.com`;
  }
  function speedChip(sp, long) {
    if (!sp) return "";
    return `<span class="fm-speed${sp.same_gpu ? "" : " other"}" title="${esc(speedTip(sp))}"><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M9 1.5 3.5 9H8l-1 5.5L12.5 7H8l1-5.5Z"/></svg>`
      + `${num(sp.decode)} tok/s${long && sp.prefill ? `<span class="dim"> · ${kfmt(sp.prefill)} prefill</span>` : ""}`
      + `${long ? `<span class="dim"> · ${sp.runs} run${sp.runs > 1 ? "s" : ""} ${sp.same_gpu ? `on ${esc(sp.gpu)}` : "elsewhere"}</span>` : sp.same_gpu ? "" : `<span class="dim"> elsewhere</span>`}</span>`;
  }
  /* fit as a mark: ✓ fits, ! part in RAM (slower), ✕ too big; the words in its tooltip */
  const FIT_MARK = { fits: '<path d="M4 10.5 8 14.5 16 5.5"/>', slower: '<path d="M10 3.5 18 17H2z"/><path d="M10 8.5v3.5M10 14.6v.1"/>', "too big": '<path d="m5 5 10 10m0-10L5 15"/>' };
  const fitMark = f => FIT_MARK[f] ? `<span class="fm-fit fm-fit-mark ${f.replace(" ", "")}" title="${fitText(f)}" aria-label="${fitText(f)}"><svg viewBox="0 0 20 20">${FIT_MARK[f]}</svg></span>` : "";
  const fitText = f => ({ fits: "fits your GPU", slower: "part in RAM: slower", "too big": "too big here", unknown: "" }[f] ?? f);

  /* ---- per-model settings: an entry of the model's own in the config, over the folder's and the engine's ---- */
  const FIELDS = [
    ["alias", "Name", "text", "What apps and the agent call this model."],
    ["max-context", "Context", "ctx", "The longest a conversation can get, in tokens. More needs more GPU memory: saving checks that it fits."],
    ["kv", "KV cache", ["", "fp16", "int8", "nvfp4", "k8v4", "k8v5", "fp8"], "How the conversation's memory is stored. Smaller formats (nvfp4, int8) fit more context for a little precision; fp16 is the most exact."],
    ["max-running", "At once", "int", "How many chats it answers at the same time. Each one takes its own memory."],
    ["spec", "Speculative", "int", "How many words it guesses ahead to answer faster. 0 turns guessing off."],
    ["ple-io", "N-gram tables", ["", "direct", "ram"], "Where the model's per-layer tables are read from: ram keeps them in system memory, freeing GPU memory; direct reads them from disk."],
    ["vision", "Vision", ["", "dynamic", "off"], "Whether it can read images you send. Off frees a little memory."],
    ["reasoning-effort", "Reasoning", ["", "none", "low", "medium", "high", "xhigh", "max"], "How much it thinks before answering, when a request doesn't say."],
    ["temperature", "Temperature", "float", "How varied the wording is: lower is more focused, higher more creative."],
    ["top-p", "Top-p", "float", "Picks only among the likeliest words that together make up this share (0 to 1)."],
    ["top-k", "Top-k", "int", "Picks only among this many likeliest words."],
    ["min-p", "Min-p", "float", "Skips words less likely than this fraction of the top choice."],
    ["idle-unload", "Unload after", "text", "Frees the GPU after this long unused, like 30m. Empty keeps it loaded."],
  ];
  function settingsForm(m) {
    const max = m.summary?.context_length || 0;
    const ctxs = [8192, 32768, 65536, 131072, 262144, 524288, 1048576].filter(n => !max || n <= max);
    return `<form class="fm-set" data-file="${esc(m.file)}"><div class="fm-set-grid">${FIELDS.map(([k, label, type, hint]) => {
      const v = m.settings[k] ?? "", inh = m.inherited[k];
      let ph = inh != null ? `${k === "max-context" ? ctx(inh) : inh}` : k === "alias" ? m.file.replace(/\.basalt$/, "") : k.match(/temperature|top-|min-p/) ? String(m.summary?.sampling?.[k.replace("-", "_")] ?? "model's") : "default";
      let input;
      let opts = type;
      if (k === "reasoning-effort") {   // only the efforts this model takes, lowest first; its default named in the empty one
        const er = efforts[m.settings.alias || m.file.replace(/\.basalt$/, "")];
        if (er?.supported_efforts?.length) {
          opts = ["", ...[...er.supported_efforts].reverse()];
          if (v && !opts.includes(String(v))) opts.push(String(v));   // a saved one it no longer takes: still shown
        }
        if (er?.default_effort && inh == null) ph = `default (${er.default_effort})`;
      }
      if (Array.isArray(type)) input = `<select name="${k}">${opts.map(o => `<option value="${o}"${String(v) === o ? " selected" : ""}>${o || `— ${esc(ph)}`}</option>`).join("")}</select>`;
      else if (type === "ctx") input = `<input name="${k}" list="ctx-${esc(m.file)}" value="${esc(v)}" placeholder="${esc(ph)}" inputmode="numeric"><datalist id="ctx-${esc(m.file)}">${ctxs.map(n => `<option value="${n}">${ctx(n)}</option>`).join("")}</datalist>`;
      else input = `<input name="${k}" value="${esc(v)}" placeholder="${esc(ph)}"${type === "int" || type === "float" ? ` inputmode="decimal"` : ""}>`;
      const def = ph.replace(/^— /, "").replace(/^default \((.+)\)$/, "$1") + (inh != null ? " (all models)" : "");
      return `<label class="fm-set-row"><span class="fm-set-what"><b>${label}</b><small class="dim">${hint}${k === "max-context" && max ? ` This model reaches ${ctx(max)}.` : ""}</small></span>
        <span class="fm-set-in">${input}<small class="dim">Default: ${esc(def === "default" ? "the model's own" : def === "model's" ? "the model's own" : def)}</small></span></label>`;
    }).join("")}</div>
    <div class="fm-row-btns"><span class="dim fm-small">Leave a field empty for its default. A restart applies changes.</span><span class="fm-grow"></span>
      <button type="button" class="btn q sm" data-reset title="Empty every setting but its name, back to the defaults. Nothing changes until you save.">Reset to defaults</button>
      <button type="button" class="btn q sm" data-settings="${esc(m.file)}">Close</button><button class="btn sm">Save</button></div></form>`;
  }
  async function makeDefault(file, on) {      // the star: this model first (see model_folders._default_first)
    try {
      await api("api/fork/settings", { file, settings: { default: on } });
      banner(on ? `<b>${esc(file)}</b> is the default model from the next restart. <button class="btn sm" id="restart">Restart now</button>`
        : `No default model from the next restart: the first by name. <button class="btn sm" id="restart">Restart now</button>`, "ok");
      await refresh();
    } catch (e) { banner(`Not saved: ${esc(e.message)}`, "err"); }
  }
  async function saveSettings(form) {
    const file = form.dataset.file, settings = {};
    for (const [k, , type] of FIELDS) {
      let v = form.elements[k].value.trim();
      if (v !== "" && (type === "int" || type === "ctx")) v = parseInt(v.replace(/k$/i, "000").replace(/M$/i, "000000"), 10);
      else if (v !== "" && type === "float") v = parseFloat(v);
      settings[k] = Number.isNaN(v) ? "" : v;
    }
    const btn = form.querySelector("button:not([type=button])"), was = btn?.innerHTML;
    if (btn) { btn.disabled = true; btn.innerHTML = `<span class="fm-spin inline"></span>Saving`; }   // the fit check takes a few seconds
    form.querySelector(".fm-err")?.remove();
    try {
      const r = await api("api/fork/settings", { file, settings });
      $("#dlg").close();
      const f = r?.fit, note = !f ? "" : f.verdict === "fits" ? " It fits on your GPU." : f.verdict === "ram"
        ? " It fits, with part of it in RAM: slower than all on the GPU." : ` Check: ${esc(f.why)}.`;
      banner(`Saved the settings of <b>${esc(file)}</b>.${note} They apply after a restart. <button class="btn sm" id="restart">Restart now</button>`, f && f.verdict !== "fits" ? "warn" : "ok");
      await refresh();
    } catch (e) {                               // shown in the popup, where the settings are
      let p = form.querySelector(".fm-err"); if (!p) { p = document.createElement("p"); p.className = "fm-err"; form.append(p); }
      p.textContent = `Not saved: ${e.message}`;
    } finally { if (btn) { btn.disabled = false; btn.innerHTML = was; } }
  }

  /* ---- Hugging Face ---- */
  let hubView = { tab: "official" }, hubSort = (() => { try { return localStorage.getItem("fm.sort") || "trending"; } catch (_) { return "trending"; } })();
  const ICON = {
    heart: `<svg class="fm-ic fm-like" viewBox="0 0 16 16" aria-hidden="true"><path d="M8 13.5S2.5 10.2 2.5 6.3C2.5 4.4 3.9 3 5.6 3c1 0 1.9.5 2.4 1.3C8.5 3.5 9.4 3 10.4 3c1.7 0 3.1 1.4 3.1 3.3 0 3.9-5.5 7.2-5.5 7.2Z" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/></svg>`,
    down: `<svg class="fm-ic" viewBox="0 0 16 16" aria-hidden="true"><path d="M8 1.5v9m0 0-3.5-3.5M8 10.5l3.5-3.5M2.5 13.5h11" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
  };
  const params = n => !n ? "" : n >= 1e12 ? `${+(n / 1e12).toFixed(1)}T` : n >= 1e9 ? `${+(n / 1e9).toFixed(1)}B` : `${Math.round(n / 1e6)}M`;
  const ago = iso => { if (!iso) return ""; const d = (Date.now() - Date.parse(iso)) / 864e5; return d < 1 ? "today" : d < 2 ? "yesterday" : d < 60 ? `${Math.floor(d)} days ago` : iso.slice(0, 10); };
  const short = n => n == null ? "" : new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 }).format(n);   // 4.2M, 636.5K
  /* a repo with files on this machine: how many, marked on its row */
  function haveTag(repo) {
    const n = data.models.filter(m => m.origin?.repo === repo).length;
    return n ? `<span class="fm-have" title="${n} of its files ${n > 1 ? "are" : "is"} on this machine"><svg viewBox="0 0 20 20">${FIT_MARK.fits}</svg>${n > 1 ? `${n} downloaded` : "downloaded"}</span>` : "";
  }
  async function drawHub() {
    const el = $("#hub");
    if (hubView.repo) return drawFiles(hubView.repo);
    // the list there stays, dimmed under a spinner, till the new one comes: the page keeps its height and place
    const prev = el.querySelector(".fm-repos");
    if (prev) { el.classList.add("fm-loading"); if (!el.querySelector(".fm-spin")) el.insertAdjacentHTML("afterbegin", `<span class="fm-spin" aria-label="Loading"></span>`); }
    else el.innerHTML = `<p class="dim"><span class="fm-spin inline"></span> Looking on Hugging Face…</p>`;
    const turn = el._turn = (el._turn || 0) + 1;             // a later change wins over a slower earlier answer
    try {
      const q = hubView.tab === "official" ? `author=${data.official}` : hubView.tab === "search" ? `search=${encodeURIComponent(hubView.search)}` : "";
      $("#hub-sort").value = hubSort;
      const { repos } = await api(`api/fork/hub?${q}&sort=${hubSort}`);
      if (turn !== el._turn) return;
      el.classList.remove("fm-loading");
      el.innerHTML = repos.length ? `<div class="fm-repos">${repos.map(r => `<button class="fm-repo fm-row" data-repo="${esc(r.id)}">
        <span class="fm-rname"><span class="fm-rn"><span class="fm-by">${esc(r.id.split("/")[0])}</span><span class="fm-sl">/</span><b>${esc(r.id.split("/")[1])}</b></span>${haveTag(r.id)}</span>
        <span class="fm-c" title="Parameters">${r.params ? params(r.params) : ""}</span>
        <span class="fm-c" title="${num(r.downloads)} downloads">${short(r.downloads)}</span>
        <span class="fm-c" title="${num(r.likes)} likes">${short(r.likes)}</span>
        <span class="fm-c dim" title="${hubSort === "created" ? "Created" : "Updated"}">${esc(ago(hubSort === "created" ? r.created : r.updated))}</span></button>`).join("")}</div>`
        : `<p class="dim">Nothing found.</p>`;
    } catch (e) { if (turn === el._turn) { el.classList.remove("fm-loading"); el.innerHTML = `<p class="fm-err">${esc(e.message)}</p>`; } }
  }
  /* a file being downloaded: a ring filling with its progress round a small arrow, kept up to date by refresh() */
  const RING = 2 * Math.PI * 8;
  function dlOf(repo, path) { return (data?.downloads || []).find(d => d.repo === repo && d.path === path && (d.state === "running" || d.state === "verifying")); }
  function gettingIcon(repo, path) {
    const d = dlOf(repo, path), pct = d && d.size ? Math.min(1, d.bytes / d.size) : 0;
    const what = d ? `Downloading: ${Math.floor(pct * 100)}%${d.eta ? `, about ${Math.ceil(d.eta / 60)} min left` : ""}` : "Downloading";
    return `<span class="fm-getting" data-dl="${esc(repo)}|${esc(path)}" title="${what}" aria-label="${what}"><svg viewBox="0 0 20 20">
      <circle class="fm-track" cx="10" cy="10" r="8"/><circle class="fm-prog" cx="10" cy="10" r="8" stroke-dasharray="${RING.toFixed(2)}" stroke-dashoffset="${(RING * (1 - pct)).toFixed(2)}"/>
      <path class="fm-arrow" d="M10 6.2v6.4m0 0-2.6-2.6M10 12.6l2.6-2.6"/></svg></span>`;
  }
  function updateGetting() {
    document.querySelectorAll(".fm-getting[data-dl]").forEach(el => {
      const [repo, path] = el.dataset.dl.split("|");
      if (dlOf(repo, path)) el.outerHTML = gettingIcon(repo, path);
    });
  }
  async function drawFiles(repo) {
    const el = $("#hub");
    el.innerHTML = `<p class="dim">Listing ${esc(repo)}…</p>`;
    try {
      const { files } = await api(`api/fork/hub/files?repo=${encodeURIComponent(repo)}`);
      el.innerHTML = `<div class="fm-files-head">${ib("back", "Back", 'id="hub-back"')}<b><span class="fm-by">${esc(repo.split("/")[0])}</span><span class="fm-sl">/</span>${esc(repo.split("/")[1] || "")}</b>
        <a class="dim fm-small" href="https://huggingface.co/${esc(repo)}" target="_blank" rel="noopener">on Hugging Face ↗</a></div>
        ${files.length ? `<div class="fm-files">${files.map(f => {
          const act = f.download === "running" ? gettingIcon(repo, f.path)   // being downloaded: a ring that fills, where its button was
            : f.download ? `<span class="fm-state">${esc(f.download)}</span>`
            : f.local === "here" ? `<span class="fm-ib fm-got" title="Downloaded" aria-label="Downloaded"><svg viewBox="0 0 20 20">${FIT_MARK.fits}</svg></span>`
            : ib("down", f.local === "update" ? "Update" : "Download", `data-get="${esc(f.path)}" data-size="${f.size}" data-fit="${f.fit}"`, "hot");
          return `<div class="fm-file"><b>${esc(f.path)}</b><span class="fm-grow"></span>${speedChip(f.speed)}<span class="fm-size">${gb(f.size)}</span>
            ${f.fit === "fits" ? "" : fitMark(f.fit)}${act}</div>`;   // only a file that doesn't fit is marked
        }).join("")}</div>` : `<p class="dim">No .basalt files in this repo.</p>`}`;
      files.forEach(f => { if (f.local === "update") updates[f.path.split("/").pop()] = repo; });
    } catch (e) { el.innerHTML = `${ib("back", "Back", 'id="hub-back"')} <span class="fm-err">${esc(e.message)}</span>`; }
  }
  async function download(repo, path, size, fit) {
    if (fit !== "fits" && !confirm(`${path} is ${gb(size)}: ${fitText(fit)} (${data.machine.gpu}, ${gb(data.machine.gpu_bytes)}).\nDownload it anyway?`)) return;
    try {
      const r = await api("api/fork/download", { repo, path });
      banner(esc(r.message.split("\n").filter(l => !/^▸ progress/.test(l)).join(" ").replace(/^▸ /gm, "")), "ok");
    } catch (e) { banner(esc(e.message.replace(/^✗ /, "")), "err"); }
    await refresh(); setTimeout(refresh, 1500);           // the downloader writes its state a moment after it starts
    if (hubView.repo) drawFiles(hubView.repo);
  }
  async function checkUpdates() {   // each origin repo once: is a newer upload there?
    if (!data?.models) return;      // the first load failed: nothing to check yet
    const repos = [...new Set(data.models.filter(m => m.origin).map(m => m.origin.repo))];
    for (const repo of repos) {
      try {
        const { files } = await api(`api/fork/hub/files?repo=${encodeURIComponent(repo)}`);
        for (const f of files) if (f.local === "update") updates[f.path.split("/").pop()] = repo;
      } catch (_) { /* offline: no update shown */ }
    }
    drawInstalled();
  }

  /* ---- refresh ---- */
  let efforts = {};                            // a model's reasoning efforts by its name in /v1/models
  async function refresh() {
    clearTimeout(timer);
    try {
      data = await api("api/fork/models");
      if (demo) for (const k of ["folder", "config"]) if (data[k]) data[k] = data[k].replace(/^\/(home|Users)\/[^/]+/, "/$1/alex");
      try {
        const r = await fetch("v1/models", { headers: hdrs() });
        if (r.ok) {
          const rows = (await r.json()).data;
          loaded = Object.fromEntries(rows.map(m => [m.id, m.status?.value]));
          efforts = Object.fromEntries(rows.filter(m => m.reasoning).map(m => [m.id, m.reasoning]));   // what its template takes
        }
      } catch (_) {}
      drawDownloads(); updateGetting();
      if (!document.querySelector(".fm-set:focus-within")) drawInstalled();
    } catch (e) { $("#installed").innerHTML = `<p class="fm-err">${esc(e.message)}</p>`; }
    const busy = data?.downloads.some(d => d.state === "running" || d.state === "verifying");
    if (running) timer = setTimeout(refresh, busy ? 2000 : 10000);
  }

  const onClick = async e => {
    if (e.target.id === "dlg") return e.target.close();              // a click outside the popup closes it
    const t = e.target.closest("button, a, [data-details]"); if (!t) return;
    const d = t.dataset;
    if (d.cancel !== undefined) { if (confirm("Cancel this download and delete what it fetched?")) { await api("api/fork/cancel", { id: d.cancel }).catch(x => banner(esc(x.message), "err")); refresh(); } }
    else if (d.resume) { await api("api/fork/resume", { id: d.resume }).catch(x => banner(esc(x.message), "err")); refresh(); }
    else if (d.default) makeDefault(d.default, t.getAttribute("aria-pressed") !== "true");
    else if (d.details) modelDialog(d.details);
    else if (d.back) modelDialog(d.back);                         // from the whole header, back to the model's popup
    else if (d.reset !== undefined) {                              // the form back to defaults: saved by Save
      const form = t.closest("form");
      for (const [k] of FIELDS) if (k !== "alias" && form.elements[k]) form.elements[k].value = "";
      form.querySelector(".fm-err")?.remove();
      let p = form.querySelector(".fm-note"); if (!p) { p = document.createElement("p"); p.className = "fm-note dim fm-small"; form.append(p); }
      p.textContent = "Every setting is back to its default. Save to keep it.";
    }
    else if (d.settings !== undefined || d.close !== undefined) $("#dlg").close();
    else if (d.header) {
      const h = await api(`api/fork/header?file=${encodeURIComponent(d.header)}`);
      dialog(`<div class="fm-dlg-head">${ib("back", "Back", `data-back="${esc(d.header)}"`)}<h3>${esc(d.header)}</h3></div>
        ${(() => { const m = data.models.find(x => x.file === d.header); return m ? `<h4>About</h4><dl class="fm-facts">${factsOf(m.summary || {}).map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join("")}</dl>` : ""; })()}
        <p class="dim fm-small">Below, everything the file's header says; long tables are cut to their size.</p>
        <h4>Sections</h4><dl class="fm-facts">${Object.entries(h.summary.sections).map(([k, v]) => `<dt>${esc(k)}</dt><dd>${sz(v)}</dd>`).join("")}</dl>
        <h4>Tensor types</h4><dl class="fm-facts">${Object.entries(h.summary.quant.tensor_types || {}).map(([k, v]) => `<dt>${esc(k)}</dt><dd>${sz(v)}</dd>`).join("") || "<dd class='dim'>not listed</dd>"}</dl>
        <h4>Header</h4><pre class="fm-pre">${esc(JSON.stringify(h.header, null, 2))}</pre>`);
    }
    else if (d.update) { const repo = updates[d.update]; const m = data.models.find(x => x.file === d.update);
      if (repo && m?.origin) download(repo, m.origin.path, m.bytes, "fits"); }
    else if (d.get) download(hubView.repo, d.get, +d.size, d.fit);
    else if (d.repo) { hubView.repo = d.repo; drawHub(); }
    else if (t.id === "hub-back") { hubView.repo = null; drawHub(); }
    else if (d.tab) { document.querySelectorAll("#hub-tabs [data-tab]").forEach(b => b.setAttribute("aria-pressed", b === t)); hubView = { tab: d.tab }; drawHub(); }
    else if (t.id === "restart") { await api("api/fork/restart", {}); banner("Restarting… the page reconnects by itself.", "ok"); setTimeout(refresh, 4000); }
  };
  const onChange = e => {
    if (e.target.id !== "hub-sort") return;
    hubSort = e.target.value;
    try { localStorage.setItem("fm.sort", hubSort); } catch (_) {}
    if (!hubView.repo) drawHub();
  };
  const onSubmit = e => {
    if (e.target.matches(".fm-set")) { e.preventDefault(); saveSettings(e.target); }
    if (e.target.id === "hub-search") {
      e.preventDefault(); const v = e.target.querySelector("input").value.trim(); if (!v) return;
      document.querySelectorAll("#hub-tabs [data-tab]").forEach(b => b.setAttribute("aria-pressed", false));
      hubView = /^[\w.-]+\/[\w.-]+$/.test(v) ? { tab: "search", search: v, repo: v } : { tab: "search", search: v };
      drawHub();
    }
  };

  function mount(el) {
    host = el;
    host.innerHTML = TEMPLATE;
    host.addEventListener("click", onClick);
    host.addEventListener("submit", onSubmit);
    host.addEventListener("change", onChange);
    host.addEventListener("keydown", e => { if (e.key === "Enter" && e.target.matches?.(".fm-card[data-details]")) modelDialog(e.target.dataset.details); });
  }
  function start(drawn) {
    running = true;
    refresh().then(() => { if (drawn) requestAnimationFrame(drawn); if (first) { first = false; drawHub(); checkUpdates(); } });
  }
  function stop() { running = false; clearTimeout(timer); }
  return { mount, start, stop, refresh };
})();
