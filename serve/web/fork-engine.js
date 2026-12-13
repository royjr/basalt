"use strict";
/* Basalt+: the engine at a glance in the top bar of every page: decode and prefill with their last minute, and the
   experts at work drawn the Console's way (serve/web/app.js, actFrame). It reads the state the bar already follows
   (BTBar.snapshot), twice a second, and puts itself back in the bar's empty middle whenever the bar redraws. Loaded by fork.js. */
const BTEngine = (function () {
const ENG = { timer: 0, heat: null, el: null, watch: null };
const ENG_HTML = `<a class="ag-eng" href="/" data-view="console" hidden title="The engine now: decode and prefill over the last minute, and the experts at work. Opens the Console.">
  <span class="eg dec"><span class="k">Decode</span><b class="v"></b><svg class="spk" viewBox="0 0 60 18" preserveAspectRatio="none"><path class="a"/><path class="l"/></svg></span>
  <span class="eg pre"><span class="k">Prefill</span><b class="v"></b><svg class="spk" viewBox="0 0 60 18" preserveAspectRatio="none"><path class="a"/><path class="l"/></svg></span>
  <canvas class="hexm" aria-hidden="true"></canvas></a>`;
const HEX = { cols: 34, rows: 5, r: 5.4, gap: 1.2 };   // 5 rows fill the 60px bar
// as many columns as the bar's free middle holds (up to 40), next to the two figures
function fitCols() {
  const g = ENG.el.parentNode, cv = ENG.el.querySelector(".hexm");
  if (!g || !g.clientWidth) return;
  const nums = [...ENG.el.querySelectorAll(".eg")].reduce((a, e) => a + e.offsetWidth, 0) + 16 * 2 + 26;
  const cell = Math.sqrt(3) * HEX.r + HEX.gap, cols = Math.min(40, Math.floor((g.clientWidth - nums - cell / 2 - 4) / cell));
  cv.style.display = cols < 8 ? "none" : "";
  if (cols >= 8 && cols !== HEX.cols) { HEX.cols = cols; HX.xs = null; }
}
// the strip lives in the page's top bar, in its empty middle; the bar redraws itself, so it is put back each time
function engAttach() {
  const g = document.querySelector("#top .grow");
  if (g && ENG.el.parentNode !== g) g.append(ENG.el);
}
const kf = n => n >= 10000 ? `${Math.round(n / 1000)}K` : n >= 1000 ? `${(n / 1000).toFixed(1)}K` : String(Math.round(n));
function spark(el, series, live) {
  const v = (series || []).slice(-60).map(x => (typeof x === "number" && x > 0 ? x : 0));
  const max = Math.max(1, ...v), step = 60 / Math.max(1, v.length - 1);
  const pts = v.map((x, i) => `${(i * step).toFixed(1)},${(17 - (x / max) * 15).toFixed(1)}`);
  el.querySelector(".l").setAttribute("d", pts.length ? "M" + pts.join("L") : "");
  el.querySelector(".a").setAttribute("d", pts.length ? `M0,18L${pts.join("L")}L60,18Z` : "");
  el.classList.toggle("live", live);
}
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
  spark(q(".dec"), hist.tok_s, gen);
  spark(q(".pre"), hist.prefill_tok_s_mean, read);
  q(".dec").title = gen ? `${Math.round(dec)} tok/s now` : dec ? `${Math.round(dec)} tok/s, the last request` : "";
  q(".pre").title = read ? `${Math.round(pre)} tok/s now` : pre ? `${Math.round(pre)} tok/s, the last prompt read` : "";
  hexes(M.experts_map);
}
/* the experts, drawn the Console's way (serve/web/app.js, actFrame) on a strip of its map: each cell's lookups a second
   set its heat, which rises fast and cools slowly in the ember scale; between the server's once-a-second maps each cell
   sparks at its own rate and the busiest send out a ripple, about 45 frames a second while anything glows */
const HX = { heat: null, spark: null, rate: null, base: 0, scale: 1, spr: 0, rip: [], raf: 0, last: 0, xs: null, ys: null, W: 0, H: 0 };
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
  HX.heat = new Float32Array(n); HX.spark = new Float32Array(n);
}
function hexes(map) {
  const cv = ENG.el.querySelector(".hexm"), routed = map && Array.isArray(map.routed) ? map.routed : null;
  cv.hidden = !routed;
  if (!HX.xs) hexGeom(cv);
  const n = HX.heat.length;
  if (!routed) { HX.rate = null; return hexKick(); }
  const per = routed.length / n, rate = new Float32Array(n);
  routed.forEach((x, i) => { rate[Math.min(n - 1, Math.floor(i / per))] += x > 0 ? x : 0; });
  HX.rate = rate;
  // as the Console scales it: from the quieter cells (30th percentile) to the busy end (97th)
  const all = Array.from(rate).sort((x, y) => x - y);
  HX.base = all[Math.floor(n * .3)]; HX.scale = Math.max(1, all[Math.min(n - 1, Math.floor(n * .97))] - HX.base);
  HX.spr = all.reduce((x, y) => x + y, 0);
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
  const dt = Math.min(.1, (now - HX.last) / 1000);
  if (document.hidden || dt < .022) { if (document.hidden) HX.last = now; HX.raf = requestAnimationFrame(hexLoop); return; }
  HX.last = now;
  if (hexFrame(dt)) HX.raf = requestAnimationFrame(hexLoop);
}
function hexFrame(dt) {
  const cv = ENG.el.querySelector(".hexm"), g = cv.getContext("2d"), n = HX.heat.length, R = HEX.r, rate = HX.rate;
  g.clearRect(0, 0, HX.W, HX.H);
  const up = 1 - Math.exp(-dt / .25), down = 1 - Math.exp(-dt / 1.4), fade = Math.exp(-dt / .28);
  const k = rate && HX.spr > 0 ? Math.min(1, 40 / HX.spr) : 0;
  let busy = false;
  g.globalAlpha = 1; g.fillStyle = ember(0);
  for (let i = 0; i < n; i++) { hexPath(g, HX.xs[i], HX.ys[i], R * .96); g.fill(); }
  for (let i = 0; i < n; i++) {
    const t = rate ? Math.min(1, Math.max(0, rate[i] - HX.base) / HX.scale) : 0;
    let h = HX.heat[i]; h += (t - h) * (t > h ? up : down); HX.heat[i] = h;
    let sp = HX.spark[i] * fade;
    if (k && rate[i] > 0 && Math.random() < rate[i] * k * dt) {
      sp = 1;
      if (t > .6 && HX.rip.length < 6 && Math.random() < .12) HX.rip.push({ i, a: 0 });
    }
    HX.spark[i] = sp;
    const v = Math.max(h, sp * .9);
    if (v > .01) busy = true;
    if (v < .04) continue;
    const col = ember(.3 + .56 * Math.min(1, h + sp * .45));
    g.globalCompositeOperation = "source-over"; g.globalAlpha = Math.min(1, v * 1.15); g.fillStyle = col;
    hexPath(g, HX.xs[i], HX.ys[i], R * .96); g.fill();
    g.globalCompositeOperation = "lighter";
    if (sp > .3) { g.globalAlpha = (sp - .3) * .8; g.fillStyle = ember(.9); hexPath(g, HX.xs[i], HX.ys[i], R * .5); g.fill(); }
    if (v > .5) { g.globalAlpha = (v - .5) * .3; g.fillStyle = col; hexPath(g, HX.xs[i], HX.ys[i], R * 2); g.fill(); }
  }
  g.globalCompositeOperation = "lighter"; g.lineWidth = 1;
  HX.rip = HX.rip.filter(r => (r.a += dt / .9) < 1);
  for (const r of HX.rip) {
    g.globalAlpha = .28 * (1 - r.a) * (1 - r.a); g.strokeStyle = ember(.7 + .16 * (1 - r.a));
    hexPath(g, HX.xs[r.i], HX.ys[r.i], R * (1.1 + r.a * 2.4)); g.stroke();
  }
  g.globalAlpha = 1; g.globalCompositeOperation = "source-over";
  return busy || HX.rip.length > 0 || (rate != null && HX.spr > 0);
}
function engStart() {
  if (!ENG.el) { const t = document.createElement("template"); t.innerHTML = ENG_HTML; ENG.el = t.content.firstElementChild; }
  const top = document.getElementById("top");
  if (top && !ENG.watch) { ENG.watch = new MutationObserver(engAttach); ENG.watch.observe(top, { childList: true }); }
  if (!ENG.timer) { engTick(); ENG.timer = setInterval(engTick, 150); }
}
function engStop() {
  clearInterval(ENG.timer); ENG.timer = 0; cancelAnimationFrame(HX.raf); HX.raf = 0;
  if (ENG.watch) { ENG.watch.disconnect(); ENG.watch = null; }
  if (ENG.el) ENG.el.remove();
}


if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", engStart); else engStart();
return { start: engStart, stop: engStop };
})();
