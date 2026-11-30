"""The number trace: a figure in a document passes only if a result file holds it."""
import json
import unittest

from helpers import ProjectCase
from mandatum_lib import trace


class Trace(ProjectCase):
    def setUp(self):
        super().setUp()
        self.write("results/a.json", json.dumps(
            {"accuracy": 0.9134, "n": 1204, "delta": -3.21, "rate": 0.0015, "nested": {"f1": [0.8049]}}))
        self.write("results/b.csv", "name,score,count\nbase,71.25,15000\nours,78.5,15000\n")

    def run_on(self, text, name="report.md", **kw):
        self.write(name, text)
        return trace.run(self.root, [name], ["results"], **kw)

    def misses(self, text, **kw):
        report = self.run_on(text, **kw)
        return [m["token"] for d in report["documents"] for m in d["unmatched"]]

    def test_matching_numbers_pass(self):
        report = self.run_on("Accuracy was 91.3% on 1,204 items; F1 0.805. Baseline 71.25, ours 78.5.\n")
        self.assertTrue(trace.ok(report))
        self.assertEqual(report["checked"], 5)
        self.assertIn("TRACE PASS: 5 numbers in 1 documents traced to 2 source files",
                      trace.render(report))

    def test_a_wrong_digit_fails_with_file_and_line(self):
        report = self.run_on("Intro.\n\nAccuracy was 91.4%.\n")
        self.assertFalse(trace.ok(report))
        out = trace.render(report)
        self.assertIn("report.md:3  91.4%  (not in any source)", out)
        self.assertIn("TRACE FAIL: 1 of 1 numbers", out)

    def test_rounding_follows_the_printed_precision(self):
        self.assertEqual(self.misses("Accuracy 0.91 and 0.913 and 0.9134.\n"), [])
        self.assertEqual(self.misses("Accuracy 0.92 and 0.914.\n"), ["0.92", "0.914"])
        # 0.9134 does not round to 0.9130
        self.assertEqual(self.misses("Accuracy 0.9130.\n"), ["0.9130"])

    def test_percent_matches_fraction_or_plain_value(self):
        self.assertEqual(self.misses("Ours reached 78.5% and accuracy 91.34 percent.\n"), [])

    def test_sign_is_loose_because_prose_says_fell_by(self):
        self.assertEqual(self.misses("The score fell by 3.21 points.\n"), [])
        self.assertEqual(self.misses("A change of −3.21.\n"), [])

    def test_exponent_notation(self):
        self.assertEqual(self.misses("Rate 1.5e-3 per step.\n"), [])
        self.assertEqual(self.misses("Rate 2.5e-3 per step.\n"), ["2.5e-3"])

    def test_what_is_not_a_measurement_is_skipped(self):
        text = (
            "Written 2026-11-29 at 14:35 with tool v2.3.1 on Python 3.12 (see Section 4.2, "
            "Table 3.1 and Figure 2.5).\n\n"
            "In 2025 we used 3 seeds and 12 runs. See https://example.com/v/9.99 and "
            "doi 10.1234/abc.5678.\n\n"
            "```\nloss = 0.123456\n```\n\n"
            "Inline `lr=0.0003` and commit 4f5a6b7.\n\n"
            "<span data-x=\"7.77\">text</span>\n")
        self.assertEqual(self.misses(text), [])

    def test_comparisons_in_prose_are_still_checked(self):
        self.assertEqual(self.misses("We need a < 3.55 and b > 2.25 here.\n"), ["3.55", "2.25"])

    def test_small_integers_are_off_by_default_and_can_be_turned_on(self):
        self.assertEqual(self.misses("We ran 12 trials on 15,000 rows and 9999 others.\n"),
                         ["9999"])
        self.assertEqual(self.misses("We ran 12 trials.\n", integer_min_digits=1), ["12"])
        self.assertEqual(self.misses("We ran 12 trials.\n", integer_min_digits=0), [])

    def test_binding_removes_coincidental_matches(self):
        # 78.5 exists in b.csv but the paragraph is bound to a.json
        bound = "<!-- src: results/a.json -->\nAccuracy 91.3% and a stray 78.5.\n"
        self.assertEqual(self.misses(bound), ["78.5"])
        report = self.run_on(bound)
        self.assertIn("not in bound source: results/a.json", trace.render(report))
        self.assertEqual(report["bound"], 2)

    def test_directive_alone_binds_the_next_block_only(self):
        text = ("<!-- src: results/b.csv -->\n\nOurs 78.5.\n\nUnbound paragraph with 0.9134.\n")
        self.assertEqual(self.misses(text), [])
        text = ("<!-- src: results/b.csv -->\n\nOurs 78.5 but also 0.9134.\n")
        self.assertEqual(self.misses(text), ["0.9134"])

    def test_default_binding_and_latex_form(self):
        tex = "% src-default: results/a.json\n\nAccuracy 91.3\\% and 78.5.\n"
        self.assertEqual(self.misses(tex, name="paper.tex"), ["78.5"])
        tex = "% src: results/b.csv\nOurs 78.5 over 71.25.\n"
        self.assertEqual(self.misses(tex, name="paper.tex"), [])

    def test_missing_bound_source_is_a_failure(self):
        report = self.run_on("<!-- src: results/nope.json -->\nValue 78.5.\n")
        self.assertIn("bound source not found", trace.render(report))
        self.assertFalse(trace.ok(report))

    def test_strict_mode_requires_a_binding(self):
        self.assertEqual(self.misses("Ours 78.5.\n", strict=True), ["78.5"])
        self.assertEqual(self.misses("<!-- src: results/b.csv -->\nOurs 78.5.\n", strict=True), [])

    def test_allow_list_needs_a_reason(self):
        self.write(".mandatum/trace-allow.txt",
                   "report.md | 99.9% | vendor's published SLA\nreport.md | 55.5 |\n")
        report = self.run_on("Uptime 99.9% and 55.5 units.\n")
        self.assertEqual([m["token"] for m in report["documents"][0]["unmatched"]], ["55.5"])
        self.assertEqual(report["bad_allow_lines"], [2])
        self.assertIn("lines 2 have no reason", trace.render(report))

    def test_nothing_to_check_is_a_failure_not_a_pass(self):
        self.write("report.md", "Ours 78.5.\n")
        empty_sources = trace.run(self.root, ["report.md"], ["nowhere"])
        self.assertFalse(trace.ok(empty_sources))
        self.assertIn("TRACE FAIL: no source files", trace.render(empty_sources))
        no_docs = trace.run(self.root, ["missing.md"], ["results"])
        self.assertFalse(trace.ok(no_docs))
        self.assertIn("TRACE FAIL: no documents", trace.render(no_docs))

    def test_a_document_is_never_its_own_source(self):
        self.write("results/summary.md", "Ours 12.345.\n")
        report = trace.run(self.root, ["results/summary.md"], ["results"])
        self.assertEqual([m["token"] for m in report["documents"][0]["unmatched"]], ["12.345"])

    def test_cli_exit_codes_and_config(self):
        self.write("report.md", "Ours 78.5.\n")
        out = self.run_cli("trace", "--docs", "report.md", "--sources", "results")
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertIn("TRACE PASS", out.stdout)
        self.write("report.md", "Ours 78.6.\n")
        out = self.run_cli("trace", "--docs", "report.md", "--sources", "results")
        self.assertEqual(out.returncode, 1)
        self.assertIn("TRACE FAIL", out.stdout)
        out = self.run_cli("trace")
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("TRACE FAIL", out.stderr)
        self.cfg(trace={"docs": ["report.md"], "sources": ["results"]})
        self.assertEqual(self.run_cli("trace").returncode, 1)


if __name__ == "__main__":
    unittest.main()
