import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

MODULE_PATH = Path(__file__).parents[1] / "scripts" / "repair_script_narration.py"
SPEC = importlib.util.spec_from_file_location("repair_script_narration", MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class FakeResponse:
    def raise_for_status(self):
        return None

    def json(self):
        return {"choices": [{"message": {"content": json.dumps({
            "narration": (
                "Start with one expensive repetitive workflow, such as sorting incoming leads. "
                "Build an agent that qualifies each lead and connects safely to the client's existing tools. "
                "Charge for setup, integration, monitoring, and ongoing maintenance. "
                "Run a measured pilot, compare time saved and errors, then expand only when results justify it."
            )
        })}}]}


class NarrationRepairTests(unittest.TestCase):
    def test_repeated_sentence_pair_is_detected(self):
        text = (
            "The best approach depends on context, task complexity, risk, and human oversight. "
            "The right choice depends on context, task complexity, risk, and the human oversight required."
        )
        self.assertTrue(MODULE.repeated_pairs(text))

    def test_repair_prompt_sets_word_count_safety_margin(self):
        import inspect
        source = inspect.getsource(MODULE.main)
        self.assertIn("aim for 48-52 words", source)
        self.assertIn("Count the words before returning JSON", source)
        self.assertIn("remove a complete low-value sentence", source)

    def test_one_repair_changes_only_narration_and_passes(self):
        with tempfile.TemporaryDirectory() as directory:
            plan_path = Path(directory) / "plan.json"
            report_path = Path(directory) / "repair.json"
            plan = {
                "topic": "Earn using AI agents in 2027",
                "narration": (
                    "Build and maintain AI agents for business workflows. "
                    "The best approach depends on context, task complexity, risk, and human oversight. "
                    "The right choice depends on context, task complexity, risk, and the human oversight required."
                ),
                "scenes": [{"beat": "Keep unchanged"}],
                "research_sources": [{"url": "https://example.com"}],
            }
            plan_path.write_text(json.dumps(plan), encoding="utf-8")
            with patch.dict(os.environ, {"CLOUDFLARE_ACCOUNT_ID": "test", "CLOUDFLARE_API_TOKEN": "test"}):
                with patch.object(MODULE.requests, "post", return_value=FakeResponse()):
                    with patch("sys.argv", ["repair", "--plan", str(plan_path),
                                            "--topic", plan["topic"], "--report", str(report_path)]):
                        self.assertEqual(MODULE.main(), 0)
            repaired = json.loads(plan_path.read_text(encoding="utf-8"))
            report = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(repaired["topic"], plan["topic"])
            self.assertEqual(repaired["scenes"], plan["scenes"])
            self.assertEqual(repaired["research_sources"], plan["research_sources"])
            self.assertNotEqual(repaired["narration"], plan["narration"])
            self.assertEqual(report["status"], "REPAIRED")
            self.assertFalse(report["repeated_sentence_pairs_after"])


if __name__ == "__main__":
    unittest.main()
