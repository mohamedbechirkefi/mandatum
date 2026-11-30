/* Mandatum site: playground controller, copy buttons, scroll reveal.
 *
 * The verdicts come from the plugin's own Python package, run by Pyodide inside a Web
 * Worker (js/engine-worker.js) through the command-line entry point. This file never
 * decides a verdict itself: it only displays what the command-line tool printed, live
 * or recorded at build time in examples.json.
 */
(function () {
  "use strict";

  var PYODIDE_VERSION = "0.27.8";
  var PYODIDE_BASE = "https://cdn.jsdelivr.net/pyodide/v" + PYODIDE_VERSION + "/full/";
  var GATES = ["FREEZE", "SPEND", "PUBLIC", "CONTACT", "DESTRUCTIVE", "OWNER"];
  var GRANT_COMMAND = "git push origin main:main";
  var INIT_TIMEOUT_MS = 60000;
  var CHECK_TIMEOUT_MS = 10000;
  var MAX_FROZEN = 8;

  var root = document.documentElement;
  var motion = root.classList.contains("motion");
  function $(id) { return document.getElementById(id); }

  /* ------------------------------ copy buttons ------------------------------ */
  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text);
    }
    return new Promise(function (resolve, reject) {
      var ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      var ok = false;
      try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
      document.body.removeChild(ta);
      if (ok) { resolve(); } else { reject(new Error("copy failed")); }
    });
  }
  /* Anonymous counts for the owner (GoatCounter: no cookies, no personal data). When the
     counter is blocked or absent, nothing happens and the page works the same. */
  function track(name, title) {
    try {
      if (window.goatcounter && typeof window.goatcounter.count === "function") {
        window.goatcounter.count({ path: name, title: title, event: true });
      }
    } catch (e) { /* counting never breaks the page */ }
  }

  Array.prototype.forEach.call(document.querySelectorAll("[data-copy]"), function (btn) {
    var label = btn.querySelector(".copy-t") || btn;
    btn.addEventListener("click", function () {
      track(btn.getAttribute("data-track") || "copy-command", "Copied: " + btn.getAttribute("data-copy"));
      copyText(btn.getAttribute("data-copy")).then(function () {
        label.textContent = "Copied";
        btn.classList.add("done");
        announce("Copied to the clipboard.");
      }, function () {
        label.textContent = "Select";
      }).then(function () {
        clearTimeout(btn._t);
        btn._t = setTimeout(function () {
          label.textContent = "Copy";
          btn.classList.remove("done");
        }, 1600);
      });
    });
  });

  /* ------------------------------ scroll reveal ------------------------------ */
  (function () {
    var items = document.querySelectorAll(".reveal");
    if (!motion || !("IntersectionObserver" in window)) { return; }
    var vh = window.innerHeight || 800;
    Array.prototype.forEach.call(items, function (el) {
      if (el.getBoundingClientRect().top < vh) { el.classList.add("in"); }
    });
    root.classList.add("reveal-on");
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (en.isIntersecting) { en.target.classList.add("in"); io.unobserve(en.target); }
      });
    }, { rootMargin: "0px 0px -8% 0px", threshold: 0.05 });
    Array.prototype.forEach.call(items, function (el) {
      if (!el.classList.contains("in")) { io.observe(el); }
    });
  })();

  /* -------------------------------- playground -------------------------------- */
  var pg = $("playground");
  if (!pg) { return; }

  var term = $("pg-term"), form = $("pg-form"), input = $("pg-input");
  var out = $("pg-out"), raw = $("pg-raw"), after = $("pg-after"), srcEl = $("pg-src");
  var stampWord = $("pg-stamp-word"), stampSub = $("pg-stamp-sub");
  var loadingEl = $("pg-loading"), loadingText = $("pg-loading-text");
  var engineEl = $("pg-engine"), engineText = $("pg-engine-text");
  var announceEl = $("pg-announce");
  var cfgEl = $("pg-cfg"), cfgNote = $("cfg-note"), cfgReset = $("cfg-reset");
  var frozenList = $("frozen-list"), frozenForm = $("frozen-form"), frozenInput = $("frozen-input");
  var grantToggle = $("grant-toggle");
  var selects = cfgEl.querySelectorAll("select[data-gate]");
  var footPy = $("foot-pyodide");
  if (footPy) { footPy.textContent = PYODIDE_VERSION; }

  var defaults = { frozen: [], gates: {}, grant: false };
  try { defaults.frozen = JSON.parse(pg.getAttribute("data-frozen") || "[]"); } catch (e) { defaults.frozen = []; }
  GATES.forEach(function (g) { defaults.gates[g] = "ask"; });

  function cloneCfg(c) {
    var gates = {};
    GATES.forEach(function (g) { gates[g] = c.gates[g]; });
    return { frozen: c.frozen.slice(), gates: gates, grant: c.grant };
  }
  var cfg = cloneCfg(defaults);

  function configJSON() {
    return JSON.stringify({ gates: cfg.gates, frozen: cfg.frozen }, null, 2);
  }
  function configIsDefault() {
    return !cfg.grant && JSON.stringify(cfg.frozen) === JSON.stringify(defaults.frozen) &&
      GATES.every(function (g) { return cfg.gates[g] === "ask"; });
  }

  var engine = { state: "idle", worker: null, info: null, timer: null, error: "" };
  var recorded = null;            /* command -> recorded result, from examples.json */
  var seq = 0;
  var current = null;             /* { seq, command } */
  var shown = { seq: -1, text: null };
  var checkTimer = null;

  var recordedReady = fetch("examples.json").then(function (r) {
    if (!r.ok) { throw new Error("HTTP " + r.status); }
    return r.json();
  }).then(function (data) {
    recorded = {};
    (data.examples || []).forEach(function (ex) { recorded[ex.command] = ex; });
  }).catch(function () { recorded = {}; });

  function announce(text) {
    if (!announceEl) { return; }
    announceEl.textContent = "";
    setTimeout(function () { announceEl.textContent = text; }, 30);
  }

  function setEngine(state, text) {
    engine.state = state;
    engineEl.setAttribute("data-state", state);
    engineText.textContent = text;
  }

  function setLoading(on, text) {
    loadingEl.hidden = !on;
    if (text) { loadingText.textContent = text; }
  }

  function stageText(stage) {
    if (stage === "package") {
      return "Loading mandatum_lib, the plugin's own Python package.";
    }
    return "Loading the Python runtime (Pyodide " + PYODIDE_VERSION +
      ", about 6 MB, fetched once and then cached by your browser).";
  }

  function markActive(command) {
    Array.prototype.forEach.call(pg.querySelectorAll(".case"), function (b) {
      b.classList.toggle("is-active", b.getAttribute("data-cmd") === command);
    });
  }

  function setOut(verdict, source) {
    out.setAttribute("data-verdict", verdict);
    out.setAttribute("data-source", source);
    out.setAttribute("data-seq", String(current ? current.seq : 0));
    out.setAttribute("data-cmd", current ? current.command : "");
    term.setAttribute("data-verdict", verdict);
    srcEl.setAttribute("data-source", source);
  }

  function replay(verdict) {
    out.classList.remove("hit");
    term.classList.remove("thud");
    if (!motion) { return; }
    void out.offsetWidth;
    out.classList.add("hit");
    if (verdict === "deny") { term.classList.add("thud"); }
  }

  function sourceLabel(source, code) {
    var exit = (typeof code === "number") ? " Exit code " + code + "." : "";
    if (source === "live") {
      return "Live: computed in your browser by mandatum " +
        (engine.info ? engine.info.mandatum : "") + "." + exit;
    }
    if (engine.state === "failed") {
      return "Recorded at build time by the real command-line tool. The live engine could not load." + exit;
    }
    return "Recorded at build time by the real command-line tool. The live engine is loading." + exit;
  }

  /* Shows what the command-line tool printed. `res` has stdout, stderr and a code. */
  function render(res, source) {
    var code = (typeof res.code === "number") ? res.code : res.exit_code;
    var text = String(res.stdout || "").replace(/\s+$/, "");
    var m = /^(ALLOW|ASK|DENY)\b/.exec(text);
    setLoading(false);

    /* A live result that confirms the recorded one already on screen: relabel only. */
    if (m && shown.seq === current.seq && shown.text === text) {
      setOut(m[1].toLowerCase(), source);
      srcEl.textContent = sourceLabel(source, code);
      return;
    }

    raw.textContent = "";
    if (!m) {
      var err = String(res.stderr || "").replace(/\s+$/, "") || text || "(no output)";
      raw.textContent = err;
      setOut("error", source);
      stampWord.textContent = "ERROR";
      stampSub.textContent = "exit " + code;
      after.textContent = "No verdict: the command-line tool stopped before classifying this input. " +
        "The text above is its own error message.";
      srcEl.textContent = sourceLabel(source, code);
      shown = { seq: current.seq, text: null };
      announce("No verdict. The command-line tool reported an error.");
      return;
    }

    var verdict = m[1];
    var nl = text.indexOf("\n");
    var first = nl === -1 ? text : text.slice(0, nl);
    var rest = nl === -1 ? "" : text.slice(nl);
    var v = document.createElement("span");
    v.className = "v";
    v.textContent = verdict;
    var l1 = document.createElement("span");
    l1.className = "l1";
    l1.textContent = first.slice(verdict.length);
    raw.appendChild(v);
    raw.appendChild(l1);
    if (rest) { raw.appendChild(document.createTextNode(rest)); }

    var gates = /gate (G-[A-Z]+(?:, G-[A-Z]+)*)/.exec(first);
    var denyRule = /^\s+-\s+\S+\s+(\S+)\s+\[deny\]/m.exec(rest);
    var sub, note;
    if (verdict === "ALLOW") {
      if (/standing grant|allow rule/.test(first)) {
        sub = "covered";
        note = "A gate was reached, and a standing grant or an allow rule covers this exact command, " +
          "so the hook lets it through without asking.";
      } else if (rest) {
        sub = "gate off";
        note = "A rule matched, and the gate it belongs to is switched off in this config, so the hook stays silent.";
      } else {
        sub = "no gate";
        note = "No gate reached. The hook stays silent and the command runs as usual.";
      }
    } else if (verdict === "ASK") {
      sub = gates ? gates[1].replace(/, /g, " + ") : "gate";
      note = "Claude Code pauses and shows you this reason. Nothing runs until you answer.";
    } else {
      sub = denyRule ? denyRule[1] : (gates ? gates[1].replace(/, /g, " + ") : "refused");
      note = denyRule
        ? "The hook refuses the command and tells Claude why. There is nothing to approve: the push has to be written differently."
        : "The hook refuses the command and tells Claude why. Nothing runs.";
    }
    stampWord.textContent = verdict;
    stampSub.textContent = sub;
    after.textContent = note;
    setOut(verdict.toLowerCase(), source);
    srcEl.textContent = sourceLabel(source, code);
    shown = { seq: current.seq, text: text };
    replay(verdict.toLowerCase());
    announce(verdict + (gates ? ", gate " + gates[1] : "") + ". " + first.slice(verdict.length).replace(/^:\s*/, ""));
  }

  function showWaiting() {
    raw.textContent = "$ mandatum check " + current.command;
    stampWord.textContent = "VERDICT";
    stampSub.textContent = "waiting";
    after.textContent = "";
    srcEl.textContent = "";
    setOut("loading", "none");
    setLoading(true, loadingText.textContent || stageText("runtime"));
    shown = { seq: current.seq, text: null };
    out.classList.remove("hit");
  }

  function showUnavailable() {
    setLoading(false);
    raw.textContent = "$ mandatum check " + current.command + "\n\nNo verdict to show for this command.";
    stampWord.textContent = "VERDICT";
    stampSub.textContent = "unavailable";
    after.textContent = "The live engine could not load" + (engine.error ? " (" + engine.error + ")" : "") +
      ", and this command is not one of the recorded cases. Pick a listed case, or try loading the engine again.";
    var b = document.createElement("button");
    b.type = "button";
    b.textContent = "Retry";
    b.addEventListener("click", retryEngine);
    after.appendChild(b);
    srcEl.textContent = "";
    setOut("unavailable", "none");
    shown = { seq: current.seq, text: null };
    out.classList.remove("hit");
    announce("No verdict: the live engine could not load and this command has no recorded result.");
  }

  function showRecordedOrUnavailable() {
    var mine = current;
    recordedReady.then(function () {
      if (current !== mine) { return; }
      var rec = configIsDefault() ? recorded[mine.command] : null;
      if (rec) { render(rec, "recorded"); } else { showUnavailable(); }
    });
  }

  /* -------------------------------- engine -------------------------------- */
  function startEngine() {
    if (engine.state !== "idle") { return; }
    setEngine("loading", "loading the Python runtime");
    loadingText.textContent = stageText("runtime");
    var w;
    try {
      w = new Worker("js/engine-worker.js");
    } catch (e) {
      failEngine("this browser could not start a worker");
      return;
    }
    engine.worker = w;
    w.onmessage = function (ev) { onWorker(w, ev.data || {}); };
    w.onerror = function (ev) {
      if (ev && ev.preventDefault) { ev.preventDefault(); }
      if (engine.worker === w) { failEngine((ev && ev.message) || "worker error"); }
    };
    w.postMessage({ type: "init", pyodideBase: PYODIDE_BASE, pyBase: new URL("py/", document.baseURI).href });
    engine.timer = setTimeout(function () {
      if (engine.worker === w && engine.state === "loading") {
        failEngine("no answer after " + Math.round(INIT_TIMEOUT_MS / 1000) + " seconds");
      }
    }, INIT_TIMEOUT_MS);
  }

  function onWorker(w, msg) {
    if (engine.worker !== w) { return; }
    if (msg.type === "progress") {
      setEngine("loading", msg.stage === "package" ? "loading mandatum_lib" : "loading the Python runtime");
      loadingText.textContent = stageText(msg.stage);
    } else if (msg.type === "ready") {
      clearTimeout(engine.timer);
      engine.info = msg.info;
      setEngine("ready", "live: mandatum " + msg.info.mandatum + ", Python " + msg.info.python +
        ", Pyodide " + msg.info.pyodide);
      if (current) { sendCheck(); }
    } else if (msg.type === "error") {
      failEngine(msg.message);
    } else if (msg.type === "result") {
      if (!current || msg.id !== current.seq) { return; }
      clearTimeout(checkTimer);
      render(msg, "live");
    }
  }

  function stopWorker() {
    clearTimeout(engine.timer);
    clearTimeout(checkTimer);
    if (engine.worker) { try { engine.worker.terminate(); } catch (e) { /* already gone */ } }
    engine.worker = null;
  }

  function failEngine(message) {
    stopWorker();
    engine.error = String(message || "unknown error").replace(/\s+/g, " ").slice(0, 160);
    setEngine("failed", "live engine unavailable: recorded results only");
    /* Recorded results were produced with the default config, so the controls go back to it. */
    cfg = cloneCfg(defaults);
    syncConfigUI();
    setConfigEnabled(false);
    cfgNote.textContent = "The live engine could not load, so the config is fixed at its defaults. ";
    var b = document.createElement("button");
    b.type = "button";
    b.className = "linkish";
    b.textContent = "Retry loading the engine";
    b.addEventListener("click", retryEngine);
    cfgNote.appendChild(b);
    if (current) { showRecordedOrUnavailable(); }
  }

  function retryEngine() {
    if (engine.state !== "failed") { return; }
    engine.state = "idle";
    engine.error = "";
    setConfigEnabled(true);
    cfgNote.textContent = "";
    if (current) { run(current.command); } else { startEngine(); }
  }

  function sendCheck() {
    var mine = current;
    clearTimeout(checkTimer);
    engine.worker.postMessage({ type: "check", id: mine.seq, command: mine.command,
      config: configJSON(), grant: cfg.grant ? GRANT_COMMAND : "" });
    checkTimer = setTimeout(function () {
      if (current !== mine) { return; }
      /* A check normally answers in milliseconds. Start over with a fresh engine. */
      stopWorker();
      setEngine("idle", "engine restarted");
      setLoading(false);
      raw.textContent = "$ mandatum check " + mine.command + "\n\nThe classifier did not answer within " +
        Math.round(CHECK_TIMEOUT_MS / 1000) + " seconds, so the engine was stopped. Run a command to load it again.";
      after.textContent = "";
      srcEl.textContent = "";
      stampWord.textContent = "VERDICT";
      stampSub.textContent = "timed out";
      setOut("unavailable", "none");
    }, CHECK_TIMEOUT_MS);
  }

  /* --------------------------------- run --------------------------------- */
  function run(command) {
    command = String(command);
    if (!command.trim()) {
      input.focus();
      return;
    }
    seq += 1;
    if (seq === 1) { track("playground-run", "Playground: first command checked in a visit"); }
    current = { seq: seq, command: command };
    markActive(command);
    if (engine.state === "ready") {
      sendCheck();
      return;
    }
    if (engine.state === "failed") {
      showRecordedOrUnavailable();
      return;
    }
    startEngine();
    if (engine.state === "failed") { return; }
    var mine = current;
    showWaiting();
    recordedReady.then(function () {
      /* While the engine loads, a recorded result for a listed case is shown at once. */
      if (current !== mine || out.getAttribute("data-source") === "live") { return; }
      if (engine.state === "ready" || engine.state === "failed") { return; }
      var rec = configIsDefault() ? recorded[mine.command] : null;
      if (rec) { render(rec, "recorded"); }
    });
  }

  form.addEventListener("submit", function (ev) {
    ev.preventDefault();
    run(input.value);
  });
  input.addEventListener("focus", startEngine);

  Array.prototype.forEach.call(document.querySelectorAll("[data-preset][data-cmd]"), function (btn) {
    btn.addEventListener("click", function () {
      var cmd = btn.getAttribute("data-cmd");
      input.value = cmd;
      if (!term.contains(btn) && !btn.closest(".pg")) {
        input.focus({ preventScroll: true });
        term.scrollIntoView({ behavior: motion ? "smooth" : "auto", block: "center" });
      }
      run(cmd);
    });
  });

  if ("IntersectionObserver" in window) {
    var near = new IntersectionObserver(function (entries) {
      if (entries.some(function (en) { return en.isIntersecting; })) {
        near.disconnect();
        startEngine();
      }
    }, { rootMargin: "300px 0px" });
    near.observe(pg);
  }

  /* -------------------------------- config -------------------------------- */
  function setConfigEnabled(on) {
    Array.prototype.forEach.call(cfgEl.querySelectorAll("input, select, .tags button, .tag-add button, #cfg-reset"),
      function (el) { el.disabled = !on; });
  }

  function renderFrozen() {
    frozenList.textContent = "";
    if (!cfg.frozen.length) {
      var none = document.createElement("li");
      none.className = "none";
      none.textContent = "no frozen paths";
      frozenList.appendChild(none);
      return;
    }
    cfg.frozen.forEach(function (path) {
      var li = document.createElement("li");
      var code = document.createElement("code");
      code.textContent = path;
      var b = document.createElement("button");
      b.type = "button";
      b.setAttribute("aria-label", "Remove frozen path " + path);
      b.textContent = "×";
      b.addEventListener("click", function () {
        cfg.frozen = cfg.frozen.filter(function (p) { return p !== path; });
        renderFrozen();
        configChanged();
        frozenInput.focus();
      });
      li.appendChild(code);
      li.appendChild(b);
      frozenList.appendChild(li);
    });
  }

  function syncConfigUI() {
    renderFrozen();
    Array.prototype.forEach.call(selects, function (s) { s.value = cfg.gates[s.getAttribute("data-gate")]; });
    grantToggle.checked = cfg.grant;
  }

  function configChanged() {
    cfgNote.textContent = configIsDefault() ? "" : "Modified config: verdicts are computed live.";
    if (current) { run(current.command); } else { startEngine(); }
  }

  frozenForm.addEventListener("submit", function (ev) {
    ev.preventDefault();
    var v = frozenInput.value.trim();
    if (!v) { return; }
    if (cfg.frozen.indexOf(v) === -1) {
      if (cfg.frozen.length >= MAX_FROZEN) {
        cfgNote.textContent = "This demo keeps at most " + MAX_FROZEN + " frozen paths.";
        return;
      }
      cfg.frozen.push(v);
    }
    frozenInput.value = "";
    renderFrozen();
    configChanged();
  });
  Array.prototype.forEach.call(selects, function (s) {
    s.addEventListener("change", function () {
      cfg.gates[s.getAttribute("data-gate")] = s.value;
      configChanged();
    });
  });
  grantToggle.addEventListener("change", function () {
    cfg.grant = grantToggle.checked;
    configChanged();
  });
  cfgReset.addEventListener("click", function () {
    cfg = cloneCfg(defaults);
    syncConfigUI();
    configChanged();
  });

  syncConfigUI();
})();
