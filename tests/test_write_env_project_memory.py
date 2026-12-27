"""Project memory M2b (coordinator decision 2026-12-20 under the owner's V10 order; design docs/design/project-memory.md).

The real infra/worker-host/write-env.sh runs on a copy in a temporary directory (as in
test_write_env_dedicated_secrets.py). When WORKER_ENV does not set OMNI_PROJECT_MEMORY the worker host gets the literal
`record` (reads and a hash only, no spend); an explicit value is kept; `inject` is never written by the script; and the
code default (unset = off) is not touched.
"""
import unittest

from tests.test_write_env_dedicated_secrets import run, values, worker_env


class ProjectMemoryDefault(unittest.TestCase):
    def test_absent_value_becomes_record(self):
        code, out, dotenv = run()
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_PROJECT_MEMORY'), ['record'])

    def test_explicit_value_is_kept(self):
        code, out, dotenv = run(OMNI_PROJECT_MEMORY='off')
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_PROJECT_MEMORY'), ['off'])

    def test_override_value_is_kept(self):
        code, out, dotenv = run(overrides='OMNI_PROJECT_MEMORY=off')
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_PROJECT_MEMORY'), ['off'])

    def test_an_explicit_empty_value_is_kept_and_reads_as_off(self):
        """Coordinator nit on #836: Compose duplicates are last-wins, so an appended `record` would override an explicit
        empty value; the script respects it, and the worker reads empty as off."""
        from omni_prod.conversation.memory import project_memory_mode
        code, out, dotenv = run(OMNI_PROJECT_MEMORY='')
        self.assertEqual(code, 0, out)
        self.assertEqual(values(dotenv, 'OMNI_PROJECT_MEMORY'), [''])
        self.assertEqual(project_memory_mode({'OMNI_PROJECT_MEMORY': ''}), 'off')

    def test_a_commented_line_is_not_a_value(self):
        """Review of #836: only a line that STARTS with the key counts; a comment that mentions it does not."""
        code, out, dotenv = run({'WORKER_ENV': worker_env() + '\n# OMNI_PROJECT_MEMORY=off'})   # WORKER_ENV is copied as is
        self.assertEqual(code, 0, out)
        self.assertIn('# OMNI_PROJECT_MEMORY=off', dotenv)
        self.assertEqual(values(dotenv, 'OMNI_PROJECT_MEMORY'), ['record'])

    def test_the_written_value_is_a_value_the_worker_accepts_and_never_inject(self):
        from omni_prod.conversation.memory import project_memory_mode
        code, out, dotenv = run()
        self.assertEqual(code, 0, out)
        written = values(dotenv, 'OMNI_PROJECT_MEMORY')
        self.assertEqual([project_memory_mode({'OMNI_PROJECT_MEMORY': v}) for v in written], ['record'])
        self.assertNotIn('inject', written)

    def test_code_default_is_still_off(self):
        from omni_prod.conversation.memory import project_memory_mode
        self.assertEqual(project_memory_mode({}), 'off')


if __name__ == '__main__':
    unittest.main()
