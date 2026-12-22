"""Регрессии пересборки на вымышленных блоках без доступа к дизайнам."""

import json
import re
from pathlib import Path
import subprocess
import sys
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / ".agents/skills/uchi-design-guide/scripts"
sys.path.insert(0, str(SCRIPTS))
import check_rebuild as rebuild


def plan(key="offline", **changes):
    return {"key": key, "search": "found", "component": "ds-net", "checks": ["reference"], **changes}


def actual(key="offline", **changes):
    return {"key": key, "id": "node-" + str(key), "root": "ds-net", "checks": {"reference": True},
            **changes}


class RebuildTests(unittest.TestCase):
    def audit(self, items, rows):
        result = rebuild.inspect_rebuild({"plan": items, "actual": rows})
        self.assertEqual(result["scope"], "rebuild")
        summary = result["summary"]
        self.assertEqual(summary["planned"], summary["found"] + summary["missing"])
        self.assertEqual(summary["found"], summary["checked"] + summary["unchecked"])
        self.assertEqual(summary["checked"], summary["passed"] + summary["failed"])
        self.assertEqual(len(result["review"]), len(items) - summary["passed"] + summary["extra"])
        return result

    def test_profile_manual_error_and_asset_regression(self):
        items = [
            plan(),
            plan("server", component="ds-error"),
            plan("avatar", component="ds-avatar", checks=["assets", "long_text", "width"]),
            plan("row", component="ds-row", checks=["repeats", "bindings"]),
        ]
        rows = [
            actual("server", root="ds-button"),
            actual(root=None, children=["ds-button", "ds-illustration"]),
            actual("avatar", root="ds-avatar", checks={"assets": False, "long_text": False}),
            actual("row", root="ds-row", checks={"repeats": False, "bindings": False}),
        ]
        report = self.audit(items, rows)
        self.assertEqual(report["summary"]["failed"], 4)
        self.assertEqual([r["issues"] for r in report["review"]], [
            ["component_mismatch"], ["component_mismatch"], ["assets", "long_text", "unknown_width"],
            ["repeats", "bindings"]])
        self.assertEqual(report["review"][0]["actual"], [2])

    def test_verified_whole_component_and_local_composition(self):
        # В обёртке проверили сам экземпляр целого блока, а не кнопку внутри.
        items = [plan(checks=sorted(rebuild.CHECKS)),
                 {"key": "custom", "search": "none", "reason": "нет варианта с выбором", "checks": []}]
        rows = [actual(id="wrapped-block", checks=dict.fromkeys(rebuild.CHECKS, True)),
                actual("custom", root=None, checks={})]
        self.assertEqual(self.audit(items, rows)["summary"]["passed"], 2)

    def test_approval_matches_one_occurrence_and_one_substitute(self):
        ex = {"root": None, "approval": "решение в задаче"}
        items = [plan(exception=ex), plan("another"), plan("third", exception=ex)]
        rows = [actual(root=None), actual("another", root=None), actual("third", root="other")]
        report = self.audit(items, rows)
        self.assertEqual(report["summary"]["passed"], 1)
        self.assertEqual([i["plan"] for i in report["review"]], [2, 3])
        item = plan(exception={"root": "specific", "approval": "согласовано в задаче"})
        self.assertEqual(self.audit([item], [actual(root="specific")])["summary"]["passed"], 1)
        self.assertEqual(self.audit([item], [actual(root=None)])["summary"]["failed"], 1)

    def test_unchecked_never_becomes_success(self):
        unknown = actual()
        del unknown["root"]
        for item, row, issue in [
            (plan(), unknown, "unknown_root"),
            (plan(), actual(id=None), "missing_id"),
            (plan(), actual(checks={}), "unknown_reference"),
            (plan(), actual(checks={"reference": None}), "unknown_reference"),
            (plan(checks=["flow"]), actual(), "unknown_flow"),
            (plan(search="ambiguous"), actual(), "ambiguous_search"),
            ({"key": "offline", "checks": []}, actual(), "unknown_search"),
            (plan(component=None), actual(root=None), "missing_component"),
            (plan(search="none", component=None), actual(root=None), "missing_reason"),
        ]:
            with self.subTest(issue=issue):
                report = self.audit([item], [row])
                self.assertEqual(report["summary"]["unchecked"], 1)
                self.assertIn(issue, report["review"][0]["issues"])

    def test_new_failure_cannot_hide_behind_initial_plan(self):
        row = actual(checks={"reference": True, "assets": False, "bindings": None})
        report = self.audit([plan()], [row])
        self.assertEqual(report["review"][0]["issues"], ["assets", "unknown_bindings"])

    def test_doc_case_rejects_handmade_block(self):
        guide = (SCRIPTS.parent / "references/rebuild.md").read_text(encoding="utf-8")
        data = json.loads(re.search(r"```json\n(.+?)\n```", guide, re.DOTALL)[1])
        result = self.audit(data["plan"], data["actual"])
        self.assertEqual(result["review"][0]["issues"],
                         ["component_mismatch", "bindings", "unknown_assets"])

    def test_search_and_actual_contradict_each_other(self):
        local = plan(search="none", component=None, reason="поиск в активной библиотеке")
        self.assertEqual(self.audit([local], [actual()])["review"][0]["issues"], ["search_conflict"])

    def test_missing_extras_and_duplicates(self):
        items = [plan(k) for k in ("a", "b", "c", "d")]
        rows = [actual("a"), actual("a", id="second"), actual("b", id="one"), actual("c", id="one"),
                actual("unexpected"), actual(None)]
        report = self.audit(items, rows)
        self.assertEqual(report["summary"], {"planned": 4, "candidates": 6, "found": 3,
                         "checked": 3, "passed": 0, "failed": 3, "unchecked": 0,
                         "missing": 1, "extra": 2})
        self.assertEqual([r["issues"][0] for r in report["review"]],
                         ["duplicate_key", "duplicate_id", "duplicate_id", "not_found",
                          "unexpected", "unidentified"])

    def test_invalid_inputs(self):
        for items, rows in [
            ([], []), ([plan(), plan()], []), ([plan(checks="width")], []),
            ([plan(checks=["typo"])], []), ([plan(checks=["assets"] * 2)], []),
            ([plan(search="false")], []), ([plan(search="none")], []),
            ([plan(exception={"root": None})], []), ([plan(exception={"approval": "ok"})], []),
            ([plan()], [actual(root=False)]), ([plan()], [actual(checks={"width": 1})]),
            ([plan()], [actual(checks={"width": "true"})]),
        ]:
            with self.subTest(items=items, rows=rows), self.assertRaises(ValueError):
                self.audit(items, rows)

    def test_cli_exit_and_privacy(self):
        for items, rows, code in [
            ([plan()], [actual()], 0),
            ([plan()], [actual("private-name")], 1),
            ([plan(checks=["private-name"])], [], 2),
        ]:
            out = subprocess.run([sys.executable, "-B", str(SCRIPTS / "check_rebuild.py")],
                                 input=json.dumps({"plan": items, "actual": rows}),
                                 capture_output=True, text=True)
            self.assertEqual(out.returncode, code, out.stderr)
            self.assertNotIn("private-name", out.stdout + out.stderr)
            if code != 2:
                self.assertEqual(bool(json.loads(out.stdout)["review"]), bool(code))


if __name__ == "__main__":
    unittest.main()
