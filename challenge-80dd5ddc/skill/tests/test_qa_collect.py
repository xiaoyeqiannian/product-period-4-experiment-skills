import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).parents[1] / "scripts" / "qa_collect.py"


class CollectorTests(unittest.TestCase):
    def run_case(self, case, materials):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        case_path = root / "case.json"
        case_path.write_text(json.dumps(case), encoding="utf-8")
        output = root / "output"
        run = subprocess.run([sys.executable, str(SCRIPT), "--case", str(case_path), "--materials", str(materials), "--output", str(output)], capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)
        return tmp, output, json.loads((output / "result.json").read_text(encoding="utf-8"))

    def test_questions_have_separate_evidence_and_missing_answer(self):
        with tempfile.TemporaryDirectory() as tmp:
            materials = Path(tmp) / "materials"
            materials.mkdir()
            (materials / "temperature.md").write_text("Incubation temperature is 37 °C.", encoding="utf-8")
            (materials / "duration.md").write_text("Incubation duration is 45 minutes.", encoding="utf-8")
            case = {"case_id": "SYNTH-MULTI", "questions": [{"id": "temp", "question": "What incubation temperature is used?"}, {"id": "time", "question": "What incubation duration is used?"}, {"id": "missing", "question": "What sequencing depth is used?"}], "output_contract": {"status": {}, "answer": {}, "answers": {}, "evidence": {}, "inventory": {}, "versions": {}, "operations": {}, "failures": {}, "uncertainty": {}, "reproducibility": {}, "sources": {}, "change_records": {}}}
            _, _, result = self.run_case(case, materials)
            self.assertEqual(result["uncertainty"], "insufficient")
            self.assertEqual([row["uncertainty"] for row in result["answers"]], ["supported", "supported", "insufficient"])
            for response in result["answers"][:2]:
                cited = [row for row in result["evidence"] if row["id"] in response["evidence_ids"]]
                self.assertTrue(cited)
                self.assertTrue(all(row["question_id"] == response["question_id"] for row in cited))
            self.assertIn("no supported answer", result["answers"][2]["answer"].lower())
            self.assertNotIn("37", result["answers"][2]["answer"])

    def test_binary_and_empty_inputs_remain_auditable(self):
        with tempfile.TemporaryDirectory() as tmp:
            materials = Path(tmp) / "materials"
            materials.mkdir()
            (materials / "image.bin").write_bytes(b"\x00\x01\x02")
            case = {"case_id": "SYNTH-BINARY", "question": "What does the image report?", "output_contract": ["status", "answer", "evidence", "inventory", "versions", "operations", "failures", "uncertainty", "reproducibility", "sources", "change_records"]}
            _, output, result = self.run_case(case, materials)
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["failures"][0]["type"], "unreadable")
            with (output / "inventory.csv").open(encoding="utf-8", newline="") as handle:
                row = next(csv.DictReader(handle))
            self.assertIn("permissions", row)
            self.assertTrue(row["source"])
            second = output.parent / "second"
            run = subprocess.run([sys.executable, str(SCRIPT), "--case", str(output.parent / "case.json"), "--materials", str(materials), "--output", str(second)], capture_output=True, timeout=30)
            self.assertEqual(run.returncode, 0)
            self.assertEqual((output / "result.json").read_bytes(), (second / "result.json").read_bytes())

    def test_missing_directory_is_not_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            case = {"case_id": "SYNTH-EMPTY", "question": "Any evidence?", "output_contract": ["status", "answer", "evidence", "inventory", "versions", "operations", "failures", "uncertainty", "reproducibility", "sources", "change_records"]}
            _, _, result = self.run_case(case, Path(tmp) / "absent")
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["failures"][0]["type"], "missing-directory")


if __name__ == "__main__":
    unittest.main()
