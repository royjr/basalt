"use strict";
/* Basalt+: the engine at a glance in the top bar of every page: the experts at work as the engine reports them
   (each cell's lookups a second, no effects) across the whole bar, behind its links, and decode and prefill on a pill in its middle. It
   reads the state the bar already follows (BTBar.snapshot) as it lands, and puts itself back whenever the bar redraws.
   Loaded by fork.js. */
const BTEngine = (function () {
const ENG = { timer: 0, heat: null, el: null, watch: null };
const ENG_HTML = `<a class="ag-eng" href="/" data-view="console" hidden title="The engine now: decode and prefill, and the experts at work behind the bar. Opens the Console.">
  <span class="ov"><span class="eg dec"><span class="k">Decode</span><b class="v"></b></span><span class="eg pre"><span class="k">Prefill</span><b class="v"></b></span></span></a>`;
const cvs = () => ENG.cv;
const HEX = { cols: 34, rows: 5, r: 5.4, gap: 1.2 };   // 5 rows fill the 60px bar
// as many columns as span the bar
function fitCols() {
  const top = document.getElementById("top"), cv = ENG.cv;
  if (!top || !top.clientWidth) return;
  const cell = Math.sqrt(3) * HEX.r + HEX.gap, cols = Math.floor((top.clientWidth - cell / 2 - 2) / cell);
  // settle on a width: grow only by 2 columns or more (or shrink when it no longer fits), so the bar redrawing a count
  // or a name never rebuilds the map
  if (cols >= 8 && (!ENG.fitted || cols < HEX.cols || cols >= HEX.cols + 2)) { HEX.cols = cols; HX.xs = null; }
  if (!ENG.fitted && cols >= 8) { ENG.fitted = true; requestAnimationFrame(() => { ENG.el.classList.add("on"); cv.classList.add("on"); }); }
}
// both live in the page's top bar; the bar redraws itself, so they are put back each time
function engAttach() {
  const top = document.getElementById("top");
  if (!top) return;
  if (ENG.cv.parentNode !== top) top.prepend(ENG.cv);
  if (ENG.el.parentNode !== top) top.append(ENG.el);
}
const kf = n => n >= 10000 ? `${Math.round(n / 1000)}K` : n >= 1000 ? `${(n / 1000).toFixed(1)}K` : String(Math.round(n));
function engTick() {
  const M = typeof BTBar !== "undefined" && BTBar.snapshot ? BTBar.snapshot() : null, box = ENG.el, q = k => box.querySelector(k);
  engAttach();
  if (M && M === ENG.seen) return;          // checked often; drawn once per new state, as it lands
  ENG.seen = M;
  fitCols();
  if (!M || !M.live) { box.hidden = true; return; }
  box.hidden = false;
  const live = M.live, reqs = M.requests || [], hist = M.history || {};
  const gen = live.state === "generating" && live.tok_s > 0, read = live.state === "reading" && live.prefill_tok_s_mean > 0;
  const lastDec = reqs.find(r => r.decode_tok_s > 0), lastRead = reqs.find(r => r.prompt_ms > 0 && (r.prompt_tokens || 0) - (r.reused || 0) >= 512);
  const dec = gen ? live.tok_s : lastDec?.decode_tok_s, pre = read ? live.prefill_tok_s_mean
    : lastRead ? ((lastRead.prompt_tokens || 0) - (lastRead.reused || 0)) / (lastRead.prompt_ms / 1000) : null;
  q(".dec .v").textContent = dec ? kf(dec) : "–";
  q(".pre .v").textContent = pre ? kf(pre) : "–";
  q(".dec").classList.toggle("live", gen);
  q(".pre").classList.toggle("live", read);
  q(".dec").title = gen ? `${Math.round(dec)} tok/s now` : dec ? `${Math.round(dec)} tok/s, the last request` : "";
  q(".pre").title = read ? `${Math.round(pre)} tok/s now` : pre ? `${Math.round(pre)} tok/s, the last prompt read` : "";
  hexes(M.experts_map, live.state === "generating" || live.state === "reading");
}
/* the experts as the engine reports them: each cell sums a slice of the server's map (its lookups a second, sent about once a
   second), its glow that rate over the busiest seen lately, eased to over ~0.3 s; dark the moment the engine stops */
const HX = { heat: null, rate: null, scale: 1, raf: 0, last: 0, xs: null, ys: null, W: 0, H: 0 };
const ember = t => (typeof BTConsoleKit !== "undefined" ? BTConsoleKit.heatAt(t) : `rgba(255,122,61,${t})`);
function hexGeom(cv) {
  const { cols, rows, r, gap } = HEX, w = Math.sqrt(3) * r, n = cols * rows;
  HX.W = Math.ceil(cols * (w + gap) + (w + gap) / 2 + 2); HX.H = Math.ceil((rows - 1) * (r * 1.5 + gap) + 2 * r + 2);
  const dpr = Math.min(2, devicePixelRatio || 1);
  cv.width = Math.round(HX.W * dpr); cv.height = Math.round(HX.H * dpr); cv.style.width = HX.W + "px"; cv.style.height = HX.H + "px";
  cv.getContext("2d").setTransform(dpr, 0, 0, dpr, 0, 0);
  HX.xs = new Float32Array(n); HX.ys = new Float32Array(n);
  for (let k = 0; k < n; k++) {
    const row = Math.floor(k / cols), col = k % cols;
    HX.xs[k] = 1 + w / 2 + col * (w + gap) + (row % 2) * (w + gap) / 2; HX.ys[k] = 1 + r + row * (r * 1.5 + gap);
  }
  HX.heat = new Float32Array(n);
}
// working: the engine is reading or generating right now. Idle, every cell is dark at once: the server holds its last
// rates for a couple of seconds after the engine stops, and those are not lookups happening
function hexes(map, working) {
  const cv = ENG.cv, routed = map && Array.isArray(map.routed) ? map.routed : null;
  cv.hidden = !routed;
  if (!HX.xs) hexGeom(cv);
  const n = HX.heat.length;
  if (!routed) { HX.rate = null; return hexKick(); }
  const per = routed.length / n, rate = new Float32Array(n);
  if (working) routed.forEach((x, i) => { rate[Math.min(n - 1, Math.floor(i / per))] += x > 0 ? x : 0; });
  HX.rate = rate;
  // a steady scale: the busiest cell of the last half minute or so (it eases down slowly), so a cell's brightness is its
  // real share of the busiest rate seen, not stretched to fill the range each second
  const top = Math.max(...rate);
  HX.scale = Math.max(top, (HX.scale || 0) * .97, 1);
  hexKick();
}
function hexPath(g, x, y, R) {
  g.beginPath();
  for (let k = 0; k < 6; k++) { const a = Math.PI / 3 * k - Math.PI / 2; g.lineTo(x + Math.cos(a) * R, y + Math.sin(a) * R); }
  g.closePath();
}
function hexKick() { if (!HX.raf && ENG.timer) { HX.last = performance.now(); HX.raf = requestAnimationFrame(hexLoop); } }
function hexLoop(now) {
  HX.raf = 0;
  if (!ENG.timer || !ENG.el || !ENG.el.isConnected) return;
  const dt = Math.min(1, (now - HX.last) / 1000);      // time-true on slow frames too (a background pane)
  if (document.hidden || dt < .022) { if (document.hidden) HX.last = now; HX.raf = requestAnimationFrame(hexLoop); return; }
  HX.last = now;
  if (hexFrame(dt)) HX.raf = requestAnimationFrame(hexLoop);
}
function hexFrame(dt) {
  // each cell: its lookups a second over the scale, eased to over ~0.3 s between the once-a-second readings; no sparks,
  // no ripples, nothing drawn that the engine did not report
  const cv = ENG.cv, g = cv.getContext("2d"), n = HX.heat.length, R = HEX.r, rate = HX.rate;
  g.clearRect(0, 0, HX.W, HX.H);
  const ease = 1 - Math.exp(-dt / .3);
  let busy = false;
  for (let i = 0; i < n; i++) {
    const t = rate ? Math.min(1, rate[i] / HX.scale) : 0;   // linear: twice the lookups, twice the glow
    let h = HX.heat[i]; h += (t - h) * ease; if (Math.abs(t - h) < .004) h = t; HX.heat[i] = h;
    if (Math.abs(t - h) > .004) busy = true;
    if (h < .03) continue;
    const col = ember(.3 + .6 * h);
    g.globalAlpha = Math.min(1, h * 1.2); g.fillStyle = col;
    hexPath(g, HX.xs[i], HX.ys[i], R * .96); g.fill();
  }
  g.globalAlpha = 1;
  return busy;
}
function engStart() {
  if (!ENG.el) {
    const t = document.createElement("template"); t.innerHTML = ENG_HTML; ENG.el = t.content.firstElementChild;
    ENG.cv = Object.assign(document.createElement("canvas"), { className: "ag-hexbg" }); ENG.cv.setAttribute("aria-hidden", "true");
  }
  const top = document.getElementById("top");
  if (top && !ENG.watch) { ENG.watch = new MutationObserver(engAttach); ENG.watch.observe(top, { childList: true }); }
  if (!ENG.timer) { engTick(); ENG.timer = setInterval(engTick, 150); }
}
function engStop() {
  clearInterval(ENG.timer); ENG.timer = 0; cancelAnimationFrame(HX.raf); HX.raf = 0;
  if (ENG.watch) { ENG.watch.disconnect(); ENG.watch = null; }
  if (ENG.el) { ENG.el.remove(); ENG.cv.remove(); }
}


if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", engStart); else engStart();
return { start: engStart, stop: engStop };
})();
