"""The task board and the architecture panel name every task the plan can produce, in every language of their table.

app.js ttLabel falls back to the raw key, so a task without a label shows English words on the Hebrew or Arabic screen
(review of #953: right_to_left, screen_states, data_kept). The keys are read from the plan code, not from a list here."""
import ast
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from omni_prod.intake import families

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / 'omni_prod/assets/app.js').read_text(encoding='utf-8')


def plan_task_keys() -> set[str]:
    """Every task_type planning/architect.py can give a task: the literal of each _t(...), the members' table, and
    '<family>_build' for each family that is not always executable. A shape this does not know fails."""
    tree = ast.parse((ROOT / 'omni_prod/planning/architect.py').read_text(encoding='utf-8'))
    keys, families_too, member_table = set(), False, False
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, 'id', None) == '_t':
            kind = node.args[1]
            if isinstance(kind, ast.Constant):
                keys.add(kind.value)
            elif isinstance(kind, ast.JoinedStr):
                assert ast.unparse(kind) == "f'{fam}_build'", ast.unparse(kind)
                families_too = True
            else:
                assert ast.unparse(kind) == 'task_type', ast.unparse(kind)
        if isinstance(node, ast.FunctionDef) and node.name == '_member_tasks':
            table = next(n.value for n in ast.walk(node) if isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == 'of')
            keys.update(row.elts[1].value for row in table.values)
            member_table = True
    assert families_too and member_table, 'the plan code changed: read its task keys again'
    keys.update(f'{f}_build' for f in set(families.FAMILIES) - families._ALWAYS_EXECUTABLE)
    return keys


class EveryPlanTaskHasALabel(unittest.TestCase):
    def test_every_task_key_has_a_label_in_every_language_of_the_table(self):
        node = shutil.which('node')
        self.assertTrue(node, 'node is required to read the table from app.js')
        start = APP.index('const TT = {')
        table = APP[start:APP.index('const ttLabel = ', start)]
        out = subprocess.run([node, '-e', table + '\nconsole.log(JSON.stringify(TT));'], capture_output=True, text=True,
                             timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        labels = json.loads(out.stdout)
        self.assertGreaterEqual(set(labels), {'he', 'ar'})
        keys = plan_task_keys()
        self.assertGreater(len(keys), 20)
        self.assertEqual([f'{lang}:{key}' for lang in sorted(labels) for key in sorted(keys)
                          if not str(labels[lang].get(key) or '').strip()], [])


if __name__ == '__main__':
    unittest.main()
