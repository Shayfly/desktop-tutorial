from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
import re
from typing import Iterable

from .agents_registry import MasterAgentsRegistry, build_canonical_agents_registry
from .build_contract import persistence_fields
from .build_contract import (
    BuildContract,
    BuildContractStatus,
    ClarificationQuestion,
    CostEnvelopeReference,
    InfrastructureRequirement,
    sha256_fingerprint,
)
from .capability_registry import CapabilityRegistry
from .product_spec import AcceptanceCriterion, ProductSpec, Requirement
from .skills_registry import MasterSkillsRegistry, build_canonical_skills_registry
from .infrastructure_registry import MANAGED_WEB_SAAS_V1, SELF_CONTAINED_WEB_V1
from .universal_brain import OmniUniversalBrain
from .owner_access import enabled as owner_access_enabled
from .intent_terms import asks_sign_in, orders_taken, paid_elsewhere, has_exact_word, has_hebrew_word, has_lead, lead_form, shop_orders, technician_works

# Self-contained profile floor (decision 2026-10-07 #27, consistent with the
# stdlib-only dependency policy #25): real embedded persistence, verified by
# tests, never presented as managed infrastructure.
_SELF_CONTAINED_DATA = (
    "Business records persist in an embedded SQLite database file (directory from the DATA_DIR "
    "environment variable, otherwise a writable temporary directory) and are read back by later "
    "requests and by a fresh application instance"
)
_SELF_CONTAINED_STACK = ("Python standard library", "SQLite (sqlite3)", "Web UI served by the app")

# Founder principle 2026-10-07: capabilities are demand-driven, not
# product-family defaults. A generated product gets platform-managed
# infrastructure only for what the product itself asks for. This is generated
# *product* infrastructure; 148AI's own artifact storage (R2) is a platform
# requirement and never adds object storage to the product.
_MANAGED_DB_TERMS = ("postgres", "postgresql", "mysql", "mariadb", "sql server", "managed database",
                     "production database", "פוסטגרס", "מסד נתונים מנוהל")
# 2026-11-10: shared Hebrew-aware vocabulary (whole words + prefixes). "העלאת מחירים" (a price rise) was an upload and
# "פתוח כל יום" (opening hours) was a scheduled job.
from .vocabulary import (OUTBOUND_ACTION_WORDS as _OUTBOUND_ACTION_TERMS, OUTBOUND_CHANNEL_WORDS as _OUTBOUND_TERMS,  # noqa: E402
                         UPLOAD_WORDS as _UPLOAD_TERMS, has_any as _has_any, schedule_words as _schedule_words)

# Contact details such as "email: contact@example.org" are not an outbound
# sending service. Preserve explicitly requested email notifications, marketing,
# SMS or webhook delivery; never silently remove a capability the planner has
# already marked required.

# 2026-12-06: an e-mail word is not a request to SEND in three roles, so those words are removed before the check
# reads the brief (production builds bld_1fbc7773e2b64cb594189abe4ddf4d79 and bld_5ec116055c92465ba340cbe1d9a3cde4
# stopped with outbound=NOT_CONFIGURED: "אימייל: hello@..." plus, sections away, "וואטסאפ לשליחת האישור"):
#   (a) a contact label with its address ("Email: x@y", "מייל - x@y") and any bare address or URL;
#   (b) a mailto link ("אימייל כקישור mailto");
#   (c) a visitor's input field ("שדה אימייל", "email field"): collecting an address is storage, not delivery.
# Everything else is read exactly as before.
# A word glued to the front ("sendemail:") is not the e-mail word; the quote may be a typographic gershayim.
_MAIL_CORE = r"(?:e-?mail|אימייל|מייל|דוא[\"\u05f4]ל|דואל)"
_MAIL_WORD = r"(?<![\w\u0590-\u05FF])" + _MAIL_CORE
# The patterns are linear on a long token: the bare address starts only at the beginning of a token (or after : or an
# arrow) and its local part cannot contain them ("notification:owner@x.com" keeps its word), a label's address part is
# bounded, and every optional run between words is bounded. A token ends at a dash, and at , or ; when a letter follows
# ("a@b.com,send a confirmation") and at an ideographic full stop, so a word glued to it stays a word.
_TAIL = r"(?:[^\s,;\u2013\u2014\u3002\uff01\uff1f]|[,;](?![A-Za-z\u0590-\u05FF]))+"
# What may stand between the e-mail word and the colon of a contact label; "Email booking confirmations to:" is a
# request to send, not a label.
_LABEL_WORDS = r"(?:\s+(?:address|us|contact|inquiries|enquiries|ליצירת\s+קשר|לפניות|לבירורים|כתובת)){0,3}"
_ADDRESS_OR_URL = (
    re.compile(r"(?:https?://|www\.)" + _TAIL),
    re.compile(r"(?<![^\s:\u2192>])[^\s@:\u2192>]*@" + _TAIL),
)
_NOT_DELIVERY_ROLES = (
    _ADDRESS_OR_URL[0],
    re.compile(r"\*{0,2}" + _MAIL_WORD + _LABEL_WORDS + r"\*{0,2}\s*[:\-\u2013\u2014]\*{0,2}\s*[^\s@]{0,200}@" + _TAIL),
    re.compile(_MAIL_WORD + r"\s+(?:us|me)\s+at\s+[^\s@]{0,200}@(?>" + _TAIL + r")(?=\s*(?:$|[.!?,;)]|(?:or|and|for|if)\b))"),
    re.compile(r"(?:" + _MAIL_WORD + r"\s+)?(?:כקישור|כלינק|as a link|link)\s+mailto|mailto:\S*"),
    _ADDRESS_OR_URL[1],
    re.compile(r"(?:שדה|שדות)\s+(?:ה)?" + _MAIL_CORE + r"|" + _MAIL_WORD + r"\s+(?:field|input)s?\b"),
)
_VISITOR_FIELD = _NOT_DELIVERY_ROLES[-1]
# the lookbehind keeps a long run of full stops from being tried from every position (linear, not quadratic)
_SENTENCE_BREAK = re.compile(r"((?<![.!?])[.!?]+)(\s+)|(\n)")
# A full stop after one of these does not end a sentence ("e.g.", "9 a.m.", "Dr.", "וכו'", "לדוג'").
_ABBREVIATIONS = frozenset((
    "e.g", "i.e", "etc", "approx", "dr", "mr", "mrs", "ms", "prof", "no", "vs", "inc", "ltd", "co", "st", "jr", "sr",
    "a.m", "p.m", "וכו'", "וכו׳", "וכו", "וכד'", "וכד׳", "וכד", "לדוג'", "לדוג׳", "לדוג", "למשל", "כו'",
))
_VERSION = re.compile(r"^v\d+$")
_DOTTED = re.compile(r"^[^\W\d_](?:\.[^\W\d_])+$")
_SENDING_RULE = re.compile(r"(?:לקבל|קבלת|יישלח|נשלח|subscribe|receive|weekly|שבועי)"
                           r"[^.!?\n]{0,140}(?:למייל|באימייל|אימייל|מייל|email|e-mail)")
_SENDING_ANYWHERE = ("webhook", "newsletter", "push notification", "sms", "וובהוק", "ניוזלטר")


def _is_abbreviation(text: str, start: int, end: int) -> bool:
    """Whether the full stop at text[start:end] belongs to an abbreviation, a one-letter initial, a dotted
    abbreviation ("a.m", "כ.ה"), a link ("www.x.com.") or a version ("v2"). (The text is case-folded here, so case cannot tell.)"""
    token = text[max(0, start - 40):start].split()[-1:] or [""]
    token = token[0].casefold().strip("(\"'[")
    if text[start:end].rstrip() != "." and not text[start:end].startswith("."):
        return False
    return ("/" in token or token.startswith("www.") or token in _ABBREVIATIONS or _DOTTED.match(token) is not None or (len(token) == 1 and token.isalpha())
            or _VERSION.match(token) is not None)


def _sentences(text: str) -> list[str]:
    """Alternating sentences and separators. A sentence ends at a line end, or at . ! ? followed by white space unless
    the full stop belongs to an abbreviation; the separators are kept so that joining the list gives the text."""
    parts, pos = [], 0
    for m in _SENTENCE_BREAK.finditer(text):
        if m.group(3):
            parts += [text[pos:m.start()], "\n"]
        elif m.group(1) == "." and _is_abbreviation(text, m.start(), m.end()):
            continue
        else:
            parts += [text[pos:m.end(1)], m.group(2)]
        pos = m.end()
    parts.append(text[pos:])
    return parts


def _asks_to_send(sentence: str) -> bool:
    """Whether one sentence is a request to send, read as the check below reads it, but with its addresses and links
    removed first (the "send" in "send@x.com" is a name, not a request). A newsletter, sms or webhook word counts even
    inside an address or a link, as it always did."""
    if any(term in sentence for term in _SENDING_ANYWHERE):
        return True
    for pattern in _ADDRESS_OR_URL:
        sentence = pattern.sub(" ", sentence)
    return _has_any(sentence, _OUTBOUND_ACTION_TERMS) or bool(_SENDING_RULE.search(sentence))


def _without_non_delivery_email(low: str) -> str:
    """The brief with its e-mail words that are not a request to send removed, sentence by sentence.

    Only a sentence that asks for no sending, and whose neighbours (the sentence or line before and after) ask for none either, is touched, so the sentence "Email: x@y.com - send confirmations" and a
    request in another sentence are read exactly as before. The separators are kept, so every window of the check
    below is bounded where it was. Removed text becomes "." (a link may swallow the full stop that ended its sentence)."""
    parts = _sentences(low)
    sends = [_asks_to_send(part) for part in parts[::2]]
    for n in range(0, len(parts), 2):
        k = n // 2
        # a role is not a delivery only when neither its own sentence nor the one before or after it asks to send
        if not (sends[k] or (k > 0 and sends[k - 1]) or (k + 1 < len(sends) and sends[k + 1])):
            for role in _NOT_DELIVERY_ROLES:
                parts[n] = role.sub(".", parts[n])
    return "".join(parts)


_NEGATION_ALONE = re.compile(r"^\W*(?:בלי|ללא|אין|no|without)\W*$", re.I)


def _negated_by_line(text: str, strip_negated) -> str:
    """The brief with its lines, each line negation-stripped alone (a line about not having a login must not take the
    next line with it); a line that is only a negation word ("בלי", "No", "Without:") negates the line after it, and
    after "Without:" the list lines under it."""
    lines, out, n = (text or "").split("\n"), [], 0
    while n < len(lines):
        line = lines[n]
        if _NEGATION_ALONE.match(line) and n + 1 < len(lines):
            joined = line.strip().rstrip(":") + " " + lines[n + 1].strip()
            n += 2
            while line.strip().endswith(":") and n < len(lines) and lines[n].lstrip().startswith(("-", "*", "\u2022")):
                joined += " " + lines[n].strip()
                n += 1
            out.append(strip_negated(joined))
        else:
            out.append(strip_negated(line))
            n += 1
    return "\n".join(out)


def _with_lines(text: str) -> str:
    """The text the check reads, case-folded, with a line that goes on in lower case ("Send the confirmation" / "to the
    email field") joined to the one before it. compile() collapses the white space of the brief before it detects
    anything, so it passes the brief with its lines here as `lined`."""
    return re.sub(r"\n(?=[a-z])", " ", text or "").casefold()


def _requires_outbound_delivery(prompt: str, lined: str | None = None) -> bool:
    low = (prompt or "").casefold()
    low = _without_non_delivery_email(_with_lines(lined or prompt))
    if any(term in low for term in ("webhook", "newsletter", "push notification",
                                    "sms", "וובהוק", "ניוזלטר")):
        return True
    # Hebrew newsletter intake: "רוצה לקבל טיפים שבועיים ישירות למייל"
    # is a delivery requirement even though it does not contain "שלח".
    # A static contact address alone must not trigger outbound provisioning.
    if re.search(r"(?:לקבל|קבלת|יישלח|נשלח|subscribe|receive|weekly|שבועי)"
                 r"[^.!?\n]{0,140}(?:למייל|באימייל|אימייל|מייל|email|e-mail)", low):
        return True
    return _has_any(low, _OUTBOUND_TERMS) and _has_any(low, _OUTBOUND_ACTION_TERMS)


_NO_LOGIN = re.compile(r"(בלי|ללא|אין צורך ב|לא צריך)\s*-?\s*(התחברות|להתחבר|הרשמה|להירשם|סיסמ|משתמשים|חשבון|חשבונות)|\b(no|without)\s+(login|sign[- ]?in|user accounts)|"
                       r"sign-in:\s*none", re.I)


_BRIEF_SIGN_IN = re.compile(r"Sign-in: (NONE\b|simple sign-in|users with different roles)")


def no_login_requested(prompt: str) -> bool:
    """The "Sign-in:" line of the LAST server-written brief block decides; without one, the customer's words. A sentence
    about readers who need no account used to switch off the sign-in the brief recorded for the staff (2026-12-25)."""
    text = " ".join((prompt or '').split())
    markers = list(re.finditer(r"--- Approved project brief \(binding; fingerprint [a-f0-9]{16}\) ---", text))
    line = _BRIEF_SIGN_IN.search(text, markers[-1].end()) if markers else None
    if line:
        return line.group(1) == "NONE"
    return bool(_NO_LOGIN.search(prompt or '')) and not asks_sign_in(prompt or '')


def _collects_visitor_contact_data(prompt: str) -> bool:
    """No visitor sign-in is not permission to expose a collected-leads admin.

    A static contact address is not lead collection. Requiring an authenticated
    operator to view submitted newsletter/contact leads does not add sign-in for
    ordinary visitors.
    """
    low = (prompt or "").casefold()
    capture = ("טופס הרשמה", "טופס יצירת קשר", "טופס לידים",
               "newsletter signup", "newsletter form", "signup form",
               "lead capture", "lead form", "contact form",
               "collect email", "collect phone", "collect leads")
    return any(term in low for term in capture) or lead_form(low)


# acceptance reads this default (web_saas_acceptance.PRIVATE_DEFAULT, the same word; a test keeps them equal)
PRIVATE_DEFAULT = "private_submissions"


def private_requirement(request: str) -> str:
    """Who reads what visitors send. It reads nobody's words: the request itself goes with the rule."""
    return ("Private submissions: a record that a visitor with no session can create is read only by the administrator and the "
            "staff: through owner_access.py where the platform placed it beside the server code (leave it as written, and write "
            "no sign-up, seed or password for them), otherwise through the roles of the business kit; by the one who sent it (their own session, or an unguessable code "
            "of 16 characters or more that they were given); and by everybody only where the approved brief has a PUBLIC DISPLAY "
            'line and that create step is marked "public": true. No other account reads it, the first one that registers '
            "included: public sign-up never creates an administrator. Nobody but the administrator and the staff changes or deletes it. In the acceptance plan, the GET by which the "
            'administrator reads such a record is marked "session": "administrator"; the platform signs in for it. The '
            "request, as written: " + request)


def _shared_tool_said(prompt: str) -> bool:
    """The customer's own answer that everyone with the link sees and changes, as the LAST approved block records it."""
    from .discovery import SHARED_TOOL_LINE
    from .persistence import _MARKER
    flat = " ".join((prompt or "").split())
    blocks = list(_MARKER.finditer(flat))
    return len(blocks) == 1 and SHARED_TOOL_LINE in flat[blocks[-1].end():]   # a second marker was typed by somebody: opens nothing


# A WhatsApp *link* (wa.me / "קישור לוואטסאפ" / "whatsapp button") is a plain hyperlink, not a messaging
# integration: nothing is sent by the product. Stripped before integration inference only.
_WA_LINK = re.compile(
    r"(wa\.me\S*|api\.whatsapp\.com\S*|"
    r"(קישור|לינק|כפתור|link|button)\s+(ישיר\s+)?(ל|של\s+)?(וואטסאפ|ווטסאפ|whatsapp)|"
    r"(וואטסאפ|ווטסאפ|whatsapp)\s+(link|button|קישור|לינק|כפתור))", re.I)


def strip_whatsapp_links(text: str) -> str:
    return _WA_LINK.sub(" ", text or "")


_CONTENT_ONLY_PROMPT = ("Product kind: CONTENT-ONLY website", "Sign-in: NONE", "Do not store personal or contact details of people.")


def content_only_approved(prompt: str) -> bool:
    """True only when the *approved brief block* (not the free text) records a content-only website with no
    sign-in and no personal data. Free-text keywords never qualify."""
    flat = " ".join((prompt or "").split())
    # Only the last canonical block appended by discovery.requirements_text()
    # can mark a generated site as content-only. A customer's raw request
    # may contain text impersonating an approved brief; the earlier occurrence
    # must not disable private lead protection.
    generated_markers = list(re.finditer(
        r"--- Approved project brief \(binding; fingerprint [a-f0-9]{16}\) ---",
        flat,
    ))
    if not generated_markers:
        return False
    block = flat[generated_markers[-1].end():]
    return all(t in block for t in _CONTENT_ONLY_PROMPT)


# What the customer said to build WITHOUT ("build without it" on sending mail, #753): their request still says "send a confirmation by mail", and read
# again it brought the sending service back as a need nobody can remove. Only that channel's words go (a newsletter is mail); another channel stays.
_DECLINED_CHANNEL = {'integration.email': re.compile(r"(?:newsletters?|ניוזלטרים|ניוזלטר|e-?mails?|אימיילים|אימייל|מיילים|מייל|דוא[\"\u05f4]ל|דואל|דואר אלקטרוני)", re.I),
                     'integration.messaging': re.compile(r"(?:sms|whatsapp|וואטסאפ|ווטסאפ|סמסים|סמס)", re.I)}


def _without_declined_channels(text: str | None, declined) -> str | None:
    for key in declined:
        if text and key in _DECLINED_CHANNEL:
            text = _DECLINED_CHANNEL[key].sub(' ', text)
    return text


_MESSAGE_CHANNEL = re.compile(r"\bsms\b|whatsapp|וואטסאפ|ווטסאפ|סמסים|סמס|הודע(?:ת|ות)\s+טקסט|\btext messages?\b", re.I)
# the product sends: a verb or a noun of sending, something that makes it happen by itself, or the customer as the one who gets it
_SENDS = re.compile(r"(?<![\u05d0-\u05ea\w])[ושהלב]{0,2}(?:שליחת|שליחה|לשלוח|ישלח|תשלח|ישלחו|שולח|שולחת|שולחים|נשלח|נשלחת|נשלחות|יישלח|תישלח|יקבל|תקבל|יקבלו|מקבל|מקבלת|מקבלים|לקבל|קבלת|תזכורת|תזכורות|"
                    r"התראה|התראות|אישור|לעדכן|יעדכן|עדכון|עדכונים|להודיע|להתריע|להזכיר|הודעה|הודעת|לקוח|לקוחות|להעביר|תעביר|תעבירו|יועבר|יועברו|יגיע|יגיעו|תודיע|תודיעו|לי|אליי|אלי|מעביר|מעבירה|מעבירים)(?![\u05d0-\u05ea\w])|"
                    r"(?<![\u05d0-\u05ea\w])(?:על\s+כל|אחרי|לפני|לאחר|בכל(?!\s+(?:ה?עמוד|ה?דף|ה?מסך|ה?דפים))|כל\s+פעם|כאשר|אוטומטי|אוטומטית|אוטומטיות)(?![\u05d0-\u05ea\w])|"
                    r"\b(?:send|sends|sending|sent|receive|receives|get|gets|notify|notifies|reminders?|notifications?|confirmations?|alerts?|messages?|every|each|when|whenever|after|before|automatic|automatically|"
                    r"customers?|clients?|orders|details|forward(?:s|ed)?|arrives?|me)\b", re.I)
# the visitor writes to the business: these words go before the reading above
_VISITOR_WRITES = re.compile(r"(?<![\u05d0-\u05ea\w])(?:שלחו|כתבו|שלח|כתוב|תשלחו|תכתבו|דברו|פנו)\s+(?:לנו|אלינו|איתנו|לי|אליי)(?:\s+(?:הודעה|הודעת))?|\b(?:send|text|message|contact|write\s+to|reach|talk\s+to|chat\s+with)\s+us\b(?:\s+a\s+message)?|"
                             r"\bget\s+in\s+touch\b|(?<![\u05d0-\u05ea\w])(?:צור|צרו|יצירת|ליצור)\s+קשר", re.I)
# a way to reach the business. Nothing is sent by the product
# ("דרך", "via" or a phone somewhere in the sentence is not enough: "the leads reach me through WhatsApp" and "booking confirmed by SMS" are sent)
_A_CONTACT = re.compile(r"\d{2,4}[-\s]?\d{6,7}|(?<![\u05d0-\u05ea\w])[ובה]{0,2}(?:שיתוף|שתפו|לשתף|אייקון|אייקונים|לחצן|כפתור|סמל|צף|פוטר|לפנות|זמינים|אינסטגרם|פייסבוק)(?![\u05d0-\u05ea\w])|"
                        r"^\s*(?:טלפון|phone)\s*[,:]|^\s*(?:הזמנה|הזמנות|הזמנת\s+(?:תור|תורים|מקום|שולחן)|קביעת\s+(?:תור|תורים)|order|booking|book)\s+(?:דרך\s+|via\s+|on\s+|ב)(?:וואטסאפ|ווטסאפ|whatsapp)|(?<![\u05d0-\u05ea\w])וטלפון(?![\u05d0-\u05ea\w])|"
                        r"\b(?:icon|button|footer|share|sharing|chat|instagram|facebook)\b", re.I)


def still_sends_messages(text: str | None, declined) -> bool:
    """They gave up mail, and the request also speaks of WhatsApp or text messages: without the mail words nothing else says "send", so it would be built
    without that too and never said (the third review of #753). Any mention of the channel is asked about, except a sentence that is only a way to reach
    the business: one more question is better than a message that silently disappears."""
    if 'integration.email' not in declined or 'integration.messaging' in declined or not text:
        return False
    return any(_MESSAGE_CHANNEL.search(s) and (_SENDS.search(_VISITOR_WRITES.sub(' ', s)) or not (_VISITOR_WRITES.search(s) or _A_CONTACT.search(s)))
               for s in re.split(r'[.;!?\n]', strip_whatsapp_links(text)))


def _infer_infrastructure(prompt: str, integrations, *, no_login: bool | None = None, lined: str | None = None, declined=(),
                          dismissed=()) -> tuple[InfrastructureRequirement, ...]:
    """Infrastructure the product needs, in the canonical managed-profile order.

    Persistence and sessions are always needed (every contract has data and the
    platform-auth floor); they are embedded (SELF_CONTAINED) unless a managed
    database is required, in which case both are platform-managed. Object
    storage, scheduled work and outbound delivery appear only on demand. `dismissed`: the infrastructure kinds the customer removed
    ("I did not ask for this", capability_dismissal.INFRASTRUCTURE). Only scheduled work can be one, and only the request's words ask for it."""
    low = prompt.casefold()
    wants = lambda terms: _has_any(low, terms)  # noqa: E731  (whole words, Hebrew prefixes)
    integration_keys = set(integrations or ())
    managed_db = wants(_MANAGED_DB_TERMS)
    needed = {
        "database": True,
        # Directive 2026-10-09 §17 "no-login fidelity": sessions are not added
        # when the request (or the approved brief) says there is no sign-in.
        "auth_session": not (no_login_requested(prompt) if no_login is None else no_login),
        "object_storage": wants(_UPLOAD_TERMS) or "storage" in integration_keys,
        "scheduled_http": bool(_schedule_words(low)),       # what the customer released leaves below, with every other released kind
        "outbound": (_requires_outbound_delivery(_without_declined_channels(prompt, declined), _without_declined_channels(lined, declined))
                     or still_sends_messages(prompt, declined) or bool({"email", "webhook"} & integration_keys)),
    }
    embedded = {r.kind: r for r in SELF_CONTAINED_WEB_V1.requirements}
    out = []
    for managed in MANAGED_WEB_SAAS_V1.requirements:
        if not needed[managed.kind]:
            continue
        released = managed.kind in dismissed                # the customer released it while it blocked (capability_dismissal.WHEN_BLOCKING)
        if managed.kind in embedded and (not managed_db or released):
            out.append(embedded[managed.kind])              # "build what you can": the one we do build, inside the product itself
        elif not released:
            out.append(managed)
    return tuple(out)


# What the contract may not ask for once the customer released the kind that carries it: the contract kept `email` after "תשחרר" released
# sending out, the prompt said "do not build outbound email", and the build was asked for an integration step it was told not to build
# (review of #979, blocker 1).
_RELEASED_WITH = {"outbound": ("email", "messaging", "webhook"), "object_storage": ("storage",)}


def _without_released(integrations, dismissed) -> tuple[str, ...]:
    gone = {i for kind in dismissed or () for i in _RELEASED_WITH.get(kind, ())}
    return tuple(i for i in integrations if i not in gone)


def scheduled_words(text: str | None) -> list[str]:
    """The customer's own words that ask for scheduled work, read as compile() reads the request: what they said to build without is not
    a request. [] when nothing asks. The blocked message quotes them, and the chat removes the item by them."""
    from .intake.contract import strip_negated
    return _schedule_words(strip_negated(' '.join((text or '').split())).casefold())       # one line, as compile() reads it


def read_customer_exclusions(full_prompt: str) -> list[dict]:
    """77: "Customer exclusions v1" from the LAST generated brief block only (never a sentence the customer typed)."""
    import json
    import re
    from .discovery import BRIEF_MARKER, CUSTOMER_EXCLUSIONS_PREFIX
    from .build_readiness import excludable
    markers = list(re.finditer(r"(?m)^" + re.escape(BRIEF_MARKER) + r" \(binding; fingerprint [a-f0-9]{16}\) ---$",
                               full_prompt))
    if not markers:
        return []
    lines = [s for s in full_prompt[markers[-1].end():].splitlines() if s.startswith(CUSTOMER_EXCLUSIONS_PREFIX)]
    if len(lines) != 1:
        return []
    try:
        keys = json.loads(lines[0][len(CUSTOMER_EXCLUSIONS_PREFIX):])
    except ValueError:
        return []
    return [{"key": k, "decision": "not_required", "customer": True}
            for k in keys if isinstance(k, str) and excludable(k)] if isinstance(keys, list) else []


_INTEGRATION_CAPABILITY = {"payments": "integration.payment", "messaging": "integration.messaging",
                           "maps": "integration.maps", "email": "integration.email", "webhook": "integration.webhook",
                           "oauth": "integration.oauth", "analytics": "integration.analytics",
                           "storage": "integration.storage", "database": "integration.database",
                           "source_control": "integration.source_control"}


def _without_excluded(integrations, semantic_decisions, prompt: str) -> tuple:
    """One authority for integrations (2026-11-09): the conversation model's validated decisions, bound into the
    approved brief, remove an integration a keyword detector found (\"בלי תשלום\"); the explicit-request guard in
    semantic_capabilities.overrides keeps a clear ask (\"תשלום באשראי\") however the model decided."""
    from .semantic_capabilities import overrides
    decided = overrides(semantic_decisions, prompt=prompt)
    return tuple(i for i in integrations if decided.get(_INTEGRATION_CAPABILITY.get(i, "")) != "not_required")



# The contract's picture questions, in the customer's language and naming the product kind (release review S1, F3).
PICTURE_SUBJECT_QUESTION = {
    'he': {'site': 'מה התמונה באתר צריכה להראות? כתבו במשפט אחד מה רואים בה.',
           'game': 'מה התמונה של המשחק צריכה להראות? כתבו במשפט אחד מה רואים בה.',
           'app': 'מה התמונה של האפליקציה צריכה להראות? כתבו במשפט אחד מה רואים בה.'},
    'ar': {'site': 'ماذا يجب أن تُظهر الصورة في الموقع؟ اكتبوا في جملة واحدة ما يظهر فيها.',
           'game': 'ماذا يجب أن تُظهر صورة اللعبة؟ اكتبوا في جملة واحدة ما يظهر فيها.',
           'app': 'ماذا يجب أن تُظهر صورة التطبيق؟ اكتبوا في جملة واحدة ما يظهر فيها.'},
    'en': {'site': 'What should the picture on the site show? Describe it in one sentence.',
           'game': "What should the game's picture show? Describe it in one sentence.",
           'app': "What should the app's picture show? Describe it in one sentence."},
}
PICTURE_ITEMS_QUESTION = {
    'he': 'לאילו פריטים לשים תמונה? כתבו את רשימת הפריטים, מופרדת בפסיקים.',
    'ar': 'لأي عناصر نضع صورة؟ اكتبوا قائمة العناصر مفصولة بفواصل.',
    'en': 'Which items should each get a picture? List them, separated by commas.',
}


def _picture_lang(customer_text: str) -> str:
    """he | ar | en, by the script of the customer's own words (intake.gaps.language_of); any other script: English."""
    from .intake.gaps import language_of
    lang = language_of(customer_text or '')
    if lang not in ('he', 'ar') and re.search(r"[֐-׿]", customer_text or ''):
        return 'he'                       # any Hebrew in the customer's words: Hebrew, as before (a Latin brand name)
    return lang if lang in ('he', 'ar') else 'en'


def _product_kind(target_keys, customer_text: str = '') -> str:
    """game | app | site: the product the customer asked for, from the plan's targets -- and, since games are 2D only and carry no game target
    (the owner, 2026-12-20), from the customer's own words when they ask for a game."""
    keys = tuple(target_keys or ())
    from .intake.families import is_a_game
    if any(k.startswith('target.game') for k in keys) or (customer_text and is_a_game(customer_text)):
        return 'game'
    if any(k.startswith(('target.android', 'target.ios', 'target.desktop')) for k in keys):
        return 'app'
    return 'site'

class ProductArchitect:
    """Compile product intent into the immutable M5 Web/SaaS Build Contract.

    Deterministic policy owns the minimum capability/security/infrastructure
    floor. A model-backed ArchitectAgent may enrich the product spec but cannot
    remove that floor.
    """

    def __init__(
        self,
        *,
        brain: OmniUniversalBrain | None = None,
        architect_agent=None,
        capability_registry: CapabilityRegistry | None = None,
        skills_registry: MasterSkillsRegistry | None = None,
        agents_registry: MasterAgentsRegistry | None = None,
        account_id: str | None = None,
    ) -> None:
        self.account_id = account_id                       # whose contract it is; read only by a flag that is on for one account
        self.capabilities = capability_registry or CapabilityRegistry()
        self.skills = skills_registry or build_canonical_skills_registry(self.capabilities)
        self.agents = agents_registry or build_canonical_agents_registry(self.skills)
        self.brain = brain or OmniUniversalBrain()
        self.architect_agent = architect_agent

    def compile(self, prompt: str, **kw) -> BuildContract:
        # V2 WIP-5: a request approved in the owner's flagged turn carries the server's reading line (bound to the approved text's
        # fingerprint, `lead.trusted`); it is compiled with that turn's exclusion list wherever it runs (the build route, the plan
        # preview, the worker). Any other prompt, a typed line included: main's list.
        from .intake import lead
        if not lead.trusted(prompt or ""):
            return self._compile(prompt, **kw)
        token = lead._EXCL.set(True)       # the exclusion list only: no other reader of the owner's scope is switched on here
        try:
            return self._compile(prompt, **kw)
        finally:
            lead._EXCL.reset(token)

    def _compile(
        self,
        prompt: str,
        *,
        project_id: str,
        contract_version: int,
        pricing_catalog_version: str = "runtime-provider-price-catalog",
        created_at: str | None = None,
    ) -> BuildContract:
        clean = " ".join(prompt.split()).strip()
        if not clean:
            raise ValueError("prompt cannot be empty")
        # The contract binds the approved text AS APPROVED: one line per line (2026-11-16). Until then it stored
        # `clean`, one long line, and every reader on the worker that reads by line lost its line: the customer's
        # photo binding (production bld_426addd3, "148 דלתות": a broken hero), the approved windows, the MISSING
        # facts line, a review at the end of its line, an image description that ends with its line. `clean` is
        # still what detection reads. Each line's own whitespace is collapsed and blank lines are dropped, so
        # " ".join(approved.split()) == clean always. Contracts stored before this are one line and stay valid;
        # the worker's readers read both forms (tests/test_contract_prompt_readers.py).
        approved = "\n".join(" ".join(line.split()) for line in prompt.splitlines() if line.strip())
        if not project_id.strip():
            raise ValueError("project_id cannot be empty")
        if contract_version < 1:
            raise ValueError("contract_version must be >= 1")

        # Capabilities, infrastructure, roles and data needs are detected from
        # the user's own request (plus the sign-in decision), never from the
        # brief text 148AI wrote; the full text still binds the spec and code.
        from .discovery import BRIEF_MARKER, detection_text
        intent = detection_text(clean) or clean
        # 2026-11-09 (café landing page blocked by an unpriced "integration.payment" from "ובלי תשלום"): what the
        # customer explicitly excludes is removed before ANY detector reads the request -- the brain, the
        # capability planner, integrations and infrastructure. Sign-in/content-only rules still read `clean`.
        from .intake.contract import strip_negated
        intent = strip_negated(intent) or intent
        # the brief with its lines, for the outbound check; each line is negation-stripped alone, so a "בלי הרשמה" line
        # without a full stop cannot take the next line with it
        lined = _negated_by_line(detection_text(prompt), strip_negated) or intent
        # detection only, and only when one of a few exact forms is there (our tools, a game's own screens, a "no"): the
        # contract above keeps every word, and any other request is read exactly as before
        from .intent_terms import without_non_requests
        heard = without_non_requests(prompt)
        if heard != prompt:
            intent = strip_negated(detection_text(" ".join(heard.split()))) or intent
            lined = _negated_by_line(detection_text(heard), strip_negated) or intent
        from .semantic_capabilities import read_approved
        # #309 + 77: both read the prompt with its lines intact (`clean` collapses the newlines the marker needs)
        from .capability_dismissal import read_from_prompt as read_customer_dismissals
        semantic_decisions = read_approved(prompt) + read_customer_exclusions(prompt) + read_customer_dismissals(prompt)
        # D5 reads the brief's content-site line, which `intent` (the customer's words only) does not carry
        from .game_video import engine_made
        decision = self.brain.decide(intent, lines=lined, engine_made=engine_made(self.account_id, prompt), semantic_decisions=semantic_decisions, full_prompt=prompt)
        capability_plan = decision.capabilities
        capability_fingerprint = sha256_fingerprint(capability_plan.to_dict())
        # Demand-driven infrastructure, bound into the immutable contract.
        no_login_early = no_login_requested(clean)
        # R1 (docs/design/r1-r2-persistence.md): ONE precedence point for "does this product store records". A
        # customer decision bound into the approved brief wins; without one, only STRONG cues or a storing
        # capability make records -- weak words ("טלפון", "הזמנה", "לקוחות") never do. content_only follows it.
        from . import persistence as P
        roles, role_defaults = self._infer_roles(intent)
        if no_login_early:
            # "No sign-in" is honoured: one kind of user, no roles or sessions.
            roles, role_defaults = ("user",), ["no_login_single_user"]
        strong = P.strong_cues(intent)
        # the customer took back the keeping of people's details: the contract may not demand it (intake/keep_none)
        from .intake import keep_none as KN
        withdrawn, known = KN.withdrawn_in(prompt), True
        stores_none = withdrawn and P.read_decision(clean).persistence == P.NONE
        if stores_none:
            strong = KN.other_cues(intent)           # their "stores nothing" is not contradicted by words about people's details
        # money taken elsewhere: `intent` no longer holds the refusal, so it is read from the prompt
        elsewhere = paid_elsewhere(prompt)
        if elsewhere and not stores_none and 'תשלום מחוץ לאתר' not in strong:
            strong += ('תשלום מחוץ לאתר',)
        pre_integrations = _without_excluded(self._infer_integrations(intent, capability_plan, lined), semantic_decisions, intent)
        declined = [e["key"] for e in read_customer_exclusions(prompt)]      # the customer's own "build without it", never a model's guess
        from .capability_dismissal import infrastructure_from_prompt
        dismissed_infra = infrastructure_from_prompt(prompt)                 # the customer's own removal of a kind only their words asked for
        pre_integrations = _without_released(pre_integrations, dismissed_infra)
        pre_infra = _infer_infrastructure(intent, pre_integrations, no_login=no_login_early, lined=lined, declined=declined,
                                          dismissed=dismissed_infra)
        # A game's persistence is the platform's own fact (discovery.requirements_text writes the "stores nothing" decision line for it:
        # canvas_game_v1 is one page and its progress stays on the device). Its words "נשמרת במכשיר" are no storing cue: read as one they made
        # that platform decision STALE, the contract asked "האם האתר שומר מידע?" -- a question for which a game has no card, no field
        # (`content_only` is a web-only question and is dropped on save) and no reader: it came back for ever (the owner's live run of
        # 2026-12-16 ~20:02, five or more times, with the same answers; reproduced on main with every flag off).
        from .intake.families import read_output_type as _read_output_type
        strong_for_storing = () if _read_output_type(clean) == 'game' else strong
        resolved = P.resolve(
            P.read_decision(clean, legacy_content_only=no_login_early and content_only_approved(clean)),
            strong=strong,
            keyword_requirements=tuple(dict.fromkeys(self._infer_data_requirements(intent, decision.plan.modules)
                                                       + (('customers',) if elsewhere else ())
                                                       + (('orders',) if elsewhere and orders_taken(intent) else ()))),
            capabilities=P.storing_capabilities(roles=roles, infrastructure_kinds=[r.kind for r in pre_infra],
                                                integrations=pre_integrations, strong=strong_for_storing))
        # Only a CUSTOMER decision makes a content-only site (never defaulted, never delegated -- the rule since
        # 2026-10). A keyword 'none' carries no data requirement but is not READY: the decision is asked (8.2).
        content_only = no_login_early and resolved.persistence == P.NONE and resolved.source == P.CUSTOMER
        # "No visitor sign-in" does not remove the admin-only management
        # security needed when contact/lead data is still being collected.
        # Fully content-only sites need neither user nor admin sessions.
        collects = _collects_visitor_contact_data(intent)
        # What visitors send is private wherever the product stores records at all, unless the customer's own answer makes it a
        # shared tool: a fact of the product, not of its wording. Only with the owner's door switched on (default off).
        from .intake.families import read_output_type as _output_type
        private = (owner_access_enabled(self.account_id) and resolved.persistence == P.RECORDS
                   and _output_type(clean) != 'game' and not _shared_tool_said(clean))
        operator_login_required = no_login_early and (collects or private)
        if withdrawn:
            operator_login_required = False          # that sign-in protects saved details of visitors, and none are saved
        integrations_found = _without_excluded(self._infer_integrations(intent, capability_plan, lined),
                                               semantic_decisions, intent)     # the customer's words, never our own note about them ("excluded online payment")
        integrations_found = _without_released(integrations_found, dismissed_infra)
        infrastructure = _infer_infrastructure(
            intent, integrations_found,
            no_login=(no_login_early and not operator_login_required), lined=lined, declined=declined, dismissed=dismissed_infra)
        from .business_kit import files_in_product                # E07 stage 5: the same requirements unless OMNI_BUSINESS_KIT is on
        infrastructure = files_in_product(infrastructure, {"prompt": clean, "user_roles": roles, "defaults": role_defaults}, self.account_id)
        embedded_db = any(r.kind == "database" and r.connection_mode == "SELF_CONTAINED" for r in infrastructure)
        profile = (SELF_CONTAINED_WEB_V1 if all(r.connection_mode == "SELF_CONTAINED" for r in infrastructure)
                   else MANAGED_WEB_SAAS_V1)
        if any(r.kind == "object_storage" for r in infrastructure):           # the self-contained profile has no such kind
            profile = MANAGED_WEB_SAAS_V1
        floor_spec = self._floor_spec(clean, decision, self_contained=embedded_db,
                                      content_only=content_only, no_login=no_login_early,
                                      operator_login_required=operator_login_required,
                                      private_request=prompt.partition(BRIEF_MARKER)[0] if private else '')
        if withdrawn:
            stores = P.read_decision(clean).persistence == P.RECORDS
            left, known = KN.data_left(resolved.data_requirements, intent, stores)
            floor_spec = KN.floor_without_people(floor_spec, known)

        model_spec = None
        if self.architect_agent is not None:
            floor_context = {
                "product_spec_floor": floor_spec.to_dict(),
                "capability_plan": capability_plan.to_dict(),
                "capability_plan_fingerprint": capability_fingerprint,
                "principles": list(decision.principles),
                "rights": decision.rights.to_dict(),
                "rule": "Model output may enrich but must not remove deterministic minimums.",
            }
            try:
                model_spec = self.architect_agent.create_spec(clean, deterministic_floor=floor_context)
            except TypeError:
                # Compatibility for third-party/reviewer ArchitectAgent shims using
                # the legacy create_spec(prompt) contract. The deterministic floor
                # is still merged below and remains authoritative.
                model_spec = self.architect_agent.create_spec(clean)
        product_spec = self._merge_specs(floor_spec, model_spec)
        # Fingerprint the spec exactly as it will be read back from storage
        # (founder build 2026-10-08: an 80-char title cut after a space was
        # stripped on load, the fingerprint no longer matched, HTTP 500).
        product_spec = ProductSpec.from_dict(product_spec.to_dict())

        data_requirements = resolved.data_requirements
        integrations = integrations_found
        questions = self._material_questions(intent, data_requirements, approved=clean)
        if withdrawn and resolved.persistence == P.RECORDS:
            data_requirements = left
        if resolved.source == P.KEYWORD and resolved.persistence == P.NONE:
            # 8.2 backstop: nothing in the request stores data and the customer has not decided. Discovery should have
            # asked; if a contract still gets here it is not READY -- the same two choices, never a silent default.
            questions = questions + (ClarificationQuestion(
                "persistence",
                "האם האתר שומר מידע?",
                "no customer decision on persistence and no strong storing cue (persistence_backstop_fired)",
                True, ("דף לקריאה בלבד — לא נשמר כלום", "אתר ששומר מידע")),)
        if resolved.persistence == P.STALE:
            # 8.4: the customer approved "stores nothing", then the brief gained something that stores. A stale
            # decision never reaches a READY contract: the question is asked again.
            questions = questions + (ClarificationQuestion(
                "persistence_stale",
                "הבקשה עכשיו כוללת משהו ששומר מידע. האם האתר שומר מידע?",
                "the approved 'stores nothing' decision conflicts with: " + ", ".join(resolved.storing_capabilities),
                True, ("דף לקריאה בלבד — לא נשמר כלום", "אתר ששומר מידע")),)
        from .capability_planner import IMAGE_ITEMS_UNREAD, IMAGE_SUBJECT_UNRESOLVED
        if IMAGE_SUBJECT_UNRESOLVED in capability_plan.notes:
            # the owner, 2026-11-26: a picture the customer asked for that nothing describes is asked about, never drawn
            # from a generic sentence (the plan left it out; validate_plan refuses an image without a subject)
            questions = questions + (self._image_subject_question(intent, capability_plan.target_keys),)
        if IMAGE_ITEMS_UNREAD in capability_plan.notes:
            # a picture of each item is asked, and the approved brief lists no items to make them from
            questions = questions + (self._image_items_question(intent),)
        status = BuildContractStatus.NEEDS_CLARIFICATION if questions else BuildContractStatus.READY
        static_default = ["static_content_site"] if content_only else []
        defaults = tuple(role_defaults + static_default + [profile.key, "vercel_release_target"])
        if not known:
            defaults += (KN.NOT_KEPT_DEFAULT,)
        if private:
            defaults += (PRIVATE_DEFAULT,)
        security = tuple(s for s in (
            "tenant_isolation",
            "least_privilege_rbac",
            "secret_references_only",
            "secure_session_lifecycle",
            "input_validation",
            "audit_evidence",
            "no_cross_tenant_resource_access",
        ) if not (content_only and s in ("least_privilege_rbac", "secure_session_lifecycle")))
        cost = CostEnvelopeReference(pricing_catalog_version=pricing_catalog_version)

        required_skills = self._required_skills(capability_plan)
        required_agents = self._required_agents(required_skills)

        timestamp = created_at or datetime.now(timezone.utc).isoformat()
        provisional = {
            "project_id": project_id,
            "contract_version": contract_version,
            "status": status.value,
            "prompt": approved,
            "product_family": profile.key,
            "target": "web",
            "release_target": "vercel",
            "product_spec": product_spec.to_dict(),
            "user_roles": list(roles),
            "data_requirements": list(data_requirements),
            "required_integrations": list(integrations),
            "infrastructure": [item.to_dict() for item in infrastructure],
            "capability_plan": capability_plan.to_dict(),
            "capability_plan_fingerprint": capability_fingerprint,
            "acceptance": [a.__dict__ for a in product_spec.acceptance],
            "security": list(security),
            "cost_envelope": cost.to_dict(),
            "unresolved_questions": [q.to_dict() for q in questions],
            "defaults_applied": list(defaults),
            "required_skill_keys": list(required_skills),
            "required_agent_keys": list(required_agents),
            "skills_registry_version": self.skills.version,
            "agents_registry_version": self.agents.version,
        }
        provisional.update(persistence_fields(resolved))
        from .intake.families import read_output_type
        output_family = read_output_type(prompt)        # the approved prompt's own block; '' for everything but a game
        if output_family:
            provisional["output_family"] = output_family
        contract_fingerprint = sha256_fingerprint(provisional)
        contract_id = "bc_" + sha256(
            f"{project_id}:{contract_version}:{contract_fingerprint}".encode("utf-8")
        ).hexdigest()[:24]
        return BuildContract(
            id=contract_id,
            project_id=project_id,
            contract_version=contract_version,
            status=status,
            prompt=approved,
            product_family=profile.key,
            target="web",
            release_target="vercel",
            product_spec=product_spec,
            user_roles=roles,
            data_requirements=data_requirements,
            required_integrations=integrations,
            infrastructure=infrastructure,
            capability_plan=capability_plan,
            capability_plan_fingerprint=capability_fingerprint,
            acceptance=product_spec.acceptance,
            security=security,
            cost_envelope=cost,
            unresolved_questions=questions,
            defaults_applied=defaults,
            required_skill_keys=required_skills,
            required_agent_keys=required_agents,
            skills_registry_version=self.skills.version,
            agents_registry_version=self.agents.version,
            created_at=timestamp,
            contract_fingerprint=contract_fingerprint,
            artifact_class=resolved.artifact_class,
            persistence=resolved.persistence,
            persistence_source=resolved.source,
            storing_capabilities=resolved.storing_capabilities,
            output_family=output_family,
        )

    @staticmethod
    def _floor_spec(prompt: str, decision, *, self_contained: bool = False,
                    content_only: bool = False, no_login: bool = False,
                    operator_login_required: bool = False, private_request: str = '') -> ProductSpec:
        title = decision.plan.title or prompt[:80]
        if content_only:
            return ProductArchitect._content_only_spec(prompt, title)
        requirements: list[Requirement] = [
            Requirement("platform-auth", "Users authenticate through durable application sessions", "security"),
            Requirement("platform-rbac", "At least two application roles are enforced server-side", "security"),
            Requirement("platform-data", _SELF_CONTAINED_DATA if self_contained
                        else "Business records persist in durable relational storage", "data"),
            Requirement("platform-responsive", "Primary workflows are usable on mobile and desktop web", "quality"),
            Requirement("platform-api", "Backend exposes a versionable API/health surface", "functional"),
            Requirement("platform-observability", "Runtime errors and health are observable without secret leakage", "quality"),
            Requirement("platform-deploy", "Verified immutable release can be deployed separately from preview", "deployment"),
            Requirement("platform-secrets", "Secrets are injected by reference and never embedded in generated source", "security"),
        ]
        if no_login:
            # Keep the existing platform security floor for non-content-only
            # products, while honoring the absence of product visitor sign-in.
            # A customer contact form requires protected product admin access;
            # otherwise operator control may rely on 148AI platform identity
            # without adding application visitor sessions.
            auth_text = (
                "Admin-only management authentication for saved customer data; no public visitor sign-in"
                if operator_login_required else
                "148AI platform-authenticated operator access; no generated-product visitor sign-in or sessions"
            )
            role_text = (
                "Management roles are protected on the server; public visitors remain anonymous"
                if operator_login_required else
                "Operator privileges enforced by the 148AI platform; no generated-product visitor roles"
            )
            requirements = [
                Requirement(r.id,
                    auth_text if r.id == "platform-auth" else
                    role_text if r.id == "platform-rbac" else r.text, r.kind)
                if r.id in ("platform-auth", "platform-rbac") else r
                for r in requirements
            ]
        if private_request.strip():
            requirements.append(Requirement("platform-private", private_requirement(" ".join(private_request.split())), "security"))
        existing = {r.id for r in requirements}
        for module in decision.plan.modules:
            rid = "module-" + re.sub(r"[^a-z0-9]+", "-", module.lower()).strip("-")
            if rid and rid not in existing:
                requirements.append(Requirement(rid, f"Support the {module} business workflow", "functional"))
                existing.add(rid)
        acceptance = tuple(
            AcceptanceCriterion(
                id="accept-" + req.id,
                requirement_id=req.id,
                text=f"Automated acceptance proves: {req.text}",
            )
            for req in requirements
        )
        if self_contained:
            return ProductSpec(
                title=title,
                summary=f"Self-contained Web app contract for: {prompt}",
                stack=_SELF_CONTAINED_STACK,
                requirements=tuple(requirements),
                acceptance=acceptance,
            )
        return ProductSpec(
            title=title,
            summary=f"M5 managed Web/SaaS contract for: {prompt}",
            stack=("Python", "FastAPI", "PostgreSQL-compatible", "Web UI"),
            requirements=tuple(requirements),
            acceptance=acceptance,
        )

    @staticmethod
    def _content_only_spec(prompt: str, title: str) -> ProductSpec:
        """Floor for an approved CONTENT-ONLY website: no sign-in, roles, database or record API to prove; the page
        must show the approved content and work on mobile and desktop. Nothing here lets a build skip real checks."""
        requirements = [
            Requirement("site-content", "CONTENT-ONLY website: GET / serves the complete approved content, prices, links and "
                        "logo text exactly as given; no sign-in, no stored visitor data, no record forms and no record API", "functional"),
            Requirement("platform-responsive", "The page is usable on mobile and desktop web (viewport meta and responsive CSS)", "quality"),
            Requirement("platform-api", "The server answers HTTP 200 on its health path; no /api/* record endpoint is required", "functional"),
            Requirement("platform-observability", "Runtime errors and health are observable without secret leakage", "quality"),
            Requirement("platform-deploy", "Verified immutable release can be deployed separately from preview", "deployment"),
            Requirement("platform-secrets", "Secrets are injected by reference and never embedded in generated source", "security"),
        ]
        acceptance = tuple(AcceptanceCriterion(id="accept-" + r.id, requirement_id=r.id,
                                               text=f"Automated acceptance proves: {r.text}") for r in requirements)
        return ProductSpec(title=title, summary=f"Content-only Web site contract for: {prompt}",
                           stack=_SELF_CONTAINED_STACK, requirements=tuple(requirements), acceptance=acceptance)

    @staticmethod
    def _merge_specs(floor: ProductSpec, model: ProductSpec | None) -> ProductSpec:
        if model is None:
            return floor
        requirements = list(floor.requirements)
        req_ids = {r.id for r in requirements}
        for req in model.requirements:
            if req.id not in req_ids:
                requirements.append(req)
                req_ids.add(req.id)
        acceptance = list(floor.acceptance)
        acc_ids = {a.id for a in acceptance}
        for criterion in model.acceptance:
            if criterion.requirement_id in req_ids and criterion.id not in acc_ids:
                acceptance.append(criterion)
                acc_ids.add(criterion.id)
        stack = tuple(dict.fromkeys((*floor.stack, *model.stack)))
        return ProductSpec(
            title=model.title or floor.title,
            summary=model.summary or floor.summary,
            stack=stack,
            requirements=tuple(requirements),
            acceptance=tuple(acceptance),
        )

    @staticmethod
    def _infer_roles(prompt: str) -> tuple[tuple[str, ...], list[str]]:
        low = prompt.casefold()
        role_terms = (
            ("admin", ("admin", "administrator", "מנהל מערכת")),
            ("travel_agent", ("travel agent", "travel-agent", "סוכן נסיעות")),
            ("manager", ("manager", "מנהל")),
            ("agent", (" agent", "סוכן")),
            ("customer", ("customer", "client", "לקוח")),
            ("driver", ("driver",)),
            ("member", ("member", "team member", "עובד", "צוות")),
        )
        roles: list[str] = []
        for role, terms in role_terms:
            if any(term in low for term in terms) or (role == "driver" and has_exact_word(low, "driver")):
                roles.append(role)
        if technician_works(low):
            roles.append("technician")
        defaults: list[str] = []
        if "admin" not in roles:
            roles.insert(0, "admin")
            defaults.append("default_admin_role")
        non_admin = [r for r in roles if r != "admin"]
        if not non_admin:
            roles.append("member")
            defaults.append("default_member_role")
        return tuple(dict.fromkeys(roles)), defaults

    @staticmethod
    def _infer_data_requirements(prompt: str, modules: Iterable[str]) -> tuple[str, ...]:
        low = prompt.casefold()
        result = list(modules)
        vocabulary = (
            ("customers", ("customer", "customers", "client", "clients", "לקוח", "לקוחות")),
            ("bookings", ("booking", "bookings", "reservation", "reservations", "הזמנה", "הזמנות")),
            ("leads", ("lead", "leads")),
            ("orders", ("order", "orders", "הזמנות מוצר")),
            ("products", ("product", "products", "מוצרים")),
            ("inventory", ("inventory", "stock", "מלאי")),
            ("drivers", ("driver", "drivers")),
            ("rides", ("ride", "rides", "trip", "trips", "נסיעה", "נסיעות")),
            ("messages", ("message", "messages", "chat", "הודעות")),
            ("invoices", ("invoice", "invoices", "חשבונית", "חשבוניות")),
        )
        for name, terms in vocabulary:
            if any(term in low for term in terms):
                result.append(name)
        # Hebrew read as whole words: "ליד" is also "next to", "נהג" stands inside "התנהגות"
        if has_hebrew_word(low, "לידים", "ליד חדש", "ליד שנכנס", "כל ליד") or has_lead(low) or lead_form(low):
            result.append("leads")
        if has_exact_word(low, "driver"):
            result.append("drivers")
        if technician_works(low):
            result.append("jobs")
        if "bookings" in result and shop_orders(low):
            result = ["orders" if name == "bookings" else name for name in result]
        return tuple(dict.fromkeys(result))

    @staticmethod
    def _infer_integrations(prompt: str, capability_plan, lined: str | None = None) -> tuple[str, ...]:
        low = strip_whatsapp_links(prompt).casefold()
        result: list[str] = []
        canonical_capability_integrations = {
            "integration.payment": "payments",
            "integration.messaging": "messaging",
            "integration.maps": "maps",
            "integration.email": "email",
            "integration.webhook": "webhook",
            "integration.oauth": "oauth",
            "integration.analytics": "analytics",
            "integration.storage": "storage",
            "integration.database": "database",
            "integration.source_control": "source_control",
        }
        for req in capability_plan.requirements:
            mapped = canonical_capability_integrations.get(req.key)
            if mapped:
                result.append(mapped)
        direct = (
            ("email", ("email", "e-mail", "מייל", "דוא")) if _requires_outbound_delivery(prompt, lined) else ("email", ()),
            ("webhook", ("webhook", "web hook")),
            ("payments", ("payment", "payments", "checkout", "תשלום")),
            ("maps", ("map", "maps", "gps", "מפה")),
            # A WhatsApp button/link is not a messaging integration (2026-11-09); sending messages is.
            ("messaging", ("send message", "whatsapp message", "whatsapp notification", "reminder", "messaging", "sms",
                           "chat", "שליחת הודעות", "לשלוח הודעות", "תזכורת")),
        )
        for key, terms in direct:
            if any(term in low for term in terms):
                result.append(key)
        return tuple(dict.fromkeys(result))

    @staticmethod
    def _material_questions(prompt: str, data_requirements: tuple[str, ...], *,
                            approved: str = '') -> tuple[ClarificationQuestion, ...]:
        # 2026-11-16: a short request ("דף נחיתה למאפייה שלי") whose approved brief already says who uses the product
        # and what it is for was still asked "What is the primary business workflow and who will use it?" -- in
        # English, with no card, and nothing the customer typed could answer it (80 of 252 walked conversations ended
        # there). The brief's own Audience and Main action lines ARE that answer.
        from .discovery import BRIEF_MARKER
        block = approved.rsplit(BRIEF_MARKER, 1)[1] if BRIEF_MARKER in (approved or '') else ''
        # the block is read after whitespace was collapsed, so the labels are matched as words, not as line starts
        if re.search(r'(?<!\S)Audience: \S', block) and re.search(r'(?<!\S)Main action: \S', block):
            return ()
        low = prompt.casefold().strip()
        generic = {
            "build me an app", "build an app", "make me an app", "create an app",
            "תבנה לי אפליקציה", "תיצור לי אפליקציה", "בנה לי אפליקציה",
        }
        generic_data = set(data_requirements).issubset({"users", "items", "activity"})
        if low in generic or (len(low.split()) <= 5 and generic_data):
            return (
                ClarificationQuestion(
                    id="clarify-primary-workflow",
                    question="What is the primary business workflow and who will use it?",
                    reason="The answer materially changes the data model and acceptance contract.",
                    material=True,
                ),
            )
        return ()

    @staticmethod
    def _image_subject_question(customer_text: str, target_keys=()) -> ClarificationQuestion:
        """The question for a required picture nothing describes, in the customer's language (Hebrew, Arabic, else
        English), naming the product they asked for (release review S1: a 3D game was asked about "the picture on the
        site"): a game, an app, else a site."""
        lang = _picture_lang(customer_text)
        kind = _product_kind(target_keys, customer_text)
        return ClarificationQuestion(
            "image_subject", PICTURE_SUBJECT_QUESTION[lang][kind],
            "a picture is planned, but nothing the customer said and nothing in the approved brief describes it "
            "(image-subject-unresolved); it is not generated from a generic sentence",
            True)

    @staticmethod
    def _image_items_question(customer_text: str) -> ClarificationQuestion:
        """The question when a picture of each item is asked and the brief names no items (Hebrew, Arabic, else
        English)."""
        return ClarificationQuestion(
            "image_items", PICTURE_ITEMS_QUESTION[_picture_lang(customer_text)],
            "a picture of each item is asked, and the approved brief lists no items to make them from "
            "(image-items-unread)",
            True)

    def _required_skills(self, capability_plan) -> tuple[str, ...]:
        keys = [
            "skill.internal.requirements.clarify",
            "skill.internal.capability.plan",
            "skill.internal.cost.plan",
            "skill.internal.infrastructure.plan",
        ]
        for requirement in capability_plan.requirements:
            if requirement.required:
                keys.extend(skill.key for skill in self.skills.skills_for_capability(requirement.key))
        return tuple(dict.fromkeys(keys))

    def _required_agents(self, required_skills: tuple[str, ...]) -> tuple[str, ...]:
        required = set(required_skills)
        keys = ["agent.chief_orchestrator", "agent.venice", "agent.capability_planner", "agent.cost_planner"]
        for agent in self.agents.all():
            if required.intersection(agent.allowed_skills):
                keys.append(agent.key)
        return tuple(dict.fromkeys(keys))
