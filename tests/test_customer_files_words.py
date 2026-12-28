"""A typed message about the customer's files: the one reading (own_pictures.read) and the decision (change.decide),
for forty sentences in four states of the files, with the model's word scripted right, wrong and missing.

No list of words may decide anything: the expectations below follow from the scripted answer and code's checks of it."""
from __future__ import annotations

import json

import pytest

from omni_prod import own_pictures as OP
from omni_prod.customer_files import change as CF

VIDEO = {'id': 'cf_' + 'a' * 32, 'name': 'clip.mp4', 'kind': 'video', 'state': 'ready', 'sha256': 'x',
         'use': {'show': True}, 'place': ''}
UNUSED = {**VIDEO, 'use': {}}


def _site(metas):
    return {'public/index.html': f'<html><body><section data-148ai-files="{CF.signature(metas)}"></section></body></html>',
            'assets/148ai-cfvideo-1.mp4': 'x'}


EMPTY = {'public/index.html': '<html><body></body></html>'}
# chosen and not on the site | not chosen any more, on the site | on the site as chosen | uploaded, not approved
STATES = {'chosen': ([VIDEO], EMPTY), 'taken_off': ([UNUSED], _site([VIDEO])), 'on_site': ([VIDEO], _site([VIDEO])),
          'unapproved': ([UNUSED], EMPTY)}
# F code places or removes it free; P with a paid change; N the normal change, files kept; A approve first;
# X nothing to change; Q the one question
EXPECT = {'add': 'FAXA', 'remove': 'XFFX', 'add+': 'PANA', 'remove+': 'NPPN', 'none': 'NNNN', 'ask': 'QQQQ'}

# (sentence, what a right model answers, the words about the file, the other orders in it)
SENTENCES = [
    ('אל תוסיף את הסרטון לאתר', 'ask', '', []),
    ('אל תכניס את הסרטון', 'ask', '', []),
    ('תוסיף את הסרטון לאתר', 'add', 'תוסיף את הסרטון לאתר', []),
    ('תוריד את הסרטון', 'remove', 'תוריד את הסרטון', []),
    ('תוריד את הסרטון ותשנה את המחיר ל-50', 'remove+', 'תוריד את הסרטון', ['ותשנה את המחיר ל-50']),
    ('remove the video and change the price', 'remove+', 'remove the video', ['and change the price']),
    ("don't add the video", 'ask', '', []),
    ('do not add the video', 'ask', '', []),
    ('Do not put the PDF on the site yet', 'ask', '', []),
    ('Is the video on the site?', 'ask', '', []),
    ('האם הסרטון באתר?', 'ask', '', []),
    ('למה הסרטון לא באתר?', 'ask', '', []),
    ('איפה הסרטון שהעליתי?', 'ask', '', []),
    ('תוסיף את הקובץ ותמחק את הטלפון', 'add+', 'תוסיף את הקובץ', ['ותמחק את הטלפון']),
    ('תוסיף את הסרטון ותשנה צבע', 'add+', 'תוסיף את הסרטון', ['ותשנה צבע']),
    ('Add the video and delete the menu', 'add+', 'Add the video', ['and delete the menu']),
    ('add the video, red', 'add+', 'add the video', ['red']),
    ('תשים את הסרטון למעלה', 'add', 'תשים את הסרטון למעלה', []),
    ('תשים סרטון של כלב רץ', 'none', '', ['תשים סרטון של כלב רץ']),
    ('תוסיף סרטון רקע', 'none', '', ['תוסיף סרטון רקע']),
    ('תוסיף סרטון חדש', 'ask', '', []),
    ('add a video background', 'none', '', ['add a video background']),
    ('show the menu at the top', 'none', '', ['show the menu at the top']),
    ('Add a file download section for customers', 'none', '', ['Add a file download section for customers']),
    ('לשנות את הכותרת ל"סרטון ההדרכה שלנו"', 'none', '', ['לשנות את הכותרת ל"סרטון ההדרכה שלנו"']),
    ('תחליף את התמונה ליד הסרטון', 'none', '', ['תחליף את התמונה ליד הסרטון']),
    ('تضيف الفيديو إلى الموقع', 'add', 'تضيف الفيديو إلى الموقع', []),
    ('لا تضع الفيديو في الموقع', 'ask', '', []),
    ('احذف الفيديو', 'remove', 'احذف الفيديو', []),
    ('احذف الفيديو وغير السعر', 'remove+', 'احذف الفيديو', ['وغير السعر']),
    ('أين الفيديو؟', 'ask', '', []),
    ('תוסיף את התפריט', 'none', '', ['תוסיף את התפריט']),
    ('תעדכן את התפריט', 'none', '', ['תעדכן את התפריט']),
    ('תוסיף 50 תמונות לסרטון', 'ask', '', []),
    ('בטל את הסרטון', 'remove', 'בטל את הסרטון', []),
    ('תסתיר את הסרטון', 'remove', 'תסתיר את הסרטון', []),
    ('בלי סרטון בבקשה', 'ask', '', []),
    ('hide the video', 'remove', 'hide the video', []),
    ('move the video to the top', 'ask', '', []),
    ('the profile page needs work', 'none', '', ['the profile page needs work']),
    ('update the text about our video editing service', 'none', '', ['update the text about our video editing service']),
]
ACTION = {'add': 'place', 'add+': 'place', 'remove': 'remove', 'remove+': 'remove', 'none': 'none', 'ask': 'unsure'}


def answer(action, quote, orders=()):
    def choose(system, user, max_tokens):
        assert [f['n'] for f in json.loads(user)['FILES']] == [1] and '"files"' in system
        return {'pictures': [], 'outside': [{'quote': q, 'kind': 'order'} for q in orders],
                'files': [{'file': 1, 'action': action, 'quote': quote}]}
    return choose


def decide(sentence, state, choose):
    metas, repo = STATES[state]
    listed = CF.entries(metas, repo)
    reading = OP.read(sentence, 0, [], choose, files=listed)
    what, more = CF.decide(reading, listed, metas, repo, CF.is_whole(reading))
    if what == 'files':
        return 'F' if CF.is_whole(reading) else 'P'
    return 'N' if what == 'pass' else {'approve_first': 'A', 'nothing_to_change': 'X', 'which': 'Q'}[more]


def test_there_are_forty_sentences():
    assert len(SENTENCES) >= 40 and len({s for s, *_ in SENTENCES}) == len(SENTENCES)


@pytest.mark.parametrize('state', list(STATES))
@pytest.mark.parametrize('sentence, kind, quote, orders', SENTENCES, ids=[f's{i}' for i in range(len(SENTENCES))])
def test_a_right_answer(sentence, kind, quote, orders, state):
    got = decide(sentence, state, answer(ACTION[kind], quote, orders))
    assert got == EXPECT[kind][list(STATES).index(state)]


@pytest.mark.parametrize('state', list(STATES))
@pytest.mark.parametrize('sentence', [s for s, *_ in SENTENCES], ids=[f's{i}' for i in range(len(SENTENCES))])
def test_no_answer_or_a_broken_one_is_the_question(sentence, state):
    broken = (None, lambda *a: None, lambda *a: {'pictures': [], 'outside': []},
              lambda *a: {'pictures': [], 'outside': [], 'files': []},
              answer('delete everything', sentence), answer('place', 'words the customer never wrote'),
              answer('remove', 'words the customer never wrote'))
    assert [decide(sentence, state, choose) for choose in broken] == ['Q'] * len(broken)


FORBIDS = ('אל ', 'לא ', 'בלי ', "don't", 'do not', 'Do not', 'لا ', '?', '؟')


@pytest.mark.parametrize('state', list(STATES))
@pytest.mark.parametrize('sentence', [s for s, *_ in SENTENCES if any(w in s for w in FORBIDS)])
def test_a_wrong_answer_to_a_refusal_or_a_question_changes_nothing(sentence, state):
    """The model says "do it" about "do not": code's check of the quoted sentence turns it into the question."""
    assert [decide(sentence, state, answer(a, sentence)) for a in ('place', 'remove')] == ['Q', 'Q']


# (sentence, the model's word, the quoted words, the other orders, the state, what must happen)
RULES = [('תוריד את הסרטון', 'unsure', '', [], 'on_site', 'Q'),                  # not sure: asked
         ('תוסיף את הסרטון', 'place', 'תוסיף את הסרטון', [], 'unapproved', 'A'),  # not approved: never placed
         ('תוסיף את הסרטון', 'place', 'תוסיף את הסרטון', [], 'on_site', 'X'),     # already so: nothing to change
         ('אל תוסיף את הסרטון', 'place', 'תוסיף את הסרטון', [], 'chosen', 'Q'),   # the sentence forbids
         ('האם להוסיף את הסרטון?', 'place', 'להוסיף את הסרטון', [], 'chosen', 'Q'),
         ('תוסיף את הסרטון ותשנה צבע', 'place', 'תוסיף את הסרטון', ['ותשנה צבע'], 'chosen', 'P'),
         ('תוסיף את הסרטון ותשנה צבע', 'place', 'תוסיף את הסרטון', [], 'chosen', 'P')]    # a forgotten rest is not free


def test_each_rule_of_the_decision():
    got = [decide(sentence, state, answer(action, quote, orders)) for sentence, action, quote, orders, state, _ in RULES]
    assert got == [want for *_, want in RULES]
    skipped = lambda *a: {'pictures': [], 'outside': [], 'files': [{'file': 2, 'action': 'none', 'quote': ''}]}
    assert decide('תוסיף את הסרטון', 'chosen', skipped) == 'Q'                    # a reading that skips a file


def test_a_quote_that_does_not_cover_the_message_is_never_free():
    for sentence, kind, quote, orders in SENTENCES:
        if not orders or not quote:
            continue
        for state in STATES:                                  # the model forgets the rest of the message
            assert decide(sentence, state, answer(ACTION[kind], quote)) not in ('F', 'X'), sentence


def test_a_long_message_is_read_whole_or_asked_never_cut():
    long = 'תוסיף את הסרטון ' + 'ותוסיף שעות פתיחה ' * 500
    assert 4000 < len(long) <= 12000
    seen = []
    OP.read(long, 0, [], lambda s, user, m: seen.append(json.loads(user)['MESSAGE']), files=CF.entries([VIDEO], EMPTY))
    assert seen == [long.strip()] and CF.words_of(CF.followup_of(long, 'prj_1', False)) == long.strip()
