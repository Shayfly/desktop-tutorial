"""Verified semantic capability decisions from the EXISTING intake conversation.

This is a bounded data contract, not an LLM client, builder or authority to pay.
Decisions are recorded in the approved Brief JSON and are therefore bound to
its fingerprint and explicit customer approval. The normal dependency DAG,
provider quote and admission checks remain authoritative.
"""
from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Mapping

SCHEMA_VERSION = 1
LINE_PREFIX = "Semantic capability decisions v1: "
MAX_DECISIONS = 16
# Exclusions can affect ambiguous, user-facing products/capabilities only.
# Never allow a model to suppress the build, testing, preview or security floor.
SUPPORTED = frozenset({
    "target.agent", "ai.agent.tools", "ai.agent.memory", "ai.agent.eval",
    "integration.maps", "integration.messaging", "integration.email", "integration.payment",
    "integration.webhook", "media.audio.tts", "media.audio.stt",
    "media.audio.realtime_voice", "media.image.generate",
    "media.video.generate", "target.mobile", "target.automation",
})
CHOICES = frozenset({"required", "not_required", "uncertain"})
# The website engine's reading of a request (docs/design/site-engine.md section 3): what KIND of site the customer wants. Seven keys
# that join the same list, read only by site_content/reading.py (and, for pictures, by site_art), on the owner's account behind
# OMNI_SITE_FULL_PAGE. None of them is a capability: overrides() ignores them, and none can state a sign-in, personal data or stored
# records, which stay the brief's own button decisions.
SITE_KEYS = frozenset({
    "site.pages.several", "site.catalogue", "site.shop", "site.booking", "site.owner_edits",
    "site.pictures.per_item", "site.pictures.none",
})
SITE_LINE_PREFIX = "Site reading v1: "


def _norm(value: str) -> str:
    value = unicodedata.normalize("NFC", value)
    value = re.sub(r"[\u0591-\u05bd\u05bf\u05c1\u05c2\u05c4\u05c5\u05c7\u200b-\u200f\u202a-\u202e\u2066-\u2069]", "", value)
    return " ".join(value.casefold().split())


def validate_decisions(raw: object, *, customer_text: str, site: bool = False) -> tuple[list[dict], list[str]]:
    """Reject ungrounded model inferences. Evidence must come from the user text. `site`: this turn asked the model for the
    website reading (site_content/reading.py), so SITE_KEYS are keys too; anywhere else they stay unknown keys, as before."""
    if not isinstance(raw, list):
        return [], ["semantic_decisions must be a list"]
    validated, rejected, seen = [], [], set()
    keys = SUPPORTED | SITE_KEYS if site else SUPPORTED
    bound = MAX_DECISIONS + (len(SITE_KEYS) if site else 0)
    for item in raw[:bound]:
        if not isinstance(item, dict):
            rejected.append("semantic decision not an object")
            continue
        key, status, evidence, reason = (
            item.get("key"), item.get("decision"), item.get("evidence"), item.get("reason")
        )
        if key not in keys or status not in CHOICES or not isinstance(evidence, str) or not isinstance(reason, str):
            rejected.append("unsupported semantic decision")
            continue
        if key in seen or not (3 <= len(evidence) <= 240) or not (1 <= len(reason) <= 220):
            rejected.append("duplicate or oversized semantic decision")
            continue
        if _norm(evidence) not in _norm(customer_text):
            rejected.append("semantic decision has no quote from customer message")
            continue
        seen.add(key)
        validated.append({"key": key, "decision": status, "evidence": evidence, "reason": reason})
    if len(raw) > bound:
        rejected.append("semantic decision limit exceeded")
    return validated, rejected


# a website reading answers these two for every request: the customer's words, or "not_asked". An answer that does neither is
# not a "no": it becomes a doubt and the customer is asked (the card never says "no bookings" because a model left a field out).
SITE_ASKS = (("asks_shop", "site.shop"), ("asks_booking", "site.booking"))
UNSAID = "the reading did not say"


def site_asks(raw: dict, decided: list, message: str) -> list[dict]:
    """The decisions the two explicit fields add to the ones the model recorded itself."""
    have, out = {x["key"] for x in decided}, []
    whole = (message or "").strip()[:240]
    for field, key in SITE_ASKS:
        said = raw.get(field)
        if key in have or said == "not_asked" or len(whole) < 3:
            continue
        if isinstance(said, str) and 3 <= len(said) <= 240 and _norm(said) in _norm(message):
            out.append({"key": key, "decision": "required", "evidence": said, "reason": "the reading quoted the request"})
        else:
            out.append({"key": key, "decision": "uncertain", "evidence": whole, "reason": UNSAID})
    return out


def updated_decisions(previous: object, new: object) -> list[dict]:
    """Latest user turn supersedes only the named capability; preserve the rest."""
    keys = SUPPORTED | SITE_KEYS
    out = {x["key"]: dict(x) for x in (previous or ()) if isinstance(x, dict) and x.get("key") in keys}
    for item in new or ():
        if isinstance(item, dict) and item.get("key") in keys and not (item.get("reason") == UNSAID and item["key"] in out):
            out[item["key"]] = dict(item)
    return ([x for k, x in out.items() if k in SUPPORTED][:MAX_DECISIONS]
            + [x for k, x in out.items() if k in SITE_KEYS])


def encode_approved(decisions: object) -> str:
    safe = [dict(x) for x in decisions or () if isinstance(x, dict) and x.get("key") in SUPPORTED]
    return LINE_PREFIX + json.dumps({"version": SCHEMA_VERSION, "decisions": safe[:MAX_DECISIONS]},
                                    separators=(",", ":"), ensure_ascii=False)


def _approved_block(full_prompt: str) -> str | None:
    """The LAST server-generated approved-brief block: the customer's own text can imitate an earlier one."""
    markers = list(re.finditer(
        r"(?m)^--- Approved project brief \(binding; fingerprint [a-f0-9]{16}\) ---$",
        full_prompt or "",
    ))
    return full_prompt[markers[-1].end():] if markers else None


def encode_site(decisions: object) -> str:
    """The approved website reading: written even with no decision, so the build knows the request WAS read."""
    safe = [dict(x) for x in decisions or () if isinstance(x, dict) and x.get("key") in SITE_KEYS]
    return SITE_LINE_PREFIX + json.dumps({"version": SCHEMA_VERSION, "decisions": safe[:len(SITE_KEYS)]},
                                         separators=(",", ":"), ensure_ascii=False)


def read_site(full_prompt: str) -> list[dict] | None:
    """The website reading of the approved block: None when the brief was not read (no line), else its decisions. A line that
    cannot be read raises ValueError: an approved reading is never dropped silently."""
    block = _approved_block(full_prompt)
    lines = [s for s in (block or "").splitlines() if s.startswith(SITE_LINE_PREFIX)]
    if not lines:
        return None
    try:
        parsed = json.loads(lines[-1][len(SITE_LINE_PREFIX):])
        version, raw = parsed["version"], parsed["decisions"]
    except (ValueError, TypeError, KeyError) as exc:
        raise ValueError(f"the approved site reading cannot be read: {type(exc).__name__}") from exc
    if version != SCHEMA_VERSION or not isinstance(raw, list) or len(raw) > len(SITE_KEYS):
        raise ValueError(f"the approved site reading is not version {SCHEMA_VERSION}")
    accepted, rejected = validate_decisions(
        raw, customer_text="\n".join(str(x.get("evidence", "")) for x in raw if isinstance(x, dict)), site=True)
    if rejected or any(x["key"] not in SITE_KEYS for x in accepted):
        raise ValueError(f"the approved site reading holds a decision that is not valid: {rejected[:2]}")
    return accepted


def read_approved(full_prompt: str) -> list[dict]:
    """Read only the generated approved-brief section, never a raw user sentence."""
    # Use the LAST canonical server-generated marker; a customer's original
    # prompt can contain text imitating an approved brief and must not create
    # authoritative capability decisions. The generated block is appended by
    # discovery.requirements_text() after the untrusted customer text.
    markers = list(re.finditer(
        r"(?m)^--- Approved project brief \(binding; fingerprint [a-f0-9]{16}\) ---$",
        full_prompt,
    ))
    if not markers:
        return []
    block = full_prompt[markers[-1].end():]
    lines = [s for s in block.splitlines() if s.startswith(LINE_PREFIX)]
    if len(lines) != 1:
        return []
    try:
        parsed = json.loads(lines[0][len(LINE_PREFIX):])
    except (ValueError, TypeError):
        return []
    if not isinstance(parsed, dict) or parsed.get("version") != SCHEMA_VERSION:
        return []
    raw = parsed.get("decisions")
    if not isinstance(raw, list) or len(raw) > MAX_DECISIONS:
        return []
    # Each turn was checked against the CURRENT message before its evidence
    # was stored in the versioned brief. Later replies can legitimately differ
    # from the original project prompt; that prompt alone is not sufficient to
    # verify the source evidence. On read, enforce the same bounded schema.
    accepted, _ = validate_decisions(
        raw, customer_text="\n".join(str(x.get("evidence", "")) for x in raw if isinstance(x, dict)))
    return accepted


# Independent explicit-request guard. An AI can disambiguate weak keyword
# matches, but cannot silently exclude an unambiguous, customer-requested tool.
# Other security/build floor capabilities are outside SUPPORTED entirely.
_EXPLICIT_USER_INTENT = {
    "target.agent": re.compile(r"\b(?:AI agent|AI assistant|voice assistant|chatbot|autonomous agent)\b|סוכן\s*(?:AI|בינה)", re.I),
    "integration.maps": re.compile(r"\b(?:interactive maps?|map integration|GPS map)\b|מפות?\s+אינטראקטיבי", re.I),
    "media.audio.tts": re.compile(r"\b(?:text.to.speech|narration|tts|voice.over)\b|קריינות", re.I),
    # 2026-11-09: a model may exclude payments ("בלי תשלום") but never a clear request to take money online.
    "integration.payment": re.compile(r"\b(?:checkout|credit card|online payment|pay online|stripe|paypal)\b|"
                                      r"סליקה|כרטיס אשראי|(?:תשלום|לשלם|ישלמו|שלמו) (?:באשראי|אונליין|מקוון|באתר|דרך האתר|בכרטיס)", re.I),
    "integration.email": re.compile(r"\b(?:send (?:an? )?email|email notifications?|newsletter)\b|שליחת?\s+(?:מייל|דוא)", re.I),
}


def _asked(prompt: str) -> str:
    """V2 WIP-1: what the customer asked for is the prompt without what they excluded ("אל תבנו סליקה" is no ask for a
    checkout). Main reads the raw text; only the owner's flagged turn reads the filtered one."""
    from .intake import lead
    if not lead.reads(prompt):
        return prompt
    from .intake.contract import strip_negated
    return strip_negated(prompt)


# One reader of a plain refusal, for the first message (overrides, below) and for the reply to "this is not available yet; build without it?"
# (conversation/supervisor.py). It accepts only a sentence that is a refusal from end to end: "לא צריך הרשמה ולא צריך תשלום באתר". Anything else
# ("אל תשכח את התשלום", "בלי תשלום אין לי עסק", "תוריד את הסליקה לתחתית העמוד") is a doubt, and a doubt is asked with two buttons: a payment is
# never dropped by a guess (the second review of #753 broke two looser readers with exactly such sentences).
REFUSED_WORDS = {
    'integration.payment': r'(?:online\s+|credit\s+card\s+)?payments?|checkout|תשלומים|תשלום|סליקת\s+אשראי|סליקה|כרטיסי?\s+אשראי|stripe|paypal|(?:ال)?دفع',
    'integration.maps': r'(?:interactive\s+)?maps?|מפות|מפה|(?:ال)?خريطة',
    'integration.email': r'(?:(?:שליחת|לשלוח|to\s+send)\s+)?(?:אימיילים|אימייל|מיילים|מייל|דוא["\u05f4]?ל|דואר\s+אלקטרוני|ניוזלטרים|ניוזלטר|e-?mails?|newsletters?)|(?:ال)?بريد',
    'integration.messaging': r'(?:(?:שליחת|לשלוח|to\s+send)\s+)?(?:הודעות|הודעת|הודעה)(?:\s+(?:sms|טקסט|וואטסאפ|ווטסאפ))?|text\s+messages?|sms|ווטסאפ|וואטסאפ|whatsapp|(?:ال)?رسائل'}
_SUBJECT = r'(?:(?:אני|אנחנו|אנו|האתר|באתר|the\s+site|i|we|פשוט|please|בבקשה)\s+)*'
_REFUSE = (r'(?:ש?(?:בלי|ללא)|without|no(?:\s+need\s+for)?|ש?אין(?:\s+צורך)?|ש?לא\s+(?:צריך|צריכה|צריכים|צריכות|רוצה|רוצים|רוצות|מעוניין|מעוניינת|מעוניינים|'
           r'לבנות|להוסיף|לחבר|לשים|לכלול|תבנה|תבנו|תוסיף|תוסיפו|תחבר|תחברו|יכלול|תכלול|יהיה|תהיה|יהיו)|'
           r'אל\s+ת(?:בנה|בני|בנו|וסיף|וסיפי|וסיפו|חבר|חברי|חברו|שים|שימי|שימו|כלול|כללי|כללו)|תוריד[יו]?|תסיר[יו]?|תוותר[יו]?\s+על|'
           r"(?:do\s+not|don['\u2019]?t)\s+(?:build|add|include|want|need)|remove|skip|drop|بدون|من\s+دون|بلا|لا\s+(?:أريد|نريد|أحتاج|نحتاج))")
_THING = r'\s+(?:שום\s+|any\s+|an?\s+|the\s+)?(?:את\s+)?(?:(?:חיבור|אפשרות|יכולת|מערכת|דף|צורך)\s+(?:של\s+|ל|ב)?)?[הבל]?'
_WHERE = (r'(?:\s+(?:הזאת|הזו|הזה|האלה|האלו|באתר|אונליין|מקוונים|מקוון|באשראי|אינטראקטיביות|אינטראקטיבית|בכלל|כרגע|עכשיו|בינתיים|בשלב\s+זה|בבקשה|תודה|'
          r'on\s+the\s+(?:site|website)|online|here|for\s+now|at\s+all|please|thanks))*')
_POLITE = re.compile(r'(?:כן|לא|טוב|תודה|בבקשה|(?:כבר\s+)?אמרתי(?:\s+כבר)?|yes|no|ok|okay|thanks|please|(?:פשוט\s+)?(?:תבנה|תבנו|תמשיך|תמשיכו)|go\s+on|'
                     r'ו?(?:נוסיף|תוסיף|תוסיפו)(?:\s+(?:את\s+זה|אותו|אותה))?\s+(?:אחר\s+כך|מאוחר\s+יותר|בהמשך)|maybe\s+later|later)', re.I)
# another thing a site can do without, by name: any other noun after "no" is the price of the refusal ("בלי תשלום באתר, אין טעם", "no payments, no business")
_SPARE = (r'(?:הרשמה|התחברות|כניסה|חשבונות|log-?in|sign-?(?:in|up)|registration|accounts?|(?:עגלת|סל)\s+קניות|(?:shopping\s+)?cart|צ.?אט|chat|טופס|טפסים|forms?|'
          r'יומן|לוח\s+שנה|calendar|הזמנת\s+תורים|גלריה|gallery|בלוג|blog|פרסומות|ads?|אנימציות|אנימציה|animations?|סל|עגלה|סיסמאות|סיסמה|passwords?|'
          r'אזור\s+אישי|' + '|'.join(REFUSED_WORDS.values()) + r')')
_OTHER_REFUSAL = re.compile(_SUBJECT + _REFUSE + _THING + _SPARE + _WHERE, re.I)
# a shop or users can be the price too ("no payments, no users"): only before the payment, and not with a bare "no / אין"
_SHOP_OR_USERS = re.compile(_SUBJECT + r'(?!(?:ש?אין(?!\s+צורך)|no(?!\s+need))\s)' + _REFUSE + _THING + r'(?:חנות|משתמשים|(?:user\s+)?accounts?|shop|store|users?)' + _WHERE, re.I)
_SPLIT = re.compile(r"\s*[,،;]\s*|\s+(?=ו(?:ש?בלי|ש?ללא|ש?לא|ש?אין|אל|תוריד|תסיר|תוותר|נוסיף)\S*(?:\s|$))|\s+and\s+(?=(?:no|without|don|do\s+not)\b)", re.I)
_DENIES = re.compile(r"(?<![\w\u0590-\u05ff])[ושה]{0,2}(?:לא|אל|אי|אין|בלי|ללא|בלתי|אסור|חייב|חייבת|חייבים|חובה)(?![\w\u0590-\u05ff])|"
                     r"\b(?:not|no|without|cannot|never|must|unless|(?:do|does|did|is|are|was|ca|wo|would|should|could)n['\u2019]?t)\b", re.I)


def _clauses(sentence: str) -> list[str]:
    return [re.sub(r'^ו(?=ש?(?:בלי|ללא|לא|אין)|אל\s|תוריד|תסיר|תוותר)', '', c.strip()) for c in _SPLIT.split(sentence) if c and c.strip()]


_GO_ON = (r'(?:(?:פשוט\s+)?(?:תבנה|תבנו|תתחיל|תתחילו|תמשיך|תמשיכי|תמשיכו|נמשיך|נתחיל)(?:\s+(?:הלאה|ככה|לבנות|(?:לבנות\s+)?(?:את\s+)?(?:האתר|המשחק|האפליקציה|הכל)))?|'
          r'(?:go\s+on|continue|build\s+(?:it|the\s+(?:site|game|app))))')
_KIND = (r'(?:תודה(?:\s+רבה)?(?:\s+לך|\s+לכם)?|שיהיה\s+(?:לך|לכם)\s+(?:יום|ערב|לילה|שבוע)\s+טוב|(?:יום|ערב|לילה)\s+טוב|אין\s+בעיה|הכל\s+(?:טוב|בסדר)|בסדר|סבבה|מעולה|אחלה|'
         r'עכשיו|כרגע|בינתיים|בבקשה|no\s+problem|that.?s\s+(?:fine|ok)|fine|great|for\s+now|now|thanks(?:\s+a\s+lot)?|thank\s+you|please|شكرا|شكرًا|من\s+فضلك)')
_LATER = r'(?:אחר\s+כך|מאוחר\s+יותר|בהמשך|later)'
_ADD_LATER = (r'(?:(?:נוסיף|אוסיף|תוסיף|תוסיפו)(?:\s+(?:את\s+)?\S+){0,3}?\s+' + _LATER + r'|' + _LATER + r'\s+(?:נוסיף|אוסיף|תוסיף|תוסיפו)(?:\s+(?:את\s+)?\S+){0,3}|'
              r'(?:we.?ll|we\s+will|i.?ll|i\s+will)\s+add\s+(?:\S+\s+){0,3}?' + _LATER + r'|(?:maybe\s+)?' + _LATER + r')')
_COURTESIES = re.compile(r'(?:(?:' + _GO_ON + r'|' + _KIND + r'|' + _ADD_LATER + r')(?:\s+|$))+', re.I)


def courtesies_only(tail: str) -> bool:
    """What stands beside a refusal is only thanks, "go on" or "we will add it later", clause by clause. For a reply to our question only: in a first message
    a clause that names a payment is a request, however it goes on."""
    clauses = [re.sub(r'^(?:ו(?=[א-ת]{2})|and\s+|but\s+|אבל\s+)', '', c.strip(), flags=re.I) for c in re.split(r'[,،.;!]|\s(?=ו(?:שיהיה|אין\s+בעיה|תמשי|נמשיך|נוסיף|תוסיפ|תודה)|and\s)', tail)]
    return all(_COURTESIES.fullmatch(c) for c in clauses if c)


def plain_refusal(sentence: str, key: str, *, after_a_description: bool = False, reply: bool = False) -> bool:
    """True only when `sentence` is a refusal of `key` from end to end: every clause refuses something or is a courtesy, and one refuses `key`.
    `after_a_description`: the request itself may come first ("אתר עם מחירון, בלי תשלום באתר"): a clause before the refusal that denies nothing and
    does not name `key`. `reply`: it answers our own question, so thanks, "go on" and "we will add it later" may stand beside it.
    A brand alone refuses nothing: "without paypal" may still mean payment by card."""
    this = re.compile(_SUBJECT + _REFUSE + _THING + r'(?!(?:stripe|paypal)\b)(?:' + REFUSED_WORDS[key] + r')' + _WHERE, re.I)
    named = re.compile(r'(?:' + REFUSED_WORDS[key] + r')', re.I)
    found = False
    for clause in _clauses(sentence.strip().rstrip('.!')):
        if this.fullmatch(clause):
            found = True
        elif reply and courtesies_only(clause):       # "we will add the map later" names it and asks for nothing now
            continue
        elif found and key == 'integration.payment' and _PAYS_THERE.fullmatch(clause):
            continue                                  # "no payment on the site, they pay at the studio"
        elif named.search(clause):
            return False
        elif not (_POLITE.fullmatch(clause) or _OTHER_REFUSAL.fullmatch(clause) or (not found and _SHOP_OR_USERS.fullmatch(clause))
                  or (after_a_description and not found and not _DENIES.search(clause))):
            return False
    return found


_PAYMENT_READ = 200          # characters read on each side of the phrase: bounded, so a long prompt stays fast; a longer sentence is a doubt
# the sentence after the refusal can take it back ("בלי תשלום באתר. רק בסל."), and a named processor means a payment is wanted somewhere
_TAKES_BACK = re.compile(r'[\s.!\n]*(?:רק|אלא|אבל|אך|תחבר|תחברו|תתחבר|תתחברו|תעביר|תעבירו|תשים|תשימו|only|just|but|instead|use|connect|move)(?![\w\u0590-\u05ff])', re.I)
_PROCESSOR = re.compile(r'טרנזיל|קארדקום|משולם|פייבוקס|פיי ?פלוס|(?<![\u0590-\u05ff])ב?ביט(?![\u0590-\u05ff])|\b(?:tranzila|cardcom|meshulam|paybox|payplus|bit)\b', re.I)


_PAYS = re.compile(r'(?<![א-ת\w])[ושהכ]{0,2}(?:משלם|משלמת|משלמים|ישלם|ישלמו|לשלם|תשלום|תשלומים|סליקה|קונה|קונים|לקנות|יקנו|קנייה|קניה|רכישה|לרכוש|למכור|מוכרים|נמכר|נמכרים|מנוי|באשראי)(?![א-ת\w])|\b(?:pay|pays|paying|payments?|checkout|charged|buy|buys|buying|sells?|selling|purchases?|subscriptions?|by (?:credit )?card)\b', re.I)
# a clause that says from end to end that customers pay in person. Closed: "directly", "in the shop" and "instead" (במקום) also stand in wishes to pay on the site
_PLACE = (r'(?:אצלי|אצלנו|במזומן|במקום|בסטודיו|בקליניקה|בהגעה|בסוף\s+(?:הטיפול|הפגישה|השיעור|התור)|אחרי\s+(?:הטיפול|הפגישה|השיעור)|בהעברה\s+בנקאית|(?:in\s+)?cash|in\s+person|on\s+arrival|'
          r'by\s+bank\s+transfer|the\s+instructor\s+directly|at\s+the\s+(?:studio|clinic|gym|counter|door|office))')
_PAYS_THERE = re.compile(r'\s*(?:(?:ה?לקוחות|הם|אנחנו|(?:the\s+)?(?:clients|customers)|they)\s+)?(?:משלמים|ה?תשלום|pay)(?:\s+(?:באשראי|by\s+card))?\s+' + _PLACE +
                         r'(?:\s+(?:ו|או\s+|or\s+|and\s+)?(?:' + _PLACE + r'|באשראי|by\s+card))*\s*', re.I)


def _excluded_payment_match(prompt: str, match: re.Match) -> bool:
    """The payment phrase stands in a sentence that plainly refuses payment. Every doubt answers False: the phrase stays a request."""
    start, end = max(0, match.start() - _PAYMENT_READ), min(len(prompt), match.end() + _PAYMENT_READ)
    before, after = prompt[start:match.start()], prompt[match.end():end]
    cut, stop = max(before.rfind(c) for c in '.!?\n:'), re.search(r'[.!?\n]', after)
    if (cut < 0 and start > 0) or (stop is None and end < len(prompt)) or (stop is not None and stop.group() == '?'):
        return False
    rest = after[stop.end():] if stop else ''
    sentence = before[cut + 1:] + match.group() + (after[:stop.start()] if stop else after)
    if any(_PAYS.search(s) and not _PAYS_THERE.fullmatch(s) and not plain_refusal(s, 'integration.payment') for s in re.split(r'[.!?]', rest.split('\n')[0])):
        return False                     # "No checkout. Customers pay by card on each page."
    return plain_refusal(sentence, 'integration.payment', after_a_description=True) and not _TAKES_BACK.match(rest)


def asked_explicitly(key: str, prompt: str) -> bool:
    """The customer's words ask for `key` by name (_EXPLICIT_USER_INTENT); False for a key with no such rule."""
    words = _EXPLICIT_USER_INTENT.get(key)
    return bool(words and words.search(_asked(prompt)))


def overrides(decisions: object, *, prompt: str = "") -> dict[str, str]:
    """Only validated semantic decisions influence the capability DAG.

    A model 'not_required' must never override a clearly explicit user ask.
    """
    out = {}
    for decision in decisions or ():
        if not isinstance(decision, Mapping):
            continue
        key, status = decision.get("key"), decision.get("decision")
        # 77: the customer's own "build without it" (product_architect.read_customer_exclusions, from the generated
        # brief line only -- validate_decisions/read_approved rebuild every model decision without this flag).
        if decision.get("customer") is True and status == "not_required":
            from .build_readiness import excludable
            from .capability_dismissal import recorded
            # a key the customer removed with the plan screen's button (capability_dismissal), or one they build without. A key released
            # while it blocked is one of them (capability_dismissal.recorded): the record held it and the plan brought it back
            if excludable(str(key)) or (decision.get("dismissed") is True and recorded(str(key))):
                out[key] = status
            continue
        if key not in SUPPORTED or status not in ("required", "not_required"):
            continue
        rule = _EXPLICIT_USER_INTENT.get(key)
        if status == "not_required" and key == "integration.payment" and rule:
            # A phrase such as "אל תבנה תשלום באתר" contains the same words as
            # an explicit payment request. The guard protects actual requests,
            # not matches inside a customer's exclusion.
            asked = _asked(prompt)
            if not _PROCESSOR.search(asked) and all(_excluded_payment_match(asked, match) for match in rule.finditer(asked)):
                rule = None
        if status == "not_required" and rule and rule.search(_asked(prompt)):
            continue
        out[key] = status
    return out
