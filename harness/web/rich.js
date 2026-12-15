"use strict";
/* Rich replies (Basalt+ Agent): LaTeX maths, highlighted code, Mermaid diagrams and charts in rendered Markdown.
   Each library is fetched the first time a reply needs it, from agent/vendor (served by the harness: nothing comes from
   the web). app.js calls BRich.protect() around marked, so maths survives Markdown, and BRich.enhance() on a finished reply. */
window.BRich = (() => {
  const V = "/agent/vendor/";        // from the root: a chat page is /agent/<id>, where "agent/…" would miss
  const got = {};
  const script = src => got[src] ||= new Promise((ok, no) => {
    const s = document.createElement("script"); s.src = V + src;
    s.onload = ok; s.onerror = () => { setTimeout(() => delete got[src], 30000); no(new Error(`could not load ${src}`)); };   // tried again later, not every frame
    document.head.append(s);
  });
  const style = href => got[href] ||= new Promise(ok => {
    const l = document.createElement("link"); l.rel = "stylesheet"; l.href = V + href; l.onload = ok; l.onerror = ok;
    document.head.append(l);
  });
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  const light = () => document.documentElement.dataset.theme === "light";

  // ---- maths: taken out before Markdown (which eats \ and _), put back as spans KaTeX fills in ----
  const MATH = [
    [/\$\$([\s\S]+?)\$\$/g, true], [/\\\[([\s\S]+?)\\\]/g, true],
    [/\\\(([\s\S]+?)\\\)/g, false],
    [/(^|[^\\$\w])\$(?![\s\d])([^$\n]+?)(?<![\s\\])\$(?![\w$])/g, false],   // $x$, not "$5 and $10"
  ];
  function protect(text) {
    const found = [];
    const take = (tex, display) => { found.push([tex, display]); return `${found.length - 1}`; };
    // code (fenced or inline) keeps its dollars
    const out = String(text || "").split(/(```[\s\S]*?(?:```|$)|`[^`\n]*`)/g).map((part, i) => {
      if (i % 2) return part;
      for (const [re, display] of MATH) {
        part = part.replace(re, (m, a, b) => typeof b === "string" ? a + take(b, display) : take(a, display));
      }
      return part;
    }).join("");
    return {
      text: out,
      restore: html => found.length ? html.replace(/(\d+)/g, (m, n) => {
        if (!found[+n]) return m;                 // the same marks typed in the text itself: left as they were
        const [tex, display] = found[+n];
        return `<span class="math${display ? " display" : ""}" data-tex="${esc(tex.trim())}">${esc(tex)}</span>`;
      }) : html,
    };
  }

  async function maths(root) {
    const spans = [...root.querySelectorAll("span.math:not(.done)")];
    if (!spans.length) return;
    await Promise.all([style("katex/katex.min.css"), script("katex/katex.min.js")]);
    for (const s of spans) {
      s.classList.add("done");
      try { katex.render(s.dataset.tex, s, { displayMode: s.classList.contains("display"), throwOnError: false, output: "html" }); }
      catch (_) {}
    }
  }

  // ---- code: highlighted by language (or guessed for a block that names none) ----
  async function code(root) {
    const blocks = [...root.querySelectorAll("pre > code:not(.hljs)")]
      .filter(c => !DRAWN.test(c.className));
    if (!blocks.length) return;
    await script("hljs/highlight.min.js");
    for (const c of blocks) {
      const lang = (c.className.match(/language-([\w+#-]+)/) || [])[1];
      try {
        if (lang && hljs.getLanguage(lang)) c.innerHTML = hljs.highlight(c.textContent, { language: lang, ignoreIllegals: true }).value;
        else if (!lang && c.textContent.length < 20000) {        // no tag: the language is guessed, and named if it's a clear guess
          // text art (bar charts, grids, boxes) is no language: a guess that greys most of it as comments, or block and
          // box-drawing characters, leaves it plain rather than half-dimmed
          const src = c.textContent;
          if (prose(src)) { c.classList.add("hljs"); continue; }   // a poem, lyrics, a letter: words, no language
          const r = hljs.highlightAuto(src, GUESS.filter(l => hljs.getLanguage(l))), t = document.createElement("div");
          t.innerHTML = r.value;
          const greyed = [...t.querySelectorAll(".hljs-comment")].reduce((n, e) => n + e.textContent.length, 0);
          const art = /[\u2500-\u259F]/.test(src) || greyed > 0.3 * src.replace(/\s/g, "").length;
          if (!art) {
            c.innerHTML = r.value;
            if (r.language && r.relevance >= 5) c.closest("pre").dataset.lang = r.language;
          } else artBars(c);
        }
      } catch (_) {}
      c.classList.add("hljs");
      if (lang) c.closest("pre").dataset.lang = lang;
    }
  }

  // the languages an untagged block may be guessed as: the common ones (the whole list guesses Visual Basic, Lisp and
  // the like for plain words)
  const GUESS = ["bash", "shell", "python", "javascript", "typescript", "json", "xml", "css", "scss", "sql", "yaml", "ini",
    "c", "cpp", "csharp", "java", "kotlin", "go", "rust", "swift", "php", "ruby", "lua", "perl", "r", "dockerfile",
    "makefile", "diff", "markdown", "plaintext", "powershell", "nginx", "cmake", "graphql", "protobuf"];
  // mostly words and ordinary punctuation, hardly any of the symbols code is made of
  function prose(src) {
    const t = src.replace(/\s+/g, ""); if (!t) return true;
    const sym = (t.match(/[{}()[\];=<>$#@\\|&*+\/^~`%]/g) || []).length;
    const letters = (t.match(/\p{L}/gu) || []).length;
    return sym / t.length < 0.02 && letters / t.length > 0.75;
  }

  /* text-art bars: the code font has no block characters, so the browser borrows them from another font and they
     don't meet (thin seams, a hair off the grid). Each run is drawn as one solid bar on the code font's own grid instead;
     the characters stay underneath, unseen, so copying the block still gives the text */
  const BLOCK = { "█": 1, "▉": .875, "▊": .75, "▋": .625, "▌": .5, "▍": .375, "▎": .25, "▏": .125 }, SHADE = { "░": .25, "▒": .5, "▓": .75 };
  function artBars(c) {
    if (!/[\u2588-\u2593]/.test(c.textContent)) return;
    const walk = document.createTreeWalker(c, NodeFilter.SHOW_TEXT), texts = [];
    while (walk.nextNode()) texts.push(walk.currentNode);
    for (const t of texts) {
      const parts = t.data.split(/(█+[▉▊▋▌▍▎▏]?|[▉▊▋▌▍▎▏]|░+|▒+|▓+)/);
      if (parts.length < 2) continue;
      const frag = document.createDocumentFragment();
      parts.forEach((x, i) => {
        if (!x) return;
        if (i % 2 === 0) return frag.append(x);
        const shade = SHADE[x[0]], fill = shade ? x.length : [...x].reduce((n, ch) => n + (BLOCK[ch] || 0), 0);
        const b = document.createElement("span");
        b.className = "tbar"; b.textContent = x;
        b.style.setProperty("--n", x.length); b.style.setProperty("--fill", fill); if (shade) b.style.setProperty("--a", shade);
        frag.append(b);
      });
      t.replaceWith(frag);
    }
  }

  // ---- diagrams: ```mermaid blocks drawn as SVG, the source a click away ----
  let mermaidReady = null, mermaidTheme = "", seq = 0;
  /* drawn diagrams are kept in the browser (by theme and source), so a reload puts them back at once instead of loading
     Mermaid and drawing each again. Each SVG's id is scoped into its own styles: kept with a stand-in, given a fresh one */
  const RUN = Math.random().toString(36).slice(2, 7), SVG_KEY = "brich.svg", SVG_MAX = 80;
  let svgMap = null;
  const svgAll = () => svgMap ||= (() => { try { return new Map(JSON.parse(localStorage.getItem(SVG_KEY) || "[]")); } catch (_) { return new Map(); } })();
  const svgKept = (key, id) => { const v = svgAll().get(key); return v && id ? v.split("\u0000ID").join(id) : v; };
  function svgKeep(key, svg, id) {
    const m = svgAll(); m.delete(key); m.set(key, svg.split(id).join("\u0000ID"));
    while (m.size > SVG_MAX) m.delete(m.keys().next().value);
    for (;;) {
      try { localStorage.setItem(SVG_KEY, JSON.stringify([...m])); return; }
      catch (_) { if (m.size <= 1) return; m.delete(m.keys().next().value); }       // full: the oldest go first
    }
  }
  async function diagrams(root) {
    const blocks = [...root.querySelectorAll("pre > code.language-mermaid")];
    if (!blocks.length) return;
    const theme = light() ? "neutral" : "dark";
    if (blocks.every(c => svgKept(`${theme}\n${c.textContent}`))) {      // every one drawn before: no library to wait for
      for (const c of blocks) {
        const fig = figure("diagram", c.textContent);
        fig.querySelector(".rv").innerHTML = svgKept(`${theme}\n${c.textContent}`, `bm-${RUN}-${++seq}`);
        c.closest("pre").replaceWith(fig);
      }
      return;
    }
    await script("mermaid.min.js");
    if (mermaidTheme !== theme) {
      mermaid.initialize({ startOnLoad: false, securityLevel: "strict", theme, fontFamily: "Geist, Helvetica Neue, Arial, sans-serif",
        themeVariables: light() ? {} : { background: "transparent", primaryColor: "#1E252B", primaryBorderColor: "#56616C",
          primaryTextColor: "#E9ECEE", lineColor: "#7E8993", secondaryColor: "#12161A", tertiaryColor: "#0C0F12", edgeLabelBackground: "#0C0F12" } });
      mermaidTheme = theme;
    }
    for (const c of blocks) {
      const pre = c.closest("pre"), src = c.textContent;
      const fig = figure("diagram", src);
      try {
        const id = `bm-${RUN}-${++seq}`, key = `${theme}\n${src}`;
        let svg = svgKept(key, id);
        if (!svg) { svg = (await mermaid.render(id, src)).svg; svgKeep(key, svg, id); }   // drawn before it goes in: one swap
        fig.querySelector(".rv").innerHTML = svg;
        pre.replaceWith(fig);
      } catch (e) {
        pre.replaceWith(fig);
        fig.querySelector(".rv").innerHTML = `<div class="rich-err">This diagram didn't draw: ${esc((e && e.message || String(e)).split("\n")[0])}</div>`;
        fig.classList.add("src-open");
      }
    }
  }

  // ---- charts: a ```chart block of Chart.js JSON ({type, data, options}) ----
  async function charts(root) {
    const blocks = [...root.querySelectorAll("pre > code.language-chart")];
    if (!blocks.length) return;
    await script("chart.umd.min.js");
    const css = getComputedStyle(document.documentElement);
    const fg2 = css.getPropertyValue("--fg-2").trim() || "#A7B0B8", line = css.getPropertyValue("--line").trim() || "#1A2026";
    const PALETTE = ["#FF7A3D", "#6E9CC9", "#A3B84B", "#E9C341", "#9A86E0", "#D93A5B", "#4FC3A1", "#C2CAD0"];
    for (const c of blocks) {
      const pre = c.closest("pre"), src = c.textContent;
      const fig = figure("chart", src);
      pre.replaceWith(fig);
      try {
        const cfg = JSON.parse(src);
        (cfg.data?.datasets || []).forEach((d, i) => {
          const col = PALETTE[i % PALETTE.length];
          const pie = /^(pie|doughnut|polarArea)$/.test(cfg.type);
          if (d.backgroundColor === undefined) d.backgroundColor = pie ? (d.data || []).map((_, j) => PALETTE[j % PALETTE.length]) : cfg.type === "line" ? col + "33" : col;
          if (d.borderColor === undefined) d.borderColor = pie ? "transparent" : col;
        });
        cfg.options = cfg.options || {};
        cfg.options.responsive = true; cfg.options.maintainAspectRatio = false;
        cfg.options.animation = false;                 // drawn finished: a reload doesn't replay bars growing in
        Chart.defaults.color = fg2; Chart.defaults.borderColor = line;
        Chart.defaults.font.family = "Geist, Helvetica Neue, Arial, sans-serif";
        const box = document.createElement("div"); box.className = "chart-box";
        const cv = document.createElement("canvas"); box.append(cv);
        fig.querySelector(".rv").append(box);
        new Chart(cv, cfg);
      } catch (e) {
        fig.querySelector(".rv").innerHTML = `<div class="rich-err">This chart didn't draw: ${esc(e.message || e)}</div>`;
        fig.classList.add("src-open");
      }
    }
  }

  // the code blocks drawn as something else rather than highlighted
  const DRAWN = /language-(mermaid|chart|svg|csv|tsv|cards|ui)\b/;

  /* ---- pictures: a ```svg block, shown as an image: an image runs no scripts and loads nothing from elsewhere, so a
     reply's SVG can't do more than be looked at ---- */
  function pictures(root) {
    for (const c of root.querySelectorAll("pre > code.language-svg")) {
      let src = c.textContent.trim();
      const fig = figure("picture", src);
      const doc = new DOMParser().parseFromString(src, "image/svg+xml"), svg = doc.documentElement;
      if (svg.nodeName !== "svg" || doc.querySelector("parsererror")) continue;      // not an SVG: left as code
      if (!svg.getAttribute("xmlns")) svg.setAttribute("xmlns", "http://www.w3.org/2000/svg");
      const vb = (svg.getAttribute("viewBox") || "").split(/[\s,]+/).map(Number);
      if (!svg.getAttribute("width") && vb.length === 4 && vb[2] > 0) { svg.setAttribute("width", vb[2]); svg.setAttribute("height", vb[3]); }   // a size of its own
      src = new XMLSerializer().serializeToString(svg);
      fig._svg = src;
      const img = new Image(); img.alt = ""; img.className = "pic";
      img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(src);
      fig.querySelector(".rv").append(img);
      c.closest("pre").replaceWith(fig);
    }
  }

  /* ---- cards: a ```cards block of JSON, the things a reply compares or lists drawn as cards in a grid ----
     [{title, subtitle, value, badge, tone, image, fields: {label: value} | [[label, value]], tags: [...], body, link}]
     or {"cards": [...], "layout": "list"}. Built as text into the page's own elements: nothing in it runs or loads,
     save a picture from this chat's folder and a link that opens in a new tab. */
  const TONES = { good: 1, warn: 1, bad: 1, info: 1 };
  let imgUrl = p => p;                         // set by app.js: a path in this chat's folder to the address that serves it
  function cards(root) {
    for (const c of root.querySelectorAll("pre > code.language-cards")) {
      const src = c.textContent;
      let spec;
      try { spec = JSON.parse(src); } catch (_) { continue; }                     // not finished or not JSON: left as code
      const list = Array.isArray(spec) ? spec : spec?.cards;
      if (!Array.isArray(list) || !list.length || list.length > 60) continue;
      const fig = figure("cards", src);
      const grid = document.createElement("div");
      grid.className = `cardgrid ${spec?.layout === "list" || list.length === 1 ? "one" : ""}`;
      const txt = v => esc(v == null ? "" : typeof v === "object" ? JSON.stringify(v) : String(v));
      grid.innerHTML = list.filter(k => k && typeof k === "object").map(k => {
        const fields = Array.isArray(k.fields) ? k.fields.map(f => Array.isArray(f) ? f : [f?.label, f?.value])
          : k.fields && typeof k.fields === "object" ? Object.entries(k.fields) : [];
        const link = typeof k.link === "string" ? { url: k.link } : k.link;
        const url = link && /^https?:\/\//i.test(link.url || "") ? link.url : "";
        let img = typeof k.image === "string" && k.image && !/^(javascript|data):/i.test(k.image) ? k.image : "";
        if (/^https?:/i.test(img) && window.BImgSeen && !window.BImgSeen(img)) img = "";   // a made-up address (it could carry a secret out): not loaded
        const tone = TONES[k.tone] ? ` ${k.tone}` : "";
        // a badge says a verdict ("My pick"); a category word ("Info", "Specs") adds nothing, so it isn't drawn
        const badge = k.badge && !/^(info|information|details?|specs?|facts?|overview|summary|key facts|good|warn(ing)?|bad|note)$/i.test(String(k.badge).trim()) ? k.badge : "";
        return `<div class="card${tone}">`
          + (img ? `<div class="ci"><img src="${esc(/^https?:/i.test(img) ? img : imgUrl(img))}" alt="" loading="lazy"></div>` : "")
          + `<div class="cb">`
          + `<div class="chd"><div class="ctt">${k.title ? `<span class="ct">${txt(k.title)}</span>` : ""}${k.subtitle ? `<span class="cs">${txt(k.subtitle)}</span>` : ""}</div>`
          + (badge ? `<span class="cbadge${tone}">${txt(badge)}</span>` : "") + `</div>`
          + (k.value != null && k.value !== "" ? `<div class="cv${String(k.value).length > 22 ? " long" : ""}">${txt(k.value)}</div>` : "")   // a sentence, not a figure: body size
          + (fields.length ? `<div class="cf">${fields.slice(0, 12).map(([l, v]) => `<div><span class="cfl">${txt(l)}</span><span class="cfv">${window.BUI?.asLink(v) || txt(v)}</span></div>`).join("")}</div>` : "")
          + (k.body ? `<p class="cp">${txt(k.body)}</p>` : "")
          + (Array.isArray(k.tags) && k.tags.length ? `<div class="ctags">${k.tags.slice(0, 8).map(t => `<span>${txt(t)}</span>`).join("")}</div>` : "")
          + (url ? `<a class="cl" href="${esc(url)}" target="_blank" rel="noopener noreferrer">${txt(link.label || new URL(url).hostname)} ↗</a>` : "")
          + `</div></div>`;
      }).join("");
      grid.querySelectorAll(".ci img").forEach(im => im.onerror = () => im.closest(".ci").remove());   // a picture that isn't there: no empty frame
      fig.querySelector(".rv").append(grid);
      c.closest("pre").replaceWith(fig);
    }
  }

  /* ---- tables: a ```csv or ```tsv block as a table, sorted by a click on a column's name ---- */
  function parseCsv(text, sep) {
    const rows = []; let row = [], cell = "", q = false;
    for (let i = 0; i < text.length; i++) {
      const ch = text[i];
      if (q) { if (ch === '"') { if (text[i + 1] === '"') { cell += '"'; i++; } else q = false; } else cell += ch; }
      else if (ch === '"' && cell === "") q = true;
      else if (ch === sep) { row.push(cell); cell = ""; }
      else if (ch === "\n" || ch === "\r") { if (ch === "\r" && text[i + 1] === "\n") i++; row.push(cell); rows.push(row); row = []; cell = ""; }
      else cell += ch;
    }
    if (cell !== "" || row.length) { row.push(cell); rows.push(row); }
    return rows.filter(r => r.some(x => x.trim() !== ""));
  }
  function tables(root) {
    for (const c of root.querySelectorAll("pre > code.language-csv, pre > code.language-tsv")) {
      const tsv = c.classList.contains("language-tsv"), src = c.textContent;
      const rows = parseCsv(src.trim(), tsv ? "\t" : ",");
      if (rows.length < 2 || rows.length > 5000) continue;
      const fig = figure("table", src);
      fig._csv = tsv ? rows.map(r => r.map(v => /[",\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v).join(",")).join("\n") : src.trim();
      const [head, ...body] = rows, n = Math.max(...rows.map(r => r.length));
      const num = v => v.trim() !== "" && !isNaN(Number(v.replace(/[,%$\s]/g, "")));
      const numeric = [...Array(n)].map((_, j) => body.every(r => !r[j] || num(r[j])) && body.some(r => r[j]));
      const t = document.createElement("table"); t.className = "csv";
      const draw = rs => { t.tBodies[0].innerHTML = rs.map(r => `<tr>${[...Array(n)].map((_, j) => `<td${numeric[j] ? ' class="n"' : ""}>${esc(r[j] ?? "")}</td>`).join("")}</tr>`).join(""); };
      t.innerHTML = `<thead><tr>${[...Array(n)].map((_, j) => `<th data-j="${j}"${numeric[j] ? ' class="n"' : ""}>${esc(head[j] ?? "")}</th>`).join("")}</tr></thead><tbody></tbody>`;
      let by = -1, dir = 1;
      t.tHead.onclick = e => {
        const th = e.target.closest("th"); if (!th) return;
        const j = +th.dataset.j; dir = by === j ? -dir : 1; by = j;
        const key = r => numeric[j] ? Number(String(r[j] ?? "").replace(/[,%$\s]/g, "")) : String(r[j] ?? "").toLowerCase();
        draw([...body].sort((a, b) => (key(a) > key(b) ? 1 : key(a) < key(b) ? -1 : 0) * dir));
        t.querySelectorAll("th").forEach(x => x.removeAttribute("aria-sort")); th.setAttribute("aria-sort", dir > 0 ? "ascending" : "descending");
      };
      draw(body);
      const wrap = document.createElement("div"); wrap.className = "csv-wrap"; wrap.append(t);
      fig.querySelector(".rv").append(wrap);
      c.closest("pre").replaceWith(fig);
    }
  }

  /* ---- downloads: every chart and diagram saves as a picture (and a chart as its data, a diagram as its SVG) ---- */
  const SAVES = { chart: ["png", "csv"], diagram: ["png", "svg"], picture: ["png", "svg"], table: ["csv"] };
  const slug = (s, d) => (String(s || "").toLowerCase().replace(/[^\w]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 60) || d);
  function fetchOut(blob, name) {
    const u = URL.createObjectURL(blob);
    Object.assign(document.createElement("a"), { href: u, download: name }).click();
    setTimeout(() => URL.revokeObjectURL(u), 4000);
  }
  const blobOf = cv => new Promise((ok, no) => cv.toBlob(b => b ? ok(b) : no(new Error("the picture could not be made")), "image/png"));
  const bgOf = fig => getComputedStyle(fig).backgroundColor || (light() ? "#fff" : "#0C0F12");
  function chartName(src, d) {
    try { const c = JSON.parse(src), t = c.options?.plugins?.title?.text; return slug(Array.isArray(t) ? t.join(" ") : t || c.data?.datasets?.[0]?.label, d); }
    catch (_) { return d; }
  }
  function csvOf(src) {                       // the chart's own numbers: a row per label, a column per series
    const c = JSON.parse(src), ds = c.data?.datasets || [], q = v => /[",\n]/.test(String(v ?? "")) ? `"${String(v).replace(/"/g, '""')}"` : String(v ?? "");
    const xy = ds.some(d => (d.data || []).some(p => p && typeof p === "object"));
    if (xy) return ["series,x,y" + (ds.some(d => (d.data || []).some(p => p?.r != null)) ? ",r" : ""),
      ...ds.flatMap(d => (d.data || []).map(p => [d.label, p?.x, p?.y, ...(p?.r != null ? [p.r] : [])].map(q).join(",")))].join("\n");
    const labels = c.data?.labels || (ds[0]?.data || []).map((_, i) => i + 1);
    return [["label", ...ds.map((d, i) => d.label || `series ${i + 1}`)].map(q).join(","),
      ...labels.map((l, i) => [l, ...ds.map(d => d.data?.[i])].map(q).join(","))].join("\n");
  }
  function svgText(svg) {                     // standalone: its size, its namespace and the page's background behind it
    const c = svg.cloneNode(true), box = svg.getBoundingClientRect();
    c.setAttribute("xmlns", "http://www.w3.org/2000/svg");
    c.setAttribute("width", Math.ceil(box.width)); c.setAttribute("height", Math.ceil(box.height));
    c.style.maxWidth = "none";
    return [new XMLSerializer().serializeToString(c), box];
  }
  async function save(fig, kind, as, src) {
    const name = kind === "chart" ? chartName(src, "chart") : kind;
    if (kind === "table") return fetchOut(new Blob([fig._csv], { type: "text/csv" }), `table.csv`);
    if (kind === "picture") {                   // the SVG as written; as a PNG, drawn at twice its size
      if (as === "svg") return fetchOut(new Blob([fig._svg], { type: "image/svg+xml" }), "picture.svg");
      const img = fig.querySelector(".rv img"), scale = Math.max(2, devicePixelRatio || 1), out = document.createElement("canvas");
      await img.decode();
      out.width = Math.ceil(img.naturalWidth * scale); out.height = Math.ceil(img.naturalHeight * scale);
      out.getContext("2d").drawImage(img, 0, 0, out.width, out.height);
      return fetchOut(await blobOf(out), "picture.png");
    }
    if (as === "csv") return fetchOut(new Blob([csvOf(src)], { type: "text/csv" }), `${name}.csv`);
    if (kind === "chart") {                     // the drawn canvas, on the card's background (a bare canvas is see-through)
      const cv = fig.querySelector("canvas"), out = document.createElement("canvas");
      out.width = cv.width; out.height = cv.height;
      const g = out.getContext("2d"); g.fillStyle = bgOf(fig); g.fillRect(0, 0, out.width, out.height); g.drawImage(cv, 0, 0);
      return fetchOut(await blobOf(out), `${name}.png`);
    }
    const svg = fig.querySelector(".rv svg");
    if (!svg) throw new Error("nothing drawn to save");
    const [text, box] = svgText(svg);
    if (as === "svg") return fetchOut(new Blob([text], { type: "image/svg+xml" }), `${name}.svg`);
    const img = new Image(), scale = Math.max(2, devicePixelRatio || 1);
    img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(text);
    await img.decode();
    const out = document.createElement("canvas");
    out.width = Math.ceil(box.width * scale); out.height = Math.ceil(box.height * scale);
    const g = out.getContext("2d"); g.fillStyle = bgOf(fig); g.fillRect(0, 0, out.width, out.height);
    g.drawImage(img, 0, 0, out.width, out.height);
    return fetchOut(await blobOf(out), `${name}.png`);
  }

  /* a diagram or picture zooms: the − / % / + buttons, a pinch or Ctrl/⌘ + scroll (about the point under it), a double
     click; zoomed in, a drag moves it about. Full screen gives it the whole window (Esc or the button again to leave) */
  function zoomable(fig) {
    const rv = fig.querySelector(".rv"), cap = fig.querySelector("figcaption");
    const z = { s: 1, x: 0, y: 0 };
    const ui = document.createElement("span"); ui.className = "rich-zoom";
    ui.innerHTML = `<button type="button" data-z="out" title="Zoom out" aria-label="Zoom out">−</button><button type="button" data-z="reset" title="Back to fit" class="zp">100%</button><button type="button" data-z="in" title="Zoom in" aria-label="Zoom in">+</button><button type="button" data-z="full" title="Full screen">Full screen</button>`;
    cap.prepend(ui);
    const target = () => rv.querySelector(":scope > svg, :scope > img, :scope > .pic > svg, :scope > *");
    const draw = () => {
      const t = target(); if (!t) return;
      if (z.s <= 1.001) { z.s = 1; z.x = 0; z.y = 0; }
      t.style.transformOrigin = "0 0";
      t.style.transform = z.s === 1 ? "" : `translate(${z.x}px, ${z.y}px) scale(${z.s})`;
      fig.classList.toggle("zoomed", z.s > 1);
      ui.querySelector(".zp").textContent = Math.round(z.s * 100) + "%";
    };
    // zoom to s about a point given in the box's own pixels, so what is under it stays under it
    const to = (s, px, py) => {
      const t = target(); if (!t) return;
      s = Math.min(12, Math.max(1, s));
      if (px == null) { px = rv.clientWidth / 2; py = rv.clientHeight / 2; }
      // where the drawing sits unzoomed, inside the box (an SVG has no offsetLeft: from its box, less the move it has now)
      const tr = t.getBoundingClientRect(), br = rv.getBoundingClientRect();
      const o = tr.left - br.left + rv.scrollLeft - z.x, oy = tr.top - br.top + rv.scrollTop - z.y;
      const lx = (px - o - z.x) / z.s, ly = (py - oy - z.y) / z.s;
      z.x = px - o - lx * s; z.y = py - oy - ly * s; z.s = s; draw();
    };
    const at = e => { const r = rv.getBoundingClientRect(); return [e.clientX - r.left + rv.scrollLeft, e.clientY - r.top + rv.scrollTop]; };
    ui.onclick = e => {
      const b = e.target.closest("button"); if (!b) return;
      if (b.dataset.z === "in") to(z.s * 1.5); else if (b.dataset.z === "out") to(z.s / 1.5);
      else if (b.dataset.z === "reset") { z.s = 1; draw(); }
      else full(!fig.classList.contains("zfull"));
    };
    // full screen: the figure goes into a modal dialog where it stands, which the browser draws above everything (the
    // chat's header and message box included) while the page's styles still reach it; Esc closes the dialog
    let dlg = null;
    function full(on) {
      if (on && !dlg) {
        dlg = document.createElement("dialog"); dlg.className = "rich-full";
        fig.before(dlg); dlg.append(fig);
        dlg.addEventListener("cancel", e => { e.preventDefault(); full(false); });
        dlg.showModal();
      } else if (!on && dlg) {
        const d = dlg; dlg = null; d.close(); d.replaceWith(fig);
      }
      fig.classList.toggle("zfull", on);
      ui.querySelector('[data-z="full"]').textContent = on ? "Exit full screen" : "Full screen";
      z.s = 1; draw();
    }
    // a click on it opens it full screen (once there, a double click zooms, as before)
    rv.addEventListener("click", e => { if (!fig.classList.contains("zfull") && !e.target.closest("a, button")) full(true); });
    rv.style.cursor = "zoom-in";
    rv.addEventListener("wheel", e => {
      if (!(e.ctrlKey || e.metaKey) && !fig.classList.contains("zfull")) return;   // plain scrolling still scrolls the chat
      e.preventDefault();
      const [px, py] = at(e); to(z.s * Math.exp(-e.deltaY * (e.ctrlKey ? .01 : .002)), px, py);
    }, { passive: false });
    rv.addEventListener("dblclick", e => { if (e.target.closest("a")) return; const [px, py] = at(e); to(z.s * 2, px, py); });
    // dragging (one pointer) moves it; two pointers pinch
    const pts = new Map(); let pinch = null;
    rv.addEventListener("pointerdown", e => {
      if (z.s === 1 && e.pointerType === "mouse") return;
      pts.set(e.pointerId, [e.clientX, e.clientY]);
      if (pts.size === 2) { const [a, b] = [...pts.values()]; pinch = { d: Math.hypot(a[0] - b[0], a[1] - b[1]), s: z.s }; }
      if (z.s > 1 || pts.size === 2) { rv.setPointerCapture(e.pointerId); e.preventDefault(); }
    });
    rv.addEventListener("pointermove", e => {
      if (!pts.has(e.pointerId)) return;
      const [ox, oy] = pts.get(e.pointerId); pts.set(e.pointerId, [e.clientX, e.clientY]);
      if (pts.size === 2 && pinch) {
        const [a, b] = [...pts.values()], r = rv.getBoundingClientRect();
        to(pinch.s * Math.hypot(a[0] - b[0], a[1] - b[1]) / pinch.d, (a[0] + b[0]) / 2 - r.left, (a[1] + b[1]) / 2 - r.top);
      } else if (z.s > 1) { z.x += e.clientX - ox; z.y += e.clientY - oy; draw(); }
    });
    const up = e => { pts.delete(e.pointerId); if (pts.size < 2) pinch = null; };
    rv.addEventListener("pointerup", up); rv.addEventListener("pointercancel", up);
  }

  function figure(kind, src) {
    const fig = document.createElement("figure");
    fig.className = `rich ${kind}`;
    const saves = (SAVES[kind] || []).map(f => `<button type="button" class="rich-dl" data-as="${f}" title="Download as ${f.toUpperCase()}">${f.toUpperCase()}</button>`).join("");
    fig.innerHTML = `<div class="rv"></div><figcaption>${saves}${saves ? `<span class="rich-gap"></span>` : ""}<button type="button" class="rich-src">Source</button><button type="button" class="rich-copy">Copy</button></figcaption><pre class="rs"><code>${esc(src)}</code></pre>`;
    fig.querySelectorAll(".rich-dl").forEach(b => b.onclick = () => save(fig, kind, b.dataset.as, src).catch(e => {
      b.textContent = "Failed"; b.title = String(e.message || e); setTimeout(() => { b.textContent = b.dataset.as.toUpperCase(); }, 1600); }));
    fig.querySelector(".rich-src").onclick = () => fig.classList.toggle("src-open");
    if (kind === "diagram" || kind === "picture" || kind === "chart") zoomable(fig);
    fig.querySelector(".rich-copy").onclick = e => navigator.clipboard?.writeText(src).then(() => {
      e.target.textContent = "Copied"; setTimeout(() => { e.target.textContent = "Copy"; }, 1200); });
    return fig;
  }

  // a finished reply: everything at once; each part fetches its library only when the reply has one
  const pending = new Set();
  function enhance(root) {
    if (!root) return;
    try { window.BUI?.render(root, figure); } catch (_) {}   // a ```ui layout first: charts and diagrams inside it draw below
    try { pictures(root); tables(root); cards(root); } catch (_) {}
    const all = Promise.allSettled([maths(root), code(root), diagrams(root), charts(root)]);
    pending.add(all); all.then(() => pending.delete(all));
  }
  // everything handed to enhance so far, drawn (or given up on)
  const settled = () => Promise.allSettled([...pending]);
  // a reply still streaming in: drawn again every frame, so what can be drawn at once is (maths, code colours, from the
  // libraries once loaded; the first use loads them, and the next frame has them). Diagrams and charts wait for the end:
  // half a diagram doesn't parse.
  // what a frame drew is kept, by its source: the next frame (which draws the reply again) reuses it, rather than
  // running KaTeX and highlight.js over every equation and block each time
  const liveCache = new Map();
  const cached = (key, make) => {
    if (liveCache.has(key)) { const v = liveCache.get(key); liveCache.delete(key); liveCache.set(key, v); return v; }   // least recently used goes first
    const v = make();
    if (liveCache.size >= 400) liveCache.delete(liveCache.keys().next().value);
    liveCache.set(key, v); return v;
  };
  function live(root) {
    if (!root) return;
    try { cards(root); window.BUI?.render(root, figure, true); } catch (_) {}   // a finished cards or ui block draws at once; one still coming stays as code
    const spans = root.querySelectorAll("span.math:not(.done)");
    if (spans.length) {
      if (typeof katex === "undefined") { style("katex/katex.min.css"); script("katex/katex.min.js").catch(() => {}); }
      else for (const s of spans) {
        s.classList.add("done");
        const display = s.classList.contains("display");
        s.innerHTML = cached(`m${display ? 1 : 0}${s.dataset.tex}`, () => {
          try { return katex.renderToString(s.dataset.tex, { displayMode: display, throwOnError: false, output: "html" }); } catch (_) { return s.innerHTML; }
        });
      }
    }
    const blocks = [...root.querySelectorAll("pre > code:not(.hljs)")].filter(c => !DRAWN.test(c.className));
    if (blocks.length) {
      if (typeof hljs === "undefined") script("hljs/highlight.min.js").catch(() => {});
      else for (const c of blocks) {
        const lang = (c.className.match(/language-([\w+#-]+)/) || [])[1];
        if (lang && hljs.getLanguage(lang) && c.textContent.length < 40000) {
          const src = c.textContent;
          c.innerHTML = cached(`c${lang}\n${src}`, () => { try { return hljs.highlight(src, { language: lang, ignoreIllegals: true }).value; } catch (_) { return c.innerHTML; } });
          c.classList.add("hljs"); c.closest("pre").dataset.lang = lang;
        }
      }
    }
  }
  return { protect, enhance, maths, live, settled, setImgUrl: f => { imgUrl = f; window.BUI?.setImgUrl(f); } };
})();
