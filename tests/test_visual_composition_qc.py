import unittest

from scripts.visual_composition_qc import analyze


def metric(warm, edge):
    return {
        "warm_tone_occupancy_proxy": warm,
        "edge_energy_grid_4x4": edge,
    }


class VisualCompositionQCTests(unittest.TestCase):
    def test_repeated_closeup_proxy_is_flagged(self):
        edge = [1.0] + [0.0] * 15
        report = analyze([
            metric(0.71, edge), metric(0.73, edge),
            metric(0.19, edge), metric(0.18, edge),
            metric(0.17, edge), metric(0.16, edge),
        ])
        self.assertEqual(report["status"], "COMPOSITION_DIVERSITY_FLAGGED")
        self.assertTrue(any("face-dominant close-ups" in item for item in report["warnings"]))
        self.assertTrue(any("fewer than three" in item for item in report["warnings"]))
        self.assertFalse(report["publication_approval"])
        self.assertTrue(report["human_visual_review_required"])

    def test_varied_proxy_bands_and_edge_layouts_have_no_automatic_flag(self):
        edges = []
        for index in range(6):
            vector = [0.0] * 16
            vector[index] = 1.0
            edges.append(vector)
        report = analyze([
            metric(0.01, edges[0]), metric(0.05, edges[1]),
            metric(0.09, edges[2]), metric(0.13, edges[3]),
            metric(0.17, edges[4]), metric(0.21, edges[5]),
        ])
        self.assertEqual(report["status"], "COMPOSITION_SCREEN_NO_OBVIOUS_FLAGS")
        self.assertFalse(report["publication_approval"])
        self.assertTrue(report["human_visual_review_required"])

    def test_wrong_shot_count_is_flagged(self):
        report = analyze([metric(0.1, [1.0] + [0.0] * 15)] * 5)
        self.assertEqual(report["status"], "COMPOSITION_DIVERSITY_FLAGGED")
        self.assertTrue(any("Expected 6" in item for item in report["warnings"]))


if __name__ == "__main__":
    unittest.main()
