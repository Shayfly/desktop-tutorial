"""CLAUDE.md section 3: every loop has a bound. The genre-word rule of families.py (is a genre word the object of a model, viewer or configurator?)
must be linear in the length of the text: the reviewer of #863 measured the first version at 64 s for 12.8 KB. The limits of the input are 20,000
characters in a chat, 48,000 in discovery and 64,000 in a build prompt (the coordinator, 2026-12-21)."""
import time
import unittest

from omni_prod.intake.families import is_a_game, plans_3d


class TheWorkIsLinear(unittest.TestCase):
    SHAPES = ('3D chess viewer ', 'שחמט תלת מימדי עם מודל ', '3D chess viewer. ')

    def timed(self, shape, size):
        text = shape * (size // len(shape))
        started = time.perf_counter()
        is_a_game(text)
        plans_3d(text)
        return time.perf_counter() - started

    def test_hostile_text_of_the_input_limits_is_fast(self):
        for shape in self.SHAPES:
            for size, limit in ((20000, 0.5), (64000, 2.0)):
                with self.subTest(shape=shape, size=size):
                    took = self.timed(shape, size)
                    self.assertLess(took, limit, f'{took:.2f} s')

    def test_a_megabyte_does_not_hang(self):
        took = self.timed(self.SHAPES[1], 1000000)               # main takes about one second for this; the cubic version never finished
        self.assertLess(took, 8.0, f'{took:.2f} s')


if __name__ == "__main__":
    unittest.main()
