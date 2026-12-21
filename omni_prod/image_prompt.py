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


def _mask_input(line: str, source: str) -> str:
    """Replace every run of MIN_INPUT_RUN or more characters of `line` that also occurs in `source` (what the customer wrote,
    which a provider's 400 may echo back) with [INPUT]. A source (or a run) shorter than that is kept: it is diagnostic, not private.
    The source is also tried in the JSON-escaped form (\\uXXXX) in which a provider's error body usually carries Hebrew."""
    import json
    n = MIN_INPUT_RUN
    forms = {source, json.dumps(source)[1:-1], source.encode('unicode_escape').decode('ascii')}
    grams = {f[i:i + n] for f in forms if len(f) >= n for i in range(len(f) - n + 1)}
    if not grams:
        return line
    covered = [False] * len(line)
    for i in range(len(line) - n + 1):
        if line[i:i + n] in grams:
            for j in range(i, i + n):
                covered[j] = True
    out, i = [], 0
    while i < len(line):
        if covered[i]:
            while i < len(line) and covered[i]:
                i += 1
            out.append('[INPUT]')
        else:
            out.append(line[i])
            i += 1
    return ''.join(out)


def failure_details(exc: BaseException, source: str = '') -> tuple[str, ...]:
    """`Type: short message` as lines of at most 200 characters, one line, through the platform's one redaction layer. The router's
    "all model routes failed: <model>: <why>; <model>: <why>" becomes one line PER ROUTE, so no route's reason is cut away by
    the others (the model that answers is usually the last one). ORDER, locked by a test: split, redact, mask the customer's own
    text (`source`), and only then cut to 200 characters (a cut first would leave half a key or half the customer's text that
    neither the redaction nor the mask recognises)."""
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


def validate_english(text: str) -> str:
    line = ' '.join((text or '').split()).strip(' "\'')
    if not line:
        raise ImagePromptError('the translation came back empty')
    if _NON_LATIN.search(line):
        raise ImagePromptError('the translation is not English')
    if len(line) > MAX_CHARS:
        raise ImagePromptError(f'the translation is longer than {MAX_CHARS} characters')
    return line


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


def english_for(constraints, *, translate, store, key, stripped: list | None = None) -> str:
    """The saved translation when there is one; otherwise translate once and save it. A quoted name the translation kept
    in Hebrew or Arabic is taken out (without_foreign_text), logged, and appended to `stripped` (the build's evidence).
    The result is validated BEFORE it is saved, so a stub is never cached."""
    saved = _cached(store, key)
    if saved is not None:
        return validate_english(saved)
    source = source_text(constraints)
    translated = source if not _NON_LATIN.search(source) else translate(source)
    english, spans = without_foreign_text(translated)
    english = validate_english(english)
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


def gateway_translator(gateway):
    """One call through the build gateway (budget, kill switches, ledger)."""
    def translate(text: str) -> str:
        try:
            return gateway.complete(system=SYSTEM, user=text, temperature=0.0, max_tokens=200, task='general')
        except Exception as exc:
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
