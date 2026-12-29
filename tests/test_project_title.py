"""The owner, 2026-12-28, from his phone: a new game was named "שם המשחק", the LABEL of the brief's line "שם המשחק: אור אחרון". The shipped app.js names it, in node.
Mutations: tests/negative_controls/project_title.json."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / 'omni_prod' / 'assets' / 'app.js').read_text(encoding='utf-8')
BRIEF = (ROOT / 'tests' / 'fixtures' / 'last_light_game_brief_owner_2026-12-28.txt').read_text(encoding='utf-8')


def titles(*messages) -> list:
    node = shutil.which('node') or '/opt/node22/bin/node'
    code = APP[APP.index('const TITLE_LEADS'):APP.index('async function selectProject')]
    script = f"const t = k => k;\n{code}\nprocess.stdout.write(JSON.stringify({json.dumps(list(messages), ensure_ascii=False)}.map(titleFrom)));"
    return json.loads(subprocess.run([node, '-e', script], capture_output=True, text=True, check=True, timeout=30).stdout)


def test_a_brief_written_as_a_form_is_named_by_the_value_not_the_label():
    assert titles(BRIEF, 'Name: Iron Harbor\nGenre: a brawler\nStages: 3') == ['אור אחרון', 'Iron Harbor']


def test_a_message_that_is_not_a_form_is_named_as_before():
    assert titles('לוח תורים למספרה: לקוחות קובעים תור', 'build me a shop, with a cart', 'אני רוצה משחק מרוצים.\nעם שלושה מסלולים') == ['לוח תורים למספרה', 'a shop', 'משחק מרוצים']
