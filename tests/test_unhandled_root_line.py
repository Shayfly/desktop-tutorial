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
        self.assertTrue(line.startswith("KeyError: 'hero' @ tests/test_unhandled_root_line.py:"), line)

    def test_a_plain_error_is_itself(self):
        try:
            raise ValueError('bad')
        except ValueError as e:
            self.assertTrue(root_error_line(e).startswith('ValueError: bad @ '))


class ReviewOf681(unittest.TestCase):
    """The findings of the review of #681, each on the real function; the last ones through the real middleware."""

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
        self.assertTrue(line.startswith('Bad: <message unavailable> @ '), line)

    def test_the_new_failure_is_named_not_the_handled_one(self):
        cache = {}
        try:
            try:
                cache['user:42']
            except KeyError:
                raise ConnectionError('db down')
        except ConnectionError as e:
            line = root_error_line(e)
        self.assertTrue(line.startswith('ConnectionError: db down'), line)

    def test_from_none_stays_hidden(self):
        try:
            try:
                {}['OMNI_SECRET_KEY']
            except KeyError:
                raise RuntimeError('config missing') from None
        except RuntimeError as e:
            line = root_error_line(e)
        self.assertNotIn('OMNI_SECRET_KEY', line)

    def test_a_key_across_the_cut_is_redacted_before_the_cut(self):
        key = 'sk-' + 'A' * 40
        try:
            raise ValueError('x' * 270 + ' ' + key)          # the key crosses the 300-character cut
        except ValueError as e:
            line = root_error_line(e)
        self.assertNotIn('sk-AAAA', line)

    def test_a_cycle_ends_on_the_error_itself_whatever_the_bound(self):
        a = ValueError('a')
        g = ExceptionGroup('g', [a])
        a.__cause__ = g                                  # a -> g -> a ...
        line = root_error_line(a)
        self.assertTrue(line.startswith(('ValueError: a', 'ExceptionGroup')), line)
        self.assertTrue(root_error_line(g).startswith('ValueError: a'), root_error_line(g))

    def _through_the_app(self, exc):
        from fastapi.testclient import TestClient
        from omni_prod.investor_app import app
        path = f'/_root_probe_{id(exc)}'

        async def boom():
            raise exc
        app.add_api_route(path, boom)
        try:
            with self.assertLogs('omni_prod.unhandled', level='ERROR') as cm:
                TestClient(app, raise_server_exceptions=False).get(path)
        finally:
            app.router.routes[:] = [r for r in app.router.routes if getattr(r, 'path', None) != path]
        self.assertEqual(len(cm.output), 1)
        return cm.output[0]

    def test_the_real_middleware_writes_the_root_first_on_one_line(self):
        out = self._through_the_app(ValueError('photo\nslot'))
        self.assertIn(':: ROOT ValueError: photo | slot @ ', out)
        self.assertNotIn('\n', out)
        self.assertLess(out.index(':: ROOT '), out.index('Traceback'))

    def test_the_real_middleware_redacts_the_root(self):
        out = self._through_the_app(ValueError('key AIza' + 'B' * 35))
        root = out.split(':: ROOT ', 1)[1].split(' :: ', 1)[0]
        self.assertNotIn('AIzaBBBB', root)


if __name__ == '__main__':
    unittest.main()
