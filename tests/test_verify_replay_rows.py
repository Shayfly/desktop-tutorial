"""Every replayed version has its own line in the daily check's log, whole (CLAUDE.md section 9).

2026-12-26, run 51925805387: the rows were joined into one notice and cut at 3800 characters, so 4 of 10 versions showed
and a report was made from them as if they were all. This runs the step's own Python, taken from postdeploy-checks.yml.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[1] / '.github' / 'workflows' / 'postdeploy-checks.yml'
STEP_HEAD = 'python3 - "$RUNNER_TEMP/verify.txt" <<\'PY\'\n'


def _script() -> str:
    text = WORKFLOW.read_text(encoding='utf-8')
    assert text.count(STEP_HEAD) == 1, 'the verify-replay printing step'
    body = text.split(STEP_HEAD, 1)[1]
    return textwrap.dedent(body.split('\n          PY\n', 1)[0])


class EveryRowIsPrintedWhole(unittest.TestCase):
    def test_ten_long_rows_give_ten_lines_and_none_is_cut(self):
        rows = [{'version': f'v_{i:016x}', 'status': 'FAIL', 'failing': ['BEHAVIOR: ' + 'x' * 190] * 3,
                 'why': 'בדיקה 100% ' + 'y' * 4000} for i in range(10)]
        report = {'versions': 10, 'counts': {'FAIL': 10}, 'results': rows}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp, 'verify.txt')
            out.write_text('VERIFY_REPLAY ' + json.dumps(report, ensure_ascii=False) + '\n', encoding='utf-8')
            run = subprocess.run([sys.executable, '-c', _script(), str(out)], capture_output=True, text=True,
                                 encoding='utf-8', timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)
        lines = [x for x in run.stdout.split('\n') if x.startswith('::notice title=verify replay result ')]
        self.assertEqual(len(lines), 10, run.stdout[:500])
        printed = [json.loads(x.split('::', 2)[2].replace('%25', '%')) for x in lines]
        self.assertEqual(printed, rows)
        self.assertIn('::notice title=verify replay result 10 of 10::', lines[-1])


if __name__ == '__main__':
    unittest.main()
