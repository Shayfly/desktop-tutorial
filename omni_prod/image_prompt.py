"""The prompt a generated image is made from (#324, Michael 2026-11-13).

The image is made from the brief: the clause of the approved request that describes it (constraints.subject, in the
customer's language -- it is also the image's alt), with the plan's style direction (constraints.style /
constraints.colours). The image model understands English best, so that source is translated ONCE into one English
line, the translation is saved next to the image (`.../capabilities/<requirement>/prompt-en.txt`) and reused on every
retry or recovery -- never translated again. The negative list is fixed text appended here, not left to a model:
no text, no letters, no logos, no watermark, no user-interface elements.

The translation is a model call through the build's own gateway: the build's model budget, the kill switches and the
write-ahead attempt ledger apply to it like any other call. A translation that does not come back as one plain English
line stops the image (fail closed): no paid image request goes out from an untranslated or malformed prompt.
"""
from __future__ import annotations

import re
from dataclasses import replace

from .artifact_keys import build_capability_artifact_key
from .capabilities import CapabilityPlan

IMAGE_CAPABILITY = 'media.image.generate'
NEGATIVE = 'No text, no letters, no logos, no watermark, no user interface elements.'
FILENAME = 'prompt-en.txt'
MAX_CHARS = 400
MAX_DETAIL_SOURCE = 120       # characters of a dish's description sent to the translation (English stays under MAX_CHARS)
# a picture left out (its English prompt cannot be made) is a plan note of generated_images.left_out_note, said to the customer
_NON_LATIN = re.compile(r'[֐-׿؀-ۿ]')

SYSTEM = ('You write prompts for an image generation model. Translate the description below into ONE line of plain '
          'English that describes the image to draw: its subject, then its style and colours. Keep every concrete '
          'detail; add nothing the description does not say. Never write a Hebrew or Arabic letter: the picture has no '
          'text, so a name or a title that is not English is left out. Output only that line: no quotes, no labels, no '
          'explanations.')


MAX_DETAIL = 200


class ImagePromptError(RuntimeError):
    """The English prompt could not be made; no image request is sent.
    `translation_failed` is True when the model call itself failed (not when its answer was unusable); `details` is then the
    real cause, redacted, as lines of at most 200 characters each (2026-12-21: the owner's card said only "ModelGatewayError")."""
    translation_failed = False
    details: tuple = ()


MIN_INPUT_RUN = 12          # a run this long that is also in the customer's text is the customer's text, not a diagnosis
_ESCAPES = re.compile(r'\\u([0-9a-fA-F]{4})|((?:%[0-9a-fA-F]{2}|\+)+)')      # \uXXXX (either hex case) and a %XX run, as a provider echoes Hebrew


def _units(line: str) -> list:
    """(character, start, end) of `line` with its \\uXXXX and %XX (UTF-8) escapes decoded; a decoded character carries the span of
    the whole escape it came from, so masking it hides the whole escape."""
    out, pos = [], 0

    def raw(lo, hi):
        out.extend((line[k], k, k + 1) for k in range(lo, hi))
    for m in _ESCAPES.finditer(line):
        raw(pos, m.start())
        if m.group(1):
            out.append((chr(int(m.group(1), 16)), m.start(), m.end()))
        elif '%' in m.group(2):                      # a %XX run, `+` as a space (form encoding)
            data = b''.join(b' ' if tok == '+' else bytes.fromhex(tok[1:]) for tok in re.findall(r'%[0-9a-fA-F]{2}|\+', m.group(2)))
            # an escape cut in the middle of a letter ends in half a character: that half is dropped, the rest is still read
            out.extend((ch, m.start(), m.end()) for ch in data.decode('utf-8', errors='ignore'))
        else:
            raw(m.start(), m.end())                  # a lone `+` is a plus
        pos = m.end()
    raw(pos, len(line))
    return out


def _normalised(units: list) -> tuple[str, list]:
    """The comparison form of `units` and, for each of its characters, the span of `line` it came from: NFC (an accent typed as one
    character or as two is the same), case-folded, and every run of white space or underscores one space."""
    import unicodedata
    chars, spans, i = [], [], 0
    while i < len(units):
        j, lo, hi = i + 1, units[i][1], units[i][2]
        while j < len(units) and unicodedata.combining(units[j][0]):
            lo, hi, j = min(lo, units[j][1]), max(hi, units[j][2]), j + 1
        cluster = ''.join(u[0] for u in units[i:j])
        if cluster == '_' or cluster.isspace():
            if chars and chars[-1] == ' ':
                spans[-1] = (spans[-1][0], hi)
            else:
                chars.append(' ')
                spans.append((lo, hi))
        else:
            for ch in unicodedata.normalize('NFC', cluster).casefold():
                chars.append(ch)
                spans.append((lo, hi))
        i = j
    return ''.join(chars), spans


def _mask_input(line: str, source: str) -> str:
    """Replace every run of MIN_INPUT_RUN or more characters of `line` that also occurs in `source` (what the customer wrote,
    which a provider's 400 may echo back) with [INPUT]. The comparison ignores what a provider or the log line changes in
    the echo: case, NFC/NFD, runs of white space and underscores, \\uXXXX and %XX escapes. A run shorter than that is
    kept: it is diagnostic (a parameter name, a limit), not private."""
    import unicodedata
    n = MIN_INPUT_RUN
    src = re.sub(r'[\s_]+', ' ', unicodedata.normalize('NFC', source).casefold())
    if len(src) < n:
        return line
    text, spans = _normalised(_units(line))
    hidden = []
    for i in range(len(text) - n + 1):
        if text[i:i + n] in src:
            hidden.extend(spans[i:i + n])
    if not hidden:
        return line
    merged = []
    for lo, hi in sorted(set(hidden)):
        if merged and lo <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], hi)
        else:
            merged.append([lo, hi])
    out, pos = [], 0
    for lo, hi in merged:
        out.append(line[pos:lo])
        out.append('[INPUT]')
        pos = hi
    out.append(line[pos:])
    return ''.join(out)


def failure_details(exc: BaseException, source: str = '') -> tuple[str, ...]:
    """`Type: short message` as lines of at most 200 characters, one line, through the platform's one redaction layer. The router's
    "all model routes failed: <model>: <why>; <model>: <why>" becomes one line PER ROUTE, so no route's reason is cut away by
    the others (the model that answers is usually the last one). ORDER, each step locked by a test: split, redact (so a key that overlaps
    the customer's text is redacted whole, not left in pieces by the mask), mask the customer's own text (`source`), and only
    then cut to 200 characters (a cut first would leave half a key or half the customer's text that neither the redaction
    nor the mask recognises)."""
    from .secret_redaction import redact
    name = type(exc).__name__
    text = ' '.join(str(exc).split())
    head = 'all model routes failed: '
    # split BEFORE redacting: a redacted token may swallow the separator
    parts = [p for p in text[len(head):].split('; ') if p] if text.startswith(head) else [text]
    lines = tuple(_mask_input(redact(f'{name}: {p}'), source)[:MAX_DETAIL] for p in parts)
    return lines or (f'{name}:',)


def source_text(constraints) -> str:
    """What is translated: the brief's own words for the image and the plan's style direction."""
    parts = [str(constraints.get('subject') or '').strip()]
    detail = str(constraints.get('detail') or '').strip()
    if len(detail) > MAX_DETAIL_SOURCE:          # the English line is bounded (MAX_CHARS): a long description is cut at a word
        detail = detail[:MAX_DETAIL_SOURCE].rsplit(' ', 1)[0]
    if detail:                       # a dish: its name, then what is in it (the menu line); the subject stays its alt
        parts[0] = f'{parts[0]}: {detail}'
    style = str(constraints.get('style') or '').strip()
    colours = str(constraints.get('colours') or '').strip()
    if style:
        parts.append(f'Style: {style}')
    if colours:
        parts.append(f'Colours: {colours}')
    return '. '.join(p for p in parts if p)


# A quoted or bracketed span that holds a Hebrew or Arabic letter: a name or a title the translation kept as written.
# Only double quotes, guillemets, gershayim and brackets delimit it -- never an apostrophe, which is English's own
# possessive ("The shop's ... the owner's" is no quotation; review of 81476d27, S2).
_QUOTED_NON_LATIN = re.compile('(?:["“”„«»״][^"“”„«»״\n]*[֐-׿؀-ۿ][^"“”„«»״\n]*["“”„«»״]'
                               r'|\([^()\n]*[֐-׿؀-ۿ][^()\n]*\)|\[[^\[\]\n]*[֐-׿؀-ۿ][^\[\]\n]*\])')
_LATIN_WORD = re.compile(r'[A-Za-z]{2,}')
MIN_ENGLISH_WORDS = 4         # what is left after a name is taken out must still describe a picture


def without_foreign_text(text: str) -> tuple[str, list[str]]:
    """(the translation with every quoted or bracketed span that holds a Hebrew or Arabic letter taken out, the spans
    taken out). Production 2026-12-02/03 (bld_c4c42fae, bld_528a4096): the subject said 'with the name "מגיני הכוכבים"
    at the top', the translation kept the name, and the whole build died with 'the translation is not English'. The
    picture carries no text (NEGATIVE), so a quoted name has no place in the prompt. Nothing else is taken out: a bare
    Hebrew word is an untranslated description, and validate_english still refuses it (review of 81476d27, S2: 'A חלל
    כהה ...' had become 'A')."""
    spans = [m.group(0) for m in _QUOTED_NON_LATIN.finditer(text or '')]
    kept = _QUOTED_NON_LATIN.sub(' ', text or '')
    return ' '.join(kept.split()), spans


def validate_english(text: str, *, limit: int = MAX_CHARS) -> str:
    line = ' '.join((text or '').split()).strip(' "\'')
    if not line:
        raise ImagePromptError('the translation came back empty')
    if _NON_LATIN.search(line):
        raise ImagePromptError('the translation is not English')
    if len(line) > limit:
        raise ImagePromptError(f'the translation is longer than {limit} characters')
    return line


def without_foreign_words(text: str) -> str:
    """`text` less every word that holds a Hebrew or Arabic letter; an answer with too little English left describes no picture and is refused."""
    kept = ' '.join(word for word in (text or '').split() if not _NON_LATIN.search(word))
    if len(_LATIN_WORD.findall(kept)) < MIN_ENGLISH_WORDS:
        raise ImagePromptError(f'with the words that are not English taken out, fewer than {MIN_ENGLISH_WORDS} English words describe the picture')
    return kept


def shortened(text: str, limit: int = MAX_CHARS) -> str:
    """`text` as one line of at most `limit` characters, cut where a sentence ends, else at a comma, else at a word; the cut keeps at least
    half of the room, so one early full stop does not leave a prompt of three words."""
    line = ' '.join((text or '').split()).strip(' "\'')
    if len(line) <= limit:
        return line
    head = line[:limit + 1]
    for marks in ('.!?;', ','):
        at = max(head.rfind(m + ' ') for m in marks)
        if at >= limit // 2:
            return head[:at].rstrip(' ,;')
    return head.rsplit(' ', 1)[0].rstrip(' ,;')[:limit]


# A picture that is drawn, not photographed: the English line (which carries the style) or the stated style says so. For
# it the fixed "realistic, high quality" is not said (production 2026-12-17: a 2D illustration was asked for twice and
# both prompts ended "realistic, high quality").
_DRAWN = re.compile(r'illustrat|\b2[\s-]?d\b|cartoon|\bflat\b|pixel|vector|comic|anime|\bdrawn\b|drawing|watercolou?r|sketch|'
                    r'paint(?:ed|ing)|איור|ציור|קריקטור|דו[\s-]?ממד|פיקסל|וקטור|קומיקס|رسم|كرتون', re.I)


def finish_for(english: str, style: str = '') -> str:
    """'; realistic, high quality' for a picture that is not drawn, else nothing."""
    return '' if _DRAWN.search(f'{style or ""} {english or ""}') else '; realistic, high quality'


def final_prompt(english: str, purpose: str, style: str = '') -> str:
    """The English description, the page purpose, and the fixed negative list. `style`: the picture's stated style
    (constraints.style); an illustration, 2D or cartoon style never gets "realistic, high quality"."""
    return f'{english.rstrip(".")}. Original {purpose} for a web page{finish_for(english, style)}. {NEGATIVE}'


def _cached(store, key):
    if store is None:
        return None
    try:
        return bytes(store.get_bytes(key)).decode('utf-8')
    except Exception:   # missing object: not translated yet
        return None


def english_for(constraints, *, translate, store, key, stripped: list | None = None, room: int | None = None) -> str:
    """The saved translation when there is one; otherwise translate once and save it. A quoted name the translation kept
    in Hebrew or Arabic is taken out (without_foreign_text), logged, and appended to `stripped` (the build's evidence).
    The result is validated BEFORE it is saved, so a stub is never cached.
    `room`: the characters the line may have, and a longer one is cut at a sentence and logged, not refused (None: MAX_CHARS, refused). A game's description is its whole request
    (production 2026-12-23, "IRON FIGHTERS": the gateway continues an answer that reached its output limit, the line passed 400 characters
    and the build stopped before the first picture)."""
    saved = _cached(store, key)
    if saved is not None:
        return validate_english(saved)
    source = source_text(constraints)
    translated = source if not _NON_LATIN.search(source) else translate(source)
    english, spans = without_foreign_text(translated)
    if room is not None and len(whole := ' '.join(english.split())) > room:
        import logging
        english = shortened(whole, room)
        logging.getLogger(__name__).warning('IMAGE_PROMPT_SHORTENED from=%d to=%d characters', len(whole), len(english))
    english = validate_english(english, limit=room or MAX_CHARS)
    if spans and len(_LATIN_WORD.findall(english)) < MIN_ENGLISH_WORDS:
        # 'Translation: "כוס קפה"' less its quotation is 'Translation:': no picture is described (review of 81476d27, S2)
        raise ImagePromptError(f'with the quoted non-English text taken out, fewer than {MIN_ENGLISH_WORDS} English '
                               'words describe the picture')
    if spans:
        import logging
        logging.getLogger(__name__).warning('IMAGE_PROMPT_STRIPPED key=%s spans=%d: %s', key, len(spans), ' | '.join(spans))
        if stripped is not None:
            stripped.extend(spans)
    if store is not None:
        try:
            store.put_bytes(key, english.encode('utf-8'))
        except KeyError:   # another worker saved it first: use the saved one
            return validate_english(_cached(store, key) or english)
    return english


def prepare_image_prompts(plan: CapabilityPlan, *, translate, store, build_id: str, project_id: str,
                          only=None) -> CapabilityPlan:
    """Every image requirement with a subject from the brief gets its final English prompt (constraints.prompt,
    which the image provider sends as is). The Hebrew subject stays for the alt. Other requirements: unchanged.
    `only`: the requirement ids a provider is assigned to -- nothing is translated for an image that will not be
    generated (a NOT_CONFIGURED one blocks the build without a translation call)."""
    if plan is None:
        return plan
    from .a4 import GALLERY_PURPOSE, ITEM_PURPOSE
    changed, dropped = [], []
    for req in plan.requirements:
        constraints = dict(req.constraints or {})
        if (req.key != IMAGE_CAPABILITY or not constraints.get('subject') or constraints.get('prompt')
                or (only is not None and req.id not in only)):
            changed.append(req)
            continue
        key = build_capability_artifact_key(project_id=project_id, build_id=build_id, requirement_id=req.id,
                                            filename=FILENAME)
        stripped: list[str] = []
        try:
            english = english_for(constraints, translate=translate, store=store, key=key, stripped=stripped)
        except ImagePromptError as exc:
            if req.purpose not in (ITEM_PURPOSE, GALLERY_PURPOSE):
                raise                    # the main picture, an icon: the build stops, as before
            # a dish or a gallery picture whose English prompt cannot be made is left out, said, and the build goes on
            # (a 200-character dish description made a translation over MAX_CHARS and failed the WHOLE build)
            import logging
            logging.getLogger(__name__).error('IMAGE_PROMPT_DROPPED requirement=%s subject=%r: %s', req.id,
                                              constraints.get('subject'), exc)
            from .generated_images import LEFT_OUT_PROMPT, left_out_note
            dropped.append(left_out_note(picture='dish' if req.purpose == ITEM_PURPOSE else 'gallery',
                                         subject=str(constraints.get('subject') or ''), why=LEFT_OUT_PROMPT))
            continue
        constraints['prompt_en'] = english
        if stripped:                                    # evidence: what the translation kept and the prompt left out
            constraints['prompt_stripped'] = stripped
        constraints['prompt'] = final_prompt(english, req.purpose, str(constraints.get('style') or ''))
        changed.append(replace(req, constraints=constraints))
    return replace(plan, requirements=tuple(changed), notes=tuple(plan.notes) + tuple(dropped))


def gateway_translator(gateway, rule: str = '', *, max_tokens: int = 200, policy_goes_up: bool = False):
    """One call through the build gateway (budget, kill switches, ledger). `rule`: one more instruction of the caller (game_look_choice.TRANSLATOR_RULE); none: SYSTEM as it is. `max_tokens`: of the first answer; a caller that asks for a long line asks for more
    (an answer cut at its limit is continued by another paid request, and the joint can glue two words). The owner's stop, the deadline and a ledger failure are raised as they are.
    A refused model policy (budget) is a failed translation, so a site drops that dish or gallery picture and goes on; `policy_goes_up` (a game's build): it is raised as it is."""
    def translate(text: str) -> str:
        try:
            return gateway.complete(system=SYSTEM + rule, user=text, temperature=0.0, max_tokens=max_tokens, task='general')
        except Exception as exc:
            from .verification_verdict import reraise_control
            from .model_policy import ModelPolicyViolation
            if policy_goes_up or not isinstance(exc, ModelPolicyViolation):
                reraise_control(exc)          # the owner's stop and the build's time limit are not "the art failed"
            import logging
            log = logging.getLogger(__name__)
            try:
                details = failure_details(exc, text)
            except Exception as why:        # the cause could not be formatted: the type alone, said loudly; the error still follows
                log.error('IMAGE_PROMPT_TRANSLATION_FAILED %s (the cause could not be formatted: %s)', type(exc).__name__, type(why).__name__)
                details = (type(exc).__name__,)
            else:
                for line in details:
                    log.error('IMAGE_PROMPT_TRANSLATION_FAILED %s', line)
            err = ImagePromptError(f'the image prompt could not be translated: {type(exc).__name__}')
            err.translation_failed, err.details = True, details
            raise err from exc
    return translate
