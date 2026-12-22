"""Проверки полного пути на обезличенных данных без Figma и сети."""

from copy import deepcopy
import json
from pathlib import Path
import re
import subprocess
import sys
import unittest

SKILL = Path(__file__).resolve().parents[1] / ".agents/skills/uchi-design-guide"
sys.path.insert(0, str(SKILL / "scripts"))
from check_coverage import inspect_coverage


def example():
    doc = (SKILL / "references/scenario.md").read_text(encoding="utf-8")
    return json.loads(re.search(r"```json\n(.+?)\n```", doc, re.DOTALL)[1])


def sample():
    data = example()
    data["scenario"]["templateAfter"] = True
    data["actual"] = [
        dict(key=e["key"], id=str(i), actual=e["base"], caption=True, grouped=True,
             own=20, previous=100, noteCount=0, linkageIssues=[],
             **({"parentKey": e["parentKey"]} if "parentKey" in e else {}))
        for i, e in enumerate(data["plan"], 1)
    ]
    return data


def profile():
    data = sample()
    sc = data["scenario"]
    sc["layouts"].append("editor")
    sc["operations"]["save"] = {"kind": "write", "step": "editor"}
    sc["states"]["save"] = {
        "pending": "wait", "success": "saved", "offline": "save-offline",
        "error": "save-error", "retry": "wait", "duplicate": {"ref": "wait", "note": "blocked"},
        "back": "exit",
    }
    for name in ("editor", "wait", "saved", "save-offline", "save-error", "exit", "preview",
                 "select", "clear", "editor-wide"):
        item = {"key": name, "base": [360, 800]}
        row = dict(data["actual"][0], key=name, id=name)
        if name == "editor-wide":
            row["actual"] = item["base"] = [640, 1024]
            item["adaptiveOf"] = "editor"
        elif name not in ("editor", "saved"):
            row["parentKey"] = item["parentKey"] = "editor"
        data["plan"].append(item)
        data["actual"].append(row)
    return data


class ScenarioTests(unittest.TestCase):
    def test_documentation(self):
        self.assertTrue(inspect_coverage(example(), before=True)["plan_ok"])
        report = inspect_coverage(sample())
        self.assertTrue(report["checks_ok"])
        self.assertEqual(report["scenario"]["states"]["expected"], 10)
        self.assertTrue(inspect_coverage(profile())["checks_ok"])

    def test_sixteen_frames_cannot_substitute_for_opening(self):
        data = profile()
        entry = data["scenario"]["states"]["entry"]
        for state in ("loading", "skeleton", "offline", "error", "retry"):
            del entry[state]
        # Все фреймы есть в плане, нет решения о состоянии при входе.
        report = inspect_coverage(data, scenario=True)
        self.assertEqual(report["summary"]["passed"], 16)
        self.assertFalse(report["checks_ok"])
        self.assertEqual(report["scenario"]["states"]["unresolved"], 5)
        del data["scenario"]["states"]["entry"]
        self.assertFalse(inspect_coverage(data, before=True)["plan_ok"])

    def test_no_entry_states_or_profile_adaptive_in_plan_or_measurements(self):
        data = profile()
        for missing in ("loading", "offline", "failure", "list-wide"):
            for field in ("plan", "actual"):
                data[field] = [row for row in data[field] if row["key"] != missing]
        data["scenario"]["states"]["entry"] = {"empty": "empty"}
        for index in range(4):
            key = "variant-" + str(index)
            data["plan"].append(dict(data["plan"][0], key=key))
            data["actual"].append(dict(data["actual"][0], key=key, id=key))
        report = inspect_coverage(data)
        self.assertEqual(report["summary"]["passed"], 16)
        self.assertFalse(report["checks_ok"])
        issues = report["scenario"]["issues"]
        self.assertIn({"issue": "missing_adaptive", "layout": 1, "window": 1}, issues)
        self.assertIn({"issue": "missing_state", "operation": 1, "state": "skeleton"}, issues)

    def test_opening_and_saving_have_different_failures(self):
        data = profile()
        data["scenario"]["states"]["entry"]["offline"] = "save-offline"
        self.assertIn("state_wrong_step", self.codes(data))
        data["scenario"]["states"]["entry"]["error"] = "unknown"
        self.assertIn("state_not_planned", self.codes(data))

    def test_reference_cannot_mask_another_operation(self):
        data = profile()
        data["scenario"]["states"]["save"]["offline"] = {"ref": "offline", "note": "Reuse dialog"}
        self.assertIn("read_write_error_reused", self.codes(data))

    def test_missing_measurement_is_not_a_shown_state(self):
        data = sample()
        del data["actual"][1]
        self.assertIn("state_unverified", self.codes(data))
        states = inspect_coverage(data)["scenario"]["states"]
        self.assertEqual(states["unresolved"], 3)
        self.assertEqual(states["shown"], 3)

    def codes(self, data):
        report = inspect_coverage(data)
        self.assertFalse(report["checks_ok"])
        return {row["issue"] for row in report["scenario"]["issues"]}

    def test_initial_state_is_required_even_with_no_other_requests(self):
        data = sample()
        sc = data["scenario"]
        sc["operations"] = {}
        sc["states"] = {}
        self.assertIn("missing_operation_states", self.codes(data))
        sc["states"]["entry"] = {
            k: {"na": "Confirmed local data, no request"} for k in example()["scenario"]["states"]["entry"]
        }
        data["plan"] = data["plan"][:1]
        data["actual"] = data["actual"][:1]
        sc["windows"] = []
        self.assertTrue(inspect_coverage(data)["checks_ok"])

    def test_unknowns_fail_closed(self):
        for item in ({"ask": "cache?"}, {"na": " "}, {"na": "Не знаю."}, {"ref": "missing", "note": "same"},
                     {"ref": "list"}, {"ask": "?", "na": "known"}, [], False):
            data = sample()
            data["scenario"]["states"]["entry"]["skeleton"] = item
            self.assertFalse(inspect_coverage(data, before=True)["plan_ok"])
            self.assertFalse(inspect_coverage(data)["checks_ok"])

    def test_missing_work_or_template(self):
        for field in ("start", "result", "windows", "layouts", "operations", "states",
                      "templateBefore", "templateAfter"):
            data = sample()
            del data["scenario"][field]
            self.assertFalse(inspect_coverage(data)["checks_ok"], field)
        data = sample()
        data["scenario"]["operations"]["detail"] = {"kind": "read", "step": "list"}
        self.assertIn("missing_operation_states", self.codes(data))
        data = sample()
        data["scenario"]["operations"]["select"]["kind"] = "bad"
        self.assertIn("unknown_operation", self.codes(data))
        data = sample()
        data["scenario"]["operations"]["select"]["step"] = "missing"
        self.assertIn("missing_step", self.codes(data))

    def test_malformed_inputs(self):
        sc = sample()["scenario"]
        for key in sc:
            for wrong in (True, None, [], {}):
                data = sample()
                data["scenario"][key] = deepcopy(wrong)
                if (key, wrong) not in (("templateAfter", True), ("windows", [])):
                    self.assertFalse(inspect_coverage(data)["checks_ok"], (key, wrong))
        data = sample()
        data["plan"][0]["noteCount"] = True
        with self.assertRaises(ValueError):
            inspect_coverage(data)

    def test_binding_and_geometry(self):
        for changes, expected in [
            ({"linkageIssues": ["note_far"]}, "note_far"),
            ({"linkageIssues": ["state_wrong_column"]}, "state_wrong_column"),
            ({"parentKey": "other"}, "parent_mismatch"),
            ({"noteCount": 1}, "note_count_mismatch"),
            ({"linkageIssues": None}, "missing_linkage_check"),
            ({"noteCount": None}, "missing_note_count"),
        ]:
            data = sample()
            data["actual"][1].update(changes)
            report = inspect_coverage(data)
            self.assertFalse(report["checks_ok"])
            self.assertIn(expected, report["review"][0]["issues"])
        data = sample()
        data["actual"].pop()
        self.assertFalse(inspect_coverage(data)["checks_ok"])

    def test_cli_modes_and_private_data(self):
        data = sample()
        no_matrix = dict(data)
        del no_matrix["scenario"]
        unknown = deepcopy(data)
        unknown["scenario"]["states"]["entry"]["loading"] = {"ask": "private-data"}
        for payload, mode, status in [
            (example(), "--plan-only", 0), (data, "--scenario", 0),
            (no_matrix, "--scenario", 1), (no_matrix, "--plan-only", 1),
            (unknown, "--scenario", 1), (unknown, "--plan-only", 1),
            ({"plan": []}, "--scenario", 2),
        ]:
            proc = subprocess.run([sys.executable, "-B", str(SKILL / "scripts/check_coverage.py"), mode],
                                  input=json.dumps(payload), text=True, capture_output=True)
            self.assertEqual(proc.returncode, status, proc.stderr + proc.stdout)
            self.assertNotIn("private-data", proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
