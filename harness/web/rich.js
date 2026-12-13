"use strict";
/* Rich replies (Basalt+ Agent): LaTeX maths, highlighted code, Mermaid diagrams and charts in rendered Markdown.
   Each library is fetched the first time a reply needs it, from agent/vendor (served by the harness: nothing comes from
   the web). app.js calls BRich.protect() around marked, so maths survives Markdown, and BRich.enhance() on a finished reply. */
window.BRich = (() => {
  const V = "agent/vendor/";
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
      .filter(c => !/language-(mermaid|chart)\b/.test(c.className));
    if (!blocks.length) return;
    await script("hljs/highlight.min.js");
    for (const c of blocks) {
      const lang = (c.className.match(/language-([\w+#-]+)/) || [])[1];
      try {
        if (lang && hljs.getLanguage(lang)) c.innerHTML = hljs.highlight(c.textContent, { language: lang, ignoreIllegals: true }).value;
        else if (!lang && c.textContent.length < 20000) {        // no tag: the language is guessed, and named if it's a clear guess
          // text art (bar charts, grids, boxes) is no language: a guess that greys most of it as comments, or block and
          // box-drawing characters, leaves it plain rather than half-dimmed
          const src = c.textContent, r = hljs.highlightAuto(src), t = document.createElement("div");
          t.innerHTML = r.value;
          const greyed = [...t.querySelectorAll(".hljs-comment")].reduce((n, e) => n + e.textContent.length, 0);
          const art = /[\u2500-\u259F]/.test(src) || greyed > 0.3 * src.replace(/\s/g, "").length;
          if (!art) {
            c.innerHTML = r.value;
            if (r.language && r.relevance >= 5) c.closest("pre").dataset.lang = r.language;
          }
        }
      } catch (_) {}
      c.classList.add("hljs");
      if (lang) c.closest("pre").dataset.lang = lang;
    }
  }

  // ---- diagrams: ```mermaid blocks drawn as SVG, the source a click away ----
  let mermaidReady = null, mermaidTheme = "", seq = 0;
  async function diagrams(root) {
    const blocks = [...root.querySelectorAll("pre > code.language-mermaid")];
    if (!blocks.length) return;
    await script("mermaid.min.js");
    const theme = light() ? "neutral" : "dark";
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
        const { svg } = await mermaid.render(`bm-${++seq}`, src);   // drawn before it goes in: one swap, no empty box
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

  function figure(kind, src) {
    const fig = document.createElement("figure");
    fig.className = `rich ${kind}`;
    fig.innerHTML = `<div class="rv"></div><figcaption><button type="button" class="rich-src">Source</button><button type="button" class="rich-copy">Copy</button></figcaption><pre class="rs"><code>${esc(src)}</code></pre>`;
    fig.querySelector(".rich-src").onclick = () => fig.classList.toggle("src-open");
    fig.querySelector(".rich-copy").onclick = e => navigator.clipboard?.writeText(src).then(() => {
      e.target.textContent = "Copied"; setTimeout(() => { e.target.textContent = "Copy"; }, 1200); });
    return fig;
  }

  // a finished reply: everything at once; each part fetches its library only when the reply has one
  function enhance(root) {
    if (!root) return;
    maths(root).catch(() => {});
    code(root).catch(() => {});
    diagrams(root).catch(() => {});
    charts(root).catch(() => {});
  }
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
    const blocks = [...root.querySelectorAll("pre > code:not(.hljs)")].filter(c => !/language-(mermaid|chart)\b/.test(c.className));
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
  return { protect, enhance, maths, live };
})();
