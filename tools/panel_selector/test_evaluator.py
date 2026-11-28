import unittest

from tools.panel_selector.evaluator import load_config, score


class ScoreTest(unittest.TestCase):
    def evaluate(self, saved, predicted, **kwargs):
        return score(saved, predicted, load_config(), **kwargs)

    def test_correct(self):
        saved = [(0, 0, 720, 940)]
        for box in [saved[0], (6, 6, 714, 934)]:
            self.assertTrue(self.evaluate(saved, [box])["strict"]["zero_fix"])

    def test_wrong_extents(self):
        saved = [(0, 0, 720, 940)]
        for box, kind in [((0, 175, 720, 1030), "both"), ((0, 0, 576, 940), "too_small")]:
            result = self.evaluate(saved, [box])
            self.assertEqual(result["area_only"]["near_subtypes"], {kind: 1})
            self.assertEqual(result["area_only"]["fix_cost"], 1)

    def test_fragment_and_shift(self):
        saved = [(0, 0, 720, 1000)]
        for box in [(0, 580, 720, 1000), (0, 538, 720, 1538)]:
            totals = self.evaluate(saved, [box])["area_only"]
            self.assertEqual((totals["missed"], totals["wrong"], totals["split"], totals["fix_cost"]),
                             (1, 1, 0, 2))

    def test_split(self):
        result = self.evaluate([(0, 0, 720, 1000)], [(0, 0, 720, 490), (0, 510, 720, 1000)])
        self.assertEqual((result["area_only"]["split"], result["area_only"]["fix_cost"]), (1, 2))

    def test_merge(self):
        saved = [(0, i, 720, i+200) for i in range(0, 800, 200)]
        totals = self.evaluate(saved, [(0, 0, 720, 800)])["area_only"]
        self.assertEqual((totals["merge"], totals["missed"], totals["fix_cost"]), (1, 0, 4))

    def test_floating(self):
        self.assertEqual(self.evaluate([], [(0, 0, 100, 200)])["area_only"]["wrong"], 1)

    def test_new_content_cut(self):
        result = self.evaluate([(0, 0, 720, 940)], [(0, 6, 720, 940)],
                               faces=[(30, 2, 70, 20)], text_lines=[(10, -4, 40, 20)])
        self.assertEqual(result["events"][0]["face_cuts"], [0])
        self.assertEqual(result["events"][0]["text_cuts"], [])
        self.assertTrue(result["area_only"]["zero_fix"])
        self.assertEqual(result["strict"]["fix_cost"], 1)


if __name__ == "__main__":
    unittest.main()
