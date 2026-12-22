"""Регрессии проверки плана, размеров и подписей на вымышленных данных."""

import json
from pathlib import Path
import subprocess
import sys
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / ".agents/skills/uchi-design-guide/scripts"
sys.path.insert(0, str(SCRIPTS))
import check_coverage as coverage


def planned(key="a", **changes):
    return {"key": key, "base": [390, 844], **changes}


def measured(key="a", **changes):
    return {"key": key, "id": "screen-" + str(key), "actual": [390, 844],
            "caption": True, "grouped": True, "own": 20, "previous": 80, **changes}


class CoverageTests(unittest.TestCase):
    def audit(self, plan, actual):
        report = coverage.inspect_coverage({"plan": plan, "actual": actual})
        self.assertEqual(report["scope"], "coverage_and_geometry")
        summary = report["summary"]
        self.assertEqual(len(plan), summary["found"] + summary["missing"])
        self.assertEqual(summary["found"], summary["checked"] + summary["unchecked"])
        self.assertEqual(summary["checked"], summary["passed"] + summary["failed"])
        self.assertEqual(len(report["review"]), len(plan) - summary["passed"] + summary["extra"])
        return report

    def test_nonstandard_window_and_first_caption(self):
        report = self.audit([planned("tablet", base=[640, 930]), planned()],
                            [measured(previous=None), measured("tablet", actual=[640, 930])])
        self.assertEqual(report["summary"]["passed"], 2)
        self.assertEqual(report["review"], [])

    def test_missing_and_extra_do_not_cancel(self):
        report = self.audit([planned("a"), planned("b"), planned("c")],
                            [measured("a"), measured("other"), measured(None)])
        self.assertEqual(report["summary"], {"planned": 3, "candidates": 3, "found": 1,
                         "checked": 1, "passed": 1, "failed": 0, "unchecked": 0,
                         "missing": 2, "extra": 2})
        self.assertEqual([e["actual"] for e in report["review"]], [[], [], [2], [3]])

    def test_empty_inventory(self):
        self.assertEqual(self.audit([planned()], [])["summary"]["missing"], 1)

    def test_no_implicit_reference_or_measures(self):
        cases = [
            (planned(base=None), measured(actual=[360, 418]), "missing_base"),
            (planned(), measured(id=None), "missing_id"),
            (planned(), measured(actual=None), "missing_size"),
            (planned(), measured(own=None), "missing_spacing"),
            (planned(), measured(own=30, previous=80), "review_spacing"),
            (planned(), measured(grouped=None), "unknown_grouped"),
            (planned(), measured(caption=None), "unknown_caption"),
        ]
        absent = measured()
        del absent["previous"]
        cases.append((planned(), absent, "missing_spacing"))
        for item, row, issue in cases:
            with self.subTest(issue=issue):
                report = self.audit([item], [row])
                self.assertEqual(report["summary"]["unchecked"], 1)
                self.assertIn(issue, report["review"][0]["issues"])

    def test_duplicates_and_reused_id(self):
        report = self.audit([planned("a"), planned("b"), planned("c")],
                            [measured("a"), measured("a", id="another"),
                             measured("b", id="x"), measured("c", id="x")])
        self.assertEqual(report["summary"]["failed"], 3)
        self.assertEqual(report["review"][0]["actual"], [1, 2])
        self.assertIn("duplicate_key", report["review"][0]["issues"])
        self.assertIn("duplicate_id", report["review"][2]["issues"])

    def test_regressions(self):
        for issue, row in [
            ("missing_caption", measured(caption=False, own=None)),
            ("missing_grouped", measured(grouped=False)),
            ("overlap", measured(previous=-4)),
            ("proximity", measured(previous=24, own=132)),
            ("window", measured(actual=[390, 432])),
            ("window", measured(actual=[390, 418], own=None)),
            ("window", measured(actual=[411, 844])),
        ]:
            with self.subTest(issue=issue):
                report = self.audit([planned()], [row])
                self.assertEqual(report["summary"]["failed"], 1)
                self.assertIn(issue, report["review"][0]["issues"])

    def test_sketch_still_needs_correct_size(self):
        sketch = planned(caption_required=False)
        row = {"key": "a", "id": "A", "actual": [390, 844]}
        self.assertEqual(self.audit([sketch], [row])["summary"]["passed"], 1)
        self.assertEqual(self.audit([planned()], [row])["summary"]["unchecked"], 1)
        row["actual"] = [390, 418]
        self.assertEqual(self.audit([sketch], [row])["summary"]["failed"], 1)

    def test_invalid_input(self):
        for plan, rows in [
            ([], []), ([planned(), planned()], []), ([planned(base=[0, 1])], []),
            ([planned()], [measured(caption="false")]), ([planned(caption_required=0)], []),
            ([planned()], [measured(own=False)]), ([planned()], [measured(actual=[390, True])]),
        ]:
            with self.subTest(plan=plan, rows=rows), self.assertRaises(ValueError):
                self.audit(plan, rows)

    def test_cli_and_no_leakage(self):
        for plan, actual, code in [
            ([planned()], [measured()], 0),
            ([planned()], [measured("private-name")], 1),
            ([], [], 2),
        ]:
            out = subprocess.run([sys.executable, "-B", str(SCRIPTS / "check_coverage.py")],
                                 input=json.dumps({"plan": plan, "actual": actual}),
                                 capture_output=True, text=True)
            self.assertEqual(out.returncode, code, out.stderr)
            self.assertNotIn("private-name", out.stdout + out.stderr)
            if code != 2:
                self.assertEqual(bool(json.loads(out.stdout)["review"]), bool(code))


if __name__ == "__main__":
    unittest.main()
