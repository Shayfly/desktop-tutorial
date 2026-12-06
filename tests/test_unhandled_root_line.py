"""An unhandled error's log line starts with its root cause (2026-12-05: Vercel cut the line and the photo-search
error could not be read). Reviews of #681: one line, never raising, redact before the cut, the deepest cause AND the error
that was raised, and tests through the real middleware (starlette turns a context into a cause before we see it)."""
import re
import unittest

from omni_prod.investor_app import root_error_line


def _slot():
    raise KeyError('hero')


def _root(line):
    return line.split(' :: RAISED ', 1)[0]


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
        self.assertTrue(line.startswith("KeyError @ tests/test_unhandled_root_line.py:"), line)
        self.assertTrue(_root(line).endswith(": 'hero'"), line)
        self.assertIn(' :: RAISED RuntimeError @ ', line)

    def test_a_plain_error_is_itself_with_no_raised_part(self):
        try:
            raise ValueError('bad')
        except ValueError as e:
            line = root_error_line(e)
        self.assertTrue(line.startswith('ValueError @ ') and line.endswith(': bad'), line)
        self.assertNotIn('RAISED', line)


class ReviewOf681(unittest.TestCase):
    def test_a_multi_line_message_stays_on_one_line(self):
        try:
            raise ValueError('first\nsecond\r\nthird')
        except ValueError as e:
            line = root_error_line(e)
        self.assertNotIn('\n', line); self.assertNotIn('\r', line)
        self.assertIn('first | second', line)

    def test_an_error_whose_message_raises_still_gives_a_line(self):
        class Bad(Exception):
            def __str__(self):
                raise RuntimeError('str boom')
        try:
            raise Bad()
        except Bad as e:
            line = root_error_line(e)
        self.assertTrue(line.startswith('Bad @ ') and line.endswith(': <message unavailable>'), line)

    def test_a_key_across_the_cut_is_redacted_before_the_cut(self):
        key = 'sk-' + 'A' * 40
        try:
            raise ValueError('x' * 220 + ' ' + key)          # the key crosses the 300-character cut
        except ValueError as e:
            line = root_error_line(e)
        self.assertNotIn('sk-AAAA', line)

    def test_where_comes_before_the_message(self):
        try:
            raise ValueError('upstream said: Cookie: a=b')
        except ValueError as e:
            line = root_error_line(e)
        self.assertRegex(line, r'^ValueError @ tests/test_unhandled_root_line\.py:\d+: ')

    def test_a_cycle_ends_on_the_error_itself_whatever_the_bound(self):
        a = ValueError('a')
        g = ExceptionGroup('g', [a])
        a.__cause__ = g                                  # a -> g -> a ...
        self.assertTrue(root_error_line(g).startswith('ValueError @ '), root_error_line(g))

    def test_a_chain_cut_at_the_bound_says_so(self):
        e = ValueError('d0')
        for i in range(1, 40):
            n = ValueError(f'd{i}'); n.__cause__ = e; e = n
        self.assertIn('(chain cut at 20)', root_error_line(e))

    def _through_the_app(self, endpoint):
        from fastapi.testclient import TestClient
        from omni_prod.investor_app import app
        path = f'/_root_probe_{id(endpoint)}'
        app.add_api_route(path, endpoint)
        try:
            with self.assertLogs('omni_prod.unhandled', level='ERROR') as cm:
                TestClient(app, raise_server_exceptions=False).get(path)
        finally:
            app.router.routes[:] = [r for r in app.router.routes if getattr(r, 'path', None) != path]
        self.assertEqual(len(cm.output), 1)
        self.assertNotIn('\n', cm.output[0])
        return cm.output[0].split(':: ROOT ', 1)[1]

    def test_the_real_middleware_writes_the_root_first_on_one_line(self):
        async def boom():
            raise ValueError('photo\nslot')
        out = self._through_the_app(boom)
        self.assertTrue(re.match(r'ValueError @ tests/test_unhandled_root_line\.py:\d+.*?: photo \| slot :: ', out), out[:200])
        self.assertNotIn('RAISED', out.split(' :: ', 1)[0])

    def test_the_real_middleware_names_the_handled_error_and_the_new_failure(self):
        async def cache_then_db():
            try:
                {}['user:42']
            except KeyError:
                raise ConnectionError('db down')
        out = self._through_the_app(cache_then_db)
        head = out[:out.index('Traceback') if 'Traceback' in out else len(out)]
        self.assertTrue(head.startswith('KeyError @ '), head[:200])
        self.assertIn(' :: RAISED ConnectionError @ ', head)
        self.assertIn('db down', head)


if __name__ == '__main__':
    unittest.main()
