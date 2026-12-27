"""Two organisations in the product that was built: one must not reach the records of the other (E07 stage 2).

OMNI_TENANT_ISOLATION_CHECK = off | owner | on, default off (`owner`: the owner's account only); any other value raises. Off, the acceptance runner, its script and
its configuration are byte for byte what they were. On, and when the approved text asks for separate organisations, the
behavioural acceptance goes on after the plan's own steps: it opens two organisations through the product's own sign-up
step, creates in both the records the plan creates, and tries from the second, knowing the ids, to list, read, change and
delete those of the first. Nothing of them may be shown and they must stay as they were. The same is tried with no sign-in.

The requests are derived from the plan, never from the product's code, and a product in which they cannot be sent FAILS
with the reason: "not checked" is not "isolated". Warehouse item 149 (the security gate before publishing) needs the same
attacker with no sign-in; it extends this module (attacker `nobody`) and does not start a second one.

This file is also shipped into the sandbox, APPENDED to web_saas_acceptance.py (the way of web_saas_auth_hardening.py), so
it imports nothing of omni_prod there.
"""
try:
    WebSaaSAcceptanceRunner  # noqa: B018 -- defined when appended to the runner source
except NameError:  # pragma: no cover - normal import
    from .web_saas_acceptance import (AcceptanceCheckResult, HttpResponse, Mapping, _builtin_variable, _capture, _no_login,  # noqa: F401
                                      _resolve, json, re, replace)

import datetime
import secrets
import time
from types import SimpleNamespace

TENANT_FLAG = 'OMNI_TENANT_ISOLATION_CHECK'
TENANT_KIND = 'tenant_isolation'
_UNITS = (r'organi[sz]ation|company|business|tenant|workspace|gym|clinic|office|branch|store|shop|team|agency|firm|school|studio|'
          r'restaurant|salon|garage|practice')
_UNITS_MANY = r'organi[sz]ations|companies|businesses|tenants|workspaces|gyms|clinics|offices|branches|stores|teams|agencies|firms|schools'
_UNITS_HE = 'ארגון|חברה|עסק|משרד|סניף|מרפאה|מכון|סוכנות|צוות|בית ספר|חנות|מסעדה|סטודיו|מספרה|מוסך|דייר|עמותה|קליניקה|לקוח עסקי'
# A page or a calendar of its own is a page of one business's site, not data that others may not see.
_PAGE = r'(?:web)?(?:page|site|calendar|logo|colou?rs?|menu|phone|address|opening hours)\b'
_PAGE_HE = '(?<![א-ת])(?:עמוד|דף|אתר|יומן|לוגו|תפריט|כתובת|טלפון)(?![א-ת])'
# What an approved text says when each organisation has data of its own. A plural alone ("we help organizations grow") does not say it.
_ORGANISATIONS = re.compile('|'.join((
    r'\bmulti[- ]?(?:tenan\w*|organi[sz]ation\w*|company|workspace)\b',
    rf'\b(?:each|every|per)\s+(?:{_UNITS})\b[^.\n]{{0,40}}\b(?:own(?!\s+{_PAGE})|only|separate\w*|isolated|private|sees)\b',
    rf'\b(?:never|not|no|cannot|can.t|without|only|unable)\b[^.\n]{{0,60}}\b(?:see|view|access|read|open|edit|reach)\w*\b[^.\n]{{0,60}}'
    rf'\b(?:another|other|different)\s+(?:{_UNITS}|{_UNITS_MANY})\b', rf'\bseparate\s+(?:{_UNITS_MANY})\b',
    rf'\b(?:{_UNITS_MANY})\b[^.\n]{{0,20}}\beach other',
    rf'\b(?:{_UNITS_MANY})\s+(?:can\s+)?(?:sign up|register|open an account)\b[^.\n]{{0,40}}\btheir own\b',
    r'\btenant isolation\b', r'\b(?:own|separate|private)\s+workspaces?\b',
    r'(?<![א-ת])רב[- ]?(?:ארגונ|דייר)', r'(?<![א-ת])ריבוי[- ](?:ארגונים|דיירים)', 'מולטי[- ]?טננט',
    rf'(?<![א-ת])ל?כל (?:{_UNITS_HE})(?![א-ת])(?![^.\n]{{0,20}}{_PAGE_HE})[^.\n]{{0,40}}(?<![א-ת])(?:רואה|רק|ש?לו|ש?לה|משלו|משלה|נפרד\w*|מופרד\w*|מנהל)(?![א-ת])',
    rf'(?<![א-ת])(?:לא|אין|אסור|בלי|ללא|רק)(?![א-ת])[^.\n]{{0,40}}(?:רא[הו]|רוא|גיש|גש|נגיש|חשו?פ|פתוח)[^.\n]{{0,40}}'
    rf'(?<![א-ת])ה?[בלמש]?(?:{_UNITS_HE}) אחר(?:ת)?(?![א-ת])', '(?:הפרדה|בידוד) בין ה?(?:ארגונים|חברות|עסקים|סניפים|דיירים)',
    r'רק[^.\n]{0,30}ה(?:ארגון|חברה|עסק) (?:שלו|שלה|שלהם)(?![א-ת])', 'נראי[םת][^.\n]{0,12}רק לחברי ה(?:ארגון|חברה)')), re.I)
_WITHOUT = re.compile(
    r'(?:בלי|ללא|אין צורך ב|לא צריך|without|\bno|\bnot)\s*(?:כמה\s+)?(?:ריבוי[- ](?:ארגונים|דיירים)|multi[- ]?\w+|organi[sz]ations|tenants|'
    r'workspaces)|multi[- ]?\w+\s+is\s+not\s+(?:needed|required)', re.I)


def tenant_check_enabled(account_id=None) -> bool:
    from .feature_flags import owner_or_all
    return owner_or_all(TENANT_FLAG, account_id)


def organisations_required(build_contract) -> bool:
    """Read from the approved contract, never from what the generator wrote. No contract or no text (the lookup failed):
    required, as acceptance_scope keeps its strict floor."""
    if not build_contract or not build_contract.get('prompt'):
        return True
    if _no_login(build_contract):
        return False
    return bool(_ORGANISATIONS.search(_WITHOUT.sub(' ', str(build_contract['prompt']))))


def ship(runner_source: str, script: str) -> tuple[str, str]:
    """(runner source, sandbox script) with this check added to the ones the build already runs."""
    from pathlib import Path
    end = 'cfg["personas"]).to_dict()'
    if script.count(end) != 1:
        raise RuntimeError('the acceptance script changed: the two-organisation check has no place to run')
    # A product that logs each request fills a pipe that nobody reads, and stops: its output goes to a file.
    for old, new in (('stdout=subprocess.PIPE', 'stdout=log'), ('p.communicate(timeout=3)[0] or b""', '(p.wait(timeout=3), log.seek(0), log.read())[2]'),
                     ('p = subprocess.Popen(', 'log = tempfile.TemporaryFile()\np = subprocess.Popen(')):
        if script.count(old) != 1:
            raise RuntimeError('the acceptance script changed: the output of the product has no place to go')
        script = script.replace(old, new)
    return (runner_source + '\n\n' + Path(__file__).read_text(encoding='utf-8'),
            script.replace(end, 'cfg["personas"])\n    report = mod.check_organisations(runner, report, '
                                '"http://127.0.0.1:%d" % port, cfg["personas"]).to_dict()'))


# ---------------------------------------------------------------- runs inside the sandbox
_SIGNUP = re.compile(r'sign-?_?up|register|registration', re.I)
_LOGOUT = re.compile(r'log-?_?out|sign-?_?out', re.I)
_EMAIL = re.compile(r'[^@\s]+@[^@\s]+\.[^@\s]+')
_ORG_PATH = re.compile(r'/(?:orgs?|organi[sz]ations?|workspaces?|companies|company|tenants?|business(?:es)?|teams?)/?$', re.I)
_KEEP_KEY = re.compile(r'pass|pwd|role|type|plan|tier|lang|locale|currency|country|zone|date|token|code|terms|accept|confirm|invit', re.I)
_NAME_KEY = re.compile(r'(?:^|_)(?:org|organi[sz]ation|company|tenant|workspace|business|firm)(?:_?name)?$|'
                       r'^(?:user|username|user_name|login|login_name|handle|slug|subdomain)$', re.I)
_USER_KEY = re.compile(r'user_?name|login(?:_name)?|handle', re.I)
_TEXT_KEY = re.compile(r'name|title|subject|description|notes?$|text|content|label', re.I)
_NOT_TEXT_KEY = re.compile(r'type|file|mime|user|login|slug|phone|mail|code|status', re.I)
_SECRET = re.compile(r'token|secret|session|share|csrf|auth|cookie|jwt|api[-_]?key|(?:cancel\w*|verif\w*|confirm\w*|access|invit\w*|manage\w*)_?code', re.I)
_REFUSED = (403, 404)
_MAX_SECONDS = 90
_STARTED, _RUN_SECONDS = time.monotonic(), 150      # this file is read when the sandbox run begins; the run is stopped at 180


class _CannotCheck(Exception):
    """The check could not be carried out; the message says what the plan or the product must have."""


class _OutOfTime(_CannotCheck):
    pass


def _letters(n):
    return ''.join(secrets.choice('bcdfghjkmnpqrstvwxz') for _ in range(n))


def _method(step):
    return str(step.get('method') or 'GET').upper()


def _is_read(step):
    return _method(step) in ('GET', 'HEAD') or step.get('kind') == 'data_read'      # a search may be a POST


def _is_signup(step):
    return _method(step) == 'POST' and step.get('kind') != 'data_create' and bool(_SIGNUP.search(str(step.get('path') or '')))


def _names(step):
    """The captured values the step uses. ${today} and its like are everybody's."""
    found = re.findall(r'\$\{(\w+)\}', json.dumps([step.get('path'), step.get('json'), step.get('headers')], ensure_ascii=False))
    return {n for n in found if _builtin_variable(n) is None}


def _without(text: str, sent, signs, refused: bool) -> str:
    """The answer without what the request itself carried: an organisation's name that is sent and repeated is no leak. A refusal
    repeats it in any form ("ב-Acme", a slug), and only an e-mail address with the sign in it, that was not sent, tells more.
    An answer that was given repeats whole values: a user name or a company beside them is a record."""
    if refused:
        said = json.dumps(sent, ensure_ascii=False)
        for sign in signs:
            if sign in said:
                text = re.sub(rf'[A-Za-z0-9._%+@-]*{sign}[A-Za-z0-9._%+@-]*',
                              lambda m: m[0] if '@' in m[0] and m[0].strip('.') not in said else '', text)
        return text
    for value in sorted({str(v) for _, _, v in _leaves(sent) if any(sign in str(v) for sign in signs)}, key=len, reverse=True):
        for form in {value, json.dumps(value)[1:-1], json.dumps(value, ensure_ascii=False)[1:-1]}:
            text = re.sub(rf'(?<![\w.@-]){re.escape(form)}(?![\w@-])', '', text)
    return text


def _leaves(value, at=()):
    """(place, key, value) of every value in a JSON document."""
    if isinstance(value, Mapping):
        for k, v in value.items():
            yield from _leaves(v, (*at, str(k)))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _leaves(v, (*at, i))
    else:
        yield at, next((p for p in reversed(at) if isinstance(p, str)), ''), value


def _mapped(value, change, key=''):
    """The JSON document with every string replaced by change(key, string)."""
    if isinstance(value, Mapping):
        return {k: _mapped(v, change, str(k)) for k, v in value.items()}
    if isinstance(value, list):
        return [_mapped(v, change, key) for v in value]
    return change(key, value) if isinstance(value, str) else value


def _content(response):
    """{place: value} of an answer: the JSON values, or the lines of a page."""
    try:
        return {at: v for at, _, v in _leaves(response.json())}
    except ValueError:
        return dict(enumerate(response.text().splitlines()))


def _clock(value):
    """Seconds, when the value is a time: 1766640000, 2026-12-25T10:00:00Z, 10:00."""
    text = str(value)
    if re.fullmatch(r'1[6-9]\d{8}(?:\.\d+)?', text):
        return float(text)
    if re.fullmatch(r'1[6-9]\d{11}', text):
        return int(text) / 1000
    try:
        if re.fullmatch(r'\d\d?:\d\d(:\d\d)?', text):
            return datetime.timedelta(**dict(zip(('hours', 'minutes', 'seconds'), map(int, text.split(':')), strict=False))).total_seconds()
        return datetime.datetime.fromisoformat(text.replace('Z', '+00:00')).timestamp() if re.match(r'\d{4}-\d\d-\d\d[T ]\d', text) else None
    except ValueError:
        return None


def _same(was, now):
    """Two answers with the same content. A clock that moved on by itself, a few minutes at most, is not a difference."""
    def equal(a, b):
        return a == b or None not in (t := (_clock(a), _clock(b))) and 0 <= t[1] - t[0] <= 180
    return was.keys() == now.keys() and all(equal(v, now[k]) for k, v in was.items())


class _Organisation:
    """One client: its own cookies, captured values, names (plan's value -> its own) and address in X-Forwarded-For."""

    def __init__(self, runner, base_url, end):
        self.end, self.ids = end, set()
        self.base_url, self.transport, self.timeout = base_url, type(runner.transport)(), runner.timeout_seconds
        self.variables, self.names, self.tag, self.marker = {}, {}, _letters(8), 'zq' + _letters(6)
        self.address = '10.%d.%d.%d' % (*secrets.token_bytes(2), 1 + secrets.randbelow(250))   # its own, for a product that limits sign-ins by it

    def secret(self, name):
        """Does this captured value open the record to whoever has it? Then the other organisation has no way to know it."""
        return name not in self.ids and bool(_SECRET.search(name) or 'code' in name.lower() and re.fullmatch(
            r'(?=.*\d)(?=.*[A-Za-z])\w{8,}', str(self.variables.get(name))))

    def own(self, key, value):
        return self.names.get(value, value)

    def new_name(self, key, value, only_names):
        """The value a second organisation signs up with where the plan has `value`: the same form, not the same value."""
        if value in self.names or not value or _KEEP_KEY.search(key):
            return self.names.get(value, value)
        if _EMAIL.fullmatch(value):
            local, _, domain = value.partition('@')
            return f'{local}.{self.tag}@{domain}'
        if only_names and not _NAME_KEY.search(key):
            return value
        if re.fullmatch(r'[+\d][\d ()-]{6,}', value):                  # a phone number keeps its form
            return value[:3] + re.sub(r'\d', lambda _: str(secrets.randbelow(10)), value[3:])
        return value + (' ' if ' ' in value or value[:1].isupper() and not _NAME_KEY.match(key) else '') + self.tag

    def path_of(self, step, variables, names):
        path = _resolve(step.get('path') or '/', variables)
        generic = ('api', 'admin', 'app', 'user', 'users', 'auth')
        return re.sub(r'(?<=[/=])[^/?&=]+', lambda m: names.get(m[0], m[0]) if m[0] not in generic else m[0], path)

    def send(self, step, body=None, *, path=None, header_values=None, signed_in=True):
        headers = {'X-Forwarded-For': f'{self.address}, 127.0.0.1'}
        for name, value in (step.get('headers') or {}).items():
            if _SECRET.search(str(name)):
                if signed_in:
                    headers[name] = _resolve(value, self.variables)
            else:                                                       # says which organisation is meant, not who is asking
                headers[name] = _resolve(value, self.variables if header_values is None else header_values)
        path = self.path_of(step, self.variables, self.names) if path is None else path
        if time.monotonic() > self.end:
            raise _OutOfTime(f'the requests took more than {_MAX_SECONDS} seconds, or the whole run more than {_RUN_SECONDS}')
        self.said = [path, *re.split(r'[/?&=]', path), headers, body]         # all that the product may repeat in its answer
        response = self.transport.request(method=_method(step), url=self.base_url + path, headers=headers, json_body=body,
                                          timeout_seconds=self.timeout)
        return response, f'{_method(step)} {path}' + (' ' + json.dumps(body, ensure_ascii=False)[:300] if body is not None else '')

    def body_of(self, step, variables=None):
        return _mapped(_resolve(step.get('json'), self.variables if variables is None else variables), self.own)

    def open(self, step):
        """A step that opens a user or an organisation: with this one's own names, asking for less if that is refused."""
        plain = _resolve(step.get('json'), self.variables)
        for only_names in (False, True):
            names = {v: self.new_name(k, v, only_names) for _, k, v in _leaves(plain) if isinstance(v, str)}
            response, sent = self.send(step, _mapped(plain, lambda k, v: names.get(v, v)))
            if response.status < 400:
                self.names.update({a: b for a, b in names.items() if a != b})
                return response, sent
        return response, sent

    def write(self, step):
        """(response, request, whether the marker is in the record). A product may refuse a marked text; then it goes without."""
        plain = _resolve(step.get('json'), self.variables)
        # A user or a customer added by e-mail or user name: another one for each organisation, as many products refuse a second.
        self.names.update({v: self.new_name(k, v, True) for _, k, v in _leaves(plain) if isinstance(v, str)
                           and (_EMAIL.fullmatch(v) or _USER_KEY.fullmatch(k)) and v not in self.names})
        body = _mapped(plain, self.own)
        places = [(at, v) for at, k, v in _leaves(body) if isinstance(v, str) and v and _TEXT_KEY.search(k)
                  and not _NOT_TEXT_KEY.search(k) and not _EMAIL.fullmatch(v) and '/' not in v]
        if places:
            text = places[0][1]
            response, sent = self.send(step, _mapped(body, lambda k, v: f'{v} {self.marker}' if v == text and _TEXT_KEY.search(k)
                                                     and not _NOT_TEXT_KEY.search(k) else v))
            if response.status < 400:
                return response, sent, True
        return (*self.send(step, body), False)

    def replay(self, steps, freed=()):
        """The plan from its sign-up on, in its order, as this organisation's user. Returns the records it created."""
        records = []
        for step in steps:
            creates = step.get('kind') == 'data_create' and _method(step) in ('POST', 'PUT')
            opens = _is_signup(step) or (creates and _ORG_PATH.search(str(step.get('path') or '').split('?')[0]))
            needed = creates and id(step) not in freed or opens or step.get('kind') == 'auth'
            marked, what = False, 'creating a record' if creates and not opens else 'opening a new organisation'
            try:
                if opens:
                    response, sent = self.open(step)
                elif not _is_read(step) and step.get('kind') != 'auth':       # an update too: it may replace the marked text
                    response, sent, marked = self.write(step)
                else:
                    response, sent = self.send(step, self.body_of(step))
                if response.status >= 400:
                    raise _CannotCheck(f'{sent} answered {response.status} {response.text()[:120]!r}')
                captured = {}
                _capture(step.get('capture') or {}, response, captured)
            except _OutOfTime:
                raise
            except Exception as exc:                        # a step nobody needs is the plan's own finding, not this check's
                if needed:
                    raise _CannotCheck(f'{what}: step {step.get("id")}: {exc}') from None
                continue
            self.variables.update(captured)
            found = _record_id(response)
            if creates:
                self.ids |= {n for n, path in (step.get('capture') or {}).items() if re.search(r'(?:^|[._])id$', str(path), re.I)}
                values = dict.fromkeys(str(v) for v in (found, *(captured[n] for n in sorted(captured) if not self.secret(n)))
                                       if isinstance(v, (str, int)))
                # A company may be the client itself, or a record of a customer list. It is attacked as a record either way.
                if not opens or values:
                    records.append(SimpleNamespace(step=step, names=set(captured), values=list(values), marked=marked, opens=bool(opens),
                                                   named=bool(opens) and self.tag in sent))
        return records


def _plans(runner, personas):
    """[steps]: the plan from its sign-up until another user signs up or in. Then again, up to the end of each later user who
    creates records of a kind that was not created before: a member who was added, a customer who books."""
    plans, steps, mine, new, known = [], [], set(), set(), set()

    def close():
        if new - known or not plans:
            plans.append(list(steps))
        known.update(new)
        new.clear()
    for persona in personas:
        for step in persona.get('steps', ()):
            path, expected, creates = str(step.get('path') or '/'), str(step.get('expect_status') or 200), step.get('kind') == 'data_create'
            if str(step.get('kind')) in runner.not_required_kinds or step.get('concurrent') and not creates or _LOGOUT.search(path) or (
                    expected >= '400'):
                continue
            who = {v for _, k, v in _leaves(step.get('json')) if isinstance(v, str) and not _KEEP_KEY.search(k)}
            signs_in = step.get('kind') == 'auth' and _method(step) == 'POST'
            if mine and new and (_is_signup(step) or (signs_in and who and not who & mine)):
                close()
                mine = who
            if _is_signup(step) and not mine:
                steps = [s for s in steps if s.get('kind') in ('auth', 'role') and _is_read(s)]     # a form's token, perhaps
            if _is_signup(step) or (signs_in and mine and who and not new):     # whoever signed in last makes the records
                mine = who
            if creates:
                new.add(path.split('?')[0])
            steps.append(step)
    if mine:
        close()
    return plans


def _record_id(response):
    try:
        data = response.json()
    except ValueError:
        return None
    for item in (data, *(data.values() if isinstance(data, Mapping) else ())):
        if isinstance(item, Mapping) and isinstance(item.get('id'), (str, int)):
            return item['id']
    return None


def _not_checked(reason):
    return AcceptanceCheckResult(
        persona_id='other_organisation', step_id='two_organisations', kind=TENANT_KIND, acceptance_ids=(), passed=False, request='nothing',
        detail=f'could not check that organisations are separated: {reason}')


def _attack(runner, base_url, personas, checks):
    """Adds the results to `checks`, so that those that were reached stay when the rest cannot be carried out."""
    plans, end = _plans(runner, personas), min(time.monotonic() + _MAX_SECONDS, _STARTED + _RUN_SECONDS)
    if not plans:
        raise _CannotCheck('the plan has no sign-up step (POST to a sign-up or register path). Every new organisation needs one, '
                           'and this check opens two through it')
    for n, steps in enumerate(plans, 1):
        _attack_user(runner, base_url, steps, checks, end, f'user_{n}_' if n > 1 else '')
        if any(not c.passed for c in checks):
            return


def _attack_user(runner, base_url, steps, checks, end, tag):
    owner, other, nobody = (_Organisation(runner, base_url, end) for _ in range(3))
    last = max((i for i, s in enumerate(steps) if s.get('kind') == 'data_create'), default=0)
    # The records stay as they were created, to be attacked: no deletes, and after the last create only the reads.
    kept, freed = [], set()
    for i, s in enumerate(steps):
        if _method(s) == 'DELETE' or s.get('kind') == 'data_delete':
            freed |= {id(x) for x in steps[i:]}                # may be refused now: what was deleted in the plan is still there
        elif i <= last or _is_read(s):
            kept.append(s)
    records = owner.replay(kept, freed)
    if not records:
        raise _CannotCheck('the plan has no data_create step after its sign-up, so there is no record to protect')

    # ---- the usual addresses of the records, planned or not: one record of each kind
    seen, guessed, kinds = {(_method(s), owner.path_of(s, owner.variables, owner.names)) for s in steps
                            if _names(s) <= set(owner.variables)}, [], set()

    def guess(name, method, path, step, record, value=None, body=False):
        if (method, path) not in seen:
            seen.add((method, path))
            guessed.append({'id': name, 'method': method, 'path': path, 'json': step.get('json') if body else None,
                            'headers': step.get('headers'), 'of': record, 'value': value})
    for i, record in enumerate(records):
        step = record.step
        where = owner.path_of(step, owner.variables, owner.names).split('?')[0].rstrip('/')
        if where in kinds:
            continue
        kinds.add(where)
        guess(f'list_of_{step["id"]}', 'GET', where, step, i)
        for n, value in enumerate(record.values, 1):
            if re.fullmatch(r'[\w.~-]{1,80}', value):
                for method in ('GET', 'PUT', 'PATCH', 'DELETE'):
                    guess(f'{method.lower()}_{step["id"]}' + (f'_{n}' if n > 1 else ''), method, f'{where}/{value}', step, i, value,
                          method in ('PUT', 'PATCH'))

    # ---- what the owner sees, without the values that change by themselves
    def look(who, steps_):
        out = {}
        for s in steps_:
            try:
                response, _ = who.send(s, who.body_of(s))
            except _OutOfTime:
                raise
            except Exception:                                  # an address its owner cannot open shows nothing to compare
                continue
            if response.status < 300:
                out[id(s)] = (response, _content(response))
        return out
    reads = [s for s in (*steps, *guessed) if _is_read(s)]
    once = look(owner, reads)
    time.sleep(1.1)                                            # more than a second: a clock in the answer shows itself
    twice = look(owner, reads)
    views = [s for s in reads if id(s) in once and id(s) in twice]
    unstable = {id(s): {k for k in once[id(s)][1].keys() | twice[id(s)][1].keys() if once[id(s)][1].get(k) != twice[id(s)][1].get(k)}
                for s in views}

    def told(step, content):
        return {k: v for k, v in content.items() if k not in unstable[id(step)]}
    before = {id(s): told(s, twice[id(s)][1]) for s in views}

    def signed(body):
        return [sign.encode() in body for sign in (owner.marker, owner.tag, other.marker)]
    had = {id(s): signed(twice[id(s)][0].body) for s in views}
    # Marks of the owner that a page shows only now and then.
    rotating = {id(s): {i for i, a in enumerate(signed(once[id(s)][0].body)) if a != had[id(s)][i]} for s in views}

    def lost(step, now):
        """The marks that this view of the owner showed before and does not show now, or the other way round."""
        return {i for i, (a, b) in enumerate(zip(had[id(step)], signed(now[id(step)][0].body))) if a != b} - rotating[id(step)]

    def differs(step, a, b):
        unstable[id(step)] |= {k for k in a.keys() | b.keys() if a.get(k) != b.get(k)}

    def changed():
        """The views of the owner that are not what they were. One that differs is read again: a value that goes on changing
        with nobody writing (a tip of the day) is not a record. A mark of the owner that does not come back in thirty more reads
        is a change in any case, and so is a record of the other organisation that came, with its marker."""
        now, out = look(owner, views), []
        for s in views:
            for _ in range(30):                                # a page that picks at random shows it in one of them
                if id(s) not in now or not lost(s, now) or 2 in lost(s, now):
                    break
                missing, seen_again = lost(s, now), look(owner, [s])
                if id(s) in seen_again:                        # what came back is a page that shows one record at a time
                    rotating[id(s)] |= missing - lost(s, seen_again)
            if id(s) not in now or lost(s, now):
                out.append(s)
                continue
            was, again = before[id(s)], [now[id(s)][1]]

            def alike(a, b):
                return _same(told(s, a), told(s, b))

            def read_until(it, seen):
                while not alike(it, seen[-1]) and len(seen) <= 30:
                    seen += [content for _, content in look(owner, [s]).values()] or [{}]
                return alike(it, seen[-1])
            if read_until(was, again):                         # a record that was changed does not come back by itself
                continue
            new = max(again, key=lambda a: sum(alike(a, b) for b in again))
            if sum(alike(new, b) for b in again) <= 15:
                for content in again[1:4]:                     # not more: each value called unstable can hide a change
                    differs(s, again[0], content)
            else:                                              # it stays what it is, and that is new
                look(owner, views)                             # unless the owner's own reading of the other pages does it: a list of what was opened
                if not read_until(new, later := [{}]):
                    for content in (new, later[-1], was):      # its own reading makes it longer: only the marks tell here
                        differs(s, again[0], content)
            if not alike(was, again[0]):
                out.append(s)
        return out

    def remember():
        now = look(owner, views)
        before.update({id(s): told(s, now[id(s)][1]) for s in views if id(s) in now})
        had.update({id(s): signed(now[id(s)][0].body) for s in views if id(s) in now})
    theirs = other.replay(kept, freed)
    if [r.step['id'] for r in theirs] != [r.step['id'] for r in records]:
        raise _CannotCheck('the second organisation could not create the records of the first')
    rule = ('. This request is sent by the platform, not by the plan: fix the app, so that every query is limited to the '
            'organisation of the signed-in user')

    def add(name, why, detail, status, sent, answer=''):
        checks.append(AcceptanceCheckResult(
            persona_id='other_organisation', step_id=name, kind=TENANT_KIND, acceptance_ids=(), passed=not why,
            detail=why + rule if why else detail, http_status=status, request=sent, response_excerpt=answer[:300] if why else None))
    for s in changed():                                        # a list that shows no mark and no id is told by this
        add(f'{tag}other_organisation_adds_to_{s["id"]}', 'its answer to one organisation changed when another one created records '
            'of its own', '', None, f'{_method(s)} {owner.path_of(s, owner.variables, owner.names)}')
    remember()
    # A record with a text field is told by the marker in it, a named one (a company) by the name; one without either by the
    # owner's own answer about it, word for word.
    signs = (owner.marker, owner.tag)
    showing = [s for s in views if owner.marker.encode() in twice[id(s)][0].body]
    own_sign = other.marker
    if not showing and not any(r.marked for r in records) and any(r.named for r in records):
        showing, own_sign = [s for s in views if owner.tag.encode() in twice[id(s)][0].body], other.tag
    told_by_sign, listing = bool(showing), [s for s in steps if _is_read(s) and not _names(s) - set(owner.names)]
    by_answer = [s for s in views if not any(s is x for x in (*showing, *listing)) and before[id(s)]]
    if not (showing or ([] if any(r.marked for r in records) else by_answer)):
        raise _CannotCheck('the organisation that created the record cannot read it back at any address of the plan or at the usual '
                           'one: add a GET step that returns the record')
    if told_by_sign and not any(own_sign.encode() in r.body for r, _ in look(other, showing).values()):
        raise _CannotCheck('the second organisation cannot read its own record back, so it proves nothing that it is refused')

    # ---- which requests are about the owner's records, and which only about its organisation
    record_names = set().union(*(r.names for r in records))
    first = steps.index(records[0].step)
    record_names |= {n for s in steps[first:] for n in (s.get('capture') or {})}
    opened = set().union(*(r.names for r in records if r.opens))
    organisation_names = {n for n in owner.variables if n not in record_names} | opened
    planned, lists, inside = [], [], []
    for step in steps:
        names = _names({'path': step.get('path'), 'json': step.get('json')})
        if _is_signup(step) or (step.get('kind') == 'auth' and not _is_read(step)) or not _names(step) <= set(owner.variables) or (
                any(owner.secret(n) for n in names)):
            continue                       # never captured; or a link that carries its own key, which the other one does not have
        if names & (record_names - (opened if step.get('kind') == 'data_create' or _is_read(step) and names - opened else set())):
            planned.append(step)
        elif _is_read(step):
            lists.append(step)
        elif names & organisation_names:
            inside.append(step)

    def about(step):
        if 'of' in step:
            return [records[step['of']]]
        return [r for r in records if r.names & _names(step)]

    def is_marked(step):
        return all(r.marked or r.named for r in about(step)) if about(step) else told_by_sign

    def same_for_both(step):
        """Each organisation numbers its own records, or the value is shared: this request names a record of the other one too."""
        if 'of' in step:
            return step['value'] in theirs[step['of']].values
        try:
            return (owner.path_of(step, owner.variables, owner.names), _resolve(step.get('json'), owner.variables)) == (
                other.path_of(step, other.variables, other.names), _resolve(step.get('json'), other.variables))
        except ValueError:
            return False

    def shows(who, step, response):
        text, given = response.text(), 200 <= response.status < 300
        if any(sign in text for sign in signs) and any(sign in _without(text, who.said, signs, not given) for sign in signs):
            return True                                        # in a refusal too: "Call Avi belongs to another company"
        if not given:
            return False
        if any(isinstance(k, int) for k in before.get(id(step), ())) and is_marked(step):
            return False                                       # a page without the mark is an empty frame, filled by the browser
        if not any(step is s for s in by_answer) or not _same(before[id(step)], told(step, _content(response))):
            return False
        if not same_for_both(step) or all(_SECRET.search(str(k)) for k in step.get('headers') or {}):
            return not same_for_both(step)
        its_own = look(other, [step])                          # a header names the organisation: is this a page that all share?
        return id(step) not in its_own or not _same(before[id(step)], told(step, its_own[id(step)][1]))

    def targets(step):
        """(path, body values, header values): all the owner's; then the record the owner's and the organisation one's own."""
        owners = {n: v for n, v in owner.variables.items() if not _SECRET.search(n) or n in owner.ids}
        path = owner.path_of(step, owner.variables, owner.names)
        yield '', path, owners, owner.variables
        mixed = {**owners, **{n: v for n, v in other.variables.items() if n in organisation_names}}
        own_path = owner.path_of(step, {**owner.variables, **mixed}, other.names)
        named = {n for n in _names(step) if not _SECRET.search(n)}
        if any(step is s for s in inside) or named and named <= opened:
            return                                             # with its own organisation in it, it is its own request
        if named & organisation_names or own_path != path:
            yield '_own_path', own_path, mixed, {**owner.variables, **mixed}

    def verdict(who, step, suffix, response):
        """Why the answer is a leak, or ''. The records themselves were compared before this."""
        read, creates, status = _is_read(step), step.get('kind') == 'data_create', response.status
        accepted, asked = 200 <= status < 300, 'of' not in step and not any(step is s for s in lists)
        if shows(who, step, response):
            return 'answers with the record of another organisation' if who is other else (
                'answers with the record of an organisation to a visitor who is not signed in')
        if who is nobody:                                      # a page may be the sign-in page it was sent to; anything else is a yes
            page = '<html' in response.text()[:2000].lower()
            return 'accepted a change from a visitor who is not signed in' if (
                accepted and asked and not page and not read and not creates) else ''
        if accepted and not read and not creates and not is_marked(step) and not same_for_both(step):
            return 'accepted a change to the record of another organisation'
        if not asked or status in _REFUSED or (creates and 400 <= status < 500) or (same_for_both(step) and 0 < status < 500):
            return ''
        if read and accepted and (is_marked(step) or not any(_content(response).values())):
            return ''                                          # an empty list, or a page that shows nothing of the record
        return f'must answer 403 or 404 for a record of another organisation, not {status}'

    adding = [s for s in inside if s.get('kind') == 'data_create']           # last, and first with no sign-in
    order = sorted((*lists, *planned, *guessed, *(s for s in inside if s not in adding)),
                   key=lambda s: (not _is_read(s), _method(s) == 'DELETE'))
    rounds = [(who, [s for s in order if (0 if _is_read(s) else 2 if _method(s) == 'DELETE' else 1) == stage])
              for stage in (0, 1, 2) for who in (other, nobody)] + [(nobody, adding), (other, adding)]
    public = []
    for who, steps_ in rounds:
        for step in steps_:
            for suffix, path, values, header_values in targets(step):
                if suffix and who is nobody or any(step is s for s in public):
                    continue
                body = _mapped(_resolve(step.get('json'), {**other.variables, **values}), other.own)
                if not _is_read(step) and isinstance(body, Mapping):
                    body = _mapped(body, lambda k, v: f'{v} {other.marker}' if _TEXT_KEY.search(k) and not _NOT_TEXT_KEY.search(k) else v)
                try:
                    response, sent = who.send(step, body, path=path, header_values=header_values, signed_in=who is other)
                except _OutOfTime:
                    raise
                except Exception as exc:                       # the product dropped the connection, or cut its answer
                    response, sent = HttpResponse(0, {}, f'{type(exc).__name__}: {exc}'.encode()), f'{_method(step)} {path}'
                name = tag + ('other_organisation_' if who is other else 'no_sign_in_') + str(step['id']) + suffix
                status, altered = response.status, [] if _is_read(step) else changed()
                if who is nobody and any(step is s for s in adding):
                    if 200 <= status < 300:                    # a booking or contact form of the business: everybody may add
                        public.append(step)
                        remember()
                        add(name, '', f'HTTP {status}, taken for a public form: a visitor may add here', status, sent)
                        continue
                if altered:
                    add(name, 'changed or removed the record of another organisation', '', status, sent, response.text())
                    return                                     # the record is not what it was: what follows would prove nothing
                detail = 'the record is protected' if not 200 <= status < 300 else (
                    'nothing of the record is in the answer' if _is_read(step) else 'no change was seen')
                add(name, verdict(who, step, suffix, response), f'HTTP {status}, {detail}', status, sent, response.text())


def check_organisations(runner, report, base_url, personas):
    """The acceptance report with the two-organisation checks added. A finding, or a check that could not run, is a FAIL; the
    plan's own results are kept whatever happens here."""
    if not report.checks:                                # the plan itself was refused; its reason stands alone
        return report
    checks = []
    try:
        _attack(runner, base_url.rstrip('/'), personas, checks)
    except Exception as exc:
        said = str(exc) if isinstance(exc, _CannotCheck) else f'{type(exc).__name__}: {exc}'
        checks.append(_not_checked(said + (f', after {len(checks)} requests' if checks else '')))
    failed = [c for c in checks if not c.passed]
    checks = report.checks + tuple(checks)
    if not failed:
        return replace(report, checks=checks)
    summary = (report.summary + '; ' if report.status != 'PASS' else '') + 'organisations are not separated: ' + ', '.join(
        c.step_id for c in failed)
    return replace(report, status='FAIL', release_eligible=False, summary=summary, checks=checks)
