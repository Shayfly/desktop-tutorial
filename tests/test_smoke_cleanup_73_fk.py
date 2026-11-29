"""Warehouse 73, reviewer BLOCK of PR #598: the cleanup DELETE must not hit a non-cascading foreign key.

Root cause of the first draft: `DELETE FROM intake_reservations` while intake_reservation_scopes, intake_outbox and
intake_reservation_events reference it with the default NO ACTION, so production would have rolled the transaction back
(observed 2026-11-29: 34 scope, 17 outbox, 34 event rows for the 17 smoke reservations).

This derives every foreign key from infra/postgres/*.sql and checks the script against it: for each table the script
deletes (explicitly, or by ON DELETE CASCADE from one it deletes), every table with a non-cascading FK to it must be
deleted earlier in the script, or be a table the script's guard counts and raises on when it holds a row.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SQL = (ROOT / 'docs' / 'ops' / 'smoke-cleanup-73.sql').read_text(encoding='utf-8')


def _strip_comments(text: str) -> str:
    return re.sub(r'--[^\n]*', '', text)


def foreign_keys() -> list[tuple[str, str, bool]]:
    """(child, parent, cascades) for every FK declared in the migrations."""
    edges = []
    for f in sorted((ROOT / 'infra' / 'postgres').glob('*.sql')):
        if f.name.endswith('.down.sql') or '.down.' in f.name:
            continue
        text = _strip_comments(f.read_text(encoding='utf-8'))
        for m in re.finditer(r'CREATE TABLE(?: IF NOT EXISTS)?\s+(\w+)\s*\(', text, re.I):
            depth, i = 1, m.end()
            while depth and i < len(text):
                depth += {'(': 1, ')': -1}.get(text[i], 0)
                i += 1
            for r in re.finditer(r'REFERENCES\s+(\w+)\s*(?:\([^)]*\))?([^,]*)', text[m.end():i], re.I):
                edges.append((m.group(1), r.group(1), bool(re.search(r'ON DELETE CASCADE', r.group(2), re.I))))
        for m in re.finditer(r'ALTER TABLE\s+(?:ONLY\s+)?(\w+)\s+[^;]*?REFERENCES\s+(\w+)\s*(?:\([^)]*\))?([^;]*)', text, re.I):
            edges.append((m.group(1), m.group(2), bool(re.search(r'ON DELETE CASCADE', m.group(3), re.I))))
    return edges


def explicit_deletes(sql: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for m in re.finditer(r'^DELETE FROM\s+(\w+)', _strip_comments(sql), re.M):
        out.setdefault(m.group(1), m.start())
    return out


def guarded_tables(sql: str) -> set[str]:
    """Tables the first DO block counts rows in and raises on (the 'must NOT have rows' guard)."""
    s = _strip_comments(sql)
    start = s.index('smoke set owns')
    block = s[s.rindex('SELECT (SELECT count(*) FROM build_jobs', 0, start):start]
    return set(re.findall(r'FROM\s+(\w+)\s+WHERE', block))


def uncovered(sql: str, edges=None) -> list[str]:
    edges = foreign_keys() if edges is None else edges
    pos = explicit_deletes(sql)
    guard = guarded_tables(sql)
    # a table deleted by cascade is removed at the position of the delete that triggers it
    changed = True
    while changed:
        changed = False
        for child, parent, cascades in edges:
            if cascades and parent in pos and (child not in pos or pos[child] > pos[parent]) and child not in explicit_deletes(sql):
                pos[child] = pos[parent]
                changed = True
    problems = []
    for child, parent, cascades in edges:
        if parent not in pos or cascades:
            continue
        if child in guard:
            continue
        if child in pos and pos[child] < pos[parent]:
            continue
        problems.append(f'{child} -> {parent}: not deleted before {parent}, not cascading, not guarded')
    return sorted(set(problems))


class CleanupRespectsForeignKeys(unittest.TestCase):
    def test_parser_sees_the_known_foreign_keys(self):
        edges = foreign_keys()
        for e in (('intake_reservation_scopes', 'intake_reservations', False),
                  ('intake_outbox', 'intake_reservations', False),
                  ('intake_reservation_events', 'intake_reservations', False),
                  ('creator_projects', 'creator_accounts', True),
                  ('project_briefs', 'creator_accounts', False)):
            self.assertIn(e, edges)

    def test_every_non_cascading_child_of_a_deleted_table_is_handled(self):
        self.assertEqual(uncovered(SQL), [])

    def test_the_three_reservation_children_are_deleted_before_the_reservations(self):
        pos = explicit_deletes(SQL)
        for child in ('intake_reservation_scopes', 'intake_outbox', 'intake_reservation_events'):
            self.assertLess(pos[child], pos['intake_reservations'], child)

    def test_the_check_catches_a_missing_child_delete(self):
        broken = re.sub(r'^DELETE FROM intake_outbox\n[^;]*;\n', '', SQL, flags=re.M)
        self.assertNotEqual(broken, SQL)
        self.assertEqual(len(uncovered(broken)), 1)
        self.assertIn('intake_outbox -> intake_reservations', uncovered(broken)[0])

    def test_transaction_compares_old_counts_to_the_approved_dry_run(self):
        expected = {'creator_accounts': 290, 'creator_projects': 22, 'creator_sessions': 541, 'creator_subscriptions': 290,
                    'intake_messages': 61, 'intake_reservations': 17, 'project_briefs': 22,
                    'intake_reservation_scopes': 34, 'intake_outbox': 17, 'intake_reservation_events': 34}
        for tbl, n in expected.items():
            self.assertRegex(SQL, rf"\('{tbl}',\s*{n}\)", tbl)
        self.assertIn("RAISE EXCEPTION 'old counts differ from the approved dry run", SQL)
        self.assertLess(SQL.index('old counts differ'), SQL.index('\nDELETE FROM'))
        for tbl in ('intake_reservation_scopes', 'intake_outbox', 'intake_reservation_events'):
            self.assertEqual(SQL.count(f"FROM {tbl}\n WHERE reservation_id") + SQL.count(f"FROM {tbl} WHERE reservation_id"), 3, tbl)  # old count, zero-left, delete


if __name__ == '__main__':
    unittest.main()
