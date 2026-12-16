"use strict";
/* Basalt+ demo mode: the agent page with made-up chats, pieces, memory and routines, for screenshots to share. While it is
   on, every request this page makes to the agent's API is answered here, in the page: nothing real is fetched or shown,
   and nothing is changed on the server. A few answers that hold nothing personal (the model list, thinking levels, usage
   counts) still come from the server, with the home folder and the machine's addresses swapped out. A message sent in
   a demo chat gets a canned reply, streamed in like a real one. Turned on and off in Settings → Chat (or ?demo=1 /
   ?demo=0 in the address); kept on this device. Loaded before app.js, which reads BDemo.on. */
(function () {
  const KEY = "ag-demo";
  let on = false;
  try {
    const q = new URLSearchParams(location.search);
    if (q.has("demo")) {
      if (q.get("demo") === "0") localStorage.removeItem(KEY); else localStorage.setItem(KEY, "1");
      q.delete("demo"); history.replaceState(null, "", location.pathname + (q.toString() ? "?" + q : "") + location.hash);
    }
    on = localStorage.getItem(KEY) === "1";
  } catch (_) {}
  window.BDemo = {
    on,
    // to the start page: a chat open now doesn't exist on the other side
    set(v) { try { v ? localStorage.setItem(KEY, "1") : localStorage.removeItem(KEY); } catch (_) {} location.href = "/agent/"; },
  };
  if (!on) return;

  // ---------- the made-up world ----------
  const NAME = "Alex", HOME = "/home/alex", HOST = "basalt.local";
  const now = () => Date.now() / 1000;
  const T0 = now();
  const MODEL = "Qwen4-35B-A3B-NVFP4";
  let n = 0;
  const id = k => `0198d3e0-${(4096 + k).toString(16)}-7000-8000-${String(k).padStart(12, "0")}`;
  const call = () => `call_demo${(++n).toString(16).padStart(6, "0")}`;
  const box = id => `${HOME}/.basalt/agent/sandboxes/${id}`;
  const usage = (i, o) => ({ usage: { input_tokens: i, output_tokens: o, cache_read_input_tokens: Math.round(i * .9) },
    timings: { prompt_n: i, prompt_ms: i / 40, predicted_n: o, predicted_ms: o * 2.2, predicted_per_second: 455, prompt_per_second: 41000 },
    stop_reason: "end_turn", model: MODEL, think_seconds: { 0: 1.4 } });

  // a chat's log, from a short script: [who, …] → events with sequence numbers and times
  function script(start, steps) {
    const ev = []; let t = start, seq = 0;
    for (const s of steps) {
      t += s.after || 9;
      if (s.raw) ev.push({ seq: seq++, t, ...s.raw });
      else if (s.user) ev.push({ seq: seq++, t, kind: "user", text: s.user, images: [] });
      else if (s.say || s.tools || s.think) {
        const content = [];
        if (s.think) content.push({ type: "thinking", thinking: s.think });
        if (s.say) content.push({ type: "text", text: s.say });
        const calls = (s.tools || []).map(([name, input]) => ({ type: "tool_use", id: call(), name, input }));
        content.push(...calls);
        ev.push({ seq: seq++, t, kind: "assistant", content, ...usage(9000 + seq * 700, 120 + (s.say || "").length / 3 | 0) });
        (s.results || []).forEach((r, i) => {
          const c = calls[i]; if (!c) return;
          t += r.secs || 1;
          ev.push({ seq: seq++, t, kind: "tool_result", tool_use_id: c.id, name: c.name, content: r.out, is_error: !!r.error,
                    display: { seconds: r.secs || .4, ...(r.display || {}) } });
        });
      }
    }
    return ev;
  }
  const lines = s => s.split("\n").map((l, i) => `${String(i + 1).padStart(6)}\t${l}`).join("\n");

  const TEST = `import pytest
from shop.checkout import Cart, apply_coupon

def test_coupon_applies_once(clock):
    cart = Cart(items=[("mug", 12_00), ("tea", 8_50)])
    apply_coupon(cart, "SPRING10", now=clock.now())
    apply_coupon(cart, "SPRING10", now=clock.now())
    assert cart.total == 18_45`;
  const CART = `def apply_coupon(cart, code, now=None):
    coupon = COUPONS[code]
    if coupon.expires < datetime.now():
        raise CouponExpired(code)
    if code in cart.coupons:
        return cart
    cart.coupons.append(code)
    cart.total = round(cart.subtotal * (1 - coupon.rate))
    return cart`;
  const POMODORO = `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Focus — a pomodoro timer</title>
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#14161b;color:#f1efe9;font:16px system-ui}
main{text-align:center}.ring{width:220px;height:220px;border-radius:50%;display:grid;place-items:center;
background:conic-gradient(#f2994a var(--p,100%),#262a33 0);margin:0 auto 22px}.in{width:186px;height:186px;border-radius:50%;
background:#14161b;display:grid;place-items:center;font-size:44px;font-variant-numeric:tabular-nums}
button{background:#f2994a;color:#14161b;border:0;border-radius:999px;padding:10px 26px;font:600 15px system-ui;cursor:pointer;margin:0 4px}
button.ghost{background:none;color:#aab;border:1px solid #333a46}.lbl{color:#8a90a0;margin-bottom:14px}</style></head>
<body><main><div class="lbl" id="l">Focus · round 1 of 4</div><div class="ring" id="r"><div class="in" id="t">25:00</div></div>
<button id="go">Start</button><button class="ghost" id="rs">Reset</button></main>
<script>let left=1500,full=1500,tick=null,round=1;const $=i=>document.getElementById(i);
const draw=()=>{$("t").textContent=String(left/60|0).padStart(2,"0")+":"+String(left%60).padStart(2,"0");$("r").style.setProperty("--p",(left/full*100)+"%")};
$("go").onclick=()=>{if(tick){clearInterval(tick);tick=null;$("go").textContent="Start";return}$("go").textContent="Pause";
tick=setInterval(()=>{if(--left<=0){round++;full=left=round%4?300:900;$("l").textContent=(round%2?"Focus":"Break")+" · round "+Math.ceil(round/2)+" of 4"}draw()},1000)};
$("rs").onclick=()=>{clearInterval(tick);tick=null;left=full=1500;round=1;$("go").textContent="Start";draw()};draw();</script></body></html>`;

  const C = [];        // the chats: their list rows and their logs
  const files = {};    // a chat's files, by path, for the Files panel
  function chat(k, o) {
    const sid = id(k), cwd = o.cwd || box(sid), sandbox = !o.cwd;
    const ev = o.events || script(T0 - o.ago - 600, [{ user: o.ask }, { say: o.answer, after: 14 }]);
    const last = ev[ev.length - 1];
    const first = ev.find(e => e.kind === "user");
    const reply = [...ev].reverse().find(e => e.kind === "assistant" && e.content.some(b => b.type === "text"));
    const row = { id: sid, title: o.title, cwd, sandbox, access: sandbox ? "sandbox" : "edit", folders: [], mode: "auto", model: MODEL,
                  state: "idle", created: first ? first.t : T0 - o.ago, updated: last ? last.t : T0 - o.ago, parent: null, call: null,
                  preview: reply ? reply.content.find(b => b.type === "text").text.slice(0, 220) : "", waiting: !!o.waiting, archived: false,
                  seen: T0 };
    if (o.state) row.state = o.state;
    if (o.parent) row.parent = o.parent;
    C.push({ row, events: ev, meta: o.meta || {}, then: o.then });
    if (o.files) files[sid] = o.files;
    return sid;
  }

  // ---------- the showcase: a chat for each thing it does ----------
  const fence = (lang, body) => "```" + lang + "\n" + (typeof body === "string" ? body : JSON.stringify(body, null, 1)) + "\n```";

  // reading the user's own files, answered as a dashboard (generative UI) and a chart
  const LISTINGS = "listing,rent,size_m2,commute_min,floor,notes\nMaple Court 4B,1850,68,22,4,balcony; laundry in unit\nHarbour Lofts 12,2100,74,12,12,gym; doorman; no pets\nElm Street 3,1620,61,35,2,garden; older kitchen";
  chat(20, { title: "Which apartment should I take?", files: { "/sandbox/listings.csv": LISTINGS }, events: script(T0 - 900, [
      { user: "I've narrowed it to three apartments (listings.csv). I bike to work and work from home twice a week. Which one?" },
      { think: "Read the file, weigh rent against commute and space, and show it as a comparison they can scan.",
        say: "Let me read the listings.", tools: [["Read", { file_path: "/sandbox/listings.csv" }]], results: [{ out: lines(LISTINGS) }] },
      { say: "Here's how they stack up for you:\n\n" + fence("ui", { type: "stack", children: [
          { type: "kpis", items: [{ label: "Best overall", value: "Maple Court", hint: "balance of all three" }, { label: "Cheapest", value: "$1,620", hint: "Elm Street" }, { label: "Shortest ride", value: "12 min", hint: "Harbour Lofts" }] },
          { type: "columns", cols: 3, children: [
            { type: "card", title: "Maple Court 4B", badge: "Pick", tone: "good", subtitle: "$1,850 · 68 m² · 22 min", children: [{ type: "meter", label: "Fit for you", value: 86 }, { type: "rating", value: 4.5 }] },
            { type: "card", title: "Harbour Lofts 12", subtitle: "$2,100 · 74 m² · 12 min", children: [{ type: "meter", label: "Fit for you", value: 71 }, { type: "rating", value: 4.0 }] },
            { type: "card", title: "Elm Street 3", subtitle: "$1,620 · 61 m² · 35 min", children: [{ type: "meter", label: "Fit for you", value: 64 }, { type: "rating", value: 3.5 }] }] },
          { type: "procons", prosLabel: "Why Maple Court", pros: ["Room for a desk on your home days", "Laundry in the unit", "A 22-minute ride is easy daily"], consLabel: "Watch out for", cons: ["$230 more than Elm Street", "4th floor: ask about bike storage"] },
          { type: "quickreplies", question: "Next?", items: ["Draft questions for the landlord", "Work out a monthly budget", "Map the bike routes"] }] })
          + "\n\nCost per month, with your commute time valued at $15/hour:\n\n" + fence("chart", { type: "bar", data: { labels: ["Maple Court", "Harbour Lofts", "Elm Street"], datasets: [{ label: "Rent", data: [1850, 2100, 1620] }, { label: "Commute time", data: [227, 124, 361] }] }, options: { scales: { x: { stacked: true }, y: { stacked: true } } } })
          + "\n\n**My pick: Maple Court.** Elm Street looks cheapest, but counting the longer ride it costs about the same, with less space for working from home." },
    ]) });

  // maths and a diagram, with Auto thinking picking its level
  chat(21, { title: "How attention works, with the maths", events: script(T0 - 3600, [
      { user: "Explain self-attention properly, with the formula and a diagram." },
      { raw: { kind: "thinking_level", level: "high", auto: true } },
      { think: "Give the scaled dot-product formula, explain each term, then draw the data flow for one head.",
        say: "Self-attention lets every token look at every other token and decide how much each one matters.\n\nFor queries $Q$, keys $K$ and values $V$ (one row per token):\n\n$$\\text{Attention}(Q,K,V) = \\operatorname{softmax}\\!\\left(\\frac{QK^\\top}{\\sqrt{d_k}}\\right)V$$\n\n- $QK^\\top$ scores every pair of tokens: how well token $i$'s question matches token $j$'s label.\n- Dividing by $\\sqrt{d_k}$ keeps the scores from growing with the vector size, so the softmax doesn't saturate.\n- The softmax turns each row into weights that sum to 1, and those weights mix the values $V$.\n\n" + fence("mermaid", "flowchart LR\n  X[Token embeddings] --> Q[Q = XW_Q]\n  X --> K[K = XW_K]\n  X --> V[V = XW_V]\n  Q --> S[\"QKᵀ / √d_k\"]\n  K --> S\n  S --> P[softmax]\n  P --> O[Weighted sum]\n  V --> O\n  O --> Y[Output]") + "\n\nMulti-head attention runs this several times in parallel with different $W$ matrices, so each head can track a different kind of relationship (syntax, coreference, position)." },
    ]) });

  // parallel subagents, a live to-do list and a goal, mid-work
  const subs3 = ["Battery range and charging", "Motors and hills", "Owner reviews and reliability"].map((d, i) => {
    const sid = chat(40 + i, { title: d, parent: id(22), ago: 300 - i * 20, ask: `Research e-bikes under $2,000: ${d.toLowerCase()}. Report the top three with sources.`,
      answer: ["Best range: the Voltra Trail 2 (about 90 km), then the Kestrel Commute and the Ridgeline M3. All charge in 4 to 6 hours.",
               "Mid-drive motors climb best: the Ridgeline M3 leads, with the Voltra close behind.",
               "Owners rate the Kestrel highest for value; the Voltra has the most repair shops."][i] });
    return sid;
  });
  chat(22, { title: "Pick an e-bike under $2,000", state: "tools",
    meta: { goal: { status: "active", round: 2, text: "Recommend one e-bike under $2,000 for a hilly 12 km commute, with reasons" },
            todos: [{ content: "Research range, motors and reviews in parallel", status: "completed" }, { content: "Compare the finalists on price and fit", status: "in_progress" },
                    { content: "Check local stock and test-ride options", status: "pending" }, { content: "Write the recommendation", status: "pending" }] },
    events: script(T0 - 420, [
      { user: "/goal Recommend one e-bike under $2,000 for a hilly 12 km commute, with reasons" },
      { think: "Three independent questions: range, motors on hills, reliability. Run them as parallel subagents, then compare.",
        say: "I'll research three things at once.", tools: [["TodoWrite", { todos: [{ content: "Research range, motors and reviews in parallel", status: "in_progress" }, { content: "Compare the finalists on price and fit", status: "pending" }, { content: "Check local stock and test-ride options", status: "pending" }, { content: "Write the recommendation", status: "pending" }] }],
          ...subs3.map((s, i) => ["Agent", { description: ["Battery range and charging", "Motors and hills", "Owner reviews and reliability"][i], prompt: "Research and report the top three with sources." }])],
        results: [{ out: "the list is updated; 4 open" }, ...subs3.map((sid, i) => ({ out: C.find(c => c.row.id === sid).row.preview, display: { session: sid }, secs: 40 + i * 9 }))] },
      { raw: { kind: "note", to_model: true, goal_check: 1, goal: "Recommend one e-bike under $2,000 for a hilly 12 km commute, with reasons",
        text: "goal check 1. The goal: Recommend one e-bike under $2,000 for a hilly 12 km commute, with reasons\nIs it fully met? Check it for real rather than assume." } },
      { think: "Not met yet: the reports are in, but nothing is compared or recommended. Compare the two finalists next.", say: "All three are back. Two bikes appear in every report: the **Voltra Trail 2** and the **Ridgeline M3**. Now comparing them on price, weight and how they handle your hills.",
        tools: [["TodoWrite", { advance: true }], ["WebSearch", { query: "Voltra Trail 2 vs Ridgeline M3 hill climbing weight price" }]],
        results: [{ out: "the list is updated; 3 open, now: Compare the finalists on price and fit" }, { out: "1. **Ridgeline M3 vs Voltra Trail 2**: mid-drive vs hub motor on steep grades\n2. **Long-term review**: 3,000 km on the Voltra", display: { results: 6 } }] },
    ]) });

  // the browser, and a question for you
  chat(23, { title: "Book dinner for Friday", waiting: true, state: "waiting",
    then: { say: "Booked: **{pick}**, Friday, table for 2. The confirmation went to your email, and I added it to your calendar with a reminder at 18:30." },
    events: script(T0 - 1500, [
      { user: "Book a table for 2 this Friday around 8 pm somewhere good near the harbour. Use my browser." },
      { say: "I'll check what's free on Friday.", tools: [["Browser", { action: "navigate", url: "https://tables.example/search?people=2&date=friday&time=20:00&near=harbour" }],
          ["Browser", { action: "read" }]],
        results: [{ out: "Opened tables.example: 14 restaurants with tables near 8 pm", secs: 3 },
          { out: "Salt & Stone (seafood, ★4.7): 19:45, 20:15 · Little Harbour (Italian, ★4.6): 20:00 · Mareva (tapas, ★4.5): 19:30, 20:30", secs: 2 }] },
      { say: "Three places have a table around 8. Which would you like?" },
      { raw: { kind: "ask", id: "ask-demo-1", status: "pending", payload: { type: "question", questions: [{ question: "Where should I book for Friday?", header: "Restaurant",
        options: [{ label: "Salt & Stone, 19:45", description: "Seafood, ★4.7, window tables" }, { label: "Little Harbour, 20:00", description: "Italian, ★4.6, quieter" },
                  { label: "Mareva, 20:30", description: "Tapas, ★4.5, livelier" }], multiSelect: false }] } } },
    ]) });

  // it asks before anything risky
  chat(24, { title: "Free up disk space", cwd: HOME, waiting: true, state: "waiting",
    then: { result: "Deleted Images: 34 untagged, 38 total\nTotal reclaimed space: 35.8GB\nTotal reclaimed space: 6.1GB", say: "Done: **41.9 GB freed**. Your disk went from 97% to 75% full.\n\nThe next biggest thing is `~/.cache` (74 GB), mostly old model downloads. Want me to list which ones you haven't used in a month?" },
    events: script(T0 - 75, [
      { user: "My disk is almost full. Find what's taking space and clean up what's safe." },
      { say: "Let me see where the space went.", tools: [["Bash", { command: "du -xh --max-depth=2 ~ 2>/dev/null | sort -rh | head -8", description: "Show the largest folders in your home" }],
          ["Bash", { command: "docker system df", description: "Show how much space Docker uses" }]],
        results: [{ out: "182G\t/home/alex\n74G\t/home/alex/.cache\n41G\t/home/alex/.local/share/docker\n23G\t/home/alex/projects\n19G\t/home/alex/Videos", display: { exit: 0 } },
          { out: "TYPE            TOTAL     ACTIVE    SIZE      RECLAIMABLE\nImages          38        4         39.2GB    35.8GB (91%)\nBuild Cache     212       0         6.1GB     6.1GB", display: { exit: 0 } }] },
      { say: "Most of it is **unused Docker images (35.8 GB)** and **build cache (6.1 GB)**. Removing them is safe: anything you use again downloads on its next run. I'll ask before deleting.",
        tools: [["Bash", { command: "docker image prune -a -f && docker builder prune -f", description: "Remove unused Docker images and build cache" }]] },
      { raw: { kind: "ask", id: "ask-demo-2", status: "pending", payload: { type: "permission", tool: "Bash", why: "it deletes files",
        input: { command: "docker image prune -a -f && docker builder prune -f", description: "Remove unused Docker images and build cache" } } } },
    ]) });

  chat(1, { title: "Fix the flaky checkout test", cwd: `${HOME}/projects/shop-api`, files: { [`${HOME}/projects/shop-api/shop/checkout.py`]: CART, [`${HOME}/projects/shop-api/tests/test_checkout.py`]: TEST },
    events: script(T0 - 2400, [
      { user: "test_coupon_applies_once fails about one run in five on CI. Can you find out why and fix it?" },
      { think: "A test that fails sometimes usually depends on time, order or randomness. The name mentions a clock fixture, so time is the first suspect.",
        say: "Let me look at the test and the code it covers.", tools: [["Read", { file_path: `${HOME}/projects/shop-api/tests/test_checkout.py` }],
          ["Grep", { pattern: "datetime.now|time.time", path: `${HOME}/projects/shop-api/shop` }]],
        results: [{ out: lines(TEST) }, { out: `${HOME}/projects/shop-api/shop/checkout.py:3:    if coupon.expires < datetime.now():` }] },
      { say: "Found it. The test passes a frozen `now` from its clock fixture, but `apply_coupon` ignores it and calls `datetime.now()`. The `SPRING10` fixture coupon expires at the next full minute, so when CI is slow the real clock crosses it mid-test and the second call raises `CouponExpired`.\n\nI'll make the function use the time it's given.",
        tools: [["Edit", { file_path: `${HOME}/projects/shop-api/shop/checkout.py`, old_string: "    if coupon.expires < datetime.now():", new_string: "    if coupon.expires < (now or datetime.now()):" }]],
        results: [{ out: "Updated shop/checkout.py (1 line changed)", display: { diff: "--- a/shop/checkout.py\n+++ b/shop/checkout.py\n@@ -1,4 +1,4 @@\n def apply_coupon(cart, code, now=None):\n     coupon = COUPONS[code]\n-    if coupon.expires < datetime.now():\n+    if coupon.expires < (now or datetime.now()):\n         raise CouponExpired(code)\n", path: `${HOME}/projects/shop-api/shop/checkout.py` } }] },
      { say: "Now I'll run it many times to be sure.", tools: [["Bash", { command: "pytest tests/test_checkout.py -q --count 200", description: "Run the checkout tests 200 times" }]],
        results: [{ out: "........................................................................ [ 36%]\n........................................................................ [ 72%]\n.......................................................                  [100%]\n200 passed in 6.84s", display: { exit: 0, seconds: 7.1 }, secs: 7 }] },
      { say: "Fixed: **200 passes in a row**, where it used to fail about 1 in 5.\n\n**The cause:** `apply_coupon` checked expiry against the real clock (`datetime.now()`) instead of the `now` the test passes in. The fixture coupon expires on the next minute, so a slow run could cross it between the two calls.\n\n**The fix** (`shop/checkout.py`):\n\n```python\nif coupon.expires < (now or datetime.now()):\n```\n\nCallers that pass no time still get the real clock, so nothing else changes." },
    ]) });

  chat(2, { title: "A long weekend in Lisbon", events: script(T0 - 7200, [
      { user: "Plan 3 days in Lisbon for two, mid-October. We like food, walking and one museum at most." },
      { think: "Three days, food and walking first, one museum. Group by neighbourhood so they don't zigzag across the hills.",
        say: "Here's a plan that keeps each day in one part of town, so you walk more and climb less.\n\n| Day | Area | Highlights |\n|---|---|---|\n| Fri | Alfama & Graça | Miradouro da Senhora do Monte at sunset, petiscos at a tasca, fado after 9 pm |\n| Sat | Belém | Pastéis de Belém early (before 10), riverside walk to the MAAT, **Gulbenkian** in the afternoon |\n| Sun | Príncipe Real & Chiado | Saturday market leftovers, Jardim do Torel, dinner in Cais do Sodré |\n\n**Eat:** bifana at a counter, grilled sardines (still in season mid-October), and a ginjinha in Rossio.\n\n**Tip:** buy a Viva Viagem card at the airport; the 28 tram is lovely but crowded, so ride it early.\n\nWant me to find two dinner places that take reservations?" },
    ]) });

  chat(3, { title: "Pomodoro timer page", files: { "/sandbox/pomodoro.html": POMODORO }, events: script(T0 - 16000, [
      { user: "Make me a simple pomodoro timer as one web page. Dark, with a ring that empties." },
      { say: "Here's a one-file timer: 25-minute focus rounds with 5-minute breaks and a longer one after four.", tools: [["Write", { file_path: "/sandbox/pomodoro.html", content: POMODORO }]],
        results: [{ out: "Created /sandbox/pomodoro.html (24 lines)", display: { path: "/sandbox/pomodoro.html", created: true, diff: "--- a//sandbox/pomodoro.html\n+++ b//sandbox/pomodoro.html\n@@ -0,0 +1,24 @@\n" + POMODORO.split("\n").map(l => "+" + l).join("\n") } }] },
      { tools: [["OpenFile", { path: "/sandbox/pomodoro.html" }]], results: [{ out: "Shown to the user: /sandbox/pomodoro.html" }] },
      { say: "It's open in Files. **Start** runs it, tapping again pauses, and the ring empties as the round goes. It keeps no data and needs no internet, so you can save the file anywhere and open it offline." },
    ]) });

  chat(4, { title: "How does a heat pump heat a house when it's cold out?", ago: 30000,
    ask: "How does a heat pump heat a house when it's freezing outside? That sounds impossible.",
    answer: "It sounds impossible, but cold air still holds heat: −10 °C is about 263 K above absolute zero.\n\n1. **Absorb:** a refrigerant colder than the outside air flows through the outdoor coil and evaporates, soaking up heat.\n2. **Compress:** the compressor squeezes that gas, which makes it much hotter, around 60–80 °C.\n3. **Release:** inside, the hot gas condenses in a coil and gives that heat to your air or radiators.\n4. **Expand:** a valve drops the pressure, the refrigerant gets very cold again, and the loop repeats.\n\nIt *moves* heat rather than making it, which is why it can deliver 3 to 4 units of heat for every unit of electricity." });
  chat(5, { title: "Rust or Go for a small CLI?", ago: 52000, ask: "I'm writing a small CLI that syncs a folder to S3. Rust or Go?",
    answer: "For this one, **Go**: the AWS SDK is mature, cross-compiling is one command, and you'll be done sooner. Pick Rust if you want the smallest binary or you're already fluent in it." });
  chat(6, { title: "Cover letter for the design role", ago: 90000, ask: "Help me write a short cover letter for a product designer job at a small climate startup.",
    answer: "Here's a draft that leads with the work, not adjectives. Swap in your own project names and keep it under 250 words." });
  chat(7, { title: "Sourdough schedule for a workday", ago: 140000, ask: "Give me a sourdough schedule that fits around a 9-to-5.",
    answer: "Feed the starter at 7 am, mix at 6 pm, stretch and fold three times before 8, shape at 10, then proof overnight in the fridge and bake at 7 the next morning." });
  chat(8, { title: "Summarize this week's standup notes", ago: 200000, ask: "Turn these standup notes into five bullets for the team update.",
    answer: "Here are the five: the checkout fix shipped, search latency is down 30%, the design review moved to Thursday, two people are out next week, and the Q3 roadmap draft is ready for comments." });
  chat(9, { title: "Explain big-O with a pizza analogy", ago: 260000, ask: "Explain big-O notation using pizza.",
    answer: "Finding one slice with pepperoni by looking at each slice is O(n). Asking the person who made it is O(1). Comparing every slice with every other to find the two most similar is O(n²)." });
  chat(10, { title: "Train times to the coast on Saturday", ago: 330000, ask: "Which trains get me to the coast before 10 on Saturday?",
    answer: "Two good options: the 7:42 (arrives 9:18, direct) and the 8:15 (arrives 9:52, one change). The 7:42 is usually quieter." });

  // the daydream pieces: their pictures drawn here, their pages made in the page (blob URLs)
  const svg = (a, b, art, title) => "data:image/svg+xml;charset=utf-8," + encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 400"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${a}"/><stop offset="1" stop-color="${b}"/></linearGradient></defs><rect width="600" height="400" fill="url(#g)"/>${art}<text x="30" y="370" font-family="system-ui,sans-serif" font-size="26" font-weight="600" fill="#fff" opacity=".92">${title}</text></svg>`);
  const dots = (c, k) => Array.from({ length: k }, (_, i) => `<circle cx="${(i * 97) % 600}" cy="${(i * 53) % 330}" r="${1 + (i % 3)}" fill="${c}" opacity=".7"/>`).join("");
  const page = (title, body) => URL.createObjectURL(new Blob([`<!doctype html><meta charset="utf-8"><title>${title}</title><body style="margin:0;min-height:100vh;display:grid;place-items:center;background:#111;color:#eee;font:18px system-ui">${body}</body>`], { type: "text/html" }));
  const PIECES = [
    { title: "Orbit — a tiny gravity toy", ago: 1500, kind: "page", note: "You asked about heat pumps and ended up on orbits, so I made a toy: drag to fling a moon around a planet and watch it settle, escape or crash. Try a slow, sideways throw.",
      preview: svg("#0b1026", "#2a1b4d", `${dots("#fff", 60)}<circle cx="300" cy="180" r="56" fill="#f2994a"/><ellipse cx="300" cy="180" rx="170" ry="70" fill="none" stroke="#9db4ff" stroke-width="2" stroke-dasharray="6 8"/><circle cx="468" cy="168" r="12" fill="#cfd8ff"/>`, "Orbit"),
      body: "<p>Orbit: drag to throw the moon.</p>", sparked: "How does a heat pump heat a house when it's cold out?" },
    { title: "Tide clock", ago: 6200, kind: "page", note: "A clock face for the sea: the hand points at high or low tide instead of the hour, so you can see at a glance when the beach walk works.",
      preview: svg("#0d3b4f", "#1d7a8c", `<circle cx="300" cy="175" r="120" fill="none" stroke="#e6f6f8" stroke-width="6"/><path d="M300 175 L385 110" stroke="#f2c94c" stroke-width="7" stroke-linecap="round"/><path d="M180 175 q30 -20 60 0 t60 0 t60 0 t60 0" fill="none" stroke="#bfe9ef" stroke-width="4"/>`, "Tide clock"),
      body: "<p>Tide clock</p>", sparked: "Train times to the coast on Saturday" },
    { title: "Starter tracker", ago: 21000, kind: "page", note: "A little log for your sourdough starter: tap when you feed it, and it charts how fast it rises so you know when it's at its peak.",
      preview: svg("#3b2a1a", "#8a5a2b", `<rect x="210" y="70" width="180" height="230" rx="26" fill="#f4e6d0" opacity=".95"/><path d="M210 180 q45 -40 90 0 t90 0 v120 h-180z" fill="#e9c79a"/><text x="300" y="140" text-anchor="middle" font-family="system-ui" font-size="40" fill="#8a5a2b">×2.1</text>`, "Starter tracker"),
      body: "<p>Starter tracker</p>", sparked: "Sourdough schedule for a workday" },
    { title: "Big-O pizza", ago: 47000, kind: "page", note: "Your pizza explanation, made into a toy: pick an algorithm and watch how many slices it has to look at as the pizza grows.",
      preview: svg("#5a1e12", "#c0392b", `<circle cx="300" cy="175" r="130" fill="#f6c453"/><circle cx="300" cy="175" r="112" fill="#e8553e"/>${[0, 1, 2, 3, 4, 5].map(i => `<line x1="300" y1="175" x2="${300 + 130 * Math.cos(i * Math.PI / 3)}" y2="${175 + 130 * Math.sin(i * Math.PI / 3)}" stroke="#f6c453" stroke-width="4"/>`).join("")}${[[260, 130], [350, 150], [290, 230], [230, 200], [360, 220]].map(([x, y]) => `<circle cx="${x}" cy="${y}" r="13" fill="#8e1b10"/>`).join("")}`, "Big-O pizza"),
      body: "<p>Big-O pizza</p>", sparked: "Explain big-O with a pizza analogy" },
    { title: "Pixel bonsai", ago: 98000, kind: "picture", note: "A small tree, grown one pixel at a time from a random seed. Every one is different; this is seed 4127.",
      preview: svg("#16241a", "#2f4a35", `${Array.from({ length: 90 }, (_, i) => `<rect x="${240 + (i * 37) % 120}" y="${80 + (i * 23) % 110}" width="10" height="10" fill="${["#6fbf73", "#4e9a52", "#8fd694"][i % 3]}"/>`).join("")}<rect x="292" y="190" width="16" height="90" fill="#7a5230"/><rect x="230" y="280" width="140" height="26" rx="4" fill="#a0522d"/>`, "Pixel bonsai"), sparked: "Pomodoro timer page" },
    { title: "Standup bingo", ago: 160000, kind: "page", note: "Made from your standup notes: a bingo card of the phrases that come up every week. First to a line buys coffee.",
      preview: svg("#1b2a41", "#324a6d", `${Array.from({ length: 16 }, (_, i) => `<rect x="${170 + (i % 4) * 66}" y="${40 + (i / 4 | 0) * 66}" width="58" height="58" rx="8" fill="${[2, 5, 10, 15].includes(i) ? "#f2994a" : "#e8edf5"}" opacity=".9"/>`).join("")}`, "Standup bingo"),
      body: "<p>Standup bingo</p>", sparked: "Summarize this week's standup notes" },
  ].map((p, i) => {
    const sp = C.find(c => c.row.title === p.sparked);
    return { id: id(100 + i), at: T0 - p.ago, title: p.title, note: p.note, preview: p.preview,
             main: p.kind === "picture" ? p.preview : page(p.title, p.body), kind: p.kind,
             sparked: sp ? { id: sp.row.id, title: sp.row.title } : null, seen: i > 1, unfinished: false };
  });

  // each piece's own chat (its "Chat" button), out of the list like a real daydream's
  PIECES.forEach((x, i) => {
    const ev = script(x.at - 900, [{ user: "Make one small thing of your own from the user's recent chats." },
      { think: "Something playful that builds on one of their chats, small enough to finish and test.", say: x.note, after: 600 }]);
    C.push({ row: { id: x.id, title: "Daydream", cwd: box(x.id), sandbox: true, access: "sandbox", folders: [], mode: "auto", model: MODEL,
                    state: "idle", created: ev[0].t, updated: ev[1].t, parent: null, call: null, preview: x.note.slice(0, 220),
                    waiting: false, archived: false, seen: T0, daydream: true }, events: ev });
  });
  const listed = () => C.filter(c => !c.row.daydream && !c.row.parent).map(c => c.row);

  const MEMORY = { global: [
      { name: "prefers-metric", description: "Use metric units and 24-hour times", text: "Alex uses metric units and the 24-hour clock.", updated: "2026-11-02" },
      { name: "writing-style", description: "Short, plain answers; no emoji", text: "Keep answers short and plain. Lead with the answer.", updated: "2026-10-18" },
      { name: "home-city", description: "Lives in a coastal town; takes the train", text: "Alex lives near the coast and mostly travels by train.", updated: "2026-09-30" },
    ], projects: [{ folder: `${HOME}/projects/shop-api`, notes: [{ name: "test-runner", description: "Run tests with pytest -q", text: "Use `pytest -q`; CI runs on Python 3.13.", updated: "2026-12-01" }] }] };
  const ROUTINES = { routines: [
      { id: "rt-demo-1", name: "Morning brief", prompt: "Summarize the weather, my calendar and any news about the projects I follow.", repeat: "daily", time: "07:30", day: "", date: "", minutes: null, sandbox: true, cwd: "", mode: "auto", enabled: true, proposed: false, last_run: T0 - 40000, last_session: "", created: T0 - 900000, when: "Every day at 07:30", next: T0 + 30000 },
      { id: "rt-demo-2", name: "Dependency check", prompt: "Check shop-api for outdated or vulnerable dependencies and summarize what to update.", repeat: "weekly", time: "09:00", day: "mon", date: "", minutes: null, sandbox: false, cwd: `${HOME}/projects/shop-api`, mode: "auto", enabled: true, proposed: false, last_run: T0 - 300000, last_session: "", created: T0 - 2000000, when: "Mondays at 09:00", next: T0 + 200000 },
    ] };

  // ---------- answering ----------
  const real = window.fetch.bind(window);
  const json = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  // the real user and machine names, learned once from the server, are taken out of anything passed on from it
  const esc = x => x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const secret = real("/agent/api/info", { headers: { "Sec-Fetch-Site": "same-origin" } }).then(r => r.json()).then(j => {
    const words = new Set([j.host, (j.home || "").split("/").pop(), String(j.host || "").split(/[-.]/)[0]].filter(w => w && w.length > 2));
    return words.size ? new RegExp([...words].map(esc).join("|"), "gi") : null;
  }).catch(() => null);
  const scrub = async s => {
    s = s.replace(/\/home\/[A-Za-z0-9._-]+/g, HOME)
      .replace(/[\w-]+\.[\w-]+\.ts\.net(:\d+)?/g, HOST).replace(/\b(100|192\.168|10)\.\d+\.\d+(\.\d+)?(:\d+)?\b/g, HOST);
    const rx = await secret;
    return rx ? s.replace(rx, "basalt") : s;
  };
  async function passed(input, init) {        // from the server, with nothing that names this machine or its owner
    const r = await real(input, init);
    const t = await scrub(await r.text());
    return new Response(t, { status: r.status, headers: { "Content-Type": r.headers.get("Content-Type") || "application/json" } });
  }
  const find = sid => C.find(c => c.row.id === sid);
  const meta = c => ({ ...c.row, root: c.row.cwd, effort: "auto", style: "", device: "", usage: {}, context_used: 14200,
                       suggest: "", auto_effort: "medium", auto_last: "medium", ...(c.meta || {}) });

  // streams: a session's (hello, then what happens), and the list's
  const subs = { list: new Set() };
  function sse(first, set, signal) {
    let ctl, ping;
    const enc = new TextEncoder();
    const body = new ReadableStream({
      start(c) {
        ctl = { send: ev => c.enqueue(enc.encode(`data: ${JSON.stringify(ev)}\n\n`)) };
        set.add(ctl); ctl.send(first);
        ping = setInterval(() => c.enqueue(enc.encode(": ping\n\n")), 15000);
        signal?.addEventListener("abort", () => { clearInterval(ping); set.delete(ctl); try { c.close(); } catch (_) {} });
      },
      cancel() { clearInterval(ping); set.delete(ctl); },
    });
    return new Response(body, { status: 200, headers: { "Content-Type": "text/event-stream" } });
  }
  const tell = (sid, ev) => (subs[sid] || new Set()).forEach(s => s.send(ev));
  const listTell = c => subs.list.forEach(s => s.send({ kind: "session", session: c.row }));

  const CANNED = [
    "Good question. Here's the short version:\n\n1. **Start with the simplest thing that works**, and measure it.\n2. **Change one thing at a time**, so you know what helped.\n3. **Write down what you tried**, including what didn't work.\n\nWant me to go deeper on any of these?",
    "Done. I kept it small and readable, and left a note at the top explaining the one tricky part. Shall I add tests for it as well?",
    "Here's what I found: the numbers line up with what you expected, except for one outlier on Tuesday, which looks like a data-entry slip. I'd fix that row and rerun the totals.",
  ];
  let cannedN = 0;
  async function reply(c, text, quiet, said) {
    const sid = c.row.id, seq = () => c.events.length;
    const add = e => { c.events.push(e); tell(sid, e); };
    if (!quiet) add({ seq: seq(), t: now(), kind: "user", text, images: [] });
    c.row.state = "thinking"; c.row.updated = now(); tell(sid, { kind: "meta", meta: meta(c) }); listTell(c);
    const say = said || CANNED[cannedN++ % CANNED.length];
    await new Promise(r => setTimeout(r, 900));
    tell(sid, { kind: "block_start", index: 0, block: { type: "text", text: "" } });
    for (const w of say.match(/\S+\s*/g)) { tell(sid, { kind: "delta", index: 0, type: "text", text: w }); await new Promise(r => setTimeout(r, 28)); }
    tell(sid, { kind: "block_stop", index: 0 });
    add({ seq: seq(), t: now(), kind: "assistant", content: [{ type: "text", text: say }], ...usage(12000, say.length / 3 | 0) });
    tell(sid, { kind: "draft_clear" });
    c.row.state = "idle"; c.row.preview = say.slice(0, 220); c.row.updated = now();
    tell(sid, { kind: "meta", meta: meta(c) }); listTell(c);
  }

  async function answer(u, init) {
    const p = u.pathname.replace(/^\/agent\/api/, ""), method = (init?.method || "GET").toUpperCase();
    const body = (() => { try { return init?.body ? JSON.parse(init.body) : {}; } catch (_) { return {}; } })();
    let m;
    // not personal, from the server
    if (/^\/(info|thinking|usage)$/.test(p) || /^\/(tts|stt)(\/warm)?$/.test(p)) return passed(u.href, init);
    if (p === "/stream") return sse({ kind: "hello", sessions: listed().sort((a, b) => b.updated - a.updated) }, subs.list, init?.signal);
    if (p === "/sessions" && method === "POST") {
      const sid = id(500 + C.length);
      const c = { row: { id: sid, title: body.title || "New chat", cwd: box(sid), sandbox: true, access: "sandbox", folders: [], mode: "auto",
                         model: MODEL, state: "idle", created: now(), updated: now(), parent: null, call: null, preview: "", waiting: false,
                         archived: false, seen: now() }, events: [] };
      C.push(c); listTell(c);
      return json({ session: c.row });
    }
    if (p === "/sessions") return json({ sessions: listed() });
    if ((m = p.match(/^\/sessions\/([\w-]+)\/(.*)$/))) {
      const c = find(m[1]), rest = m[2];
      if (!c) return json({ error: "Not found" }, 404);
      if (rest === "stream") return sse({ kind: "hello", meta: meta(c), events: c.events, changed: [], busy: c.row.state !== "idle",
                                          reset: false, now: now(), live: { queued: { count: 0 }, outputs: {}, draft: [] } },
                                        subs[c.row.id] ||= new Set(), init?.signal);
      if (rest === "message") { reply(c, body.text || ""); return json({ ok: true }); }
      if (rest === "answer") {                 // a question or a permission answered: marked so, then a canned reply goes on
        const e = c.events.find(x => x.kind === "ask" && x.status === "pending");
        if (e) { e.status = "answered"; e.answer = body.answer || body; tell(c.row.id, { kind: "update", seq: e.seq, data: { status: "answered", answer: e.answer } }); }
        c.row.waiting = false; c.row.state = "idle";
        const pick = body.answer && typeof body.answer === "object" ? Object.values(body.answer).flat().join(", ") : "";
        const denied = body.allow === false || body.answer?.allow === false;
        if (c.then && !denied) {                // its own follow-up: the step it was waiting on, then what it says
          const open = [...c.events].reverse().flatMap(x => x.kind === "assistant" ? x.content.filter(b => b.type === "tool_use") : [])
            .find(b => !c.events.some(x => x.kind === "tool_result" && x.tool_use_id === b.id));
          setTimeout(() => {
            if (open && c.then.result) { const r = { seq: c.events.length, t: now(), kind: "tool_result", tool_use_id: open.id, name: open.name,
              content: c.then.result, is_error: false, display: { exit: 0, seconds: 3.2 } }; c.events.push(r); tell(c.row.id, r); }
            reply(c, "", true, c.then.say.replace("{pick}", pick.split(",")[0] || "it"));
          }, 600);
        } else reply(c, "", true, denied ? "Okay, I won't run it. Want me to just list what's taking the space instead?" : undefined);
        return json({ ok: true });
      }
      if (rest === "settings") { if (body.title) c.row.title = body.title; tell(c.row.id, { kind: "meta", meta: meta(c) }); listTell(c); return json({ ok: true }); }
      if (rest === "delete") { C.splice(C.indexOf(c), 1); subs.list.forEach(s => s.send({ kind: "deleted", id: c.row.id })); return json({ ok: true }); }
      if (rest === "context") return json({ model: MODEL, max: 262144, total: 14200, compact_at: "auto", default_compact_at: .8, system: 2900, skills: 900,
        instructions: 0, tools: 6400, messages: 4000, message_parts: { user: 600, images: 0, replies: 1800, thinking: 400, calls: 700, results: 500, summary: 0 },
        tool_rows: [["Bash", 900], ["Read", 700], ["Edit", 650], ["Write", 600], ["Grep", 500], ["WebSearch", 450], ["Browser", 1400]].map(([name, tokens]) => ({ name, tokens })),
        skill_rows: [["pdf", 300], ["slides", 320], ["charts", 280]].map(([name, tokens]) => ({ name, tokens })), instruction_rows: [], compacted: null, max_reply: 64000 });
      if (rest === "agents") return json({ agents: [] });
      if (rest === "files") return json({ files: Object.entries(files[c.row.id] || {}).map(([path, t]) => ({ path, exists: true, size: t.length, extra: false })) });
      if (rest === "file") {
        const t = (files[c.row.id] || {})[u.searchParams.get("path")];
        return t == null ? json({ error: "no such file in this session" }, 404) : new Response(t, { headers: { "Content-Type": "text/plain; charset=utf-8" } });
      }
      return json({ ok: true });            // seen, viewing, react, stop… nothing to keep
    }
    if (p === "/daydream") return json({ all: PIECES.map(x => ({ ...x, shelf: true })), pieces: PIECES, now: {},
      settings: { on: true, idle_minutes: 60, per_day: 6, max_minutes: 45 }, next: { left: 3, per_day: 6, in: 2400, state: "resting" } });
    if (p === "/profile") return json({ name: NAME });
    if (p === "/memory") return json(MEMORY);
    if (p === "/routines") return json(ROUTINES);
    if (p === "/permissions") return json({ global: [], projects: {}, deny: { global: [], projects: {} } });
    if (p === "/failures") return json({ failures: [] });
    if (p === "/procs") return json({ procs: [] });
    if (p === "/artifacts") return json({ artifacts: Object.entries(files).flatMap(([sid, fs]) => Object.entries(fs).map(([path, t]) => ({
      sid, chat: find(sid)?.row.title || "", path, name: path.split("/").pop(), kind: /\.html?$/.test(path) ? "page" : "code",
      t: find(sid)?.row.updated || T0, edits: 1, exists: true, size: t.length }))) });
    if (p === "/search") { const q = (u.searchParams.get("q") || "").toLowerCase();
      return json({ results: C.filter(c => !c.row.daydream && !c.row.parent && c.row.title.toLowerCase().includes(q)).map(c => ({ id: c.row.id, title: c.row.title, snippet: c.row.preview.slice(0, 120), updated: c.row.updated })) }); }
    if (p === "/fs") return json({ path: u.searchParams.get("path") || HOME, parent: "/home", dirs: ["projects", "projects/shop-api", "Documents", "notes"].map(d => ({ name: d.split("/").pop(), path: `${HOME}/${d}` })), files: [] });
    if (p === "/push") return json({ key: "", devices: [] });
    if (p === "/browser") return json({ use: "extension", extension: { connected: true, version: "1.12", stale: false }, chrome: { running: false, debugging: false }, ext_dir: "" });
    if (p === "/extpair") return json({ pairing: null });
    return json(method === "GET" ? {} : { ok: true });   // anything else: nothing real, nothing kept
  }

  window.fetch = function (input, init) {
    let u;
    try { u = new URL(typeof input === "string" ? input : input.url, location.href); } catch (_) { return real(input, init); }
    if (u.origin === location.origin && u.pathname.startsWith("/agent/api/")) return answer(u, init || (typeof input === "string" ? {} : input));
    return real(input, init);
  };
})();
