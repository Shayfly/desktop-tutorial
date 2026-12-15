"""Conversation rehearsal (conversation agent, phase 4; the owner, 2026-11-17): real conversations with the live
model, on the worker host, through the real supervisor -- with no database, no project and no credit.

The agent is real (by default the production intake path, below); the customer is scripted: for every turn it answers the
question the agent asked (recorded as `asked`) with what a real customer would type, or, when nothing was asked,
with its next line. Bounded: MAX_TURNS per scenario and the gateway budget (OMNI_EXTERNAL_BUDGET_USD).

Acceptance per scenario, all measured, never judged by eye:
  no_cards      not one question card in the whole conversation
  approval      the conversation reaches the spec approval (an `approve_spec` action)
  facts         every fact the customer gave (phone, address) is in the brief the builder gets, as written
  model         the replies were written by a model (the interpreter name), not by the rules alone
  asked_again   no reply asks for a fact the customer already gave in the conversation (GIVEN: name, phone, address,
                hours) -- runs 45702506669 / 45702519795 passed while the agent asked a name the first message gave
  one_message   no message both asks a question and shows the summary ("שלב 1 מתוך 2")
Cost (the interpreter's metered USD) and the number of turns are reported.

The path (the owner's human test, 2026-11-17): by default the agent runs on the PRODUCTION path -- the gateway the intake
worker builds for a reservation (reservation_worker.build_gateway), from the quote of the newest settled production
reservation, read from the database (CLAUDE.md section 4: global data from a global source). Its provider, allowed
models, price ceiling and per-call amount are production's own. The first version ran on the routed gateway, which
production intake does not use (production runs through Venice): it passed on Sonnet while every real conversation ran
on Haiku. Every call's real model is recorded (`provider_models`). REHEARSAL_PATH=routed keeps the old path.
"""
from __future__ import annotations

import json
import os
import re
import sys
from decimal import Decimal

MAX_TURNS = 14
TYPED = {'content_only': 'כן, רק להציג מידע ומחירים, לא שומרים כלום מהמבקרים',
         'audience': 'לקוחות שלי ואנשים מהאזור', 'personal_data': 'רק הטלפון שלי מופיע באתר',
         'login': 'בלי התחברות', 'storage_intent': 'רק פרטי העסק', 'access_scope': 'לא לשמור פרטים',
         'unavailable': 'לבנות בלי זה'}


def typed_reply(meta: dict, fallback: str) -> str:
    """What the rehearsal customer types next. A sensitive value (what is kept, who signs in, who sees what) is only PROPOSED by
    free words and said back as one question, so an answer to that question is "כן"; a list is answered by the number of the
    line, as a customer does (2026-11-30, third review of #615)."""
    if meta.get('confirm'):
        return 'כן'
    shown = list(meta.get('asked') or [])
    typed = [x for x in shown if x in TYPED]
    if len(shown) > 1 and typed:
        return f'{shown.index(typed[0]) + 1} {TYPED[typed[0]]}'
    return TYPED[typed[0]] if typed else fallback


SCENARIOS = {
    'doors': {'lines': ['''שם העסק: 148 דלתות בהנהלת: נסים אוחנה טלפון: 050-345-6723 אזור שירות: אשקלון, אשדוד, קרית גת, שדרות והסביבה
מה זה: התקנת דלתות ממד פולימריות ודלתות פנים. עבודה עצמאית, בלי קבלן ביניים, אספקה והתקנה באותו יום.
המבצע: דלת ממד פולימרית, 1,390 ₪ כולל הובלה והרכבה, אחריות שנה על ההתקנה.
טון: ישיר, מקצועי, בגובה העיניים.

מבנה הדף:
הירו — "דלת ממד פולימרית. 1,390 ₪ כולל הובלה והרכבה." שני כפתורים: וואטסאפ ראשי, חיוג משני.
מה כלול במחיר — הובלה, הרכבה, פירוק הדלת הישנה, אחריות שנה על ההתקנה.
שאלות נפוצות — חמש, עם תשובות אמיתיות.
צור קשר — טלפון לחיץ, כפתור וואטסאפ גדול. בלי טופס.

החלטות מפורשות: דף סטטי. בלי סל, בלי תשלום, בלי טופס הרשמה. בלי קרוסלה.'''],
              'facts': ['050-345-6723']},
    'butcher': {'lines': ['אתר לאטליז "בשר השכונה" ברחוב הרצל 12, חיפה. טלפון 04-8123456. שעות: ראשון עד חמישי 8:00 עד '
                          '19:00, שישי 7:00 עד 14:00.'],
                'facts': ['04-8123456', 'הרצל 12']},
    'bare': {'lines': ['אתר', 'למספרה שלי, "תספורת טובה" בחולון, טלפון 03-5550000', 'מחירון ותיאום תור בוואטסאפ',
                       'נקי ומודרני'],
             'facts': ['03-5550000']},
}
# What each scenario's customer gives, by kind, as written: once the customer's messages contain the value, the agent
# never asks for that kind again (asked_again). Written by the scenario's author, not read by the product's own
# recogniser, so a recogniser that misses a name cannot also hide the question it causes.
GIVEN = {
    'doors': {'name': '148 דלתות', 'phone': '050-345-6723'},
    'butcher': {'name': 'בשר השכונה', 'phone': '04-8123456', 'address': 'הרצל 12', 'hours': '8:00 עד 19:00'},
    'bare': {'name': 'תספורת טובה', 'phone': '03-5550000'},
}


class MemoryBriefs:
    """In-process brief repository (the same contract as brief_repository.PostgresBriefRepository): no database."""
    class Row:
        def __init__(self, revision, brief):
            from . import discovery as d
            self.revision, self.brief = revision, brief
            self.complete, self.fingerprint = d.complete(brief), brief.fingerprint()

    def __init__(self):
        self.rows: dict[str, list] = {}

    def latest(self, project_id):
        return (self.rows.get(project_id) or [None])[-1]

    def save(self, *, project_id, account_id, brief, expected_revision, request_key=None):
        from . import discovery as d
        from .brief_repository import StaleBrief
        current = self.latest(project_id)
        if (current.revision if current else 0) != expected_revision:
            raise StaleBrief('stale')
        row = self.Row(expected_revision + 1, d.Brief.from_dict(json.loads(json.dumps(brief.to_dict()))))
        self.rows.setdefault(project_id, []).append(row)
        return row


class _Supervisor:
    """The real ConversationSupervisor with the live model interpreter injected (no reservation, no database)."""

    def __new__(cls, interpreter):
        from .conversation.store import MemoryConversationStore
        from .conversation.supervisor import ConversationSupervisor

        class Live(ConversationSupervisor):
            def _interpreter(self, project_id, account_id=None, request_key=None, task='conversation'):
                gateway = getattr(interpreter, 'gateway', None)
                if gateway is not None:
                    gateway.task = task                      # conversation or conversation_complex, as the lane says
                return interpreter
        return Live(briefs=MemoryBriefs(), store=MemoryConversationStore(), credits=10,
                    context=lambda p: {})


PATH_ENV = 'REHEARSAL_PATH'
PATHS = ('production', 'routed', 'agent')


def production_quote(pool) -> dict:
    """The newest settled production intake reservation's quote, with its id and per-call amount. Loud when none."""
    with pool.connection() as conn:
        # the plain profile only: after the agent's release the newest quote may be an agent (Sonnet) one, and the
        # production path must not measure that by chance (D10 review); the agent path adds its profile itself
        row = conn.execute("SELECT id, quoted_usd, quote FROM intake_reservations WHERE state = 'SETTLED' "
                           "AND quote IS NOT NULL AND COALESCE(quote->>'mode', 'plain') = 'plain' "
                           "ORDER BY settled_at DESC NULLS LAST, updated_at DESC LIMIT 1").fetchone()
    if row is None:
        raise SystemExit('no settled production intake reservation: the production path cannot be rehearsed')
    rid, quoted, quote = row[0], row[1], row[2]
    quote = quote if isinstance(quote, dict) else json.loads(quote)
    return {'reservation_id': rid, 'quoted_usd': Decimal(str(quoted)), 'quote': quote}


def project_cap(quote: dict) -> Decimal:
    """The per-conversation cap production reserved this quote under (its caps snapshot, the database): the worker has
    no OMNI_INTAKE_MODEL_BUDGET_USD of its own, and a cap is never guessed."""
    caps = quote.get('caps') or {}
    found = [v.get('cap') for k, v in caps.items() if str(k).startswith('project:') and isinstance(v, dict)]
    if len(found) != 1 or found[0] in (None, ''):
        raise SystemExit(f'the production quote carries no single project cap snapshot ({sorted(caps)}): the agent '
                         'path cannot hold the conversation to it')
    cap = Decimal(str(found[0]))
    if not cap.is_finite() or cap <= 0:
        raise SystemExit(f'the production project cap snapshot is not a positive amount ({found[0]!r})')
    return cap


CANDIDATE_ENV = 'REHEARSAL_CANDIDATE'     # agent path only: one model of conversation_agent.CANDIDATES (owner 2026-11-19)


def agent_quote(prod: dict, candidate: str | None = None) -> dict:
    """The conversation agent's quote (owner 2026-11-18): production's newest quote (its token bounds, the database) with
    the agent's Venice profile from the code the API quotes with (conversation_agent.venice_profile) -- one source for
    both, never a list typed into the workflow."""
    from .intake import conversation_agent as agent
    q = dict(prod['quote'])
    if q.get('provider') != 'venice':
        raise SystemExit(f"the newest production quote is not a Venice quote ({q.get('provider')!r}): the agent "
                         'profile cannot be rehearsed on it')
    p = agent.candidate_profile(candidate) if candidate else agent.venice_profile()
    q.update({'mode': 'agent', 'venice_select': p['select'], 'venice_allowed_models': list(p['models']),
              'allowed_models': ['venice:' + m for m in p['models']],
              'venice_ceiling_usd_per_m': [str(x) for x in p['ceiling']]})
    return q


def _redacted(text: str) -> str:
    """A provider error, safe to print: API keys and bearer tokens are masked."""
    import re
    text = re.sub(r'(AIza|sk-ant-|sk-|vn-)[0-9A-Za-z_-]{12,}', r'\1[redacted]', str(text))
    return re.sub(r'(?i)(bearer\s+)[^\s\'"]+', r'\1[redacted]', text)


class ProductionPathGateway:
    """Every call builds the gateway the intake worker builds for a reservation, from production's own quote. The
    per-call amount is the quote's bound recomputed for THIS call's input (the same formula as budget.quote), so a
    longer conversation is not refused by an amount priced for a shorter one. Records the model every call ran on."""

    accepts_call_id = True

    def __init__(self, quote: dict, *, cap_usd: Decimal | None = None, max_turns: int | None = None):
        self.quote = quote
        self.recorder = None
        self.models_used: list[str] = []
        # the agent path holds each conversation to the production limits, checked as reserve() checks them: before
        # the call, at its worst case (an unknown cost counts at its worst case, never $0)
        self.cap_usd, self.max_turns = cap_usd, max_turns
        self.spent, self.turns = Decimal('0'), 0
        # run 44445874611 (2026-11-19): 9 of 10 agent calls failed and the rehearsal could not say why -- the
        # interpreter keeps only the exception's type. Each failed call's reason is kept here and printed.
        self.call_errors: list[str] = []

    def reset(self) -> None:
        self.spent, self.turns, self.models_used, self.call_errors = Decimal('0'), 0, [], []

    def amount(self, system: str, user: str, max_tokens: int) -> Decimal:
        from decimal import ROUND_CEILING
        q = self.quote
        if q.get('provider') == 'venice':
            cin, cout = (Decimal(str(x)) for x in q['venice_ceiling_usd_per_m'])
            tokens_in = len(f'{system}{user}'.encode('utf-8')) + 64
            return ((Decimal(tokens_in) * cin + Decimal(max_tokens) * cout) / Decimal(1_000_000)).quantize(
                Decimal('0.00000001'), rounding=ROUND_CEILING)
        from .intake import budget as B
        return B.quote(system=system, user=user, max_tokens=max_tokens, task='conversation',
                       models=tuple(q.get('allowed_models') or ()) or None).amount_usd

    def complete_json(self, *, system: str, user: str, max_tokens: int, call_id: str,
                      task: str = 'conversation') -> dict:
        from types import SimpleNamespace
        from .intake.reservation_worker import build_gateway
        q = self.quote
        # building never contacts a provider: if it fails, THIS call has an empty ledger (not contacted), never the
        # previous call's
        self.recorder = SimpleNamespace(records=[])
        amount = self.amount(system, user, max_tokens)
        from .intake import budget as B
        if self.max_turns is not None and self.turns >= self.max_turns:
            raise B.TurnCapReached('project:rehearsal', self.max_turns, self.turns, 0)
        if self.cap_usd is not None and self.spent + amount > self.cap_usd:
            raise B.BudgetExceeded('project:rehearsal', self.cap_usd, self.spent, amount)
        gateway = build_gateway(amount, tuple(q.get('allowed_models') or ()), q)
        self.recorder = getattr(gateway, 'recorder', None)
        try:
            return gateway.complete_json(system=system, user=user, max_tokens=max_tokens, task=task, call_id=call_id)
        except Exception as exc:
            self.call_errors.append(_redacted(f'call {self.turns + 1}: {type(exc).__name__}: {exc}')[:400])
            raise
        finally:
            records = [r for r in (getattr(self.recorder, 'records', None) or []) if getattr(r, 'call_id', None) == call_id]
            for r in records:
                if getattr(r, 'model', None):
                    self.models_used.append(str(r.model))
            if records:
                self.turns += 1
                costs = [getattr(r, 'provider_reported_cost_usd', None) for r in records]
                self.spent += sum(costs) if all(c is not None for c in costs) else amount


class RoutedPathGateway:
    """The routed gateway under task `conversation`. From the gateway's own route events of each call (by its call id)
    it records which route answered and which refused, and why: run 44263232985 (2026-11-18) passed on this path with
    provider_models=None, so it could not say whether Sonnet answered or a fallback did.

    The routed gateway's ledger keeps every attempt of the run; each turn is priced by its own call id
    (reservation_worker.meter), never by the whole ledger -- which is what made every routed rehearsal cost to
    2026-11-18 invalid."""

    accepts_call_id = True

    def __init__(self, routed):
        from .attempt_ledger import TaskTaggedGateway
        if not isinstance(getattr(routed, 'events', None), list) or \
                not isinstance(getattr(getattr(routed, 'recorder', None), 'records', None), list) or \
                not getattr(routed, 'accepts_call_id', False):
            raise SystemExit('the routed gateway keeps no route events, no attempt ledger or no call ids: the '
                             'rehearsal could not say which model answered or what a turn cost')
        self.routed = routed
        self.tagged = TaskTaggedGateway(routed, 'conversation')
        self.recorder = routed.recorder
        self.models_used: list[str] = []
        self.route_failures: list[str] = []

    @property
    def task(self) -> str:
        return self.tagged.task

    @task.setter
    def task(self, value: str) -> None:
        # the lane's task (conversation / conversation_complex) reaches the routed gateway: _Supervisor sets it per turn
        self.tagged.task = value

    def complete_json(self, *, call_id: str, **kwargs):
        if not call_id:
            raise ValueError('a rehearsal call without a call id cannot be priced or attributed')
        try:
            return self.tagged.complete_json(call_id=call_id, **kwargs)
        finally:
            for e in self.routed.events:
                if getattr(e, 'call_id', '') != call_id:
                    continue
                if e.ok:
                    self.models_used.append(f'{e.provider}:{e.model}' if e.model else e.provider)
                else:
                    self.route_failures.append(f'{e.provider}: {e.error}'[:240])


def run_scenario(name: str, interpreter) -> dict:
    from . import discovery as d
    spec = SCENARIOS[name]
    sup = _Supervisor(interpreter)
    lines, turns, cards, cost, models, reached = list(spec['lines']), [], 0, Decimal('0'), set(), False
    unknown = 0
    spoken = []                          # every message in full: the checks read what was said, not a printed excerpt
    message = lines.pop(0)
    for _ in range(MAX_TURNS):
        t = sup.turn(project_id=name, account_id='rehearsal', message=message, lang='he')
        meta = (sup.store.messages_for(name)[-1].get('interpretation') or {})
        cards += len(t.questions)
        if t.cost_usd is None:           # UNKNOWN / PENDING: never counted as $0
            unknown += 1
        else:
            cost += t.cost_usd
        models.add(str(meta.get('interpreter') or (t.interpretation or {}).get('interpreter') or 'deterministic'))
        turns.append({'customer': message[:160], 'agent': t.reply[:600], 'asked': meta.get('asked') or [],
                      'cost_usd': None if t.cost_usd is None else str(t.cost_usd), 'cost_state': t.cost_state})
        spoken.append({'customer': message, 'agent': t.reply})
        if any(a['type'] == 'approve_spec' for a in t.actions):
            reached = True
            break
        if meta.get('confirm') or [x for x in meta.get('asked') or [] if x in TYPED]:
            message = typed_reply(meta, '')
        else:
            message = lines.pop(0) if lines else 'תחליטו אתם על השאר'
    row = sup.briefs.latest(name)
    built_from = (row.brief.prompt + '\n' + d.requirements_text(row.brief)) if row else ''
    missing = [f for f in spec['facts'] if f not in built_from]
    used = getattr(getattr(interpreter, 'gateway', None), 'models_used', None)
    result = {'scenario': name, 'turns': len(turns), 'cards': cards, 'approval': reached, 'facts_missing': missing,
              'models': sorted(models), 'cost_usd': None if unknown else str(cost), 'cost_unknown_turns': unknown,
              'transcript': turns, 'provider_models': sorted(set(used)) if used is not None else None,
              'route_failures': list(getattr(getattr(interpreter, 'gateway', None), 'route_failures', None) or [])[:20]}
    result['asked_again'] = asked_again(spoken, GIVEN.get(name) or {})
    result['question_with_summary'] = question_with_summary(spoken)
    result['passed'] = accepted(cards=cards, reached=reached, missing=missing, models=models,
                                asked_again=result['asked_again'], with_summary=result['question_with_summary'])
    # V2 WIP-0: the meter, read from what the conversation stored (not from the loop above); reported, not yet accepted on
    result.update(measure(sup.store.messages_for(name, limit=500), sup.briefs.rows.get(name) or [], EXCLUDED.get(name) or {}))
    return result


def accepted(*, cards: int, reached: bool, missing, models, asked_again=(), with_summary=()) -> bool:
    """No card, the approval reached, no fact missing, at least one reply written by a model, no fact the customer gave
    asked again, and no message that both asks a question and shows the summary."""
    if asked_again or with_summary:
        return False
    return cards == 0 and reached and not missing and any(str(m).startswith('model') for m in models)


# ---- the conversation's own checks (2026-11-25). Runs 45702506669 (Flash-Lite) and 45702519795 (Haiku) reported
# passed=True while the agent asked "איך קוראים לעסק?" twice after "שם העסק: 148 דלתות", asked "מה שם האטליז" after
# 'לאטליז "בשר השכונה"', and showed the summary in the same message as a question. These read the agent's words
# themselves, independently of the product's own recogniser (conversation_agent.asks_for_name), so the check catches
# what the product misses.
# a question mark, a request ("ספרו לי", "כתבו"), or a question word that opens a clause ("לפני שנמשיך, מה שם ...");
# "זה מה שהבנתי" and "(מתוך מה שכתבתם)" say, they do not ask
_ASKING = re.compile(r'[?؟]|(?:^|[\s,:;(])(?:האם|ספרו|כתבו|תכתבו|תגידו|שתפו|נשאר\s+רק\s+לדעת|tell\s+me|write)(?=[\s,:]|$)|'
                     r'(?:^|[,:;(—–-]\s*)(?:מה|מהו|מהי|מהם|איך|איזה|אילו|באילו|מתי|איפה|היכן|what|how|which|when|where)'
                     r'(?=[\s,:]|$)', re.I)
_NOT_THIS_FACT = re.compile(r'פרטים\s+אישיים|personal\s+details', re.I)    # "האם יישמרו פרטים אישיים (שם, טלפון, מייל)?"
# Each asks FOR the fact ("מה מספר הטלפון", "מהי הכתובת המלאה"); a question about showing it ("האם להציג את הטלפון
# בראש העמוד?", "האם להציג את שם העסק בגדול?") is about the page, not a fact asked again.
ASKS_FOR = {
    'name': re.compile(r'(?:מה|מהו)\s+(?:ה)?שם|(?:מה|מהו)\s+שמ(?:ו|ה|כם)|איך\s+(?:קוראים|נקרא|נקראת|נקראים)|לקרוא\s+ל|'
                       r'כתבו\s+את\s+השם|what\s+is\s+(?:the|your)\s+(?:business\s+)?name|what\s+is\s+.{0,30}called|'
                       r'name\s+should\s+appear', re.I),
    'phone': re.compile(r'מספר\s+(?:ה)?(?:טלפון|נייד)|(?:מה|מהו)\s+(?:ה)?טלפון|(?:באיזה|לאיזה)\s+(?:מספר|טלפון)|'
                        r'להתקשר\s+(?:אליכם|אליך)|phone\s+number|number\s+to\s+call|what\s+number', re.I),
    'address': re.compile(r'(?:מה|מהי)\s+(?:ה)?כתובת|כתובת\s+(?:המלאה|מלאה|העסק|של\s+העסק)|'
                          r'איפה\s+(?:אתם|העסק|נמצא|נמצאים|המקום)|היכן\s+(?:אתם|העסק|נמצא)|'
                          r"what(?:'s|\s+is)\s+(?:the|your)\s+(?:full\s+)?address|where\s+(?:are\s+you|is\s+the)", re.I),
    'hours': re.compile(r'(?:מה|מהן|מהם)\s+(?:ה)?שעות|(?:באילו|אילו|איזה)\s+(?:ימים|שעות)|'
                        r'מתי\s+(?:אתם\s+)?(?:פתוח|פתוחים|עובדים|פותחים)|what\s+(?:are\s+)?(?:your\s+)?(?:opening\s+)?hours|'
                        r'when\s+are\s+you\s+open', re.I),
}
_NOT_THE_PHONE = re.compile(r'וואטסאפ|ווטסאפ|whats\s*app', re.I)        # a WhatsApp number is its own question
SUMMARY_MARKS = ('שלב 1 מתוך 2', 'Step 1 of 2')
_SENT = re.compile(r'[^.!?؟\n]*(?:[.!?؟]+|$)')


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENT.findall(text or '') if s.strip()]


def _plain(text: str) -> str:
    return ' '.join(str(text or '').split())


def asks_for(fact: str, sentence: str) -> bool:
    """Does this sentence ask the customer for this kind of fact?"""
    s = sentence or ''
    if not _ASKING.search(s) or _NOT_THIS_FACT.search(s) or not ASKS_FOR[fact].search(s):
        return False
    return not (fact == 'phone' and _NOT_THE_PHONE.search(s))


def asked_again(transcript, given: dict) -> list[dict]:
    """Each agent message that asks for a fact the customer had already given (the value is in their messages so
    far, this turn's included): [{turn, fact, sentence}]. A sentence that quotes the value confirms it; it does not ask.
    The summary's own lines are not read: they list the facts, they do not ask for them."""
    out, said = [], ''
    for i, t in enumerate(transcript, 1):
        said += '\n' + _plain(t.get('customer'))
        reply = _before_summary(str(t.get('agent') or ''))
        for fact, value in given.items():
            value = _plain(value)
            if value not in said:
                continue
            hit = next((s for s in _sentences(reply) if value not in _plain(s) and asks_for(fact, s)), None)
            if hit:
                out.append({'turn': i, 'fact': fact, 'sentence': hit[:200]})
    return out


def question_with_summary(transcript) -> list[dict]:
    """Each agent message that shows the summary and, before it, asks something: [{turn, sentence}]. The summary's own
    lines (a needed fact it asks with the approval box) come after its mark and are part of the one approval."""
    out = []
    for i, t in enumerate(transcript, 1):
        reply = str(t.get('agent') or '')
        before = _before_summary(reply)
        if before == reply:
            continue
        hit = next((s for s in _sentences(before) if re.search(r'[?؟]', s)
                    or any(asks_for(f, s) for f in ASKS_FOR)), None)
        if hit:
            out.append({'turn': i, 'sentence': hit[:200]})
    return out


def _before_summary(reply: str) -> str:
    """The message up to the summary's mark; the whole message when it shows no summary."""
    at = min((reply.find(m) for m in SUMMARY_MARKS if m in reply), default=-1)
    return reply if at < 0 else reply[:at]


# ---- V2 WIP-0: the meter (PLAN_V2 section 4; the owner, 2026-12-14). Deterministic measures of one conversation, read
# from what it stored -- the messages (the content the customer read, the stored interpretation, created_at) and every
# brief revision -- not from the loop's variables, so the same function can read production rows (intake_messages,
# project_briefs) once a row carries its clock; a row without one is an error, never a turn left out.
# Which of them lean on the product's own reading, and which do not:
#   questions_asked   question sentences (a "?" outside quotation marks) the customer read before the summary, all turns.
#                     A quoted "?" is a hint, not a question: 'או שאלו "מה חסר?"' (supervisor _TXT nothing / rephrase)
#   re_asked_settled  [{turn, key}]: a question asked about a field the PRODUCT had already settled when the turn began
#                     (brief.fields source message/answer/delegated, skipped, or declined). It reads the product's own
#                     brief: a field the product failed to read is not "settled", so 0 does NOT mean no question was
#                     asked twice -- see asked_after_answer and ask_shows
#   asked_after_answer [{turn, key}]: a question asked again (in `asked` or as the detector's question; a "did you mean
#                     X?" confirmation is not counted) after the customer answered it by its number ("1 כן ...", the
#                     format the product itself asks for), read from the customer's words and the previous reply's
#                     `asked` list, independent of what the product understood
#   repeated_block    the showings of a blocker beyond the plan's limit (intake/lead.SHOW_LIMIT, 2); block_shows has
#                     the showings per blocker, and ask_shows the showings per question (detail, not a measure)
#   excluded_in_spec  [key]: what the customer excluded (the scenario author's list, EXCLUDED, written from the brief,
#                     never by the product's recogniser) that the requirements contract of the last brief still carries
#   ms_per_turn       per turn, the customer message's created_at to the reply's (the production formula, PLAN_V2 §4);
#                     seconds as a number or a datetime (timestamptz); a missing clock raises MeasureError
# A turn is one customer message and its reply; the reply to the approval button (intent approve_spec) is not a turn.
# What the customer excluded, by the contract's keys (login, or an integration kind of contract._INTEGRATION_WORDS), with
# the customer's own words.
EXCLUDED = {
    'doors': {'payments': 'בלי תשלום'},
}
_QUESTION = re.compile(r'[?؟]')
# A quotation: its opening mark not right after a letter and its closing mark not right before one, so the acronym mark
# of ש"ח or צה״ל (a letter on both sides) neither opens nor closes a quotation.
_QUOTED = re.compile(r'(?<!\w)(?:"[^"\n]*"|“[^”\n]*”|„[^“”\n]*[“”]|״[^״\n]*״)(?!\w)')
_NUMBERED = re.compile(r'^\s*(\d{1,2})\s*[.):\-]?\s+\S', re.M)


class MeasureError(ValueError):
    """The rows cannot be measured as given (a missing or unreadable clock): never a silently shorter list."""


def questions_in(reply: str) -> int:
    """The question sentences of a reply before its summary: a question mark outside quotation marks. The quotes are
    removed from the whole reply first, so 'שאלו "מה חסר?".' (a quoted question, asking none) is one plain sentence."""
    return sum(1 for s in _sentences(_QUOTED.sub(' ', _before_summary(reply or ''))) if _QUESTION.search(s))


def _seconds(value, where: str) -> float:
    import datetime as _dt
    if isinstance(value, _dt.datetime):
        if value.tzinfo is None:
            raise MeasureError(f'{where}: created_at {value!r} has no time zone (intake_messages.created_at is timestamptz)')
        return value.timestamp()
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise MeasureError(f'{where}: created_at is {value!r}, not seconds or a datetime')
    return float(value)


def _settled(brief) -> set:
    """The fields and question ids decided in this brief, and the items the customer declined."""
    from . import discovery as d
    out = {k for k, f in brief.fields.items() if f.get('source') in ('message', 'answer', 'delegated')}
    out |= {d.BY_ID[q].field for q in brief.skipped if q in d.BY_ID} | set(brief.skipped)
    return out | set(d.declined_keys(brief))


def _in_spec(brief, account_id=None) -> set:
    """The excludable keys the requirements contract of this brief carries: login when it signs anyone in, and each
    integration kind it lists. `account_id`: the account whose turns made the brief; the contract is read in that
    account's V2 scope (intake/lead.enter), as the supervisor reads it. None: main's reading."""
    from .intake import contract as C, lead
    token = lead.enter(account_id) if account_id is not None else None
    try:
        c = C.from_brief(brief)
    finally:
        if token is not None:
            lead.leave(token)
    keys = {i['kind'] for i in c.integrations}
    return keys | ({'login'} if c.authentication_requirements.get('mode') != 'none' else set())


def measure(messages: list[dict], rows: list, excluded: dict, account_id=None) -> dict:
    """The measures of one conversation. `messages` in their stored order, each with its created_at; `rows` every brief
    revision (objects with .revision and .brief); `excluded` {key: the customer's words}."""
    from . import discovery as d
    from .intake.lead import SHOW_LIMIT, shown_keys
    by_rev = {r.revision: r.brief for r in rows}
    questions, re_asked, after, blocks, asks, ms = 0, [], [], {}, {}, []
    customer, start_rev, turn, last_asked, answered = None, None, 0, [], set()
    for i, m in enumerate(messages):
        meta = m.get('interpretation') or {}
        if meta.get('system'):
            continue
        if m.get('role') not in ('customer', 'assistant'):
            continue
        if 'created_at' not in m or m['created_at'] is None:
            raise MeasureError(f"message {i} ({m.get('role')}) has no created_at: ms_per_turn cannot be measured")
        if m.get('role') == 'customer':
            customer = m
            for n in _NUMBERED.findall(str(m.get('content') or '')):
                if 1 <= int(n) <= len(last_asked):
                    answered.add(last_asked[int(n) - 1])
            continue
        if meta.get('intent') == 'approve_spec':
            customer = None
            continue
        if customer is None:
            raise MeasureError(f'message {i}: a reply with no customer message before it')
        turn += 1
        ms.append(round((_seconds(m['created_at'], f'message {i}')
                         - _seconds(customer['created_at'], 'its customer message')) * 1000))
        customer = None
        questions += questions_in(str(m.get('content') or ''))
        settled = _settled(by_rev[start_rev]) if start_rev in by_rev else set()
        asked_now = set(meta.get('asked') or ()) | ({str(meta['gap_field'])} if meta.get('gap_field') else set())
        for key in shown_keys(meta):
            asks[key] = asks.get(key, 0) + (0 if key.startswith('blocked:') else 1)
            if key.startswith('blocked:'):
                blocks[key[len('blocked:'):]] = blocks.get(key[len('blocked:'):], 0) + 1
                continue
            field_ = d.BY_ID[key].field if key in d.BY_ID else key
            if key in settled or field_ in settled:
                re_asked.append({'turn': turn, 'key': key})
            if key in answered and key in asked_now:      # asked again; "you meant X, right?" (confirm) is not
                after.append({'turn': turn, 'key': key})
        last_asked = list(meta.get('asked') or [])
        if m.get('brief_revision') is not None:
            start_rev = m['brief_revision']
    last = rows[-1].brief if rows else None
    carried = _in_spec(last, account_id) if last is not None else set()
    return {'questions_asked': questions, 're_asked_settled': re_asked, 'asked_after_answer': after,
            'repeated_block': sum(max(0, n - SHOW_LIMIT) for n in blocks.values()), 'block_shows': blocks,
            'ask_shows': {k: n for k, n in asks.items() if n},
            'excluded_in_spec': sorted(k for k in excluded if k in carried), 'ms_per_turn': ms}


def typed_from(meta: dict, fallback: str, typed: dict) -> str:
    """typed_reply, with a scenario's own answers over TYPED (an owner's brief states some of them itself)."""
    if meta.get('confirm'):
        return 'כן'
    answers = {**TYPED, **typed}
    shown = list(meta.get('asked') or [])
    hit = [x for x in shown if x in answers]
    if len(shown) > 1 and hit:
        return f'{shown.index(hit[0]) + 1} {answers[hit[0]]}'
    return answers[hit[0]] if hit else fallback


def converse(lines: list[str], interpreter, *, project_id: str, account_id: str, typed: dict | None = None,
             max_turns: int = MAX_TURNS, approve: bool = False) -> dict:
    """One scripted conversation through the real supervisor (run_scenario's customer, for any brief and any account):
    the brief, then the answer to what was asked, else the next line, else "תחליטו אתם על השאר". Stops at the spec
    approval; with `approve`, then presses it (gate 1 -> the plan and the price). Returns the supervisor and the turns."""
    sup = _Supervisor(interpreter)
    lines, turns, approved = list(lines), [], None
    message = lines.pop(0)
    for _ in range(max_turns):
        t = sup.turn(project_id=project_id, account_id=account_id, message=message, lang='he')
        turns.append(t)
        meta = (sup.store.messages_for(project_id, limit=500)[-1].get('interpretation') or {})
        action = next((a for a in t.actions if a['type'] == 'approve_spec'), None)
        if action is not None:
            if approve:
                approved = sup.approve_spec(project_id=project_id, account_id=account_id,
                                            brief_fingerprint=action['brief_fingerprint'], lang='he', canon_ack=True)
            break
        if meta.get('confirm') or [x for x in meta.get('asked') or [] if x in {**TYPED, **(typed or {})}]:
            message = typed_from(meta, '', typed or {})
        else:
            message = lines.pop(0) if lines else 'תחליטו אתם על השאר'
    return {'supervisor': sup, 'turns': turns, 'approved': approved}


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    os.environ['OMNI_INTAKE_AGENT'] = '1'
    names = [n for n in (argv or list(SCENARIOS)) if n]
    unknown = [n for n in names if n not in SCENARIOS]
    if unknown:
        raise SystemExit(f'unknown scenario(s): {unknown}; known: {sorted(SCENARIOS)}')
    from .intake.interpreter import ModelInterpreter
    path = os.environ.get(PATH_ENV, 'production').strip() or 'production'
    if path not in PATHS:
        raise SystemExit(f'{PATH_ENV} must be one of {PATHS}, not {path!r}')
    if path in ('production', 'agent'):
        from .db import DatabasePool
        pool = DatabasePool(os.environ['OMNI_DATABASE_URL'], min_size=1, max_size=2).open()
        try:
            prod = production_quote(pool)
        finally:
            pool.close()
        candidate = os.environ.get(CANDIDATE_ENV, '').strip() or None
        if candidate and path != 'agent':
            raise SystemExit(f'{CANDIDATE_ENV} is for the agent path only, not {path!r}')
        q = prod['quote'] if path == 'production' else agent_quote(prod, candidate)
        print(f"::notice title=conversation path::{path} -- the quote of reservation {prod['reservation_id']}"
              f"{' with the agent profile from the code' if path == 'agent' else ''}: "
              f"provider {q.get('provider') or 'routed'}, allowed {q.get('allowed_models')}, "
              f"select {q.get('venice_select', 'cheapest')}, ceiling {q.get('venice_ceiling_usd_per_m')}, "
              f"max_tokens {q.get('max_tokens')}")
        if path == 'agent':                           # the production limits, per conversation (owner 2026-11-18)
            from .intake import conversation_agent as agent
            gateway = ProductionPathGateway(q, cap_usd=min(project_cap(prod['quote']), agent.MAX_COST_USD),
                                            max_turns=agent.MAX_TURNS)
            print(f"::notice title=conversation limits::per conversation: {agent.MAX_TURNS or 'no limit on'} turns, "
                  f"${gateway.cap_usd} (worst case checked before each call, as reserve() does)")
        else:
            gateway = ProductionPathGateway(q)
    else:
        from .investor_app import _live_components
        _, inner = _live_components()
        gateway = RoutedPathGateway(getattr(inner, '_inner', inner))
        print('::notice title=conversation path::routed -- NOT the production intake path')
    results = []
    for n in names:
        gateway.models_used = []                      # per scenario: which models answered THIS conversation
        if path == 'agent':
            gateway.reset()                           # each scenario is its own conversation: its own 8 and $0.15
        if path == 'routed':
            gateway.route_failures = []
        results.append(run_scenario(n, ModelInterpreter(gateway)))
        results[-1]['call_errors'] = list(getattr(gateway, 'call_errors', None) or [])
    for r in results:
        print('CONVERSATION ' + json.dumps(r, ensure_ascii=False))
        level = 'notice' if r['passed'] else 'error'
        print(f"::{level} title=conversation {r['scenario']}::passed={r['passed']} turns={r['turns']} "
              f"cards={r['cards']} approval={r['approval']} facts_missing={r['facts_missing']} "
              f"models={r['models']} provider_models={r['provider_models']} cost_usd={r['cost_usd']} "
              f"cost_unknown_turns={r['cost_unknown_turns']}")
        for f in r['route_failures']:
            print(f"::warning title=conversation {r['scenario']} route refused::{f}".replace('\n', ' '))
        for e in r.get('call_errors') or ():
            print(f"::warning title=conversation {r['scenario']} call failed::{e}".replace('\n', ' '))
        for a in r.get('asked_again') or ():
            print(f"::error title=conversation {r['scenario']} asked again::turn {a['turn']} asked for the {a['fact']} "
                  f"the customer already gave: {a['sentence']}".replace('\n', ' '))
        for q in r.get('question_with_summary') or ():
            print(f"::error title=conversation {r['scenario']} question with the summary::turn {q['turn']} asked "
                  f"and showed the summary in one message: {q['sentence']}".replace('\n', ' '))
        for i, t in enumerate(r['transcript'], 1):
            print(f"::notice title=conversation {r['scenario']} turn {i}::cost_usd={t['cost_usd']} ({t['cost_state']}) "
                  f"|| customer: {t['customer']} || agent: {t['agent']}".replace('\n', ' ')[:1800])
    return 0 if all(r['passed'] for r in results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
