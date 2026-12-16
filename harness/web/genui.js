/* Generative UI: a ```ui block of JSON in a reply, drawn as a layout the reply composes from this page's own blocks,
   after Google's A2UI and Vercel's json-render: the model names blocks from a fixed catalog and fills them in, the page
   draws them. Nothing in a block runs or loads, save pictures (this chat's folder, or https) and links that open in a new
   tab; buttons, choices and forms send a message to the chat, as if typed.

   A node is {"type": "...", ...props, "children": [...]}. Forgiving on purpose, as a small model writes it: an unknown
   type draws its children or its text, {"Card": {...}} and "props": {...} are read too, a bare string is a paragraph and
   a bare array a stack. */
window.BUI = (() => {
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  let imgUrl = p => p, sendFn = null;
  const TONE = { good: "good", success: "good", ok: "good", positive: "good", pass: "good", green: "good",
    warn: "warn", warning: "warn", caution: "warn", amber: "warn", yellow: "warn",
    bad: "bad", error: "bad", danger: "bad", negative: "bad", fail: "bad", red: "bad", destructive: "bad",
    info: "info", blue: "info", note: "info", accent: "accent", primary: "accent", brand: "accent" };
  const tone = t => TONE[String(t || "").toLowerCase()] || "";
  const str = v => v == null ? "" : typeof v === "object" ? (Array.isArray(v) ? v.join(", ") : JSON.stringify(v)) : String(v);
  // text: escaped, with **bold**, *italic* and `code`
  const CARET = "\u2063";                       // marks where a streaming string is still being written
  // a value that is a web address, whole: a link (shown as its site, the full address on hover)
  const asLink = v => {
    const s = str(v).trim();
    if (!s || /\s/.test(s) || !/^(https?:\/\/)?(www\.)?([a-z0-9-]+\.)+[a-z]{2,}(:\d+)?(\/\S*)?$/i.test(s)) return "";
    let u; try { u = new URL(/^https?:/i.test(s) ? s : "https://" + s); } catch (_) { return ""; }
    return `<a class="u-vlink" href="${esc(u.href)}" target="_blank" rel="noopener noreferrer" title="${esc(u.href)}">${esc(u.hostname.replace(/^www\./, ""))}<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M6 3.5H3.5v9h9V10M9 3.5h3.5V7M12.5 3.5 7 9"/></svg></a>`;
  };
  const tx = v => esc(str(v)).replace(CARET, '<span class="u-caret"></span>').replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")
    .replace(/(^|[^*\w])\*([^*\s][^*]*?)\*(?!\w)/g, "$1<i>$2</i>");
  // a web picture only from an address the chat has already seen (a search result, a page, the user): one the model made up
  // could carry a secret out in its address, sent the moment it loads
  const pic = p => typeof p === "string" && p && !/^(javascript|data|vbscript|file):/i.test(p) ? (/^https?:/i.test(p) ? (window.BImgSeen && !window.BImgSeen(p) ? "" : p) : imgUrl(p)) : "";
  const url = u => typeof u === "string" && /^https?:\/\//i.test(u) ? u : "";
  const arr = v => Array.isArray(v) ? v : v == null ? [] : [v];
  const num = v => { const n = typeof v === "number" ? v : parseFloat(String(v).replace(/[^\d.+-]/g, "")); return isFinite(n) ? n : NaN; };
  const pairs = f => Array.isArray(f) ? f.map(x => Array.isArray(x) ? x : x && typeof x === "object" ? [x.label ?? x.name ?? x.key, x.value ?? x.text] : [x, ""])
    : f && typeof f === "object" ? Object.entries(f) : [];
  const ICON = {
    up: '<svg viewBox="0 0 16 16"><path d="M4 10l4-4 4 4"/></svg>', down: '<svg viewBox="0 0 16 16"><path d="M4 6l4 4 4-4"/></svg>',
    check: '<svg viewBox="0 0 16 16"><path d="M3.5 8.5l3 3 6-7"/></svg>', x: '<svg viewBox="0 0 16 16"><path d="M4.5 4.5l7 7m0-7l-7 7"/></svg>',
    info: '<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="6"/><path d="M8 7.5v3.5M8 5h.01"/></svg>',
    warn: '<svg viewBox="0 0 16 16"><path d="M8 2.5l6 11H2z"/><path d="M8 7v3M8 12h.01"/></svg>',
    bad: '<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="6"/><path d="M6 6l4 4m0-4l-4 4"/></svg>',
    good: '<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="6"/><path d="M5.5 8.2l1.8 1.8 3.3-3.6"/></svg>',
    ext: '<svg viewBox="0 0 16 16"><path d="M6 3.5H3.5v9h9V10M9 3.5h3.5V7M12.5 3.5L7 9"/></svg>',
    send: '<svg viewBox="0 0 16 16"><path d="M8 13V3m0 0L4 7m4-4l4 4"/></svg>' };
  const KIDS = /^(stack|column|col|vstack|section|group|box|container|row|hstack|flex|grid|columns|card|panel|tile)$/;

  function spark(data, t) {                      // a small line of the values, no axes
    const v = arr(data).map(num).filter(isFinite); if (v.length < 2) return "";
    const lo = Math.min(...v), hi = Math.max(...v), w = 100, h = 28;
    const pts = v.map((y, i) => `${(i / (v.length - 1) * w).toFixed(1)},${(h - 2 - (hi === lo ? .5 : (y - lo) / (hi - lo)) * (h - 4)).toFixed(1)}`);
    return `<svg class="u-spark ${t}" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none"><path class="a" d="M0,${h} L${pts.join(" L")} L${w},${h} Z"/><path class="l" d="M${pts.join(" L")}"/></svg>`;
  }
  function ring(value, max, t, size) {
    const p = Math.max(0, Math.min(1, value / (max || 100))), r = 15.5, c = 2 * Math.PI * r;
    return `<svg class="u-ringsvg ${t}" viewBox="0 0 36 36" style="width:${size}px;height:${size}px"><circle class="tr" cx="18" cy="18" r="${r}"/><circle class="fl" cx="18" cy="18" r="${r}" stroke-dasharray="${(p * c).toFixed(2)} ${c.toFixed(2)}"/></svg>`;
  }
  const sendBtn = (label, msg, cls = "") => `<button type="button" class="u-btn ${cls}" data-send="${esc(msg)}">${tx(label)}</button>`;

  // a table cell: text; a block (a badge, link, progress, rating…); a list of those, side by side; or a styled value
  // {text, tone, bold, muted, mono, hint, badge: true}
  function cellHtml(v, d) {
    if (v == null || v === "") return "";
    if (Array.isArray(v)) return `<span class="u-cell">${v.map(x => cellHtml(x, d + 1)).join("")}</span>`;
    if (typeof v !== "object") return asLink(v) || tx(v);
    if (v.type ?? v.component ?? v.kind) return node(v, d + 1);
    const text = v.text ?? v.value ?? v.label ?? "", T = tone(v.tone ?? v.color ?? v.status);
    if (v.badge || v.pill) return `<span class="u-badge ${T || "neutral"}">${tx(text)}</span>`;
    const cls = [T ? "t-" + T : "", v.bold || v.strong ? "b" : "", v.muted || v.dim ? "m" : "", v.mono || v.code ? "mono" : "", v.strike ? "s" : ""].filter(Boolean).join(" ");
    const link = url(v.url ?? v.href ?? v.link);
    const body = link ? `<a class="u-link" href="${esc(link)}" target="_blank" rel="noopener noreferrer">${tx(text)}</a>` : tx(text);
    return `<span class="u-tcv${cls ? " " + cls : ""}">${body}${v.hint ?? v.sub ? `<span class="u-tch">${tx(v.hint ?? v.sub)}</span>` : ""}</span>`;
  }
  function node(n, d) {
    if (d > 14 || n == null || n === "") return "";
    if (typeof n === "string" || typeof n === "number") return `<p class="u-text">${tx(n)}</p>`;
    if (Array.isArray(n)) return `<div class="u-stack">${n.map(x => node(x, d + 1)).join("")}</div>`;
    if (typeof n !== "object") return "";
    let t = n.type ?? n.component ?? n.kind ?? n.block;
    if (!t) { const k = Object.keys(n); if (k.length === 1 && n[k[0]] && typeof n[k[0]] === "object" && !Array.isArray(n[k[0]])) { t = k[0]; n = n[k[0]]; } }
    if (n.props && typeof n.props === "object") n = { ...n, ...n.props };
    // a block wrapped in another's name ({"type": "actions", "choices": {...}}, {"type": "x", "form": {...}}): the inner one
    for (const k of ["choices", "form", "suggestions"]) if (n[k] && typeof n[k] === "object" && !Array.isArray(n[k]) && !(n.items ?? n.children)) return node({ type: k, ...n[k] }, d);
    if (/^(actions|buttons|choices|suggestions)$/i.test(String(n.type || "")) && Array.isArray(n.choices) && !n.items) n = { ...n, items: n.choices };
    t = String(t || "").toLowerCase().replace(/[\s_-]/g, "");
    const kids = n.children ?? n.content ?? (KIDS.test(t) ? n.items : undefined);
    const ch = (a = kids) => arr(a).map(x => node(x, d + 1)).join("");
    const T = tone(n.tone ?? n.variant ?? n.status ?? n.color ?? n.intent);
    const title = n.title ?? n.heading ?? n.name;
    const label = n.label ?? n.text ?? n.title;
    switch (t) {
      case "stack": case "column": case "col": case "vstack": case "section": case "group": case "box": case "container":
        return `<div class="u-stack">${title && t === "section" ? `<div class="u-h u-h3">${tx(title)}</div>` : ""}${ch()}</div>`;
      case "row": case "hstack": case "flex":
        return `<div class="u-row${n.align === "center" ? " mid" : ""}">${ch()}</div>`;
      case "grid": case "columns": {
        const cols = Math.max(1, Math.min(6, num(n.cols ?? n.columns) || arr(kids).length || 2));
        return `<div class="u-grid" style="--cols:${cols}">${ch()}</div>`;
      }
      case "card": case "panel": case "tile": {
        const img = pic(n.image ?? n.img ?? n.photo ?? n.cover), side = n.layout === "horizontal" || n.horizontal;
        const badge = n.badge ?? n.tag;
        const head = title || n.subtitle || n.description || badge || n.icon ? `<div class="u-chd">${n.icon ? `<span class="u-ico">${tx(n.icon)}</span>` : ""}<div class="u-ctt">${title ? `<div class="u-ct">${tx(title)}</div>` : ""}${n.subtitle ?? n.description ? `<div class="u-cs">${tx(n.subtitle ?? n.description)}</div>` : ""}</div>${badge ? `<span class="u-badge ${tone(n.badgeTone) || T || "accent"}">${tx(badge)}</span>` : ""}</div>` : "";
        const foot = n.footer ? `<div class="u-cfoot">${typeof n.footer === "object" ? node(n.footer, d + 1) : tx(n.footer)}</div>` : "";
        const lk = url(n.link ?? n.href ?? n.url);
        return `<div class="u-card${T ? " t-" + T : ""}${side && img ? " side" : ""}${n.highlight || n.selected ? " hl" : ""}">${img ? `<div class="u-cimg"><img src="${esc(img)}" alt="" loading="lazy"></div>` : ""}<div class="u-cbody">${head}${n.value != null ? `<div class="u-tcv">${tx(n.value)}</div>` : ""}${n.text && kids === undefined ? `<p class="u-text">${tx(n.text)}</p>` : ""}${n.fields ? node({ type: "kv", fields: n.fields }, d + 1) : ""}${ch()}${lk ? `<a class="u-link" href="${esc(lk)}" target="_blank" rel="noopener noreferrer">${tx(n.linkLabel || new URL(lk).hostname.replace(/^www\./, ""))} ${ICON.ext}</a>` : ""}${foot}</div></div>`;
      }
      case "heading": case "title": case "h1": case "h2": case "h3": case "h4": {
        const lv = Math.max(1, Math.min(4, num(n.level) || num(t.slice(1)) || 2));
        return `<div class="u-h u-h${lv}">${tx(n.text ?? title)}</div>${n.subtitle ? `<div class="u-sub">${tx(n.subtitle)}</div>` : ""}`;
      }
      case "text": case "paragraph": case "p": case "markdown": case "body": case "caption": case "description":
        return `<p class="u-text${n.muted || t === "caption" ? " muted" : ""}${n.size === "lg" || n.size === "large" || n.lead ? " lead" : ""}${n.size === "sm" || n.size === "small" ? " sm" : ""}">${tx(n.text ?? n.value ?? n.content)}</p>`;
      case "stat": case "metric": case "kpi": case "number": {
        const dl = n.delta ?? n.change ?? n.diff, dn = num(dl);
        const tr = n.trend ?? (isFinite(dn) && dn !== 0 ? (dn > 0 ? "up" : "down") : "");
        const good = n.goodWhen === "down" || n.inverse ? tr === "down" : tr === "up";
        const dt = T || (tr ? (good ? "good" : "bad") : "");
        return `<div class="u-stat">${n.label ?? title ? `<div class="u-sl">${n.icon ? `<span class="u-ico">${tx(n.icon)}</span>` : ""}${tx(n.label ?? title)}</div>` : ""}<div class="u-sv">${tx(n.value)}${n.unit ? `<span class="u-su">${tx(n.unit)}</span>` : ""}</div>${dl != null && dl !== "" ? `<span class="u-delta ${dt}">${ICON[tr] || ""}${tx(dl)}</span>` : ""}${n.hint ?? n.caption ?? n.sub ? `<div class="u-sh">${tx(n.hint ?? n.caption ?? n.sub)}</div>` : ""}${n.spark || n.sparkline || n.history ? spark(n.spark || n.sparkline || n.history, dt || "accent") : ""}</div>`;
      }
      case "stats": case "metrics": case "kpis":
        return `<div class="u-stats" style="--cols:${Math.min(6, arr(n.items ?? kids).length || 1)}">${arr(n.items ?? kids).map(x => node({ type: "stat", ...x }, d + 1)).join("")}</div>`;
      case "progress": case "bar": case "meter": case "progressbar": {
        const max = num(n.max) || 100, v = num(n.value ?? n.percent), p = isFinite(v) ? Math.max(0, Math.min(100, v / max * 100)) : 0;
        return `<div class="u-prog"><div class="u-pl"><span>${tx(label ?? "")}</span><span class="u-pv">${tx(n.display ?? n.valueLabel ?? (max === 100 ? `${Math.round(v)}%` : `${v} / ${max}`))}</span></div><div class="u-pt"><i class="${T || "accent"}" style="width:${p.toFixed(1)}%"></i></div>${n.hint ? `<div class="u-sh">${tx(n.hint)}</div>` : ""}</div>`;
      }
      case "bars": case "barlist": case "ranking": case "breakdown": {
        const items = pairs(n.items ?? n.data ?? n.values).map(([l, v]) => [l, v]);
        const vals = items.map(([, v]) => num(typeof v === "object" ? v?.value : v));
        const max = num(n.max) || Math.max(...vals.filter(isFinite), 1);
        return `<div class="u-bars">${title ? `<div class="u-h u-h4">${tx(title)}</div>` : ""}${items.map(([l, v], i) => `<div class="u-br"><div class="u-bf ${T || "accent"}" style="width:${Math.max(2, (vals[i] || 0) / max * 100).toFixed(1)}%"></div><span class="u-bl">${tx(l)}</span><span class="u-bv">${tx(typeof v === "object" ? v?.display ?? v?.value : v)}${n.unit ? tx(n.unit) : ""}</span></div>`).join("")}</div>`;
      }
      case "rating": case "stars": {
        const max = num(n.max) || 5, v = num(n.value);
        const stars = Array.from({ length: max }, (_, i) => `<i style="--f:${Math.max(0, Math.min(1, v - i)) * 100}%"></i>`).join("");
        return `<div class="u-rating">${label && label !== n.value ? `<span class="u-rl">${tx(label)}</span>` : ""}<span class="u-stars">${stars}</span><span class="u-rv">${tx(n.display ?? v)}${n.count ? ` <span class="muted">(${tx(n.count)})</span>` : ""}</span></div>`;
      }
      case "score": case "gauge": case "ring": case "donut": case "radial": {
        const max = num(n.max) || 100, v = num(n.value);
        return `<div class="u-ring">${ring(v, max, T || "accent", num(n.size) || 72)}<div class="u-rt"><div class="u-rnum">${tx(n.display ?? (max === 100 ? Math.round(v) : `${v}/${max}`))}</div>${label ? `<div class="u-sl">${tx(label)}</div>` : ""}${n.hint ? `<div class="u-sh">${tx(n.hint)}</div>` : ""}</div></div>`;
      }
      case "badge": case "pill": case "tag": case "chip": case "label":
        return `<span class="u-badge ${T || "neutral"}">${tx(n.text ?? n.label ?? n.value)}</span>`;
      case "tags": case "chips": case "badges": case "labels":
        return `<div class="u-tags">${arr(n.items ?? n.tags ?? kids).map(x => typeof x === "object" ? `<span class="u-badge ${tone(x.tone) || "neutral"}">${tx(x.text ?? x.label)}</span>` : `<span class="u-badge neutral">${tx(x)}</span>`).join("")}</div>`;
      case "list": case "bullets": case "ul": case "ol": case "checklist": case "features": {
        const ord = n.ordered || t === "ol", check = n.check || n.checks || t === "checklist" || t === "features";
        const items = arr(n.items ?? kids).map(x => {
          if (x && typeof x === "object") {
            const done = x.done ?? x.checked ?? x.ok ?? (check ? true : undefined);
            const mk = check || x.done != null || x.ok != null ? `<span class="u-mk ${done === false ? "off" : "on"}">${done === false ? ICON.x : ICON.check}</span>` : "";
            const body = x.text ?? x.description ?? x.value, sep = body != null && !/^\s*[—–:,-]/.test(str(body)) ? " — " : " ";
            return `<li>${mk}<div>${x.title ?? x.label ? `<b>${tx(x.title ?? x.label)}</b>` : ""}${body != null && body !== "" ? `${x.title ?? x.label ? sep : ""}<span class="u-li-t">${tx(str(body).replace(/^\s+/, ""))}</span>` : ""}</div></li>`;
          }
          return `<li>${check ? `<span class="u-mk on">${ICON.check}</span>` : ""}<div>${tx(x)}</div></li>`;
        }).join("");
        return `<div class="u-lw">${title ? `<div class="u-h u-h4">${tx(title)}</div>` : ""}<${ord ? "ol" : "ul"} class="u-list${check ? " chk" : ""}">${items}</${ord ? "ol" : "ul"}></div>`;
      }
      case "kv": case "keyvalue": case "fields": case "specs": case "details": case "properties": case "facts": case "datalist":
        return `<dl class="u-kv${n.columns === 1 || n.layout === "rows" ? " rows" : ""}">${title ? `<div class="u-h u-h4">${tx(title)}</div>` : ""}${pairs(n.fields ?? n.items ?? n.data).slice(0, 30).map(([l, v]) => `<div><dt>${tx(l)}</dt><dd>${asLink(v) || tx(v)}</dd></div>`).join("")}</dl>`;
      case "table": case "datatable": {
        let cols = arr(n.columns ?? n.headers ?? n.head), rows = arr(n.rows ?? n.data ?? n.items);
        if (!cols.length && rows[0] && typeof rows[0] === "object" && !Array.isArray(rows[0])) cols = Object.keys(rows[0]);
        const keys = cols.map(c => typeof c === "object" ? c.key ?? c.label : c);
        // a row: [cells], {key: cell}, or {cells: [...], tone, highlight, bold}
        const cellsOf = r => Array.isArray(r) ? r : Array.isArray(r?.cells ?? r?.values) ? r.cells ?? r.values : null;
        const cell = (r, i) => { const c = cellsOf(r); return c ? c[i] : r?.[keys[i]]; };
        // what a cell says, for lining figures up: its text, or a styled cell's text
        const plain = v => v && typeof v === "object" && !Array.isArray(v) && !(v.type ?? v.component) ? v.text ?? v.value : v;
        const isNum = i => rows.every(r => { const v = plain(cell(r, i)); return v == null || v === "" || (typeof v !== "object" && isFinite(num(v)) && /^[\s$€£¥~≈<>+-]*[\d.,]+\s*[%a-zA-Z/]*$/.test(String(v))); });
        const align = (c, i) => { const a = typeof c === "object" && c ? c.align : ""; return a === "right" || a === "end" ? "n" : a === "center" ? "c" : a === "left" ? "" : nums[i] ? "n" : ""; };
        const nums = keys.map((_, i) => isNum(i));
        const foot = n.footer ?? n.total ?? n.totals;
        const tr = (r, tag = "td") => {
          const o = r && typeof r === "object" && !Array.isArray(r) ? r : {};
          const cls = [o.highlight ? "hl" : "", tone(o.tone) ? "t-" + tone(o.tone) : "", o.bold || o.strong ? "b" : "", o.muted ? "m" : ""].filter(Boolean).join(" ");
          return `<tr${cls ? ` class="${cls}"` : ""}>${keys.map((_, i) => `<${tag} class="${align(cols[i], i)}">${cellHtml(cell(r, i), d)}</${tag}>`).join("")}</tr>`;
        };
        return `<div class="u-table">${title ? `<div class="u-h u-h4">${tx(title)}</div>` : ""}<table><thead><tr>${cols.map((c, i) => `<th class="${align(c, i)}"${typeof c === "object" && c?.width ? ` style="width:${esc(String(c.width).replace(/[^\w.%]/g, ""))}"` : ""}>${tx(typeof c === "object" ? c.label ?? c.key : c)}</th>`).join("")}</tr></thead><tbody>${rows.slice(0, 200).map(r => tr(r)).join("")}</tbody>${foot && typeof foot === "object" ? `<tfoot>${tr(foot)}</tfoot>` : ""}</table>${n.caption ?? n.note ? `<div class="u-tcap">${tx(n.caption ?? n.note)}</div>` : ""}</div>`;
      }
      case "timeline": case "steps": case "history": case "events": case "stepper": {
        const items = arr(n.items ?? n.events ?? n.steps ?? kids);
        return `<ol class="u-tl${t === "steps" || t === "stepper" ? " steps" : ""}">${items.map((x, i) => {
          x = typeof x === "object" && x ? x : { title: x };
          const st = x.status ?? (x.done === true ? "done" : x.current || x.active ? "current" : x.done === false ? "todo" : "");
          return `<li class="${esc(st)} ${tone(x.tone)}"><span class="u-dot">${st === "done" ? ICON.check : t === "steps" || t === "stepper" ? i + 1 : ""}</span><div>${x.date ?? x.time ?? x.when ? `<div class="u-tld">${tx(x.date ?? x.time ?? x.when)}</div>` : ""}<div class="u-tlt">${tx(x.title ?? x.label ?? x.event)}</div>${x.text ?? x.description ? `<div class="u-tlx">${tx(x.text ?? x.description)}</div>` : ""}</div></li>`;
        }).join("")}</ol>`;
      }
      case "image": case "img": case "photo": case "picture": {
        const s = pic(n.src ?? n.path ?? n.url ?? n.image); if (!s) return "";
        return `<figure class="u-img${n.aspect === "wide" ? " wide" : n.aspect === "square" ? " sq" : ""}"><img src="${esc(s)}" alt="${esc(str(n.alt ?? n.caption ?? ""))}" loading="lazy">${n.caption ? `<figcaption>${tx(n.caption)}</figcaption>` : ""}</figure>`;
      }
      case "gallery": case "images": case "photos": {
        const ims = arr(n.images ?? n.items ?? n.photos).map(x => typeof x === "string" ? { src: x } : x).filter(x => pic(x?.src ?? x?.path ?? x?.url));
        return `<div class="u-gallery n${Math.min(ims.length, 4)}">${ims.slice(0, 12).map(x => node({ type: "image", ...x }, d + 1)).join("")}</div>`;
      }
      case "callout": case "alert": case "note": case "tip": case "warning": case "notice": case "banner": {
        const tt = T || (t === "warning" ? "warn" : t === "tip" ? "good" : "info");
        return `<div class="u-callout ${tt}"><span class="u-ci">${ICON[tt] || ICON.info}</span><div>${title ? `<div class="u-cot">${tx(title)}</div>` : ""}${n.text ?? n.description ?? n.body ? `<div class="u-cox">${tx(n.text ?? n.description ?? n.body)}</div>` : ""}${kids !== undefined ? ch() : ""}</div></div>`;
      }
      case "proscons": case "procon": case "prosandcons": case "procons": {
        const col = (h, items, ok) => `<div class="u-pc ${ok ? "good" : "bad"}"><div class="u-pch">${ok ? ICON.check : ICON.x}${tx(h)}</div><ul>${arr(items).map(x => `<li>${tx(x)}</li>`).join("")}</ul></div>`;
        return `<div class="u-proscons">${col(n.prosLabel ?? "Pros", n.pros ?? n.good, true)}${col(n.consLabel ?? "Cons", n.cons ?? n.bad, false)}</div>`;
      }
      case "quote": case "blockquote": case "testimonial":
        return `<blockquote class="u-quote"><p>${tx(n.text ?? n.quote)}</p>${n.by ?? n.author ?? n.source ? `<cite>${tx(n.by ?? n.author ?? n.source)}</cite>` : ""}</blockquote>`;
      case "tabs": {
        const tabs = arr(n.tabs ?? n.items ?? kids).filter(x => x && typeof x === "object");
        return `<div class="u-tabs"><div class="u-tabbar" role="tablist">${tabs.map((x, i) => `<button type="button" role="tab" class="${i ? "" : "on"}" data-tab="${i}">${tx(x.label ?? x.title ?? `Tab ${i + 1}`)}</button>`).join("")}</div>${tabs.map((x, i) => `<div class="u-tabp" data-tab="${i}"${i ? " hidden" : ""}>${arr(x.children ?? x.content ?? x.items ?? (x.text ? [x.text] : [])).map(y => node(y, d + 1)).join("")}</div>`).join("")}</div>`;
      }
      case "accordion": case "collapsible": case "faq": case "disclosure":
        return `<div class="u-acc">${arr(n.items ?? kids).map(x => `<details${x.open ? " open" : ""}><summary>${tx(x.title ?? x.label ?? x.question)}</summary><div class="u-accb">${x.children ?? x.content ? arr(x.children ?? x.content).map(y => node(y, d + 1)).join("") : `<p class="u-text">${tx(x.text ?? x.answer)}</p>`}</div></details>`).join("")}</div>`;
      case "divider": case "separator": case "hr": case "rule":
        return n.label ? `<div class="u-hr lbl"><span>${tx(n.label)}</span></div>` : `<hr class="u-hr">`;
      case "person": case "avatar": case "profile": case "user": case "contact": {
        const img = pic(n.image ?? n.avatar ?? n.photo), nm = str(n.name ?? title ?? "");
        return `<div class="u-person">${img ? `<img src="${esc(img)}" alt="">` : `<span class="u-av">${esc(nm.split(/\s+/).map(w => w[0] || "").join("").slice(0, 2).toUpperCase())}</span>`}<div><div class="u-pn">${tx(nm)}</div>${n.role ?? n.subtitle ?? n.description ? `<div class="u-pr">${tx(n.role ?? n.subtitle ?? n.description)}</div>` : ""}</div></div>`;
      }
      case "link": {
        const u = url(n.url ?? n.href ?? n.link); if (!u) return tx(label);
        return `<a class="u-link" href="${esc(u)}" target="_blank" rel="noopener noreferrer">${tx(label ?? new URL(u).hostname)} ${ICON.ext}</a>`;
      }
      case "button": {
        const u = url(n.url ?? n.href ?? n.link), v = n.variant === "outline" || n.variant === "secondary" ? "out" : n.variant === "ghost" ? "ghost" : "pri";
        if (u) return `<a class="u-btn ${v}" href="${esc(u)}" target="_blank" rel="noopener noreferrer">${tx(label)} ${ICON.ext}</a>`;
        return sendBtn(label, str(n.send ?? n.message ?? n.action ?? n.value ?? label), v);
      }
      case "buttons": case "actions": case "buttongroup":
        return `<div class="u-actions">${arr(n.items ?? n.buttons ?? kids).map((x, i) => node(typeof x === "string" ? { type: "button", label: x, variant: i ? "outline" : "primary" } : { type: "button", ...x }, d + 1)).join("")}</div>`;
      case "choices": case "suggestions": case "options": case "followups": case "quickreplies": case "replies":
        return `<div class="u-choices">${n.question ?? title ? `<div class="u-cq">${tx(n.question ?? title)}</div>` : ""}<div class="u-cw">${arr(n.items ?? n.options ?? n.choices ?? kids).map(x => typeof x === "object" ? sendBtn(x.label ?? x.text, str(x.send ?? x.message ?? x.value ?? x.label ?? x.text), "chip") : sendBtn(x, str(x), "chip")).join("")}</div></div>`;
      case "form": case "input": case "inputs": case "questionnaire": {
        const fields = arr(n.fields ?? n.inputs ?? n.items ?? kids).filter(x => x && typeof x === "object");
        const f = (x, i) => {
          const id = `f${i}`, lab = x.label ?? x.name ?? `Field ${i + 1}`, ty = String(x.type || (x.options ? "select" : "text")).toLowerCase();
          const ph = x.placeholder ? ` placeholder="${esc(x.placeholder)}"` : "", val = x.value ?? x.default;
          let ctl;
          if (ty === "select" || ty === "dropdown") ctl = `<select data-l="${esc(lab)}">${arr(x.options).map(o => `<option${str(o) === str(val) ? " selected" : ""}>${esc(str(typeof o === "object" ? o.label ?? o.value : o))}</option>`).join("")}</select>`;
          else if (ty === "radio" || ty === "segmented" || ty === "choice") ctl = `<div class="u-seg" data-l="${esc(lab)}">${arr(x.options).map((o, j) => `<label><input type="radio" name="${id}" value="${esc(str(o))}"${str(o) === str(val) || (val == null && !j) ? " checked" : ""}><span>${tx(o)}</span></label>`).join("")}</div>`;
          else if (ty === "checkbox" || ty === "switch" || ty === "toggle" || ty === "boolean") return `<label class="u-check"><input type="checkbox" data-l="${esc(lab)}"${val ? " checked" : ""}><span>${tx(lab)}</span></label>`;
          else if (ty === "textarea" || ty === "longtext") ctl = `<textarea rows="3" data-l="${esc(lab)}"${ph}>${esc(str(val ?? ""))}</textarea>`;
          else if (ty === "range" || ty === "slider") { const mn = num(x.min) || 0, mx = num(x.max) || 100; ctl = `<div class="u-range"><input type="range" min="${mn}" max="${mx}" step="${num(x.step) || 1}" value="${isFinite(num(val)) ? num(val) : (mn + mx) / 2}" data-l="${esc(lab)}"><output>${isFinite(num(val)) ? num(val) : (mn + mx) / 2}</output></div>`; }
          else ctl = `<input type="${/^(number|date|time|email|url)$/.test(ty) ? ty : "text"}" data-l="${esc(lab)}" value="${esc(str(val ?? ""))}"${ph}>`;
          return `<label class="u-field"><span>${tx(lab)}</span>${ctl}${x.hint ? `<small>${tx(x.hint)}</small>` : ""}</label>`;
        };
        return `<form class="u-form" data-title="${esc(str(title ?? ""))}">${title ? `<div class="u-h u-h4">${tx(title)}</div>` : ""}${n.description ? `<p class="u-text muted">${tx(n.description)}</p>` : ""}${fields.map(f).join("")}<div class="u-actions"><button type="submit" class="u-btn pri">${tx(n.submit ?? n.submitLabel ?? "Send")}</button></div></form>`;
      }
      case "code": case "pre":
        return `<pre class="u-code"><code${n.lang || n.language ? ` class="language-${esc(n.lang || n.language)}"` : ""}>${esc(str(n.text ?? n.code ?? n.content))}</code></pre>`;
      case "chart": case "graph": case "plot": {           // drawn by the page's charts (Chart.js), like a ```chart block
        const cfg = n.spec ?? n.config ?? (n.data ? { type: n.chart ?? n.chartType ?? n.kind2 ?? "bar", data: n.data, options: n.options } : null);
        return cfg ? `<div class="u-chart">${title ? `<div class="u-h u-h4">${tx(title)}</div>` : ""}<pre><code class="language-chart">${esc(JSON.stringify(cfg))}</code></pre></div>` : "";
      }
      case "mermaid": case "diagram": case "flow":
        return `<pre><code class="language-mermaid">${esc(str(n.code ?? n.text ?? n.source))}</code></pre>`;
      case "spacer": return `<div class="u-spacer"></div>`;
      default:
        if (kids !== undefined) return `<div class="u-stack">${title ? `<div class="u-h u-h3">${tx(title)}</div>` : ""}${ch()}</div>`;
        if (n.text ?? n.value ?? title) return `<p class="u-text">${tx(n.text ?? n.value ?? title)}</p>`;
        return "";
    }
  }

  function wire(box) {
    box.querySelectorAll("img").forEach(im => im.onerror = () => (im.closest(".u-cimg, figure.u-img") || im).remove());
    box.querySelectorAll("[data-send]").forEach(b => b.onclick = () => {
      if (!sendFn) return;
      b.closest(".u-choices, .u-actions")?.querySelectorAll("[data-send]").forEach(x => x.classList.toggle("picked", x === b));
      sendFn(b.dataset.send);
    });
    box.querySelectorAll(".u-tabs").forEach(tb => tb.querySelectorAll(".u-tabbar button").forEach(b => b.onclick = () => {
      tb.querySelectorAll(".u-tabbar button").forEach(x => x.classList.toggle("on", x === b));
      tb.querySelectorAll(".u-tabp").forEach(p => p.hidden = p.dataset.tab !== b.dataset.tab);
    }));
    box.querySelectorAll(".u-range input").forEach(r => r.oninput = () => { r.nextElementSibling.textContent = r.value; });
    box.querySelectorAll("form.u-form").forEach(f => f.onsubmit = e => {
      e.preventDefault(); if (!sendFn) return;
      const lines = [];
      f.querySelectorAll("[data-l]").forEach(el => {
        const l = el.dataset.l;
        const v = el.classList.contains("u-seg") ? el.querySelector("input:checked")?.value ?? "" : el.type === "checkbox" ? (el.checked ? "yes" : "no") : el.value;
        lines.push(`- ${l}: ${v}`);
      });
      sendFn(`${f.dataset.title ? f.dataset.title + "\n" : ""}${lines.join("\n")}`);
      f.classList.add("sent");
    });
  }

  // every finished ```ui block under root, drawn; one still streaming (not yet JSON) is left as code
  /* JSON still coming in, made whole: the open string ended (with the caret in it), a key with no value yet or a
     half-typed word dropped, the open brackets closed. What's there so far, drawn as it will look; null if nothing yet */
  function partial(src) {
    const stack = []; let inStr = false, esc_ = false, strStart = -1;
    for (let i = 0; i < src.length; i++) {
      const ch = src[i];
      if (inStr) { if (esc_) esc_ = false; else if (ch === "\\") esc_ = true; else if (ch === '"') inStr = false; continue; }
      if (ch === '"') { inStr = true; strStart = i; }
      else if (ch === "{" || ch === "[") stack.push(ch === "{" ? "}" : "]");
      else if (ch === "}" || ch === "]") stack.pop();
    }
    let t = src;
    if (inStr) t = t.replace(/\\(u[0-9a-fA-F]{0,3})?$/, "") + CARET + '"';
    const close = () => stack.slice().reverse().join("");
    const RULES = [/,$/,                                         // a comma before the next item
      /("(?:[^"\\]|\\.)*")\s*:$/,                                // a key, its value not begun
      /:$/, /(?:-|\d+\.|tr?u?|fa?l?s?|nu?l?)$/,                     // half a number or a word
      /(?<=[{,]\s*)"(?:[^"\\]|\\.)*"$/];                          // a key cut short (its string closed above)
    for (let k = 0; k < 8; k++) {                                  // one fix at a time, tried after each
      try { return JSON.parse(t + close()); } catch (_) {}
      t = t.replace(/\s+$/, "");
      const r = RULES.find(r => r.test(t)); if (!r) break;
      t = t.replace(r, "");
    }
    try { return JSON.parse(t + close()); } catch (_) { return null; }
  }

  // a block as written, or as a model often writes it: two blocks side by side ({...}, {...}) or a comma before a bracket
  function whole(src) {
    const j = joined(src), t2 = s => s.replace(/,(\s*[}\]])/g, "$1");
    for (const t of [src, `[${src}]`, t2(src), `[${t2(src)}]`, `[${j}]`, `[${t2(j)}]`]) { try { return JSON.parse(t); } catch (_) {} }
    const b = balanced(src), bj = joined(b);        // a stray closing bracket (one } too many): left out
    for (const t of [b, t2(b), `[${bj}]`, `[${t2(bj)}]`]) { try { return JSON.parse(t); } catch (_) {} }
    return undefined;
  }
  // a closing bracket that matches nothing open is dropped; what's still open at the end is closed
  function balanced(src) {
    const st = []; let inStr = false, esc_ = false, out = "";
    for (const ch of src) {
      if (inStr) { out += ch; if (esc_) esc_ = false; else if (ch === "\\") esc_ = true; else if (ch === '"') inStr = false; continue; }
      if (ch === '"') inStr = true;
      else if (ch === "{" || ch === "[") st.push(ch === "{" ? "}" : "]");
      else if (ch === "}" || ch === "]") { if (st[st.length - 1] !== ch) continue; st.pop(); }
      out += ch;
    }
    return out + st.reverse().join("");
  }
  // blocks written one after another with nothing between them ({…}\n{…}): the commas a list of them needs
  function joined(src) {
    let depth = 0, inStr = false, esc_ = false, out = "";
    for (let i = 0; i < src.length; i++) {
      const ch = src[i];
      if (!inStr && depth === 0 && (ch === "{" || ch === "[") && /[}\]]\s*$/.test(out)) out += ",";
      out += ch;
      if (inStr) { if (esc_) esc_ = false; else if (ch === "\\") esc_ = true; else if (ch === '"') inStr = false; continue; }
      if (ch === '"') inStr = true; else if (ch === "{" || ch === "[") depth++; else if (ch === "}" || ch === "]") depth--;
    }
    return out;
  }
  function several(src) {                      // a first block closed, and more after it
    let depth = 0, inStr = false, esc_ = false;
    for (let i = 0; i < src.length; i++) {
      const ch = src[i];
      if (inStr) { if (esc_) esc_ = false; else if (ch === "\\") esc_ = true; else if (ch === '"') inStr = false; continue; }
      if (ch === '"') inStr = true; else if (ch === "{" || ch === "[") depth++;
      else if ((ch === "}" || ch === "]") && --depth === 0) return /\S/.test(src.slice(i + 1));
    }
    return false;
  }

  // every ```ui block under root, drawn. A finished reply: only whole JSON (a broken block stays as code). A reply still
  // streaming (live): a block still coming is drawn as far as it has come, with a placeholder where the rest will go
  /* the same block across frames: its drawing is kept and changed in place (a word typed, a row added), never drawn
     afresh, so nothing on screen flickers, pictures don't load again, a bar doesn't restart; what's new fades in */
  const kept = new WeakMap();                  // a reply's element -> its ui blocks' drawings, in order
  function morph(a, b) {
    const an = [...a.childNodes], bn = [...b.childNodes];
    bn.forEach((y, i) => {
      const x = an[i];
      if (!x) { if (y.nodeType === 1) y.classList.add("u-in"); a.appendChild(y); return; }
      if (x.nodeType !== y.nodeType || x.nodeName !== y.nodeName) { if (y.nodeType === 1) y.classList.add("u-in"); a.replaceChild(y, x); return; }
      if (x.nodeType !== 1) { if (x.data !== y.data) x.data = y.data; return; }
      for (const at of [...x.attributes]) if (at.name !== "class" && !y.hasAttribute(at.name)) x.removeAttribute(at.name);
      for (const at of [...y.attributes]) if (at.name !== "class" && x.getAttribute(at.name) !== at.value) x.setAttribute(at.name, at.value);
      const cls = y.className + (x.classList.contains("u-in") ? " u-in" : "");
      if (x.className !== cls) x.className = cls;
      if (x.tagName === "INPUT" || x.tagName === "TEXTAREA" || x.tagName === "SELECT") return;   // what you typed stays
      morph(x, y);
    });
    for (let i = an.length - 1; i >= bn.length; i--) an[i].remove();
  }

  // every ```ui block under root, drawn. A finished reply: only whole JSON (a broken block stays as code). A reply still
  // streaming (live): a block still coming is drawn as far as it has come, with a placeholder where the rest will go
  function render(root, figure, live) {
    const boxes = kept.get(root) || [];
    [...root.querySelectorAll("pre > code.language-ui")].forEach((c, i) => {
      const src = c.textContent;
      let spec = whole(src), growing = false;
      if (spec === undefined) { if (!live) return; spec = partial(several(src) ? `[${joined(src)}` : src); growing = true; }
      let html = spec == null ? "" : node(spec, 0);
      if (!html && !growing) return;
      if (growing) html += `<div class="u-skel" aria-hidden="true"><i></i><i></i><i></i></div>`;
      let box = boxes[i];
      if (box) { const fresh = document.createElement("div"); fresh.innerHTML = html; morph(box, fresh); }
      else { box = document.createElement("div"); box.className = "u-root u-in"; box.innerHTML = html; boxes[i] = box; }
      const fig = figure && !live ? figure("ui", src) : document.createElement("figure");
      fig.classList.add("rich", "ui");
      if (live) fig.classList.add("streaming");
      wire(box);
      (fig.querySelector(".rv") || fig).append(box);
      c.closest("pre").replaceWith(fig);
    });
    if (boxes.length) kept.set(root, boxes);
  }
  return { asLink, render, node, parse: whole, setImgUrl: f => { imgUrl = f; }, setSend: f => { sendFn = f; } };
})();
