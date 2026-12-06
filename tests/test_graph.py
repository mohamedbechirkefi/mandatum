"""The code graph: what each language gives, the evidence on every edge, the commands."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import BIN, ProjectCase, git, state
from mandatum_lib import graph


class GraphCase(ProjectCase):
    def setUp(self):
        super().setUp()
        self.write("pkg/__init__.py", "")
        self.write("pkg/b.py", "class Base:\n    pass\n\n\ndef helper():\n    return 1\n")
        self.write("pkg/c.py", "def work():\n    return 2\n")
        self.write("pkg/a.py", (
            "from .b import Base, helper\n"
            "import pkg.c as c\n\n\n"
            "class Local:\n    pass\n\n\n"
            "class Child(Base):\n"
            "    def run(self):\n"
            "        helper()\n"
            "        self.go()\n\n"
            "    def go(self):\n"
            "        return c.work()\n\n\n"
            "class Sib(Local):\n    pass\n"))
        self.write("web/util.ts", "export function shared() { return 1; }\n")
        self.write("web/app.js", "import { shared } from './util';\n\nexport function start() {\n"
                                 "  return shared();\n}\n")
        self.write("docs/guide.md", "# Guide\n\n## Setup\n\nSee [the code](../pkg/a.py) and "
                                    "call `helper()` once.\n\n```\n`work()` in a fence\n```\n")
        self.write("db/schema.sql", "-- tables\nCREATE TABLE users (\n  id INTEGER PRIMARY KEY\n);\n"
                                    "CREATE TABLE orders (\n  id INTEGER,\n  user_id INTEGER "
                                    "REFERENCES users(id)\n);\n")
        git(self.root, "add", "-A")

    def build(self):
        return graph.build(self.root)

    def edge(self, g, kind, source, target):
        hits = [e for e in g["edges"] if e["kind"] == kind and e["source"] == source
                and e["target"] == target]
        self.assertEqual(len(hits), 1, "%s %s -> %s not found once" % (kind, source, target))
        return hits[0]


class Languages(GraphCase):
    def test_python_edges_and_their_confidence(self):
        g = self.build()
        a = "file:pkg/a.py"
        imp = self.edge(g, "imports", a, "file:pkg/b.py")
        self.assertEqual(imp["confidence"], "EXTRACTED")
        self.assertEqual(imp["why"], "pkg/a.py:1 imports Base from .b")
        self.assertEqual(self.edge(g, "imports", a, "file:pkg/c.py")["confidence"], "EXTRACTED")
        self.assertEqual(self.edge(g, "defines", a, "class:pkg/a.py:Child")["confidence"],
                         "EXTRACTED")
        self.edge(g, "defines", "class:pkg/a.py:Child", "function:pkg/a.py:Child.run")
        # a base from another file is resolved by Mandatum; one in the same file is stated
        far = self.edge(g, "inherits", "class:pkg/a.py:Child", "class:pkg/b.py:Base")
        self.assertEqual(far["confidence"], "INFERRED")
        self.assertIn("pkg/a.py:9", far["why"])
        self.assertEqual(self.edge(g, "inherits", "class:pkg/a.py:Sib",
                                   "class:pkg/a.py:Local")["confidence"], "EXTRACTED")
        for src, dst in (("function:pkg/a.py:Child.run", "function:pkg/b.py:helper"),
                         ("function:pkg/a.py:Child.run", "function:pkg/a.py:Child.go"),
                         ("function:pkg/a.py:Child.go", "function:pkg/c.py:work")):
            e = self.edge(g, "calls", src, dst)
            self.assertEqual(e["confidence"], "INFERRED")
        node = next(n for n in g["nodes"] if n["id"] == "function:pkg/a.py:Child.run")
        self.assertEqual((node["kind"], node["name"], node["file"], node["line"]),
                         ("function", "Child.run", "pkg/a.py", 10))

    def test_a_javascript_import_resolves_to_the_file(self):
        g = self.build()
        e = self.edge(g, "imports", "file:web/app.js", "file:web/util.ts")
        self.assertEqual(e["confidence"], "EXTRACTED")
        self.assertEqual(e["why"], "web/app.js:1 imports './util'")
        self.edge(g, "defines", "file:web/app.js", "function:web/app.js:start")

    def test_markdown_link_and_mention(self):
        g = self.build()
        ref = self.edge(g, "references", "file:docs/guide.md", "file:pkg/a.py")
        self.assertEqual(ref["confidence"], "EXTRACTED")
        self.edge(g, "defines", "file:docs/guide.md", "doc_section:docs/guide.md:setup")
        m = self.edge(g, "mentions", "doc_section:docs/guide.md:setup", "function:pkg/b.py:helper")
        self.assertEqual(m["confidence"], "INFERRED")
        self.assertEqual(m["why"], "docs/guide.md:5 names `helper()` in backticks")
        # a name inside a fenced block is an example, not a mention
        self.assertFalse([e for e in g["edges"] if e["kind"] == "mentions"
                          and e["target"] == "function:pkg/c.py:work"])

    def test_sql_foreign_key(self):
        g = self.build()
        e = self.edge(g, "references", "table:db/schema.sql:orders", "table:db/schema.sql:users")
        self.assertEqual(e["confidence"], "EXTRACTED")
        self.assertEqual(e["why"], "db/schema.sql:7 orders references users")

    def test_unparsable_python_is_a_note_not_a_crash(self):
        self.write("pkg/bad.py", "def broken(:\n    pass\n")
        git(self.root, "add", "-A")
        g = self.build()
        self.assertIn("file:pkg/bad.py", [n["id"] for n in g["nodes"]])
        self.assertTrue(any(n.startswith("pkg/bad.py:1 could not be parsed") for n in g["notes"]),
                        g["notes"])

    def test_the_same_files_give_byte_identical_json(self):
        one, two = graph.dumps(self.build()), graph.dumps(self.build())
        self.assertEqual(one, two)
        data = json.loads(one)
        self.assertEqual(data["schema_version"], 1)
        self.assertEqual([n["id"] for n in data["nodes"]], sorted(n["id"] for n in data["nodes"]))
        self.assertNotIn(self.root, one)

    def test_metrics(self):
        g = self.build()
        self.assertTrue(g["hubs"])
        self.assertEqual(sum(s["size"] for s in g["subsystems"]), len(g["nodes"]))
        self.assertTrue(all("subsystem" in n and "degree" in n for n in g["nodes"]))


class Commands(GraphCase):
    def test_build_writes_three_files_and_the_brief_mentions_them(self):
        out = self.run_cli("graph", "build")
        self.assertEqual(out.returncode, 0, out.stderr)
        folder = state.path(self.root, "graph")
        for name in ("graph.json", "GRAPH.md", "graph.html"):
            self.assertTrue(os.path.exists(os.path.join(folder, name)), name)
        self.assertIn("Open the viewer: %s" % os.path.join(folder, "graph.html"), out.stdout)
        self.assertIn("Python", out.stdout)
        with open(os.path.join(folder, "graph.json"), "rb") as fh:
            first = fh.read()
        self.run_cli("graph", "build")
        with open(os.path.join(folder, "graph.json"), "rb") as fh:
            self.assertEqual(fh.read(), first)
        report = state.read(os.path.join(folder, "GRAPH.md"))
        self.assertIn("## Hubs", report)
        self.assertNotIn("\u2014", report)
        brief = state.brief(self.root, state.load_config(self.root)[0])
        self.assertIn("mandatum graph explain <name>", brief)
        self.assertIn("graph/", state.read(state.path(self.root, ".gitignore")))

    def test_explain(self):
        self.run_cli("graph", "build")
        out = self.run_cli("graph", "explain", "helper")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("function helper\n  at pkg/b.py:5", out.stdout)
        self.assertIn("called by (1):", out.stdout)
        self.assertIn("<- function Child.run (pkg/a.py:10)  [INFERRED] pkg/a.py:11 calls helper",
                      out.stdout)
        self.assertIn("mentioned in (1):", out.stdout)

    def test_path_follows_edges_either_way(self):
        self.run_cli("graph", "build")
        out = self.run_cli("graph", "path", "Child.run", "work")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("2 hops from Child.run to work:", out.stdout)
        self.assertIn("-- calls ->  [INFERRED] pkg/a.py:12 calls self.go", out.stdout)
        out = self.run_cli("graph", "path", "users", "Child")
        self.assertIn("No path links", out.stdout)

    def test_callers(self):
        self.run_cli("graph", "build")
        out = self.run_cli("graph", "callers", "Base")
        self.assertIn("inherited by (1):", out.stdout)
        self.assertIn("class Child (pkg/a.py:9)  [INFERRED]", out.stdout)
        out = self.run_cli("graph", "callers", "pkg/b.py")
        self.assertIn("imported by (1):", out.stdout)

    def test_ambiguous_and_missing_names(self):
        self.write("pkg/d.py", "def helper_two():\n    pass\n\n\ndef helper_three():\n    pass\n")
        git(self.root, "add", "-A")
        self.run_cli("graph", "build")
        out = self.run_cli("graph", "explain", "helper_t")
        self.assertEqual(out.returncode, 1)
        self.assertIn("2 nodes match \"helper_t\" (substring)", out.stdout)
        out = self.run_cli("graph", "explain", "HELPER")
        self.assertIn("function helper", out.stdout)
        self.write("web/more.js", "export function helper() { return 0; }\n")
        git(self.root, "add", "-A")
        self.run_cli("graph", "build")
        out = self.run_cli("graph", "explain", "helper")
        self.assertIn("with its file when names repeat", out.stdout)
        out = self.run_cli("graph", "explain", "more.js:helper")
        self.assertIn("function helper\n  at web/more.js:1", out.stdout)
        out = self.run_cli("graph", "explain", "pkg/b.py:5")
        self.assertIn("function helper\n  at pkg/b.py:5", out.stdout)
        out = self.run_cli("graph", "explain", "nothing_like_it")
        self.assertEqual(out.returncode, 1)
        self.assertIn("No node matches", out.stdout)

    def test_without_a_saved_graph_it_still_answers(self):
        out = self.run_cli("graph", "callers", "work")
        self.assertIn("built one in memory", out.stdout)
        self.assertIn("called by (1):", out.stdout)
        self.assertFalse(os.path.exists(state.path(self.root, "graph", "graph.json")))

    def test_a_stale_graph_is_named(self):
        self.run_cli("graph", "build")
        p = os.path.join(self.root, "pkg", "c.py")
        later = os.path.getmtime(state.path(self.root, "graph", "graph.json")) + 10
        os.utime(p, (later, later))
        out = self.run_cli("graph", "explain", "work")
        self.assertIn("Files changed after graph.json was built", out.stdout)
        self.assertIn("function work", out.stdout)

    def test_graphify_hand_over(self):
        self.write("graphify-out/graph.json", "{}")
        out = self.run_cli("graph", "build")
        self.assertIn("A Graphify graph is present", out.stdout)

    def test_the_viewer_is_one_offline_file(self):
        self.write("docs/odd.md", "# A </script> heading & <b>more</b>\n")
        git(self.root, "add", "-A")
        self.run_cli("graph", "build")
        html = state.read(state.path(self.root, "graph", "graph.html"))
        self.assertIn('<script type="application/json" id="graph-data">', html)
        self.assertIn("Child.run", html)
        self.assertEqual(html.count("</script>"), 2)
        self.assertIsNone(re.search(r"<(script|link|img|iframe)\b[^>]*\b(src|href)\s*=", html, re.I))
        self.assertNotIn("http", state.read(graph.VIEWER))
        self.assertNotIn("__GRAPH_DATA__", html)
        data = html.split('id="graph-data">', 1)[1].split("</script>", 1)[0]
        self.assertIn("A \\u003c/script\\u003e heading", data)
        self.assertIn("prefers-color-scheme: dark", html)
        self.assertIn("prefers-reduced-motion", html)


class OutsideAProject(unittest.TestCase):
    def test_writes_to_a_folder_here_and_says_so(self):
        root = os.path.realpath(tempfile.mkdtemp(prefix="mandatum-graph-"))
        self.addCleanup(shutil.rmtree, root, True)
        with open(os.path.join(root, "tool.py"), "w", encoding="utf-8") as fh:
            fh.write("def main():\n    return helper()\n\n\ndef helper():\n    return 0\n")
        env = dict(os.environ)
        env.pop("CLAUDE_PROJECT_DIR", None)
        out = subprocess.run([sys.executable, BIN, "graph", "build"], cwd=root, env=env,
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("No .mandatum/ here: the graph is kept in mandatum-graph/", out.stdout)
        self.assertTrue(os.path.exists(os.path.join(root, "mandatum-graph", "graph.json")))
        out = subprocess.run([sys.executable, BIN, "graph", "callers", "helper"], cwd=root,
                             env=env, capture_output=True, text=True)
        self.assertIn("<- function main (tool.py:1)", out.stdout)


if __name__ == "__main__":
    unittest.main()


class JavaScriptCalls(GraphCase):
    """0.3.0: calls by name in JavaScript and TypeScript, INFERRED."""

    def setUp(self):
        super().setUp()
        self.write("web/lib.ts", "export function shared2(x: number) { return x; }\n"
                                 "export const twice = (x: number) => shared2(x) * 2;\n")
        self.write("web/main.ts", "import { shared2, twice as tw } from './lib';\n"
                                  "// shared2( in a comment\nconst s = 'shared2(';\n"
                                  "export function main() {\n  return tw(shared2(1));\n}\n"
                                  "function helper() { main(); obj.shared2(); }\n")
        git(self.root, "add", "-A")

    def calls(self, g):
        return sorted((e["source"], e["target"], e["why"]) for e in g["edges"]
                      if e["kind"] == "calls" and e["source"].startswith(("function:web/",
                                                                          "file:web/")))

    def test_calls_across_files_and_within_one(self):
        g = self.build()
        self.assertEqual(self.calls(g), [
            ("function:web/app.js:start", "function:web/util.ts:shared", "web/app.js:4 calls shared"),
            ("function:web/lib.ts:twice", "function:web/lib.ts:shared2", "web/lib.ts:2 calls shared2"),
            ("function:web/main.ts:helper", "function:web/main.ts:main", "web/main.ts:7 calls main"),
            ("function:web/main.ts:main", "function:web/lib.ts:shared2", "web/main.ts:5 calls shared2"),
            ("function:web/main.ts:main", "function:web/lib.ts:twice", "web/main.ts:5 calls tw"),
        ])
        for e in g["edges"]:
            if e["kind"] == "calls" and e["source"].startswith("function:web/"):
                self.assertEqual(e["confidence"], "INFERRED")

    def test_comments_strings_and_methods_are_not_calls(self):
        whys = [w for _, _, w in self.calls(self.build())]
        self.assertFalse(any(w.startswith(("web/main.ts:2", "web/main.ts:3")) for w in whys))
        self.assertEqual(len([w for w in whys if w.startswith("web/main.ts:7")]), 1)

    def test_the_graph_stays_deterministic(self):
        self.assertEqual(json.dumps(self.build(), sort_keys=True),
                         json.dumps(self.build(), sort_keys=True))
