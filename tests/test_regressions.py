import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
TMP = Path(tempfile.gettempdir()).resolve()
SCRIPT = ROOT / "skills/decompose/scripts/decompose.py"
EXAMPLES = SCRIPT.parent.parent / "examples"
sys.dont_write_bytecode = True
sys.path.insert(0, str(SCRIPT.parent))
import decompose
import unitmap


def unit(ident, inputs, outputs, deps=(), **extra):
    row = {"id": ident, "type": "data", "speed": "fast", "clause_ids": ["C1"], "inputs": list(inputs),
           "outputs": list(outputs), "deps": list(deps), "paths": [], "verify": "check it"}
    row.update(extra)
    return row


class UnitMapRegressionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=TMP)
        self.addCleanup(self.temp.cleanup)
        patcher = mock.patch.dict(os.environ, {"DECOMPOSE_RECIPES": str(Path(self.temp.name) / "r.json")})
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_plan(self, data, *extra):
        path = Path(self.temp.name) / "plan.json"
        path.write_text(json.dumps(data))
        return subprocess.run([sys.executable, str(SCRIPT), "--plan", str(path), *map(str, extra)],
                              capture_output=True, text=True)

    def write_advice(self, data):
        path = Path(self.temp.name) / "advice.json"
        path.write_text(json.dumps(data))
        return path

    def test_plan_json_round_trip(self):
        example = json.loads((EXAMPLES / "plan.json").read_text())
        for patched in (False, True):
            with self.subTest(patched=patched):
                extra = ["--apply-patch", EXAMPLES / "patch.json"] if patched else []
                first = self.run_plan(example, "--json", *extra)
                self.assertEqual(first.returncode, 0, first.stderr)
                data = json.loads(first.stdout)
                self.assertEqual(set(data), {"ask", "clauses", "units", "advisor", "waves",
                                             "critical_path", "coverage", "steps", "patched", "warnings", "questions"})
                self.assertEqual(data["patched"], patched)
                self.assertEqual(data["advisor"]["required"], not patched)
                self.assertEqual("reviewed_plan" in data["advisor"], patched)
                for row in data["units"]:
                    row.update(model="chosen-model", machine="chosen-machine", runner_up="alternate-model")
                before = copy.deepcopy(data)
                second = self.run_plan(data, "--json")
                self.assertEqual(second.returncode, 0, second.stderr)
                expected = copy.deepcopy(data)
                expected["patched"] = False
                self.assertEqual(json.loads(second.stdout), expected)
                for source in (data, {k: data[k] for k in ("ask", "clauses", "units")}):
                    clean = unitmap.normalize(source)
                    self.assertEqual(set(clean), {"ask", "clauses", "units"})
                    for row in clean["units"]:
                        self.assertFalse(set(row) & {"wave", "parallel_group", "downstream_readers",
                                                     "shape", "shape_reason"})
                self.assertEqual(data, before)

    def test_review_survives_picks_and_expires_with_plan_or_settings_changes(self):
        example = json.loads((EXAMPLES / "plan.json").read_text())
        applied = self.run_plan(example, "--apply-patch", self.write_advice({}), "--json")
        self.assertEqual(applied.returncode, 0, applied.stderr)
        reviewed = json.loads(applied.stdout)
        self.assertFalse(reviewed["advisor"]["required"])
        self.assertIn("reviewed_plan", reviewed["advisor"])
        self.assertTrue(reviewed["advisor"]["reasons"])
        reviewed["units"][0].update(model="a-model", effort="low", context_tokens=1024)
        reviewed["units"].reverse()
        picked = self.run_plan(reviewed)
        self.assertEqual(picked.returncode, 0, picked.stderr)
        self.assertIn("Advisor review: patch previously applied to this map", picked.stdout)
        self.assertNotIn("REQUIRED before picks", picked.stdout)

        edited = copy.deepcopy(reviewed)
        edited["units"][0]["verify"] = "a new verification rule"
        replayed = self.run_plan(edited, "--json")
        self.assertEqual(replayed.returncode, 0, replayed.stderr)
        self.assertTrue(json.loads(replayed.stdout)["advisor"]["required"])
        self.assertNotIn("reviewed_plan", json.loads(replayed.stdout)["advisor"])

        Path(os.environ["DECOMPOSE_RECIPES"]).write_text(
            json.dumps({"plan_defaults": {"advisor_min_readers": 2}}))
        configured = self.run_plan(reviewed, "--json")
        self.assertEqual(configured.returncode, 0, configured.stderr)
        self.assertTrue(json.loads(configured.stdout)["advisor"]["required"])

    def test_computed_flags_alone_do_not_record_review(self):
        example = json.loads((EXAMPLES / "plan.json").read_text())
        example["patched"] = True
        example["advisor"] = {"required": False, "reviewed_plan": "unmatched"}
        checked = self.run_plan(example, "--json")
        self.assertEqual(checked.returncode, 0, checked.stderr)
        data = json.loads(checked.stdout)
        self.assertFalse(data["patched"])
        self.assertTrue(data["advisor"]["required"])
        self.assertNotIn("reviewed_plan", data["advisor"])

    def test_round_trip_recomputes_importance_without_losing_explicit_request(self):
        plan = {"clauses": ["C1"], "units": [
            unit("S1", ["source"], ["seed"]),
            unit("S2", ["source"], ["other"], importance="high"),
            *(unit("R%d" % i, ["seed", "other", "source"], ["out%d" % i], ["S1", "S2"])
              for i in range(3)),
        ]}
        preview = self.run_plan(plan, "--json")
        self.assertEqual(preview.returncode, 0, preview.stderr)
        emitted = json.loads(preview.stdout)
        rows = {row["id"]: row for row in emitted["units"]}
        self.assertEqual(rows["S1"]["importance"], "high")
        self.assertIsNone(rows["S1"]["requested_importance"])
        self.assertEqual(rows["S2"]["requested_importance"], "high")
        advice = self.write_advice({"cut_edges": [
            {"from": source, "to": "R%d" % i} for source in ("S1", "S2") for i in range(3)
        ]})
        original = self.run_plan(plan, "--apply-patch", advice, "--json")
        reloaded = self.run_plan(emitted, "--apply-patch", advice, "--json")
        self.assertEqual(original.returncode, 0, original.stderr)
        self.assertEqual(reloaded.returncode, 0, reloaded.stderr)
        changed = json.loads(reloaded.stdout)
        self.assertEqual(changed, json.loads(original.stdout))
        rows = {row["id"]: row for row in changed["units"]}
        self.assertEqual(rows["S1"]["importance"], "medium")
        self.assertEqual(rows["S2"]["importance"], "high")

    def test_dispatch_groups_exclude_explicit_hints_and_separate_batches(self):
        path = Path(self.temp.name)
        plan = unitmap.normalize({"clauses": ["C1"], "units": [
            unit("S.1", ["source"], ["one"], parent_id="S", type="coding",
                 paths=[str(path / "one")], dispatch_hint="single"),
            unit("S.2", ["source"], ["two"], parent_id="S", type="coding",
                 paths=[str(path / "two")]),
            unit("T.1", ["source"], ["three"], parent_id="T", item_count=10),
            unit("T.2", ["source"], ["four"], parent_id="T"),
        ]})
        self.assertEqual(unitmap.validate(plan, decompose.same_path, decompose.path_inside), [])
        result = unitmap.compute(plan, unitmap.defaults())
        rows = {row["id"]: row for row in result["units"]}
        self.assertEqual(rows["S.1"]["shape_reason"], "dispatch_hint")
        self.assertEqual(rows["S.2"]["shape"], "single")
        self.assertEqual(rows["T.1"]["shape"], "agent-fanout")
        self.assertIn("N=10", rows["T.1"]["shape_reason"])
        self.assertEqual(rows["T.2"]["shape"], "single")

    def test_dispatch_recomputes_readers_after_writers_move_to_worktrees(self):
        path = Path(self.temp.name)
        plan = unitmap.normalize({"clauses": ["C1"], "units": [
            unit("S.1", ["source"], ["one"], parent_id="S", type="coding", paths=[str(path / "one")]),
            unit("S.2", ["source"], ["two"], parent_id="S"),
            unit("S.3", ["source"], ["three"], parent_id="S"),
            unit("T", ["source"], ["four"], type="coding", paths=[str(path / "four")]),
        ]})
        self.assertEqual(unitmap.validate(plan, decompose.same_path, decompose.path_inside), [])
        rows = {row["id"]: row for row in unitmap.compute(plan, unitmap.defaults())["units"]}
        for ident in ("S.1", "T"):
            self.assertEqual(rows[ident]["shape"], "split-worktrees")
        for ident in ("S.2", "S.3"):
            self.assertEqual(rows[ident]["shape"], "bulk-prompt")
            self.assertIn("N=2 ", rows[ident]["shape_reason"])

    def test_deep_graph_validation_is_independent_of_input_order(self):
        path = str(Path(self.temp.name) / "shared-output")
        length = 1100
        units = [unit("S0", ["source"], ["o0"])]
        units.extend(unit("S%d" % i, ["o%d" % (i - 1)], ["o%d" % i], ["S%d" % (i - 1)])
                     for i in range(1, length))
        for write in (False, True):
            if write:
                units[0]["paths"] = [path]
                units[-1]["paths"] = [path]
            for reverse in (False, True):
                with self.subTest(write=write, reverse=reverse):
                    ordered = list(reversed(units)) if reverse else units
                    result = self.run_plan({"clauses": ["C1"], "units": ordered}, "--json")
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(len(json.loads(result.stdout)["waves"]), length)

    def test_malformed_patch_fields_report_errors_and_explicit_null_clears_hint(self):
        example = json.loads((EXAMPLES / "plan.json").read_text())
        cases = [
            ({"split": [{"id": "S4", "into": [
                {"id": "S4.1", "outputs": None}, {"id": "S4.2", "outputs": ["check"]},
            ]}]}, "split: S4.1: outputs"),
            ({"split": [{"id": "S4", "into": [
                {"id": "S4.1", "outputs": ["recommendation.md"], "paths": None},
                {"id": "S4.2", "outputs": ["check"]},
            ]}]}, "split: S4.1: invalid paths"),
            ({"dispatch": [{"id": "S1", "dispatch_hnt": "single"}]}, "dispatch: unknown field dispatch_hnt"),
            ({"dispatch": [{"id": "S1"}]}, "dispatch: give dispatch_hint"),
            ({"dispatch": [{"id": "S1", "dispatch_hint": ["single"]}]}, "dispatch: unknown dispatch_hint"),
            ({"retier": [{"id": "S1", "speed": "frontier", "reason": None}]}, "retier: reason must be a string"),
            ({"retier": [{"id": "S1", "speed": []}, {"id": "S1", "speed": "standard"}]},
             "retier: S1: unknown speed"),
            ({"needs": [{"id": "S1", "needs": {"gpu": "yes"}}, {"id": "S1", "needs": {"gpu": False}}]},
             "needs: S1: invalid needs.gpu"),
            ({"cut_edges": [{"from": "S1"}]}, "cut_edges: expected a valid unit id for to"),
            ({"split": [{"id": "S4", "into": [
                {"id": "S4.1", "outputs": ["recommendation.md"]}, {"id": "S4.1", "outputs": ["check"]},
            ]}]}, "split: duplicate child id S4.1"),
        ]
        for advice, message in cases:
            with self.subTest(message=message):
                result = self.run_plan(example, "--apply-patch", self.write_advice(advice))
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("patch rejected, map unchanged: " + message, result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertEqual(json.loads((Path(self.temp.name) / "plan.json").read_text()), example)
        batch = {"clauses": ["C1"], "units": [
            unit("S1", ["source"], ["result"], item_count=10, dispatch_hint="single"),
        ]}
        clear_hint = self.write_advice({"dispatch": [{"id": "S1", "dispatch_hint": None}]})
        result = self.run_plan(batch, "--apply-patch", clear_hint, "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        row = json.loads(result.stdout)["units"][0]
        self.assertNotIn("dispatch_hint", row)
        self.assertEqual(row["shape"], "agent-fanout")

    def test_split_review_children_gate_all_readers(self):
        plan = unitmap.normalize({"clauses": ["C1"], "units": [
            unit("S0", ["source"], ["seed"]),
            unit("S1", ["source"], ["draft", "data"], parent_id=None),
            unit("S2", ["draft", "seed"], ["published"], ["S1", "S0"]),
            unit("S3", ["data"], ["report"], ["S1"]),
            unit("S4", ["source"], ["unrelated"]),
        ]})
        advice = {"split": [{"id": "S1", "into": [
            {"id": "S1.1", "outputs": ["draft"]},
            {"id": "S1.2", "outputs": ["data"]},
            {"id": "S1.3", "type": "review", "inputs": ["draft"], "deps": ["S1.1"],
             "outputs": ["review-ok", "review-notes"]},
            {"id": "S1.4", "type": "review", "inputs": ["data"], "deps": ["S1.2"],
             "outputs": ["data-ok"]},
        ]}]}
        original = copy.deepcopy(plan)
        original_advice = copy.deepcopy(advice)
        self.assertEqual(unitmap.validate(plan, decompose.same_path, decompose.path_inside), [])
        patched = unitmap.apply_patch(plan, advice)
        rows = {row["id"]: row for row in patched["units"]}
        for ident, feeder, inputs, other_deps in (
                ("S2", "S1.1", ["draft", "seed"], ["S0"]),
                ("S3", "S1.2", ["data"], [])):
            with self.subTest(reader=ident):
                self.assertEqual(rows[ident]["deps"], other_deps + [feeder, "S1.3", "S1.4"])
                self.assertEqual(rows[ident]["inputs"], inputs + ["review-ok", "review-notes", "data-ok"])
        self.assertEqual(rows["S4"], original["units"][-1])
        self.assertEqual(unitmap.validate(patched, decompose.same_path, decompose.path_inside), [])
        waves = unitmap.compute(patched, unitmap.defaults())["waves"]
        positions = {ident: index for index, wave in enumerate(waves) for ident in wave}
        for reader in ("S2", "S3"):
            for review in ("S1.3", "S1.4"):
                self.assertGreater(positions[reader], positions[review])
        self.assertEqual(plan, original)
        self.assertEqual(advice, original_advice)
        invalid = copy.deepcopy(advice)
        invalid["needs"] = [{"id": "missing", "needs": {"minutes": 1}}]
        with self.assertRaisesRegex(ValueError, "needs: unknown unit missing"):
            unitmap.apply_patch(plan, invalid)
        self.assertEqual(plan, original)

    def test_unknown_fields_still_rejected(self):
        plan = {"clauses": ["C1"], "units": [unit("S1", ["source"], ["result"])]}
        bad = copy.deepcopy(plan)
        bad["not_computed"] = True
        result = self.run_plan(bad)
        self.assertEqual(result.returncode, 2)
        self.assertIn("unknown plan field: not_computed", result.stderr)
        bad = copy.deepcopy(plan)
        bad["units"][0]["not_computed"] = True
        result = self.run_plan(bad)
        self.assertEqual(result.returncode, 2)
        self.assertIn("S1: unknown field not_computed", result.stderr)


if __name__ == "__main__":
    unittest.main()
