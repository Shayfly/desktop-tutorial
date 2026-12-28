from __future__ import annotations

"""M5 Task 11: behavioral acceptance for running Web/SaaS previews.

A health probe only proves that an HTTP process is alive.  This module proves
that the generated product behaves like the accepted contract: auth/role,
CRUD, at least one integration/background path, responsive smoke and API
smoke.  The test plan is data, not demo-specific Python, and every step must
trace to acceptance IDs from the immutable ProductSpec/build contract.
"""

import copy
import http.cookiejar
import json
import re
import secrets
from dataclasses import dataclass, replace
from typing import Any, Mapping, Protocol, Sequence
from urllib import error as urlerror
from urllib import request as urlrequest
from urllib.parse import urljoin, urlparse


WEB_SAAS_REQUIRED_KINDS: tuple[str, ...] = (
    'auth', 'role', 'data_create', 'data_read', 'data_update', 'data_delete',
    'integration', 'responsive', 'api_smoke',
)
# Demand-driven acceptance scope (founder principle 2026-10-07), taken from the
# immutable build contract, never from generated metadata. The `integration`
# behavior kind is required only when the contract needs outbound delivery,
# scheduled work or an external integration; otherwise it is NOT_REQUIRED for
# that build: such steps are never executed or counted as covered and are
# listed as not verified. No contract (lookup failed) -> the strict full floor.
_NON_EXTERNAL_INTEGRATIONS = frozenset({'database', 'storage'})


# Directive 2026-10-09 (autonomous completion §2): acceptance follows what
# was approved. Words that promise editing or removal in the user's request
# or the approved brief make those behaviours mandatory; otherwise they are
# NOT_REQUIRED (a booking app that only creates, lists and cancels is not
# failed for having no "edit"). Sign-in approved as NONE removes auth/role.
# 2026-11-10: whole Hebrew words with prefixes, never substrings: the stems 'בטל', 'מחק', 'הסר' matched "בטלפון",
# "מחקר", "הסרט" and 'מצב' matched "במצב רוח". This file runs alone inside the sandbox, so the matcher is a copy of
# omni_prod.vocabulary (tests/test_vocabulary_20261110.py keeps both identical).
_UPDATE_WORDS = (
    'edit*', 'update*', 'change', 'changes', 'changing', 'rename*', 'mark', 'marks', 'marked', 'done', 'complete',
    'completed', 'completion', 'toggle*', 'status', 'statuses', 'modify', 'reschedule*', 'עריכה', 'עריכת', 'לערוך',
    'ערוך', 'ערכו', 'עורך', 'עורכת', 'נערך', 'עדכון', 'עדכונים', 'לעדכן', 'עדכן', 'עדכנו', 'מעדכן', 'מעדכנת',
    'מתעדכן', 'שינוי', 'שינויים', 'לשנות', 'סימון', 'לסמן', 'סמן', 'סמנו', 'מסמן', 'הושלם', 'הושלמה', 'בוצע',
    'בוצעה', 'השלמה', 'סטטוס', 'סטטוסים', 'מצב המשימה', 'מצב ההזמנה', 'מצב הטיפול', 'להזיז', 'הזזה', 'לדחות',
    'דחייה', 'לתקן פרטים', 'תיקון פרטים',
)
_DELETE_WORDS = (
    'delete*', 'remove*', 'cancel*', 'archive*', 'unsubscribe*', 'מחיקה', 'מחיקת', 'למחוק', 'מחק', 'מחקו', 'מוחק',
    'מוחקת', 'נמחק', 'נמחקת', 'למחיקה', 'להסיר', 'הסר', 'הסירו', 'הסרה', 'הסרת', 'מסיר', 'ביטול', 'ביטולים', 'לבטל',
    'בטל', 'בטלו', 'מבטל', 'מבטלת', 'בוטל', 'בוטלה', 'ארכיון', 'לארכב', 'ארכוב', 'להוריד מהרשימה', 'הסרה מהרשימה',
    'הסרה מרשימת',
)
# bld_85c75f5d (2026-12-13): words of an update list that are NOT an edit of a record when they stand in these phrases: a
# newsletter sign-up, news by mail/WhatsApp, the open-now marker of opening hours, Schema markup. Only the phrase is removed
# from the text the update words are read in; "סימון מוצרים שנקנו" or "עדכונים בתפריט" still count (read-only row
# m5_build_contracts bc_6065f9077a0b89b8224870de: "הרשמה לעדכונים", "סימון \"פתוח עכשיו\"", "סימון Schema").
_NON_EDIT_CONTEXT = re.compile(
    r'(?:הרשמ[הו]|הירשמו|להירשם|קבלת|קבלו|לקבל|לקבלת|מנוי)\s+(?:ל|ב)?עדכונים'
    r'|עדכונים\s+(?:ב|ל)?(?:מייל|אימייל|דוא["\u05F4]ל|וואטסאפ|טלגרם|sms|ניוזלטר|דיוור)'
    r'|סימון\s*["\u05F4\'\u05F3\u201c]?\s*(?:פתוח|סגור)\s+עכשיו(?![\wא-ת])'
    r'|סימון\s+(?:של\s+)?schema', re.I)
_HE = '\u0590-\u05FF'
_PREFIX = r'(?:ו|ש|כש|מ|ב|ל|כ|ה|וה|וב|ול|ומ|וש|שה|שב|של|שמ|מה|בה|לה|כה|וכש)?'


def _vocab_entry(word: str) -> str:
    stem = word.endswith('*')
    w = word[:-1] if stem else word
    body = re.escape(w).replace(r'\ ', r'[\s\-]+').replace("'", '[\'\u05F3]').replace('"', '["\u05F4]')
    if re.search(f'[{_HE}]', w):
        return _PREFIX + body + (f'[{_HE}]*' if stem else '')
    return body + (r'\w*' if stem else '')


def _has_any(text: str, words) -> bool:
    alts = '|'.join(_vocab_entry(w) for w in sorted(set(words), key=len, reverse=True))
    return bool(re.search(f'(?<![\\w{_HE}])(?:{alts})(?![\\w{_HE}])', text or '', re.I))


def scope_rule_text() -> str:
    """The rule acceptance_scope applies, for the generator's prompt (2026-12-17: the prompt said 'the kinds this product
    really has' while the gate makes data_update and data_delete mandatory when the approved text holds one of these words).
    Read from the same word lists; the Hebrew entries are summarised, not listed."""
    def latin(words):
        return ', '.join(sorted({w.rstrip('*') for w in words if w.isascii()}))
    return ('data_update is mandatory (the plan needs a step of that kind) when the request or the approved brief contains any of '
            f'these words or their Hebrew equivalents: {latin(_UPDATE_WORDS)}; data_delete is mandatory when it contains any of: '
            f'{latin(_DELETE_WORDS)}. Otherwise leave that kind out. ')


def _no_login(contract: Mapping[str, Any]) -> bool:
    roles = [str(r) for r in (contract.get('user_roles') or ())]
    defaults = [str(d) for d in (contract.get('defaults') or contract.get('defaults_applied') or ())]
    prompt = str(contract.get('prompt') or '')
    return ('no_login_single_user' in defaults or 'Sign-in: NONE' in prompt) and roles in ([], ['user'])


# product_architect.PRIVATE_DEFAULT: visitors of this product leave details about themselves and somebody signs in.
_PRIVATE_DEFAULT = 'private_submissions'
_MARKER_VALUE = 'pv-' + secrets.token_hex(8)         # ${marker}: the plan puts it in one such record; a new one every run
_SIGNUP_PATH = re.compile(r'sign[-_]?up|register|registration', re.I)
_LOGIN_PATH = re.compile(r'log[-_]?in|sign[-_]?in|session', re.I)
_OWN_GROUP = re.compile(r'org|company|tenant|workspace', re.I)     # a sign-up that opens a group of its own
_CLOSED_SIGNUP = re.compile(r'invit|code|token|secret|setup', re.I)      # a sign-up that needs one is not open to the public


def _keeps_private(contract: Mapping[str, Any] | None) -> bool:
    contract = contract or {}
    return _PRIVATE_DEFAULT in set(map(str, contract.get('defaults') or contract.get('defaults_applied') or ()))


def acceptance_scope(build_contract: Mapping[str, Any] | None) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(required floor, NOT_REQUIRED kinds) from the approved contract. No
    contract (lookup failed) -> the strict full floor, nothing waived."""
    if not build_contract:
        return WEB_SAAS_REQUIRED_KINDS, ()
    not_required: list[str] = []
    kinds = {str(i.get('kind')) for i in (build_contract.get('infrastructure') or ())
             if isinstance(i, Mapping) and i.get('required', True)}
    external = set(map(str, build_contract.get('required_integrations') or ())) - _NON_EXTERNAL_INTEGRATIONS
    if not (kinds & {'scheduled_http', 'outbound'} or external):
        not_required.append('integration')
    if 'prompt' in build_contract:  # the approved text is known: derive the rest from it
        text = str(build_contract.get('prompt') or '').lower()
        if _no_login(build_contract) and not _keeps_private(build_contract):      # who reads them is what sign-in is for
            not_required += ['auth', 'role']
        if not _has_any(_NON_EDIT_CONTEXT.sub(' ', text), _UPDATE_WORDS):
            not_required.append('data_update')
        if not _has_any(text, _DELETE_WORDS):
            not_required.append('data_delete')
    # A content-only website approved in the brief (no sign-in, no personal data, no external integration,
    # no storage/scheduled/outbound infrastructure) has no record to create. Only data_create is waived; data_read
    # (the content is served), responsive and api_smoke (GET on the health path; no /api/* is required) remain.
    if ('static_content_site' in set(map(str, build_contract.get('defaults') or build_contract.get('defaults_applied') or ()))
            and _no_login(build_contract) and 'integration' in not_required
            and not (kinds & {'object_storage', 'scheduled_http', 'outbound'})
            and 'prompt' in build_contract):
        # bld_2ded07f0 (2026-11-09, café landing page): a word in the approved text ("בטל", "remove"...) kept
        # data_delete required for a site that stores nothing, and the build failed "missing data_delete" with
        # every check passing. A content-only site has no records: nothing to create, change or delete.
        not_required += ['data_create', 'data_update', 'data_delete']
    # the customer took back the keeping of people's details and nothing else is known to be stored (intake/keep_none): a step that saves, changes
    # or deletes a record is not demanded. It is not "not required" either (those steps never run): a plan that has one is run and must pass.
    if 'no_details_of_people_kept' in set(map(str, build_contract.get('defaults') or build_contract.get('defaults_applied') or ())):
        waived = tuple(dict.fromkeys(not_required))
        return tuple(k for k in WEB_SAAS_REQUIRED_KINDS if k not in waived and k not in ('data_create', 'data_update', 'data_delete')), waived
    waived = tuple(dict.fromkeys(not_required))
    return tuple(k for k in WEB_SAAS_REQUIRED_KINDS if k not in waived), waived


def expects_missing(step: Mapping[str, Any]) -> bool:
    """A step that calls a path on purpose to see the server answer 404 (bld_85c75f5d, 2026-12-13: 'missing-page' called
    /no-such-page). Only a GET step of kind data_read or api_smoke that expects exactly 404 is one. The consistency gate
    does not judge its route, and it does NOT count as coverage of its kind: an app with no read route answers 404 too."""
    try:
        return (int(step.get('expect_status', 200)) == 404 and str(step.get('method') or 'GET').upper() == 'GET'
                and str(step.get('kind') or '') in ('data_read', 'api_smoke'))
    except (TypeError, ValueError):
        return False


_ALLOWED_METHODS = {'GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD'}
_WRITE_KINDS = frozenset({'data_create', 'data_update'})
_BODY_METHODS = frozenset({'POST', 'PUT', 'PATCH'})


def _empty_body(body: Any) -> bool:
    """No body at all, or an empty one: nothing for a create/update endpoint to validate and store."""
    return body is None or (isinstance(body, (str, bytes, Mapping, list, tuple)) and len(body) == 0)
_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: Mapping[str, str]
    body: bytes

    def text(self) -> str:
        return self.body.decode('utf-8', errors='replace')

    def json(self) -> Any:
        return json.loads(self.text() or 'null')


class HttpTransport(Protocol):
    def request(self, *, method: str, url: str, headers: Mapping[str, str] | None = None,
                json_body: Any = None, timeout_seconds: float = 10.0) -> HttpResponse: ...


class ForeignRedirectRefused(RuntimeError):
    """A preview answered with a redirect that leaves the origin (scheme, host, port) it was asked at.
    The client runs on the worker host, so following it would read host-local or other customers' services."""


def _origin(url):
    parts = urlparse(url)
    scheme = (parts.scheme or '').lower()
    try:
        port = parts.port
    except ValueError as exc:  # a malformed port in a Location header is a refused target, not a crash
        raise ForeignRedirectRefused(f'preview redirect refused: malformed port in {url.split("?")[0]}') from exc
    if port is None:
        port = {'http': 80, 'https': 443}.get(scheme)
    return scheme, (parts.hostname or '').lower(), port


class SameOriginRedirectHandler(urlrequest.HTTPRedirectHandler):
    """Follows a redirect only inside the origin of the request it answers; any other target is refused
    loudly. urllib already bounds the chain (max_redirections), so the loop is bounded."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urljoin(req.full_url, newurl)
        try:
            foreign = _origin(target) != _origin(req.full_url)
        except ForeignRedirectRefused:
            fp.close()
            raise
        if foreign:
            fp.close()  # urllib skips its own close of the 3xx response when this raises
            raise ForeignRedirectRefused(
                f'preview redirect refused: {req.full_url.split("?")[0]} -> {target.split("?")[0]} '
                f'(leaves origin {_origin(req.full_url)[0]}://{_origin(req.full_url)[1]}:{_origin(req.full_url)[2]})')
        return super().redirect_request(req, fp, code, msg, headers, target)


def same_origin_opener(*handlers):
    """build_opener whose redirect handler is SameOriginRedirectHandler (replaces urllib's default one)."""
    return urlrequest.build_opener(SameOriginRedirectHandler(), *handlers)


class UrllibSessionTransport:
    """Stateful stdlib HTTP client: preserves cookies across persona steps."""

    def __init__(self):
        jar = http.cookiejar.CookieJar()
        self._opener = same_origin_opener(urlrequest.HTTPCookieProcessor(jar))

    def request(self, *, method: str, url: str, headers: Mapping[str, str] | None = None,
                json_body: Any = None, timeout_seconds: float = 10.0) -> HttpResponse:
        request_headers = dict(headers or {})
        data = None
        if json_body is not None:
            data = json.dumps(json_body, ensure_ascii=False).encode('utf-8')
            request_headers.setdefault('Content-Type', 'application/json')
        req = urlrequest.Request(url, data=data, headers=request_headers, method=method)
        try:
            with self._opener.open(req, timeout=timeout_seconds) as resp:
                return HttpResponse(
                    status=int(resp.status), headers={k.lower(): v for k, v in resp.headers.items()},
                    body=resp.read(),
                )
        except urlerror.HTTPError as exc:
            return HttpResponse(
                status=int(exc.code), headers={k.lower(): v for k, v in exc.headers.items()}, body=exc.read(),
            )
        except (urlerror.URLError, TimeoutError, OSError) as exc:
            raise RuntimeError(f'preview request failed: {type(exc).__name__}: {exc}') from exc


@dataclass(frozen=True)
class AcceptanceCheckResult:
    persona_id: str
    step_id: str
    kind: str
    acceptance_ids: tuple[str, ...]
    passed: bool
    detail: str
    http_status: int | None = None
    # Repair evidence (autonomous completion §1): what was sent and what came
    # back, truncated. Synthetic test data only; never headers or cookies.
    request: str | None = None
    response_excerpt: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            'persona_id': self.persona_id, 'step_id': self.step_id, 'kind': self.kind,
            'acceptance_ids': list(self.acceptance_ids), 'passed': self.passed,
            'detail': self.detail, 'http_status': self.http_status,
            'request': self.request, 'response_excerpt': self.response_excerpt,
        }


@dataclass(frozen=True)
class AcceptanceReport:
    status: str
    release_eligible: bool
    summary: str
    checks: tuple[AcceptanceCheckResult, ...]
    covered_acceptance_ids: tuple[str, ...]
    missing_acceptance_ids: tuple[str, ...]
    covered_kinds: tuple[str, ...]
    missing_kinds: tuple[str, ...]
    runtime_logs: str | None = None
    not_required_kinds: tuple[str, ...] = ()
    not_verified_steps: tuple[str, ...] = ()
    private_records_unchecked: str | None = None       # why who reads visitors' records was not (wholly) proven; report only

    def with_runtime_logs(self, logs: str | None) -> 'AcceptanceReport':
        if logs is None:
            return self
        return replace(self, runtime_logs=str(logs)[-8000:])

    def to_dict(self) -> dict[str, Any]:
        return {
            'status': self.status, 'release_eligible': self.release_eligible, 'summary': self.summary,
            'checks': [x.to_dict() for x in self.checks],
            'covered_acceptance_ids': list(self.covered_acceptance_ids),
            'missing_acceptance_ids': list(self.missing_acceptance_ids),
            'covered_kinds': list(self.covered_kinds), 'missing_kinds': list(self.missing_kinds),
            'not_required_kinds': list(self.not_required_kinds),
            'not_verified_steps': list(self.not_verified_steps),
            'runtime_logs': self.runtime_logs,
            **({'private_records_unchecked': self.private_records_unchecked} if self.private_records_unchecked else {}),
        }


class WebSaaSAcceptanceRunner:
    def __init__(self, *, transport: HttpTransport | None = None,
                 required_kinds: Sequence[str] = WEB_SAAS_REQUIRED_KINDS,
                 timeout_seconds: float = 10.0, build_contract: Mapping[str, Any] | None = None):
        self.transport = transport or UrllibSessionTransport()
        requested = tuple(str(x).strip() for x in required_kinds if str(x).strip())
        floor, not_required = acceptance_scope(build_contract)
        self.not_required_kinds = tuple(not_required)
        # Generated metadata may ask for *more* checks, never fewer. This
        # deterministic floor prevents model output from weakening M5 acceptance.
        self.required_kinds = tuple(k for k in dict.fromkeys((*floor, *requested)) if k not in not_required)
        self.timeout_seconds = float(timeout_seconds)
        self.keeps_private = _keeps_private(build_contract)

    def verify(self, preview: Mapping[str, Any], contract: Any,
               personas: Sequence[Mapping[str, Any]]) -> AcceptanceReport:
        base_url = str(preview.get('preview_url') or '').strip().rstrip('/')
        if not base_url.startswith(('https://', 'http://')):
            return self._invalid('preview has no routable http(s) URL')
        contract_ids = _contract_acceptance_ids(contract)
        if not contract_ids:
            return self._invalid('contract has no acceptance IDs')

        validation_error = _validate_plan(personas, contract_ids)
        if validation_error:
            return self._invalid(validation_error, missing_ids=contract_ids)

        checks: list[AcceptanceCheckResult] = []
        passed_ids: set[str] = set()
        passed_kinds: set[str] = set()
        variables: dict[str, Any] = {}
        not_verified: list[str] = []
        first, marked, reads, shown_back = None, None, [], False    # the plan's first sign-up and first marked record

        for persona in personas:
            persona_id = str(persona.get('id') or '').strip()
            for raw_step in persona.get('steps', ()):
                step = copy.deepcopy(dict(raw_step))
                step_id = str(step['id'])
                kind = str(step['kind'])
                acceptance_ids = tuple(str(x) for x in step.get('acceptance_ids', ()))
                if kind in self.not_required_kinds:
                    # NOT_REQUIRED for this build: never executed, never counted.
                    not_verified.append(f'{persona_id}:{step_id}')
                    continue
                request_text = None
                try:
                    method = str(step.get('method', 'GET')).upper()
                    path = _resolve(step.get('path', '/'), variables)
                    request_text = f'{method} {path}'
                    if step.get('json') is not None:
                        request_text += ' ' + json.dumps(_resolve(step.get('json'), variables), ensure_ascii=False)[:600]
                    if not isinstance(path, str) or not path.startswith('/') or path.startswith('//'):
                        raise ValueError('path must be a relative absolute-path beginning with one /')
                    headers = _resolve(step.get('headers') or {}, variables)
                    body = _resolve(step.get('json'), variables)
                    timeout = float(step.get('timeout_seconds', self.timeout_seconds))
                    if step.get('concurrent'):
                        # T8: N identical requests at the same instant; the SERVER must accept exactly
                        # expect_accepted of them and refuse the rest (a UI that blocks double clicks proves nothing).
                        resp, detail = _concurrent(self.transport, step, method=method, url=base_url + path,
                                                   headers=headers, body=body, timeout=timeout)
                    else:
                        if self.keeps_private and marked and method == 'GET' and _MARKER_VALUE not in path \
                                and '${' not in str(step.get('path')).partition('?')[2]:     # no token of the plan's in the query
                            reads.append(path)               # asked again below by others, however this one is answered
                        resp = self.transport.request(
                            method=method, url=base_url + path, headers=headers, json_body=body,
                            timeout_seconds=timeout,
                        )
                        for key in ('expect_text_contains', 'expect_json_contains'):
                            if '${marker}' in json.dumps(step.get(key), ensure_ascii=False):
                                step[key] = json.loads(json.dumps(step[key]).replace('${marker}', _MARKER_VALUE))
                        detail = _assert_response(step, resp)
                    _capture(step.get('capture') or {}, resp, variables)
                    passed = True
                    if kind == 'data_create' and '${marker}' in json.dumps(step.get('json'), ensure_ascii=False):
                        marked = marked or step
                    elif (first is None and method == 'POST' and _SIGNUP_PATH.search(path) and isinstance(body, Mapping)
                          and any('pass' in str(k).lower() for k in body)
                          and not any(_CLOSED_SIGNUP.search(str(k)) or _OWN_GROUP.search(str(k)) for k in body)):
                        first = (body, resp)                 # in an empty product this is the first account there is
                    elif method == 'GET' and path in reads and _shows_marker(resp):
                        shown_back = True
                    passed_ids.update(acceptance_ids)
                    if not expects_missing(step):
                        passed_kinds.add(kind)
                except Exception as exc:
                    resp = locals().get('resp')
                    detail = f'{type(exc).__name__}: {exc}'
                    passed = False
                excerpt = None
                if not passed and 'resp' in locals() and resp is not None:
                    try:
                        excerpt = resp.text()[:500]
                    except Exception:
                        excerpt = None
                checks.append(AcceptanceCheckResult(
                    persona_id=persona_id, step_id=step_id, kind=kind,
                    acceptance_ids=acceptance_ids, passed=passed, detail=detail,
                    http_status=(getattr(resp, 'status', None) if 'resp' in locals() else None),
                    request=request_text, response_excerpt=excerpt,
                ))
                if 'resp' in locals():
                    del resp

        unchecked = None
        if self.keeps_private:
            extra, unchecked = self._private_records(base_url, personas, first, marked, reads, shown_back, variables)
            checks.extend(extra)

        missing_ids = tuple(sorted(contract_ids - passed_ids))
        missing_kinds = tuple(sorted(set(self.required_kinds) - passed_kinds))
        failed_count = sum(1 for x in checks if not x.passed)
        passed = bool(checks) and failed_count == 0 and not missing_ids and not missing_kinds
        if passed:
            summary = f'behavioral acceptance passed: {len(checks)} checks, {len(passed_ids)} acceptance IDs'
        else:
            parts = [f'{failed_count} failed check(s)']
            if missing_ids:
                parts.append('missing acceptance coverage: ' + ','.join(missing_ids))
            if missing_kinds:
                parts.append('missing required behavior kinds: ' + ','.join(missing_kinds))
            summary = '; '.join(parts)
        return AcceptanceReport(
            status='PASS' if passed else 'FAIL', release_eligible=passed, summary=summary,
            checks=tuple(checks), covered_acceptance_ids=tuple(sorted(passed_ids)),
            missing_acceptance_ids=missing_ids, covered_kinds=tuple(sorted(passed_kinds)),
            missing_kinds=missing_kinds, not_required_kinds=self.not_required_kinds,
            not_verified_steps=tuple(not_verified), private_records_unchecked=unchecked,
        )

    def _new_account(self, base_url: str, personas):
        """(client, headers) of an account nobody invited, made through the plan's own public sign-up step; None when the
        plan has none or the product refused it."""
        signup = _account_step(personas, _SIGNUP_PATH)
        if signup is None or any(_CLOSED_SIGNUP.search(str(k)) for k in signup['json']):
            return None
        tag = secrets.token_hex(4)

        def own(body):
            out = dict(body)
            for key in out:
                low = str(key).lower()
                if 'mail' in low:
                    out[key] = f'private-{tag}@example.com'
                elif low in ('user', 'username', 'user_name', 'login'):
                    out[key] = f'private{tag}'
                elif 'pass' in low:
                    out[key] = f'Private-Check-{tag}!'
                elif _OWN_GROUP.search(low):
                    out[key] = f'private-{tag}'
            return out
        try:
            client = type(self.transport)()
            body = own(_resolve(signup['json'], {}))
            answer = client.request(method='POST', url=base_url + _resolve(signup.get('path'), {}), json_body=body,
                                    timeout_seconds=self.timeout_seconds)
            if answer.status >= 400:
                return None
            headers = _bearer(answer)
            login = _account_step(personas, _LOGIN_PATH)
            if not headers and not answer.headers.get('set-cookie') and login is not None:
                again = {k: body.get(k, v) for k, v in own(_resolve(login['json'], {})).items()}
                headers = _bearer(client.request(method='POST', url=base_url + _resolve(login.get('path'), {}),
                                                 json_body=again, timeout_seconds=self.timeout_seconds))
            return client, headers
        except Exception:           # a sign-up that needs a captured value, or a transport with no second client
            return None

    def _account_of(self, base_url: str, personas, first):
        """(client, headers) of an account a sign-up step of the plan already made: nothing new is registered."""
        body, answer = first
        client = type(self.transport)()
        headers = _bearer(answer)
        cookie = str(answer.headers.get('set-cookie') or '').split(';')[0]
        if not headers and cookie:
            headers = {'Cookie': cookie}
        login = _account_step(personas, _LOGIN_PATH)
        if not headers and login is not None:
            again = {k: body.get(k, v) for k, v in _resolve(login['json'], {}).items()}
            try:
                headers = _bearer(client.request(method='POST', url=base_url + _resolve(login.get('path'), {}),
                                                 json_body=again, timeout_seconds=self.timeout_seconds))
            except Exception:
                return None
        return client, headers

    def _strangers_record(self, base_url: str, marked, variables, later) -> str | None:
        """One more record with a mark of its own, sent after the plan by nobody, else by the new account: the plan's own
        record may have been sent in the first account's session."""
        value = 'private-record-' + secrets.token_hex(6)
        for client, headers in ((type(self.transport)(), {}), *(() if later is None else (later,))):
            try:
                body = json.loads(json.dumps(marked.get('json')).replace('${marker}', value))
                answer = client.request(method='POST', url=base_url + _resolve(marked.get('path'), variables),
                                        headers=headers, json_body=_resolve(body, variables),
                                        timeout_seconds=self.timeout_seconds)
            except Exception:
                return None
            if answer.status < 400:
                return value
        return None

    def _private_records(self, base_url: str, personas, first, marked, reads, shown_back: bool, variables):
        """(checks, why not wholly checked). The addresses the plan reads after it left a marked record are asked again by
        the platform itself, with no session, as an account it registers now and as the plan's first account. All of it
        after the plan, so no step of the plan meets an account it did not make. Only a mark that IS shown fails: a plan
        that lacks the steps is reported, not failed, because nothing says how a product makes its administrator, so a
        correct product may have none that the plan can sign in as."""
        if not marked:
            return [], 'no data_create step of the plan puts ${marker} in the record it creates'
        if not reads:
            return [], 'no GET step comes after the record with ${marker}'
        later = self._new_account(base_url, personas)
        oldest = self._account_of(base_url, personas, first) if first is not None else None
        other = self._strangers_record(base_url, marked, variables, later) if oldest is not None else None
        out = []

        def shown(path, account, value=_MARKER_VALUE):
            client, headers = account
            try:
                answer = client.request(method='GET', url=base_url + path, headers=headers,
                                        timeout_seconds=self.timeout_seconds)
            except Exception:
                return None
            return answer.status if _shows_marker(answer, value) else None

        def add(name, path, status, why):
            out.append(AcceptanceCheckResult(
                persona_id='private_records', step_id=name, kind='private_records', acceptance_ids=(), passed=status is None,
                detail=('not shown' if status is None else why + '. This request is sent by the platform, not by the plan: '
                        'fix the app, so that only the administrator and the people the request names read what another '
                        'person left'), http_status=status, request=f'GET {path}'))
        for n, path in enumerate(list(dict.fromkeys(reads))[:5], 1):
            tail = f'_{n}' if n > 1 else ''
            add('private_records_no_session' + tail, path, shown(path, (type(self.transport)(), {})),
                'what a visitor left is shown to a request with no session')
            if later is not None:
                add('private_records_new_account' + tail, path, shown(path, later),
                    'an account that was just registered reads what another person left')
            if other is not None:
                add('private_records_first_account' + tail, path, shown(path, oldest, other),
                    'the first account that registered reads what another person left: public sign-up must never make an '
                    'administrator')
        missing = []
        if not shown_back:
            missing.append('no step was shown the marked record, so the administrator reading it is not proven')
        if later is None:
            missing.append('the plan has no public sign-up step that answered, so no new account was tried')
        if other is None:
            missing.append('the first registered account was not tried')
        return out, '; '.join(missing) or None

    def _invalid(self, summary: str, *, missing_ids: set[str] | None = None) -> AcceptanceReport:
        return AcceptanceReport(
            status='FAIL', release_eligible=False, summary=summary, checks=(),
            covered_acceptance_ids=(), missing_acceptance_ids=tuple(sorted(missing_ids or ())),
            covered_kinds=(), missing_kinds=tuple(sorted(self.required_kinds)), runtime_logs=None,
        )


def _contract_acceptance_ids(contract: Any) -> set[str]:
    acceptance = getattr(contract, 'acceptance', None)
    if acceptance is not None:
        return {str(getattr(x, 'id', '')).strip() for x in acceptance if str(getattr(x, 'id', '')).strip()}
    if isinstance(contract, Mapping):
        raw = contract.get('acceptance', ())
        ids = set()
        for item in raw:
            if isinstance(item, Mapping):
                aid = str(item.get('id') or '').strip()
            else:
                aid = str(item).strip()
            if aid:
                ids.add(aid)
        return ids
    return set()


def _bad_json_path_key(expected: Any) -> str | None:
    """The first path-shaped key of an expect_json_contains value that does not parse, with the reason."""
    if isinstance(expected, Mapping):
        for k, v in expected.items():
            if isinstance(k, str) and _is_path_key(k):
                why = _path_key_error(k)
                if why:
                    return why
            found = _bad_json_path_key(v)
            if found:
                return found
    elif isinstance(expected, list):
        for item in expected:
            found = _bad_json_path_key(item)
            if found:
                return found
    return None


def _validate_plan(personas: Sequence[Mapping[str, Any]], contract_ids: set[str]) -> str | None:
    if not isinstance(personas, Sequence) or isinstance(personas, (str, bytes)) or not personas:
        return 'acceptance personas must be a non-empty array'
    seen_steps: set[str] = set()
    for persona in personas:
        if not isinstance(persona, Mapping) or not str(persona.get('id') or '').strip():
            return 'every acceptance persona requires an id'
        steps = persona.get('steps')
        if not isinstance(steps, Sequence) or isinstance(steps, (str, bytes)) or not steps:
            return f'persona {persona.get("id")!r} has no steps'
        for step in steps:
            if not isinstance(step, Mapping):
                return 'acceptance step must be an object'
            step_id = str(step.get('id') or '').strip()
            kind = str(step.get('kind') or '').strip()
            method = str(step.get('method', 'GET')).upper()
            ids = tuple(str(x).strip() for x in step.get('acceptance_ids', ()) if str(x).strip())
            if not step_id or step_id in seen_steps:
                return 'acceptance step ids must be non-empty and unique'
            seen_steps.add(step_id)
            if not kind:
                return f'step {step_id} requires kind'
            if method not in _ALLOWED_METHODS:
                return f'step {step_id} uses unsupported HTTP method {method}'
            if not ids:
                return f'step {step_id} must reference contract acceptance_ids'
            if 'concurrent' in step:
                n = step.get('concurrent')
                if not isinstance(n, int) or isinstance(n, bool) or not 2 <= n <= 5:
                    return f'step {step_id}: concurrent must be an integer from 2 to 5'
                if method not in {'POST', 'PUT', 'PATCH'}:
                    return f'step {step_id}: concurrent applies to POST, PUT or PATCH'
                accepted = step.get('expect_accepted', 1)
                if not isinstance(accepted, int) or isinstance(accepted, bool) or not 0 <= accepted <= n:
                    return f'step {step_id}: expect_accepted must be an integer from 0 to concurrent'
                if accepted == 0 and ('expect_text_contains' in step or 'expect_json_contains' in step):
                    return (f'step {step_id}: expect_text_contains / expect_json_contains apply to accepted responses, '
                            'and expect_accepted is 0')
            if kind in _WRITE_KINDS and method in _BODY_METHODS and _empty_body(step.get('json')):
                # Live run 1 (bld_15f930f7, 2026-10-22): a data_create step POSTed with no body, the app rightly
                # answered 400, and a correct app could never pass. Refused here, before any request is sent.
                return (f'step {step_id} ({kind}) sends {method} {step.get("path", "/")} without a json body: a '
                        f'{kind} step must send, in "json", the data the endpoint needs, valid under the approved '
                        'rules (for dates use ${today} or ${date_plus_N})')
            unknown = sorted(set(ids) - contract_ids)
            if unknown:
                return f'step {step_id} references unknown acceptance id(s): {",".join(unknown)}'
    return None


_DATE_VAR = re.compile(r'^date_(plus|minus)_(\d{1,4})$')


def _builtin_variable(key: str) -> str | None:
    """Dates relative to the day the plan runs: ${today}, ${date_plus_7},
    ${date_minus_1}. Paid build bld_2be07937 (2026-10-09): a plan with a fixed
    date went stale, the app rightly refused it, and repair tried to special-
    case the test data instead."""
    import datetime
    today = datetime.date.today()
    if key == 'today':
        return today.isoformat()
    if key == 'marker':
        return _MARKER_VALUE
    m = _DATE_VAR.match(key)
    if m:
        days = int(m.group(2)) * (1 if m.group(1) == 'plus' else -1)
        return (today + datetime.timedelta(days=days)).isoformat()
    return None


def _account_step(personas, path: re.Pattern):
    for persona in personas:
        for step in persona.get('steps', ()):
            body = step.get('json')
            if (str(step.get('method') or 'GET').upper() == 'POST' and step.get('kind') != 'data_create'
                    and path.search(str(step.get('path') or '')) and isinstance(body, Mapping)
                    and any('pass' in str(k).lower() for k in body)):
                return step
    return None


def _bearer(response) -> dict:
    try:
        data = response.json()
    except ValueError:
        return {}
    for item in (data, *(data.values() if isinstance(data, Mapping) else ())):
        if isinstance(item, Mapping):
            for key in ('token', 'access_token'):
                if isinstance(item.get(key), str) and item[key]:
                    return {'Authorization': 'Bearer ' + item[key]}
    return {}


def _shows_marker(response, value: str = _MARKER_VALUE) -> bool:
    return 200 <= response.status < 300 and _text_contains(response.text(), value)


def _resolve(value: Any, variables: Mapping[str, Any]) -> Any:
    if isinstance(value, str):
        def sub(match):
            key = match.group(1)
            if key in variables:
                return str(variables[key])
            builtin = _builtin_variable(key)
            if builtin is None:
                raise ValueError(f'unresolved acceptance variable {key}')
            return builtin
        return _VAR.sub(sub, value)
    if isinstance(value, list):
        return [_resolve(x, variables) for x in value]
    if isinstance(value, tuple):
        return tuple(_resolve(x, variables) for x in value)
    if isinstance(value, dict):
        return {str(k): _resolve(v, variables) for k, v in value.items()}
    return value


def _concurrent(transport, step: Mapping[str, Any], *, method: str, url: str, headers, body, timeout: float):
    """T8 (founder 2026-10-21): fire `concurrent` identical requests released by one barrier. Exactly
    `expect_accepted` (default 1) must answer `expect_status` (default 200) and every other one
    `expect_conflict_status` (default 409). Returns (an accepted response for capture, detail)."""
    import threading
    n = int(step['concurrent'])
    accepted_status = int(step.get('expect_status', 200))
    conflict_status = int(step.get('expect_conflict_status', 409))
    want = int(step.get('expect_accepted', 1))
    barrier = threading.Barrier(n)
    results: list = [None] * n

    def fire(i):
        try:
            barrier.wait(timeout=timeout)
            results[i] = transport.request(method=method, url=url, headers=headers, json_body=body,
                                           timeout_seconds=timeout)
        except Exception as exc:                       # a crash or a dropped connection is an outcome too
            results[i] = exc

    threads = [threading.Thread(target=fire, args=(i,), daemon=True) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout * 2 + 5)
    statuses = [getattr(r, 'status', type(r).__name__) for r in results]
    ok = [r for r in results if getattr(r, 'status', None) == accepted_status]
    refused = [r for r in results if getattr(r, 'status', None) == conflict_status]
    if len(ok) != want or len(ok) + len(refused) != n:
        raise AssertionError(f'{n} concurrent {method} requests: expected exactly {want} x HTTP {accepted_status} and '
                             f'the rest HTTP {conflict_status}, got {statuses} (the server must lock and check the '
                             'overlap inside one transaction; blocking in the page is not enough)')
    # Matt on #106: the ordinary response contract holds for EVERY accepted response (status, expect_text_contains,
    # expect_json_contains), not only the first one's JSON. With expect_accepted 0 the plan validator refuses those
    # assertions (there is no accepted response to hold them), so nothing is ever silently skipped.
    for i, r in enumerate(ok):
        try:
            _assert_response(step, r)
        except AssertionError as exc:
            raise AssertionError(f'accepted response {i + 1} of {len(ok)}: {exc}') from None
    return (ok[0] if ok else refused[0]), f'{n} concurrent requests: {statuses} (exactly {want} accepted, each matched)'


def _assert_response(step: Mapping[str, Any], response: HttpResponse) -> str:
    expected_status = int(step.get('expect_status', 200))
    if response.status != expected_status:
        raise AssertionError(f'expected HTTP {expected_status}, got {response.status}')
    if 'expect_text_contains' in step:
        # A string, or a list/tuple of strings that must ALL appear. Paid run 39377332673 (2026-10-20): the plan gave
        # ['viewport', 'width=device-width'], the old str() searched for the Python repr of the list, and a page that
        # had both strings failed three repair rounds.
        wanted = step['expect_text_contains']
        needles = [str(x) for x in wanted] if isinstance(wanted, (list, tuple)) else [str(wanted)]
        if not needles or not all(needles):
            raise AssertionError('expect_text_contains is empty: quote the text the page must show')
        body = response.text()
        missing = [n for n in needles if not _text_contains(body, n)]
        if missing:
            raise AssertionError(f'response text missing {missing[0]!r}' if len(needles) == 1
                                 else f'response text missing {missing!r} (all of {needles!r} must appear)')
    if 'expect_json_contains' in step:
        actual = response.json()
        expected = step['expect_json_contains']
        if not _json_contains(actual, expected):
            hint = _bad_json_path_key(expected)
            raise AssertionError(f'JSON response does not contain expected subset {expected!r}'
                                 + (f' (key {hint})' if hint else ''))
    return f'HTTP {response.status} matched expectations'


def _text_contains(text: str, needle: str) -> bool:
    """Literal match, or match in the decoded JSON body: a JSON API may send
    Hebrew as \\u05d4 escapes (paid build bld_2e55113c, 2026-10-09: the
    conflict message was present but escaped and the check failed)."""
    if needle in text:
        return True
    try:
        decoded = json.loads(text)
    except (ValueError, TypeError):
        return False
    return needle in json.dumps(decoded, ensure_ascii=False)


def _json_contains(actual: Any, expected: Any) -> bool:
    if isinstance(expected, Mapping):
        if not expected:                    # {} says "an object", as before: never null, a list, a string or a number
            return isinstance(actual, Mapping)
        return all(_key_contains(actual, k, v) for k, v in expected.items())
    if isinstance(expected, list):
        return isinstance(actual, list) and all(any(_json_contains(item, wanted) for item in actual) for wanted in expected)
    return actual == expected


def _key_contains(actual: Any, key: Any, wanted: Any) -> bool:
    """One key of an expect_json_contains object. A literal key of the response wins. Otherwise a path-shaped key
    ('[0].points', 'items[0].id', '$.a.b': the forms `capture` accepts and the plan prompt teaches) is resolved
    through the response with the same walker as `capture`. Rehearsal run 47589486113 (2026-12-06): a correct app
    failed step s_standings because '[0].points' was compared as a literal key, and plan_floor then protected the false
    assertion. A path that does not resolve is NOT contained: no silent pass."""
    if isinstance(actual, Mapping) and key in actual:
        return _json_contains(actual[key], wanted)
    if not isinstance(key, str) or not _is_path_key(key) or _path_key_error(key) is not None:
        return False
    try:
        value = _resolve_path(actual, key)
    except _PathMissing:
        return False
    return _json_contains(value, wanted)


class _PathMissing(LookupError):
    pass


def _is_path_key(key: str) -> bool:
    """True for a key written as a path: it holds '.', '[' or ']'; a '$' counts only as the '$.' or '$[' prefix
    (a bare '$foo' is a literal key and never resolves as 'foo')."""
    if key.startswith('$'):
        return key.startswith(('$.', '$['))
    return any(ch in key for ch in '.[]')


def _path_key_error(key: str) -> str | None:
    """None when the path-shaped key parses exactly (the same tokens as `capture`, no white space around a segment),
    else why not."""
    path = key
    if path.startswith('$'):
        path = path[1:].lstrip('.')
    clean = _PATH_FULL.match(path) and all(
        m.group(2) is None or m.group(2) == m.group(2).strip() for m in _CAPTURE_TOKEN.finditer(path))
    if not clean:
        return (f'{key!r} looks like a path into the response but does not parse: use "[0].points", '
                '"items[0].id", "items.0.id" or "data.total" (no empty or doubled dots, no spaces around a name, '
                'brackets hold an integer)')
    return None


def _resolve_path(data: Any, dotted_path: str) -> Any:
    """Walk `data` along a capture-style path; raise _PathMissing when a step is absent."""
    current = data
    for part in _capture_parts(str(dotted_path)):
        if isinstance(part, _DigitKey) and isinstance(current, list):
            part = int(part)
        if isinstance(part, int):
            if not isinstance(current, list) or not -len(current) <= part < len(current):
                raise _PathMissing(dotted_path)
            current = current[part]
            continue
        if not isinstance(current, Mapping) or part not in current:
            raise _PathMissing(dotted_path)
        current = current[part]
    return current


def _capture(capture: Mapping[str, str], response: HttpResponse, variables: dict[str, Any]) -> None:
    if not capture:
        return
    data = response.json()
    for variable, dotted_path in capture.items():
        try:
            variables[str(variable)] = _resolve_path(data, str(dotted_path))
        except _PathMissing:
            raise AssertionError(f'capture path {dotted_path!r} missing from response') from None


_PATH_FULL = re.compile(r'^(?:\[-?\d+\]|[^.\[\]]+)(?:\.[^.\[\]]+|\.?\[-?\d+\])*$')
_CAPTURE_TOKEN = re.compile(r'\[(-?\d+)\]|([^.\[\]]+)')


def _capture_parts(dotted_path: str) -> list:
    """Split a capture path into keys and list indexes.

    Founder build bld_ca727ba7 (2026-11-08): GET /api/classes returned a JSON
    array whose first item had id 1, the plan captured '[0].id', and the old
    resolver only walked object keys, so a correct app failed A2-A4. Accepted
    forms: '[0].id', 'items[0].id', 'items.0.id', '$.items[0].id', 'id'.
    A digit-only segment indexes a list only when the current value is a list
    (an object key '0' still works, see _capture)."""
    path = dotted_path.strip()
    if path.startswith('$'):
        path = path[1:].lstrip('.')
    parts: list = []
    for m in _CAPTURE_TOKEN.finditer(path):
        if m.group(1) is not None:
            parts.append(int(m.group(1)))
        else:
            seg = m.group(2).strip()
            if seg:
                parts.append(_DigitKey(seg) if seg.lstrip('-').isdigit() else seg)
    return parts


class _DigitKey(str):
    """A dotted segment like '0': an index into a list, or the key '0' of an object."""
