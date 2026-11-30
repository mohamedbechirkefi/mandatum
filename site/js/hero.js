/* Mandatum site: the hero.
 *
 * Two jobs. The stage shows the four parts of the offer one at a time, in turn, and
 * stops as soon as the visitor takes over. The replay runs part 02: the markup in
 * index.html is the state it stops in (five commands, the fifth waiting for the
 * visitor), and this file replays them one at a time and then really waits. It never
 * decides a verdict: each one is read from examples.json, where the build recorded what
 * `mandatum check` printed. The markup is the fallback when that file cannot be read.
 */
(function () {
  "use strict";

  var demo = document.getElementById("hero-demo");
  var reg = document.getElementById("hero-reg");
  if (!demo || !reg) return;

  var motion = document.documentElement.classList.contains("motion");
  function $(id) { return document.getElementById(id); }
  var owner = $("hero-owner");
  var count = $("hero-count");
  var gate = $("hero-gate");
  var waiting = $("hero-wait");
  var cmd = $("hero-cmd");
  var why = $("hero-why");
  var done = $("hero-done");
  var replay = $("hero-replay");

  var TYPE_MS = 14;        /* per character */
  var TYPE_MAX_MS = 420;   /* a long command is typed faster, never slower than this in all */
  var CHECK_MS = 200;
  var ALLOW_MS = 260;
  var DENY_MS = 950;

  /* The session, read from the markup. */
  var steps = Array.prototype.map.call(reg.querySelectorAll("li[data-cmd]"), function (li) {
    var p = li.querySelector(".why");
    return { cmd: li.getAttribute("data-cmd"), v: li.getAttribute("data-v"), why: p ? p.textContent : "" };
  });
  steps.forEach(function (s) {
    if (s.v === "ask") { s.gate = gate.textContent; s.why = why.textContent; }
  });
  /* What Claude does next when the owner declines. */
  var after = { cmd: "npm test", v: "allow", why: "" };

  var WAITING = waiting.textContent;
  var timers = [];
  var clock = null;
  var held = null;

  function wait(ms) {
    return new Promise(function (resolve) { timers.push(setTimeout(resolve, ms)); });
  }
  /* A cancelled wait never resolves, which is what ends a replay that was interrupted. */
  function cancel() {
    timers.forEach(clearTimeout);
    timers = [];
    if (clock) clearInterval(clock);
    clock = null;
  }
  function state(name) { demo.setAttribute("data-state", name); }
  function capital(text) { return text.charAt(0).toUpperCase() + text.slice(1); }

  /* ------------------------------ recorded verdicts ------------------------------ */
  function apply(data) {
    if (!data || !Array.isArray(data.examples)) return;
    var by = {};
    data.examples.forEach(function (e) { by[e.command] = e.stdout || ""; });
    steps.concat(after).forEach(function (s) {
      var out = by[s.cmd];
      var m = out && /^(ALLOW|ASK|DENY)\b/.exec(out);
      if (!m) return;
      s.v = m[1].toLowerCase();
      if (s.v === "deny") {
        var d = /blocked this command: (.+)/.exec(out);
        if (d) s.why = capital(d[1].trim());
      } else if (s.v === "ask") {
        var a = /gate G-([A-Z]+): (.+?) \(\1\)\./.exec(out);
        if (a) { s.gate = "Gate " + a[1]; s.why = capital(a[2]) + ". Only the owner decides this."; }
      }
    });
  }
  function recorded() {
    if (!window.fetch) return Promise.resolve();
    var got = fetch("examples.json")
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(apply)
      .catch(function () {});
    /* Never hold the page for it: after a second the markup's values are used. */
    return Promise.race([got, new Promise(function (resolve) { setTimeout(resolve, 1000); })]);
  }

  /* --------------------------------- the register -------------------------------- */
  function row(n) {
    var li = document.createElement("li");
    li.innerHTML = '<span class="no"></span><span class="c"><code></code><i></i></span><b class="v"></b>';
    li.firstChild.textContent = (n < 10 ? "0" : "") + n;
    reg.appendChild(li);
    return li;
  }
  function note(li, text) {
    var p = document.createElement("p");
    p.className = "why";
    p.textContent = text;
    li.appendChild(p);
  }
  function settle(li, s, land) {
    li.classList.remove("typing", "check");
    li.setAttribute("data-cmd", s.cmd);
    li.setAttribute("data-v", s.v);
    li.querySelector("code").textContent = s.cmd;
    li.querySelector(".v").textContent = s.v.toUpperCase();
    if (land) li.classList.add("land");
    if (s.v === "deny" && s.why) note(li, s.why);
  }
  function type(li, s) {
    var code = li.querySelector("code");
    var per = Math.min(TYPE_MS, TYPE_MAX_MS / s.cmd.length);
    var n = 0;
    li.classList.add("typing");
    function next() {
      n += 1;
      code.textContent = s.cmd.slice(0, n);
      if (n < s.cmd.length) return wait(per).then(next);
      li.classList.add("check");
      return wait(CHECK_MS);
    }
    return next();
  }
  function tally(ran, refused) {
    if (!ran && !refused) return "The session is starting.";
    var t = ran === 1 ? "1 command ran without you." : ran + " commands ran without you.";
    if (refused) t += refused === 1 ? " 1 was refused." : " " + refused + " were refused.";
    return t;
  }

  /* ---------------------------------- the owner ---------------------------------- */
  function hold(li, s) {
    held = li;
    li.classList.add("held");
    gate.textContent = s.gate || "Gate";
    cmd.textContent = s.cmd;
    why.textContent = s.why;
    count.textContent = "One command is waiting for you.";
    waiting.textContent = WAITING;
    state("asking");
    if (stale) reserve();
    if (!motion) return;
    var t0 = Date.now();
    clock = setInterval(function () {
      var sec = Math.floor((Date.now() - t0) / 1000);
      waiting.textContent = "waiting " + Math.floor(sec / 60) + ":" + (sec % 60 < 10 ? "0" : "") + (sec % 60);
    }, 1000);
  }

  function play() {
    cancel();
    held = null;
    reg.textContent = "";
    done.textContent = "";
    count.textContent = tally(0, 0);
    state("running");
    var ran = 0, refused = 0, i = 0;

    function step() {
      if (i >= steps.length) return;
      var s = steps[i];
      var li = row(i + 1);
      i += 1;
      if (!motion) { settle(li, s, false); return finish(li, s) ? step() : null; }
      return type(li, s).then(function () {
        settle(li, s, true);
        if (!finish(li, s)) return null;
        return wait(s.v === "deny" ? DENY_MS : ALLOW_MS).then(step);
      });
    }
    /* Returns false when the session stops here to wait for the owner. */
    function finish(li, s) {
      if (s.v === "ask") { hold(li, s); return false; }
      if (s.v === "deny") refused += 1; else ran += 1;
      count.textContent = tally(ran, refused);
      return true;
    }
    return motion ? wait(250).then(step) : step();
  }

  function decide(kind) {
    if (demo.getAttribute("data-state") !== "asking" || !held) return;
    cancel();
    var li = held;
    held = null;
    li.classList.remove("held");
    li.classList.add(kind === "approve" ? "passed" : "stopped");
    count.textContent = "Nothing is waiting for you.";
    if (kind === "approve") {
      note(li, "Approved by you. The push runs.");
      done.textContent = "Approved. The push runs, once, exactly as you read it.";
      state("approved");
    } else {
      note(li, "Declined by you. Nothing was pushed.");
      done.textContent = "Declined. Claude is told not to retry, to log the request, and to carry on with work that does not need you.";
      state("declined");
      var next = row(reg.children.length + 1);
      if (motion) wait(500).then(function () { return type(next, after); }).then(function () { settle(next, after, true); });
      else settle(next, after, false);
    }
    if (replay) replay.focus({ preventScroll: true });
  }

  demo.addEventListener("click", function (e) {
    var b = e.target.closest ? e.target.closest("[data-decide]") : null;
    if (b) decide(b.getAttribute("data-decide"));
  });
  if (replay) replay.addEventListener("click", function () {
    play();
    reg.parentNode.scrollIntoView({ block: "nearest", behavior: motion ? "smooth" : "auto" });
  });

  /* Hold the height of both panes so the replay does not move the page under the reader.
     Only the waiting state can be measured; a resize in any other state is redone the
     next time a command waits. */
  var stale = false;
  function reserve() {
    if (demo.getAttribute("data-state") !== "asking") { stale = true; return; }
    stale = false;
    reg.style.minHeight = "";
    owner.style.minHeight = "";
    reg.style.minHeight = reg.offsetHeight + "px";
    owner.style.minHeight = owner.offsetHeight + "px";
  }
  reserve();
  var resizing = null;
  window.addEventListener("resize", function () {
    clearTimeout(resizing);
    resizing = setTimeout(reserve, 200);
  });

  /* ----------------------------------- the stage ---------------------------------- */
  var stage = $("hero-scenes");
  var scenes = Array.prototype.slice.call(demo.querySelectorAll(".scenes > .st"));
  var tabs = Array.prototype.slice.call(demo.querySelectorAll('.tabs [role="tab"]'));
  var toggle = $("hero-auto");
  var ready = recorded();
  if (!stage || !scenes.length || tabs.length !== scenes.length) {
    /* No stage in this markup: only the replay runs. */
    if (motion) { reg.textContent = ""; count.textContent = tally(0, 0); state("running"); }
    ready.then(play);
    return;
  }

  var SCENE_MS = 4000;     /* how long a part stays before the next one */
  var GATES_MS = 7000;     /* part 02: the replay, then the hold below */
  var HOLD_MS = 2600;      /* how long the question waits before the stage moves on */
  var TYPE_SLOW_MS = 28;
  var gates = reg.closest ? reg.closest(".st") : null;
  var cur = -1;
  var elapsed = 0;
  var last = 0;
  var auto = motion;
  var over = false;        /* pointer or focus is inside the stage */
  var seen = true;         /* the stage is on screen */
  var fx = [];
  var typed = Array.prototype.slice.call(stage.querySelectorAll("[data-type]"));
  typed.forEach(function (el) { el.setAttribute("data-type", el.textContent); });

  function later(ms, fn) { fx.push(setTimeout(fn, ms)); }
  function settleTyped() {
    fx.forEach(clearTimeout);
    fx = [];
    typed.forEach(function (el) {
      el.textContent = el.getAttribute("data-type");
      el.classList.remove("typing");
    });
  }
  function typeOut(el) {
    var full = el.getAttribute("data-type");
    var n = 0;
    el.textContent = "";
    el.classList.add("typing");
    later(Number(el.getAttribute("data-at")) || 0, function next() {
      n += 1;
      el.textContent = full.slice(0, n);
      if (n < full.length) later(TYPE_SLOW_MS, next);
      else later(700, function () { el.classList.remove("typing"); });
    });
  }

  function show(i) {
    if (i === cur) return;
    if (cur >= 0) {
      settleTyped();
      if (scenes[cur] === gates) cancel();
    }
    cur = i;
    elapsed = 0;
    scenes.forEach(function (s, k) { s.classList.toggle("on", k === i); });
    tabs.forEach(function (t, k) {
      t.setAttribute("aria-selected", k === i ? "true" : "false");
      t.tabIndex = k === i ? 0 : -1;
      t.style.setProperty("--p", k === i && !auto ? "1" : "0");
    });
    if (scenes[i] === gates) {
      ready.then(function () { if (scenes[cur] === gates) play(); });
    } else if (motion) {
      Array.prototype.forEach.call(scenes[i].querySelectorAll("[data-type]"), typeOut);
    }
  }
  function setAuto(on) {
    auto = on && motion;
    if (toggle) toggle.textContent = auto ? "Pause" : "Play";
    if (cur >= 0) tabs[cur].style.setProperty("--p", auto ? "0" : "1");
  }
  function tick(now) {
    var dt = last ? Math.min(now - last, 100) : 0;
    last = now;
    if (auto && !over && seen && !document.hidden) {
      var dur = scenes[cur] === gates ? GATES_MS : SCENE_MS;
      elapsed += dt;
      /* Part 02 never moves on before its question has been asked and has waited. */
      if (scenes[cur] === gates && demo.getAttribute("data-state") === "running") {
        elapsed = Math.min(elapsed, dur - HOLD_MS);
      }
      if (elapsed >= dur) show((cur + 1) % scenes.length);
      else tabs[cur].style.setProperty("--p", (elapsed / dur).toFixed(4));
    }
    requestAnimationFrame(tick);
  }

  scenes.forEach(function (s, k) {
    s.setAttribute("role", "tabpanel");
    s.setAttribute("aria-labelledby", tabs[k].id);
  });
  tabs.forEach(function (t, k) {
    t.addEventListener("click", function () { setAuto(false); show(k); });
    t.addEventListener("keydown", function (e) {
      var to = e.key === "ArrowRight" ? (k + 1) % tabs.length
        : e.key === "ArrowLeft" ? (k + tabs.length - 1) % tabs.length
        : e.key === "Home" ? 0
        : e.key === "End" ? tabs.length - 1 : -1;
      if (to < 0) return;
      e.preventDefault();
      setAuto(false);
      show(to);
      tabs[to].focus();
    });
  });
  /* Using anything inside a part means the visitor has taken over. */
  stage.addEventListener("click", function (e) {
    if (e.target.closest && e.target.closest("button, a")) setAuto(false);
  });
  stage.addEventListener("pointerenter", function (e) { if (e.pointerType === "mouse") over = true; });
  stage.addEventListener("pointerleave", function () { over = stage.contains(document.activeElement); });
  stage.addEventListener("focusin", function () { over = true; });
  stage.addEventListener("focusout", function (e) { if (!stage.contains(e.relatedTarget)) over = stage.matches(":hover"); });
  if (toggle && motion) {
    toggle.hidden = false;
    toggle.addEventListener("click", function () {
      if (auto) { setAuto(false); return; }
      setAuto(true);
      show((cur + 1) % scenes.length);
    });
  }
  if ("IntersectionObserver" in window) {
    new IntersectionObserver(function (entries) {
      seen = entries[entries.length - 1].isIntersecting;
    }, { threshold: 0.25 }).observe(stage);
  }

  /* A link to one part opens that part and leaves it open. */
  var start = 0;
  scenes.forEach(function (s, k) { if (location.hash === "#" + s.id) { start = k; auto = false; } });
  setAuto(auto);
  show(start);
  if (motion) requestAnimationFrame(tick);
})();
