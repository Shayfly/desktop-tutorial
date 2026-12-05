"""An unhandled error's log line starts with its root cause (2026-12-05: Vercel cut the line and the photo-search
error could not be read)."""
import unittest

from omni_prod.investor_app import root_error_line


def _slot():
    raise KeyError('hero')


class RootFirst(unittest.TestCase):
    def test_the_cause_inside_a_group_and_a_wrapper_is_named(self):
        try:
            try:
                _slot()
            except KeyError as e:
                raise RuntimeError('middleware') from e
        except RuntimeError as e:
            outer = e
        try:                                       # raised outside the except, as anyio does: no context to follow
            raise ExceptionGroup('task group', [outer])
        except ExceptionGroup as g:
            line = root_error_line(g)
        self.assertTrue(line.startswith("KeyError: 'hero' @ test_unhandled_root_line.py:"), line)

    def test_a_plain_error_is_itself(self):
        try:
            raise ValueError('bad')
        except ValueError as e:
            self.assertTrue(root_error_line(e).startswith('ValueError: bad @ '))


if __name__ == '__main__':
    unittest.main()
