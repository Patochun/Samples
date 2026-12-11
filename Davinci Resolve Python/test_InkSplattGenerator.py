"""Tests for InkSplattGenerator. Run: python -m unittest test_InkSplattGenerator"""

import random
import re
import unittest

import InkSplattGenerator as gen

CASES = [(1, 30), (3, 240), (5, 30), (8, 1000), (128, 240)]


class SplineFramesTest(unittest.TestCase):
    def test_key_frames_are_ordered_and_in_range(self):
        for count, frames in CASES:
            for seed in range(50):
                rng = random.Random(seed)
                for number in range(1, count + 1):
                    f = gen.generate_spline_frames(rng, number, count, frames)
                    with self.subTest(count=count, frames=frames, seed=seed, number=number):
                        self.assertTrue(
                            0 <= f["start_frame"] < f["inter_frame"] < f["lh_frame"]
                            < f["end_frame"] < frames, f)

    def test_starts_are_staggered_for_many_splashes(self):
        # Regression: with 128 splashes over 240 frames every start used to be 0
        rng = random.Random(1)
        starts = [gen.generate_spline_frames(rng, n, 128, 240)["start_frame"]
                  for n in range(1, 129)]
        self.assertGreater(len(set(starts)), 20)
        self.assertGreater(max(starts), 20)


class NoiseParamsTest(unittest.TestCase):
    def test_contrast_stays_within_bounds(self):
        rng = random.Random(0)
        for _ in range(1000):
            p = gen.generate_noise_params(rng, 16 / 9)
            self.assertGreaterEqual(p["contrast"], gen.CONTRAST_EDGE[0] - 1e-9)
            self.assertLessEqual(p["contrast"], gen.CONTRAST_CENTER[1] + 1e-9)


class BuildSettingTest(unittest.TestCase):
    def check_structure(self, text, count, frames):
        self.assertEqual(text.count("{"), text.count("}"))
        self.assertNotIn("$", text)
        self.assertIsNone(re.search(r",\s*,", text))
        self.assertEqual(text.count("= FastNoise {"), count)
        self.assertEqual(text.count("= BezierSpline {"), count)
        self.assertEqual(text.count("= MultiMerge {"), 1)
        self.assertEqual(text.count("= Background {"), 1)
        self.assertEqual(text.count("= MediaOut {"), 1)
        self.assertEqual(text.count(f"GlobalOut = Input {{ Value = {frames - 1}, }}"), count + 1)
        self.assertIn(f"[{count - 1}] = {count}", text)

    def test_structure(self):
        for count, frames in CASES:
            with self.subTest(count=count, frames=frames):
                text = gen.build_setting(count, frames, rng=random.Random(count))
                self.check_structure(text, count, frames)

    def test_seed_is_reproducible(self):
        a = gen.build_setting(4, 240, rng=random.Random(42))
        b = gen.build_setting(4, 240, rng=random.Random(42))
        self.assertEqual(a, b)

    def test_invalid_arguments(self):
        with self.assertRaises(ValueError):
            gen.build_setting(0, 240)
        with self.assertRaises(ValueError):
            gen.build_setting(3, 10)


if __name__ == "__main__":
    unittest.main()
