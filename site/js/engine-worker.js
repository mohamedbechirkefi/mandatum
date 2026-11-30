/* Mandatum playground engine.
 *
 * Runs in a Web Worker so the page never blocks. It loads Pyodide from jsDelivr,
 * copies the plugin's own Python package (site/py/mandatum_lib/, written there by
 * scripts/build_site.py) into Pyodide's file system, creates a virtual project that
 * has a .mandatum/ directory, and answers each request by calling the command-line
 * entry point exactly as the real tool does:
 *
 *     mandatum_lib.cli.main(["check", "<command>"])
 *
 * The library is not patched. `check` needs a project root (a directory holding
 * .mandatum/) and a config file; it does not call git or any subprocess.
 */
"use strict";

var pyodide = null;
var runCheck = null;

var BOOT = [
  "import contextlib, io, json, os, sys, traceback",
  "LIB = '/mandatum/lib'",
  "PROJECT = '/project'",
  "if LIB not in sys.path:",
  "    sys.path.insert(0, LIB)",
  "os.makedirs(os.path.join(PROJECT, '.mandatum'), exist_ok=True)",
  "os.chdir(PROJECT)",
  "import mandatum_lib",
  "from mandatum_lib import cli",
  "",
  "def _cli(argv):",
  "    out, err, code = io.StringIO(), io.StringIO(), 0",
  "    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):",
  "        try:",
  "            code = cli.main(argv) or 0",
  "        except SystemExit as exc:",
  "            if exc.code is None:",
  "                code = 0",
  "            elif isinstance(exc.code, int):",
  "                code = exc.code",
  "            else:",
  "                err.write(str(exc.code) + '\\n')",
  "                code = 1",
  "        except Exception:",
  "            traceback.print_exc(file=err)",
  "            code = 1",
  "    return out.getvalue(), err.getvalue(), code",
  "",
  "def run_check(command, config_json, grant):",
  "    os.chdir(PROJECT)",
  "    with open(os.path.join(PROJECT, '.mandatum', 'config.json'), 'w', encoding='utf-8') as fh:",
  "        fh.write(config_json)",
  "    grants = os.path.join(PROJECT, '.mandatum', 'grants.json')",
  "    if os.path.exists(grants):",
  "        os.remove(grants)",
  "    if grant:",
  "        # The documented form takes the command as a positional argument. The option",
  "        # form is tried second, in case the command line changes.",
  "        g_out, g_err, g_code = _cli(['grant', 'add', grant, '--gate', 'PUBLIC', '--mode', 'exact'])",
  "        if g_code != 0:",
  "            g_out, g_err, g_code = _cli(['grant', 'add', '--gate', 'PUBLIC', '--match', grant])",
  "        if g_code != 0:",
  "            return json.dumps({'stdout': '', 'code': g_code, 'stderr':",
  "                'The standing grant could not be created in the virtual project: ' + g_err})",
  "    out, err, code = _cli(['check', command])",
  "    return json.dumps({'stdout': out, 'stderr': err, 'code': code})",
  "",
  "def engine_info():",
  "    return json.dumps({'mandatum': mandatum_lib.__version__,",
  "                       'python': sys.version.split()[0]})",
].join("\n");

function post(msg) { self.postMessage(msg); }

async function init(opts) {
  post({ type: "progress", stage: "runtime" });
  importScripts(opts.pyodideBase + "pyodide.js");
  pyodide = await self.loadPyodide({ indexURL: opts.pyodideBase });

  post({ type: "progress", stage: "package" });
  var res = await fetch(opts.pyBase + "manifest.json");
  if (!res.ok) throw new Error("manifest.json: HTTP " + res.status);
  var manifest = await res.json();
  var sources = await Promise.all(manifest.files.map(async function (rel) {
    var r = await fetch(opts.pyBase + rel);
    if (!r.ok) throw new Error(rel + ": HTTP " + r.status);
    return [rel, await r.text()];
  }));
  sources.forEach(function (pair) {
    var path = "/mandatum/lib/" + pair[0];
    pyodide.FS.mkdirTree(path.slice(0, path.lastIndexOf("/")));
    pyodide.FS.writeFile(path, pair[1], { encoding: "utf8" });
  });

  pyodide.runPython(BOOT);
  runCheck = pyodide.globals.get("run_check");
  var info = JSON.parse(pyodide.globals.get("engine_info")());
  info.pyodide = pyodide.version;
  post({ type: "ready", info: info });
}

self.onmessage = function (ev) {
  var msg = ev.data || {};
  if (msg.type === "init") {
    init(msg).catch(function (err) {
      post({ type: "error", message: String((err && err.message) || err) });
    });
  } else if (msg.type === "check") {
    try {
      var out = JSON.parse(runCheck(msg.command, msg.config, msg.grant || ""));
      post({ type: "result", id: msg.id, stdout: out.stdout, stderr: out.stderr, code: out.code });
    } catch (err) {
      post({ type: "result", id: msg.id, stdout: "", code: 1,
             stderr: "The classifier raised an error in the browser: " +
                     String((err && err.message) || err) });
    }
  }
};
