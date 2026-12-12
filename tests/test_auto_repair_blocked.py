"""A run that stopped before any model call (2026-12-11: "Credit balance is too low", issues #702-#715) must block
the next runs and open ONE issue, not one per build attempt. The cap and the reservation logic are untouched."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from scripts import auto_repair as a

BID = 'bld_' + 'a' * 32
NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
BOT = {'login': a.LEDGER_AUTHOR}
OWNER = {'login': a.OWNER_LOGIN}
CREDIT = {'type': 'result', 'is_error': True, 'total_cost_usd': 0, 'error': 'Credit balance is too low'}


def comment(body, user=BOT, hours_ago=0):
    return {'body': body, 'user': user, 'created_at': (NOW - timedelta(hours=hours_ago)).strftime('%Y-%m-%dT%H:%M:%SZ')}


class StopReason(unittest.TestCase):
    def test_credit_balance_is_an_account_reason(self):
        self.assertEqual(a.stop_reason(CREDIT), 'credit_balance')

    def test_a_bad_key_is_an_account_reason(self):
        for text in ('invalid x-api-key', 'API Error: 401 authentication_error', 'Invalid API key'):
            self.assertEqual(a.stop_reason({'type': 'result', 'total_cost_usd': 0, 'error': text}), 'api_key', text)

    def test_another_stop_before_the_model_is_soft(self):
        self.assertEqual(a.stop_reason({'type': 'result', 'total_cost_usd': 0, 'error': 'API Error: 404 model'}), a.UNKNOWN_STOP)
        self.assertEqual(a.stop_reason({'type': 'result', 'total_cost_usd': 0, 'error_subtype': 'success'}), a.UNKNOWN_STOP)

    def test_a_run_where_a_model_ran_is_never_a_stop(self):
        self.assertIsNone(a.stop_reason({'type': 'result', 'total_cost_usd': 0.4}))


class BlockedReason(unittest.TestCase):
    def test_an_account_block_stands_for_days(self):
        c = [comment('agent_blocked=credit_balance run=1-1', hours_ago=90)]
        self.assertEqual(a.blocked_reason(c, NOW), 'credit_balance')

    def test_a_soft_block_ends_after_the_backoff(self):
        line = 'agent_blocked=' + a.UNKNOWN_STOP + ' run=1-1'
        self.assertEqual(a.blocked_reason([comment(line, hours_ago=1)], NOW), a.UNKNOWN_STOP)
        self.assertIsNone(a.blocked_reason([comment(line, hours_ago=a.SOFT_BACKOFF_HOURS + 1)], NOW))

    def test_only_the_owner_unblocks(self):
        block = comment('agent_blocked=credit_balance run=1-1', hours_ago=5)
        self.assertEqual(a.blocked_reason([block, comment('unblock', user={'login': 'someone'})], NOW), 'credit_balance')
        self.assertEqual(a.blocked_reason([block, comment('unblock', user=BOT)], NOW), 'credit_balance')
        self.assertIsNone(a.blocked_reason([block, comment('unblock', user=OWNER)], NOW))

    def test_a_block_after_the_unblock_stands(self):
        c = [comment('agent_blocked=credit_balance run=1-1', hours_ago=9), comment('unblock', user=OWNER, hours_ago=8),
             comment('agent_blocked=credit_balance run=2-1', hours_ago=1)]
        self.assertEqual(a.blocked_reason(c, NOW), 'credit_balance')

    def test_a_block_line_by_anyone_but_the_bot_is_ignored(self):
        self.assertIsNone(a.blocked_reason([comment('agent_blocked=credit_balance run=1-1', user=OWNER)], NOW))

    def test_the_block_line_is_not_a_ledger_entry(self):
        bodies = ['agent_blocked=credit_balance run=1-1']
        self.assertFalse(a.ledger_unreadable(bodies))
        self.assertEqual(a.spent(bodies), 0.0)
        self.assertEqual(a.ledger_builds(bodies), set())


class RecordAndPick(unittest.TestCase):
    def _record(self, execution, out_env=None):
        posted = []
        with tempfile.TemporaryDirectory() as d:
            f = Path(d, 'execution.json')
            f.write_text(json.dumps(execution))
            args = mock.Mock(execution_file=str(f), build_id=BID, run_id='9-1', redaction_module='')
            env = {'GITHUB_OUTPUT': str(Path(d, 'out'))}
            with mock.patch.object(a, '_ledger', lambda: 1), mock.patch.object(a, '_ledger_bodies', lambda n: []), \
                    mock.patch.object(a, '_gh', lambda m, p, body=None: posted.append(body)), mock.patch('builtins.print'), \
                    mock.patch.dict('os.environ', env):
                a.cmd_record(args)
            out = Path(d, 'out').read_text() if Path(d, 'out').exists() else ''
        return posted, out

    def test_record_writes_the_cost_then_the_block_and_names_it_for_the_workflow(self):
        posted, out = self._record(CREDIT)
        self.assertEqual(posted[0]['body'], f'cost_usd=0.0000 build={BID} run=9-1 model=none')
        self.assertEqual(posted[1]['body'], 'agent_blocked=credit_balance run=9-1')
        self.assertEqual(out.strip(), 'blocked=credit_balance')

    def test_record_blocks_softly_without_an_issue_output(self):
        posted, out = self._record({'type': 'result', 'total_cost_usd': 0, 'error': 'API Error: 404 model'})
        self.assertEqual(posted[1]['body'], 'agent_blocked=' + a.UNKNOWN_STOP + ' run=9-1')
        self.assertEqual(out, '')

    def test_record_blocks_nothing_when_a_model_ran(self):
        posted, out = self._record({'type': 'result', 'total_cost_usd': 0.4})
        self.assertEqual(len(posted), 1)
        self.assertEqual(out, '')

    def _pick(self, comments, rows):
        outs, reserved = [], []
        args = mock.Mock(build_id='', run_id='9-1', task_file='')
        with mock.patch.object(a, '_ledger', lambda: 1), mock.patch.object(a, '_ledger_comments', lambda n: comments), \
                mock.patch.object(a, '_failed_builds', lambda b: rows), mock.patch.object(a, '_open_tasks', lambda: []), \
                mock.patch.object(a, '_reserve', lambda *x: reserved.append(x)), mock.patch.object(a, '_out', lambda **kv: outs.append(kv)), \
                mock.patch('builtins.print'):
            rc = a.cmd_pick(args)
        return rc, outs, reserved

    def test_pick_starts_nothing_while_blocked(self):
        rows = [(BID, 'verification_failed', 'm')]
        rc, outs, reserved = self._pick([comment('agent_blocked=credit_balance run=1-1', hours_ago=30)], rows)
        self.assertEqual((rc, outs, reserved), (0, [{'build_id': ''}], []))

    def test_pick_runs_again_after_the_owner_unblocks(self):
        rows = [(BID, 'verification_failed', 'm')]
        rc, outs, reserved = self._pick([comment('agent_blocked=credit_balance run=1-1', hours_ago=30),
                                         comment('unblock', user=OWNER, hours_ago=2)], rows)
        self.assertEqual(rc, 0)
        self.assertEqual(len(reserved), 1)
        self.assertEqual(outs[0]['build_id'], BID)

    def test_the_cap_still_wins_over_the_block(self):
        rows = [(BID, 'verification_failed', 'm')]
        spent = comment(f'cost_usd=99.0000 build={BID} run=0-1')
        with mock.patch.object(a, '_gh') as gh:
            rc, outs, reserved = self._pick([spent, comment('agent_blocked=credit_balance run=1-1')], rows)
        self.assertEqual((rc, reserved), (0, []))
        self.assertTrue(gh.called)                                      # the one cap notice is still posted


class Workflow(unittest.TestCase):
    wf = (Path(__file__).resolve().parents[1] / '.github' / 'workflows' / 'auto-repair.yml').read_text()

    def test_one_open_issue_for_a_blocked_account(self):
        self.assertIn('id: record', self.wf)
        self.assertIn('BLOCKED: ${{ steps.record.outputs.blocked }}', self.wf)
        self.assertIn('select(.title == \\"$T\\")', self.wf)
        self.assertIn('blocked) ;;', self.wf)

    def test_the_blocked_issue_text_names_the_owner_action(self):
        body = a.issue_body('', run_url='u', artifact='x', state='blocked')
        self.assertIn('`unblock`', body)


if __name__ == '__main__':
    unittest.main()
