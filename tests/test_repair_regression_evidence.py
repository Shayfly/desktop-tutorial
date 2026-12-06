"""The REPAIR_REGRESSION note carries the evidence (traceback) of what the discarded candidate broke.

Root cause (rehearsal run 47589486113, 2026-12-06): the note held only 'A1: remote verification failed: unit tests at
rules.py:36', so the next repair never saw the traceback and broke rules.py again for four rounds."""
import json
import unittest

from omni_prod.autonomous_core import AcceptanceFailure, AutonomousProductEngine, ExecutionReport
from omni_prod.repository_patch import parse_patch


class _Architect:
    def create_spec(self, prompt):
        return 'spec'


class _Generator:
    def generate(self, spec):
        return parse_patch({'files': [{'path': 'app.py', 'content': 'v0'}]})


class _Repairer:
    def __init__(self, contents):
        self.contents, self.seen = list(contents), []

    def repair(self, **kw):
        self.seen.append(kw['failures'])
        return parse_patch({'files': [{'path': 'app.py', 'content': self.contents.pop(0)}]})


TRACE = ('Traceback (most recent call last):\n  File "rules.py", line 36, in points\n'
         '    return wins * POINTS_FOR_WIN\nNameError: name \'POINTS_FOR_WIN\' is not defined')


class _Executor:
    def execute(self, *, repository, spec):
        v = repository['app.py']
        if v == 'v2':
            return ExecutionReport(True)
        if v == 'v1':   # worse than v0: a new failure, with a traceback in its evidence
            return ExecutionReport(False, (AcceptanceFailure('BEHAVIOR', 'one check failed'),
                                           AcceptanceFailure('A1', 'remote verification failed: unit tests at rules.py:36',
                                                             TRACE + ' key=sk-SECRETSECRETSECRET123456')))
        return ExecutionReport(False, (AcceptanceFailure('BEHAVIOR', 'one check failed'),))


class _Transform:
    """The real repository transform only strips images and base64 (it does not touch a secret): this one changes
    nothing, so a secret that does not reach the note can only have been removed by secret_redaction.redact."""

    def __call__(self, repo):
        return repo

    def redact_text(self, text):
        return text


class RegressionEvidenceTests(unittest.TestCase):
    def _run(self):
        rep = _Repairer(['v1', 'v2'])
        engine = AutonomousProductEngine(architect=_Architect(), generator=_Generator(), repairer=rep,
                                         executor=_Executor(), max_repair_rounds=4)
        engine.repository_transform = _Transform()
        engine._summary = lambda repo, failures=(): dict(repo)
        result = engine.build('p')
        return result, rep

    def test_the_next_repair_sees_the_traceback_of_the_discarded_candidate(self):
        result, rep = self._run()
        self.assertEqual(result.status, 'ready')
        note = rep.seen[1][-1]
        self.assertEqual(note['acceptance_id'], 'REPAIR_REGRESSION')
        self.assertIn('NameError: name', note['evidence'])
        self.assertIn('rules.py", line 36', note['evidence'])
        self.assertIn('A1: remote verification failed', note['evidence'])

    def test_the_evidence_goes_through_the_real_secret_redaction(self):
        _, rep = self._run()
        note = rep.seen[1][-1]
        self.assertIn('[REDACTED]', note['evidence'])
        self.assertNotIn('sk-SECRET', note['evidence'])
        self.assertNotIn('SECRETSECRETSECRET123456', json.dumps(note))

    def test_the_evidence_is_bounded(self):
        from omni_prod.autonomous_core import REGRESSION_EVIDENCE_EACH, REGRESSION_EVIDENCE_TOTAL, _regression_evidence
        many = [AcceptanceFailure(f'A{i}', 'm', 'x' * 9000) for i in range(6)]
        text = _regression_evidence(many)
        self.assertLessEqual(len(text), REGRESSION_EVIDENCE_TOTAL)
        self.assertLess(text.count('x'), 4 * REGRESSION_EVIDENCE_EACH + 1)


if __name__ == '__main__':
    unittest.main()
