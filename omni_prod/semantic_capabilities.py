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


def _norm(value: str) -> str:
    value = unicodedata.normalize("NFC", value)
    value = re.sub(r"[\u0591-\u05bd\u05bf\u05c1\u05c2\u05c4\u05c5\u05c7\u200b-\u200f\u202a-\u202e\u2066-\u2069]", "", value)
    return " ".join(value.casefold().split())


def validate_decisions(raw: object, *, customer_text: str) -> tuple[list[dict], list[str]]:
    """Reject ungrounded model inferences. Evidence must come from the user text."""
    if not isinstance(raw, list):
        return [], ["semantic_decisions must be a list"]
    validated, rejected, seen = [], [], set()
    for item in raw[:MAX_DECISIONS]:
        if not isinstance(item, dict):
            rejected.append("semantic decision not an object")
            continue
        key, status, evidence, reason = (
            item.get("key"), item.get("decision"), item.get("evidence"), item.get("reason")
        )
        if key not in SUPPORTED or status not in CHOICES or not isinstance(evidence, str) or not isinstance(reason, str):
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
    if len(raw) > MAX_DECISIONS:
        rejected.append("semantic decision limit exceeded")
    return validated, rejected


def updated_decisions(previous: object, new: object) -> list[dict]:
    """Latest user turn supersedes only the named capability; preserve the rest."""
    out = {x["key"]: dict(x) for x in (previous or ()) if isinstance(x, dict) and x.get("key") in SUPPORTED}
    for item in new or ():
        if isinstance(item, dict) and item.get("key") in SUPPORTED:
            out[item["key"]] = dict(item)
    return list(out.values())[:MAX_DECISIONS]


def encode_approved(decisions: object) -> str:
    safe = [dict(x) for x in decisions or () if isinstance(x, dict) and x.get("key") in SUPPORTED]
    return LINE_PREFIX + json.dumps({"version": SCHEMA_VERSION, "decisions": safe[:MAX_DECISIONS]},
                                    separators=(",", ":"), ensure_ascii=False)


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


# The explicit-payment guard must distinguish "אל תבנה תשלום באתר" from
# "צריך תשלום באתר". A broad negation search would also misread "לא רק
# תשלום" and "לא מתכוון לוותר על תשלום" as exclusions.
_PAYMENT_EXCLUSION_BEFORE = re.compile(
    r'(?<![\w\u0590-\u05ff])(?P<no>(?:ו?(?:בלי|ללא|אין)|אל\s+ת(?:בנה|בנו|וסיף|וסיפו|חבר|חברו|שים|שימו|כלול|כללו)|'
    r'לא\s+(?:צריך|צריכה|צריכים|רוצה|רוצים|רוצות|מעוניין|מעוניינת|מעוניינים|לבנות|להוסיף|לחבר|לשים|לכלול|תבנה|תוסיף|תוסיפו|תחבר|'
    r'יכלול|תכלול|יהיה|תהיה)|'
    r'(?:תוריד|תורידו|תסיר|תסירו|להוריד|להסיר)(?=\s+את\s)|'
    r'without|no|do\s+not\s+(?:build|add|include)|don.t\s+(?:build|add|include)))'
    r'\s+(?:שום\s+)?(?:את\s+)?(?:(?:חיבור|אפשרות|יכולת|מערכת|דף|צורך)\s+(?:של\s+|ל|ב)?)?[הב]?$', re.I)
# "אי אפשר בלי תשלום", "cannot sell without payment": the opt-out word is itself denied, so the payment is asked for
# (under_negator reads only the words right before it).
_CANNOT_BEFORE = re.compile(r'(?:אי\s+אפשר|בלתי\s+אפשרי|\bcan.?t\b|\bcannot\b)', re.I)
_PAYMENT_CLAUSE_BREAK = re.compile(r'[.!?;,\n]|(?<![\w\u0590-\u05ff])(?:אבל|אך|אלא|but|however)(?![\w\u0590-\u05ff])', re.I)


def _excluded_payment_match(prompt: str, match: re.Match) -> bool:
    """An explicit-payment phrase is excluded only by a direct, unnegated opt-out in its clause."""
    before = prompt[:match.start()]
    breaks = list(_PAYMENT_CLAUSE_BREAK.finditer(before))
    clause_start = breaks[-1].end() if breaks else 0
    direct = _PAYMENT_EXCLUSION_BEFORE.search(before[clause_start:])
    if direct is None or _CANNOT_BEFORE.search(before[clause_start:clause_start + direct.start('no')]):
        return False
    # "לא בלי תשלום" is a double negation, so it remains an explicit request.
    from .intake.conversation_agent import under_negator
    return not under_negator(prompt, clause_start + direct.start('no'), clause_start + direct.end('no'))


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
            from .capability_dismissal import DECISIONS
            # a key the customer removed with the plan screen's button (capability_dismissal), or one they build without
            if excludable(str(key)) or (decision.get("dismissed") is True and DECISIONS.get(str(key), (False,))[0]):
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
            if not any(not _excluded_payment_match(asked, match) for match in rule.finditer(asked)):
                rule = None
        if status == "not_required" and rule and rule.search(_asked(prompt)):
            continue
        out[key] = status
    return out
