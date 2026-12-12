import unittest

from scripts.script_quality_gate import sentence_redundancy


class NarrationRedundancyTests(unittest.TestCase):
    def test_exact_repeated_sentence_is_detected(self):
        findings = sentence_redundancy(
            "Build useful agents for businesses. Build useful agents for businesses."
        )
        self.assertEqual(len(findings), 1)

    def test_paraphrased_repeated_sentence_is_detected(self):
        findings = sentence_redundancy(
            "The best approach depends on context, task complexity, risk, and human oversight. "
            "The right choice depends on context, task complexity, risk, and the human oversight required."
        )
        self.assertEqual(len(findings), 1)
        self.assertGreaterEqual(findings[0]["longest_shared_word_run"], 7)

    def test_distinct_sentences_are_not_flagged(self):
        findings = sentence_redundancy(
            "Map repetitive customer requests into a reliable workflow. "
            "Measure resolution time and verify every consequential action."
        )
        self.assertEqual(findings, [])


if __name__ == "__main__":
    unittest.main()
