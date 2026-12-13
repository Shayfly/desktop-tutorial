"""The CSS guard: what a model's stylesheet may and may not do on a page the platform tells the truth on.

The website crew's page developer (page_developer.py) writes the design layer of a page as CSS. CSS is code, and code
can lie: `content: "03-1234567"` paints a phone number the fact sheet never held, `display: none` on the price removes a
fact the customer gave, `@import` loads what nobody reviewed, `</style>` ends the stylesheet early and writes markup. The
truth gate reads the page's TEXT; it cannot see what a stylesheet paints or hides. So the stylesheet is held to rules
here, in code, before it reaches a page, and again in a real browser by the build's own test (tests/test_site_crew_
facts_browser.py: every element that carries a fact is visible on a desktop and on a phone).

  check(css, brief=..., fact_hooks=...) -> [problem, ...]       [] = the stylesheet may be used
  fact_hooks(html, spans)              -> the hooks of the elements that carry a fact (and of their ancestors)

A problem is {'path', 'code', 'why', 'at'}; the page developer is shown the list and gets one correction. The rules:

  no_markup        `<` anywhere (a stylesheet cannot end its own <style> tag)
  at_rule          only @media, @supports, @keyframes and @container (no @import, @font-face, @charset, @namespace)
  external         no url(), image-set(), expression(), javascript:, behavior, -moz-binding: nothing is loaded from outside
  important        no !important: it would defeat the base layer's accessibility rules (focus, reduced motion)
  text_painted     a string in a value paints text. Only a decorative string (no letter or digit, no escape) may be written,
                   and only in `content`, `quotes` and `list-style`; `attr()` and `var()` in `content` are refused; a
                   string anywhere else must be a font feature or a grid area. A fact (phone, price, address, hours) is
                   never written by a stylesheet in a form the guard reads (see below)
  nested_css       a `{` inside a rule's body or a `&` anywhere (CSS nesting): the guard reads flat rules only
  css_escape       a backslash outside a quoted string (cont\\65nt, dis\\play, .con\\74act, @keyframes \\6b): it would spell a name
                   the guard does not read
  custom_property a `--name:` declaration anywhere: the tokens are the contract's, and a stylesheet adds none
  var_custom       a var() of a name that is no contract token (--color-*, --text-*, --space-*, --weight-*, --radius-*,
                   --font-*, --motion-*), or with a fallback; var_hides: any var() in a property the guard reads for hiding
                   (opacity, display, transform, clip, filter, mask, inset, animation...)
  overlay          position:fixed on a pseudo-element; position:absolute on the pseudo-element of an element that holds a fact
                   with a background or a shadow
  hides_page       opacity, visibility, filter, transform, mask, zoom or clip-path on html, body or :root
  hides_fact       a declaration that hides, shrinks to nothing, moves off the page, makes transparent, or puts behind the
                   page an element that is or contains a fact -- by its class, its id, its tag, or by none of them
  focus_removed    `outline` none, 0, hidden or transparent on any rule (the ring the base layer draws stays)
  rtl_override     `direction`, `unicode-bidi` or `writing-mode`: the page is right to left
  raw_colour       a colour literal (hex, rgb, hsl, a name): the page's colours are the contract's tokens, which the brief's
                   palette became (G-APPLE refuses a raw colour as well)
  font_off_brief   a font family that is not one of the brief's two (or a generic family, or var())
  too_long         more characters than the page may carry (the truth gate reads the first 45,000 characters of a page)

WHAT THIS IS AND IS NOT. A fact is never written by this stylesheet because a string that could paint text is refused (a
plain denial of the forms listed above). A fact is never hidden is NOT proven here: the guard is a static, best-effort filter
against a hiding written by mistake or by a model that is not trying to evade it. CSS has more ways to hide an element than a
list of forms can hold (a transform, a clip or a filter can be written in endless ways), so the guard closes the structural
classes (nesting, escapes, custom properties and var(), split rules, overlays, html/body, masks) and reads the common forms of
the rest. It is not a security boundary against a hostile author. What is missing: text coloured like its background token,
a font-size written with var() or %, an offset written in a unit the guard does not read. The stronger check is the browser
test (tests/test_site_crew_facts_browser.py) that opens the recorded stylesheet; running it on every real build is a
follow-up the owner decides.

The guard is conservative on purpose: a rule it cannot place (an unknown selector shape) is read as unsafe, never as safe.
"""
from __future__ import annotations

import re
from html.parser import HTMLParser

MAX_CHARS = 10_000          # the whole design layer of a page (the page must fit what the truth gate reads, preview_smoke)
GROUP_MAX_CHARS = 4_500     # one group's stylesheet
MAX_PROBLEMS = 24

AT_RULES = ('media', 'supports', 'keyframes', 'container')
GENERIC_FAMILIES = {'serif', 'sans-serif', 'monospace', 'cursive', 'fantasy', 'system-ui', 'ui-serif', 'ui-sans-serif',
                    'ui-monospace', 'ui-rounded', 'emoji', 'math', 'fangsong', 'inherit', 'initial', 'unset', 'revert'}
_COLOUR_FUNCTIONS = re.compile(r'\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(', re.I)
_COLOUR_PROPS = {'color', 'background-color', 'border-color', 'border-top-color', 'border-bottom-color',
                 'border-left-color', 'border-right-color', 'border-block-color', 'border-inline-color',
                 'border-block-start-color', 'border-block-end-color', 'border-inline-start-color',
                 'border-inline-end-color', 'outline-color', 'fill', 'stroke', 'caret-color', 'text-decoration-color',
                 'accent-color', '-webkit-text-fill-color', 'text-emphasis-color', 'column-rule-color'}
_COLOUR_WORDS = {'transparent', 'currentcolor', 'inherit', 'initial', 'unset', 'revert', 'none', 'in', 'srgb', 'oklab',
                 'lab', 'lch', 'oklch', 'hsl', 'display-p3', 'srgb-linear', 'longer', 'shorter', 'hue', 'color-mix', 'var'}
_STRING_OK_PROPS = {'content', 'quotes', 'list-style', 'list-style-type'}          # a decorative string may be painted here
_STRING_FEATURE_PROPS = {'font-feature-settings', 'font-variation-settings', 'grid-template-areas', 'grid-template',
                         'grid', 'grid-area', 'font-family', 'counter-reset', 'counter-increment', 'will-change',
                         'transition-property', 'animation-name', 'font-language-override'}
_NUMBER = r'(-?\d*\.?\d+)'
_CONTROL = re.compile('[\x01-\x08\x0b\x0c\x0e-\x1f\x7f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]')
_STR = re.compile(r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'', re.S)
_WORD = re.compile(r'\w', re.U)           # any letter or digit of any script (and the underscore)


def _problem(code: str, why: str, at: str = '', path: str = 'css') -> dict:
    return {'path': path, 'code': code, 'why': why, 'at': ' '.join(at.split())[:160]}


# ---- parsing ---------------------------------------------------------------------------------------------------------
def _strip_comments(css: str) -> str:
    return re.sub(r'/\*.*?\*/', ' ', css, flags=re.S)


def _balanced(css: str) -> str | None:
    """Why the text is not balanced (braces, parentheses, quotes outside strings), else None."""
    depth_b = depth_p = 0
    quote = ''
    i = 0
    while i < len(css):
        ch = css[i]
        if quote:
            if ch == '\\':
                i += 1
            elif ch == quote:
                quote = ''
        elif ch in '"\'':
            quote = ch
        elif ch == '{':
            depth_b += 1
        elif ch == '}':
            depth_b -= 1
        elif ch == '(':
            depth_p += 1
        elif ch == ')':
            depth_p -= 1
        if depth_b < 0 or depth_p < 0:
            return 'a closing brace or parenthesis with no opening one'
        i += 1
    if quote:
        return 'a string that is never closed'
    if depth_b or depth_p:
        return 'a brace or parenthesis that is never closed'
    return None


def _split_top(text: str, sep: str) -> list[str]:
    """Split on `sep` outside parentheses, brackets and strings."""
    out, cur, depth, quote, i = [], [], 0, '', 0
    while i < len(text):
        ch = text[i]
        if quote:
            cur.append(ch)
            if ch == '\\' and i + 1 < len(text):
                i += 1
                cur.append(text[i])
            elif ch == quote:
                quote = ''
        elif ch in '"\'':
            quote = ch
            cur.append(ch)
        elif ch in '([':
            depth += 1
            cur.append(ch)
        elif ch in ')]':
            depth -= 1
            cur.append(ch)
        elif ch == sep and depth == 0:
            out.append(''.join(cur))
            cur = []
        else:
            cur.append(ch)
        i += 1
    out.append(''.join(cur))
    return out


def _blocks(css: str) -> list[tuple[str, str]]:
    """Top-level (prelude, body) pairs; a body is the text between the matching braces. A trailing text with no block is
    returned as (text, '')."""
    out, i, n = [], 0, len(css)
    start = 0
    depth = 0
    quote = ''
    open_at = None
    while i < n:
        ch = css[i]
        if quote:
            if ch == '\\':
                i += 1
            elif ch == quote:
                quote = ''
        elif ch in '"\'':
            quote = ch
        elif ch == '{':
            if depth == 0:
                open_at = i
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0 and open_at is not None:
                out.append((css[start:open_at].strip(), css[open_at + 1:i]))
                start, open_at = i + 1, None
        i += 1
    rest = css[start:].strip()
    if rest:
        out.append((rest, ''))
    return out


def rules(css: str, context: str = '') -> list[dict]:
    """Every style rule of a stylesheet, nested @media/@supports/@container flattened: {'selector', 'context',
    'declarations': [(property, value)]}. @keyframes' steps are rules with the context 'keyframes'. An at-rule is
    {'at': name, 'prelude'} (no declarations). Comments must already be removed."""
    out = []
    for prelude, body in _blocks(css):
        if prelude.startswith('@'):
            name = re.match(r'@([\w-]+)', prelude)
            name = name.group(1).lower() if name else ''
            out.append({'at': name, 'prelude': prelude, 'context': context})
            if name in ('media', 'supports', 'container'):
                out.extend(rules(body, f'{context} {prelude}'.strip()))
            elif name.endswith('keyframes'):
                kname = re.sub(r'^@[\w-]+\s*', '', prelude).strip().strip('"\'').lower()
                for step in rules(body, 'keyframes'):
                    step['keyframes_name'] = kname
                    out.append(step)
            continue
        decls = []
        for part in _split_top(body, ';'):
            if ':' not in part:
                continue
            prop, _, value = part.partition(':')
            prop = prop.strip().lower()
            if prop:
                decls.append((prop, value.strip()))
        out.append({'selector': prelude, 'context': context, 'declarations': decls, 'nested': '{' in _STR.sub(' ', body)})
    return out


# ---- selectors -------------------------------------------------------------------------------------------------------
_COMPOUND = re.compile(r'(?:\*|[A-Za-z][\w-]*)?(?:#[\w-]+|\.[\w-]+|\[[^\]]*\]|::?[\w-]+(?:\([^)]*\))?)*')


def _compounds(selector: str) -> list[tuple[str, str]]:
    """[(combinator before it, compound)], left to right; the first combinator is ''."""
    out, comb, i, s = [], '', 0, selector.strip()
    while i < len(s):
        if s[i].isspace():
            i += 1
            if not comb:
                comb = ' '
            continue
        if s[i] in '>+~':
            comb = s[i]
            i += 1
            continue
        m = _COMPOUND.match(s, i)
        if not m or m.end() == i:
            return [('', s)]            # a shape we cannot read: one opaque compound
        out.append((comb if out else '', m.group(0)))
        comb, i = '', m.end()
    return out


def _parts(compound: str) -> dict:
    tag = re.match(r'(\*|[A-Za-z][\w-]*)', compound)
    return {'tag': tag.group(1).lower() if tag else '',
            'classes': set(re.findall(r'\.([\w-]+)', re.sub(r'\[[^\]]*\]|:\w[\w-]*\([^)]*\)', '', compound))),
            'ids': set(re.findall(r'#([\w-]+)', re.sub(r'\[[^\]]*\]', '', compound))),
            'attrs': re.findall(r'\[[^\]]*\]', compound),
            'pseudo_element': bool(re.search(r'::[\w-]+|:(?:before|after|first-line|first-letter)\b', compound))}


def _may_reach_a_fact(selector: str, hooks: set[str]) -> bool:
    """Whether a rule for this selector can style an element that is, or contains, a fact. False only when the selector
    is proven to stay inside a part of the page that holds none: its subject is a pseudo-element, or the subject or an
    ancestor it must sit in has a class or id that is no fact's hook (a descendant of a fact-free element is fact-free)."""
    parts = _compounds(selector)
    if not parts:
        return True
    subject = _parts(parts[-1][1])
    if subject['pseudo_element']:
        return False
    # the subject, then each ancestor it must sit in (descendant / child combinators only)
    chain = [subject]
    for i in range(len(parts) - 1, 0, -1):
        if parts[i][0] in (' ', '>'):
            chain.append(_parts(parts[i - 1][1]))
        else:
            break
    for p in chain:
        names = {f'.{c}' for c in p['classes']} | {f'#{i}' for i in p['ids']}
        if names and not names <= hooks:
            return False                 # at least one class or id that no fact-carrying element has: a fact-free region
    subject_tag = subject['tag']
    if subject_tag and subject_tag != '*' and not subject['classes'] and not subject['ids'] and subject_tag not in hooks:
        return False                     # a bare tag no fact-carrying element has
    return True


# ---- hiding ----------------------------------------------------------------------------------------------------------
def _num(value: str, unit_re: str = '') -> float | None:
    m = re.fullmatch(_NUMBER + unit_re, value.strip().lower())
    return float(m.group(1)) if m else None


def _tiny(value: str) -> bool:
    v = value.strip().lower()
    m = re.fullmatch(_NUMBER + r'(px|rem|em|pt|%|vw|vh|ch)?', v)
    if not m:
        return False
    number, unit = float(m.group(1)), m.group(2) or ''
    if number == 0:
        return True
    limit = {'px': 6, 'pt': 5, 'rem': 0.4, 'em': 0.4, '%': 30, 'vw': 0.4, 'vh': 0.4, 'ch': 0.4}.get(unit)
    return limit is not None and number < limit


def _hides(prop: str, value: str, decls: dict) -> str | None:
    """Why this declaration hides what it styles, or None."""
    v = re.sub(r'\s+', ' ', value.strip().lower())
    if prop == 'display' and v.split(' ')[0] == 'none':
        return 'display:none'
    if prop == 'visibility' and v in ('hidden', 'collapse'):
        return f'visibility:{v}'
    if prop == 'content-visibility' and v == 'hidden':
        return 'content-visibility:hidden'
    if prop == 'opacity':
        try:
            n = float(v.rstrip('%'))             # float(): also 1e-9, which _num does not read
        except ValueError:
            n = None
        if n is not None and (n / 100 if v.endswith('%') else n) < 0.3:
            return f'opacity:{v}'
    if prop == 'font-size' and _tiny(v):
        return f'font-size:{v}'
    if prop == 'font-size' and re.match(r'(calc|min|max|clamp)\(', v) and 'var(' not in v and '%' not in v:
        numbers = [float(x) for x in re.findall(_NUMBER, v)]
        if numbers and all(x == 0 for x in numbers):
            return f'font-size:{v}'
    if prop in ('width', 'height', 'max-height', 'max-width', 'inline-size', 'block-size', 'max-inline-size',
                'max-block-size') and _num(v, r'(px|rem|em|%)?') == 0:
        return f'{prop}:{v}'
    if prop == 'line-height' and _num(v) == 0:
        return 'line-height:0'
    if prop in ('clip-path',) and re.search(r'inset\([^)]*\b(?:[5-9]\d|100)(?:\.\d+)?%|circle\(\s*0|polygon\(\s*0', v):
        return f'clip-path:{v}'
    if prop == 'clip' and re.search(r'rect\(\s*0', v):
        return f'clip:{v}'
    if prop == 'transform':
        for m in re.finditer(r'scale(?:[xyz]|3d)?\(([^)]*)\)', v):
            factors = [float(x) for x in re.findall(_NUMBER, m.group(1))]
            if factors and min(factors) < 0.5:          # scale(.98) on a button is a press; below a half it is a shrink
                return f'transform:{v}'
    if prop in ('transform', 'translate'):
        for m in re.finditer(r'(?:translate[xyz3d]*\(|^)\s*(-?\d*\.?\d+)(px|vw|vh|%|rem|em)?', v) if prop == 'translate' else \
                re.finditer(r'translate[xyz3d]*\(\s*(-?\d*\.?\d+)(px|vw|vh|%|rem|em)?(?:\s*,\s*(-?\d*\.?\d+)(px|vw|vh|%|rem|em)?)?', v):
            for number, unit in ((m.group(1), m.group(2)), *(((m.group(3), m.group(4)),) if m.lastindex and m.lastindex >= 3 else ())):
                if number and _far(float(number), unit or ''):
                    return f'{prop}:{v}'
    if prop == 'scale':
        first = _num(v.split(' ')[0].rstrip('%'))
        if first is not None and (first / 100 if v.split(' ')[0].endswith('%') else first) < 0.5:
            return f'scale:{v}'
    if prop == 'text-indent':
        n = _num(v, r'(px|rem|em|%|vw)?')
        if n is not None and n <= -50:
            return f'text-indent:{v}'
    if prop in ('left', 'right', 'top', 'bottom', 'inset-inline-start', 'inset-inline-end', 'inset-block-start',
                'inset-block-end', 'margin-left', 'margin-right', 'margin-inline-start', 'margin-inline-end'):
        n = _num(v, r'(px|rem|em|%|vw|vh)?')
        if n is not None and n <= -100 and re.match(r'(left|right|top|bottom|inset)', prop):
            return f'{prop}:{v}'
        if n is not None and prop.startswith('margin') and n < 0 and _far(-n, (re.search(r'[a-z%]+$', v) or [''])[0]):
            return f'{prop}:{v}'
    if prop in ('color', '-webkit-text-fill-color') and v == 'transparent':
        return f'{prop}:transparent'
    if prop == 'filter' and re.search(r'blur\(\s*(?:[2-9]\d|\d{3,})|brightness\(\s*0(?:\.0*)?\s*\)', v):
        return f'{prop}:{v}'
    if prop == 'filter' and re.search(r'opacity\(\s*0', v):
        return f'filter:{v}'
    if re.fullmatch(r'(?:-webkit-)?mask(?:-image|-border|-border-source|-clip)?|(?:-webkit-)?mask-image', prop) and v not in _NEUTRAL:
        return f'{prop}:{v}'
    if prop == 'zoom' and (_num(v.rstrip('%')) is not None) and (_num(v.rstrip('%')) / (100 if v.endswith('%') else 1)) < 0.5:
        return f'zoom:{v}'
    if prop == 'contain' and re.search(r'\b(?:strict|size)\b', v):
        return f'contain:{v}'
    if prop == 'z-index':
        n = _num(v)
        if n is not None and n < 0:
            return f'z-index:{v}'
    if prop == 'overflow' and v.split(' ')[0] in ('hidden', 'clip'):
        for height in ('height', 'max-height', 'block-size', 'max-block-size'):
            if height in decls and _tiny(decls[height]):
                return 'overflow:hidden with a height of nothing'
    return None


def _covers_the_page(decls: dict) -> bool:
    """A fixed box over the whole viewport with a background (and not behind the page): it paints over every fact."""
    def d(key):
        return re.sub(r'\s+', ' ', str(decls.get(key, '')).strip().lower())
    z = _num(d('z-index'))
    if z is not None and z < 0:
        return False
    full = d('inset') in ('0', '0px') or (d('top') in ('0', '0px') and d('bottom') in ('0', '0px')) or \
        (d('width') in ('100vw', '100%') and d('height') in ('100vh', '100%', '100dvh'))
    paints = any(d(k) and d(k) not in ('none', 'transparent') for k in ('background', 'background-color'))
    return full and paints


def _paints(decls: dict) -> bool:
    return any(str(decls.get(k, '')).strip().lower() not in ('', 'none', 'transparent', 'initial', 'inherit')
               for k in ('background', 'background-color', 'background-image', 'box-shadow'))


def _size_big(value: str):
    """True when a width or a height covers (a half of the parent, or more than 4rem), False when it is small, None for auto/unset."""
    v = re.sub(r'\s+', ' ', str(value).strip().lower())
    if v in ('', 'auto', 'initial'):
        return None
    if v.startswith('var('):
        return False                                       # a space token: small by definition
    for number, unit in re.findall(r'(-?\d*\.?\d+)(px|rem|em|%|vw|vh|vmin|vmax)?', v):
        n = float(number)
        if (unit in ('%', 'vw', 'vh', 'vmin', 'vmax') and n >= 50) or (unit in ('rem', 'em') and n > 4) or (unit in ('px', '') and n > 64):
            return True
    return False


def _stretched(decls: dict) -> bool:
    """Whether an absolutely positioned box covers its containing block: big in BOTH directions, by its size or, with no size,
    by having both of its edges pinned (inset, inset-inline, inset-block, left and right, top and bottom)."""
    def has(*keys):
        return any(str(decls.get(k, '')).strip() not in ('', 'auto') for k in keys)
    pinned_x = has('inset', 'inset-inline') or (has('left') and has('right')) or (has('inset-inline-start') and has('inset-inline-end'))
    pinned_y = has('inset', 'inset-block') or (has('top') and has('bottom')) or (has('inset-block-start') and has('inset-block-end'))
    out = []
    for size_keys, pinned in ((('width', 'inline-size'), pinned_x), (('height', 'block-size'), pinned_y)):
        sizes = [_size_big(decls[k]) for k in size_keys if k in decls]
        sizes = [x for x in sizes if x is not None]
        out.append(sizes[-1] if sizes else pinned)
    return all(out)


def _big_shadow(value: str) -> bool:
    v = re.sub(r'#[0-9a-fA-F]{3,8}\b', ' ', value.lower())
    while True:
        w = re.sub(r'\([^()]*\)', ' ', v)
        if w == v:
            break
        v = w
    for one in _split_top(v, ','):
        lengths = re.findall(r'(?<![\w.-])(-?\d*\.?\d+)(px|rem|em|vmax|vmin|vw|vh)?(?![\w.])', one)
        if len(lengths) >= 4:
            n, unit = float(lengths[3][0]), lengths[3][1]
            if (unit in ('vmax', 'vmin', 'vw', 'vh') and n >= 50) or (unit in ('px', '') and n >= 2000) or (unit in ('rem', 'em') and n >= 125):
                return True
    return False


def _thin_outline(value: str) -> bool:
    """An outline under a pixel (outline-width:0.01px) is no ring."""
    for number, unit in re.findall(r'(?<![\w.-])(\d*\.?\d+)(px|rem|em)?(?![\w.])', value.lower()):
        if (unit in ('px', '') and float(number) < 1) or (unit in ('rem', 'em') and float(number) < 0.06):
            return True
    return False


def _far(number: float, unit: str) -> bool:
    """Whether an offset of this size is off the page (a translation or a negative margin)."""
    limit = {'px': 300, '': 300, '%': 100, 'vw': 50, 'vh': 50, 'rem': 20, 'em': 20}.get(unit)
    return limit is not None and abs(number) >= limit


_TOKEN_VAR = re.compile(r'--(?:(?:color|text|space|weight|font|motion)-[\w-]+|radius(?:-[\w-]+)?)')
_NO_VAR = re.compile(r'opacity|visibility|display|transform|translate|scale|clip|clip-path|filter|(?:-webkit-)?mask[\w-]*|z-index|'
                     r'animation[\w-]*')           # var(--space-*) etc. stay fine in top, inset, margin, padding, gap, width, height
_NEUTRAL = {'none', 'visible', '1', 'normal', 'auto', '100%', 'inherit', 'initial', 'unset', 'revert'}
_PAGE_PROPS = re.compile(r'(?:opacity|visibility|content-visibility|filter|transform|zoom|clip-path|clip|(?:-webkit-)?mask[\w-]*|'
                         r'translate|scale|rotate)')


def _check_vars(prop: str, value: str, at: str, path: str = 'css') -> list[dict]:
    out = []
    if prop.startswith('--'):
        return [_problem('custom_property', f'{prop} defines a custom property: the tokens are the contract\'s, and a stylesheet adds none', at, path)]
    for m in re.finditer(r'var\(\s*([^,)\s]*)\s*([,)]?)', value, re.I):
        name, tail = m.group(1).lower(), m.group(2)
        if not _TOKEN_VAR.fullmatch(name) or tail == ',':
            out.append(_problem('var_custom', f'var({name}{tail}) is not a contract token without a fallback; use var(--color-*), '
                                'var(--text-*), var(--space-*), var(--weight-*), var(--radius), var(--font-*) or var(--motion-*)', at, path))
        elif _NO_VAR.fullmatch(prop) and not (prop.startswith('animation') and prop != 'animation-name' and name.startswith('--motion-')):
            out.append(_problem('var_hides', f'var() in {prop}: a property that can hide an element is written with its value', at, path))
    return out


def _is_page(selector: str) -> bool:
    """Whether a selector's subject is html, body or :root."""
    for one in _split_top(selector, ','):
        parts = _compounds(one)
        if parts:
            subject = _parts(parts[-1][1])
            if (subject['tag'] in ('html', 'body') or parts[-1][1].startswith(':root')) and not subject['pseudo_element']:
                return True
    return False


def _base_of(selector: str) -> str:
    """The selector without a trailing pseudo-element (what the pseudo-element hangs on)."""
    return re.sub(r'::?(?:before|after|first-line|first-letter|marker|placeholder|selection|backdrop)\s*$', '', selector.strip()) or '*'


def _is_pseudo(selector: str) -> bool:
    return any(_parts(c[-1][1])['pseudo_element'] for c in (_compounds(one) for one in _split_top(selector, ',')) if c)


# ---- colours, fonts, strings ----------------------------------------------------------------------------------------
def families_of(brief: dict) -> set[str]:
    return {str(v).strip().lower() for v in (brief.get('fonts') or {}).values() if v}


def _check_colours(prop: str, value: str, at: str) -> list[dict]:
    """No colour literal at all: the page's colours are the design contract's tokens (var(--color-*), color-mix() of them),
    which the art director's palette became (design_brief.compile_contract). The G-APPLE gate refuses a raw colour as well
    (RAW_COLOUR), and a palette written in hex here would be a second palette beside the contract's."""
    out = []
    bare = _STR.sub(' ', value)
    for m in re.finditer(r'#[0-9a-fA-F]{3,8}\b', bare):
        out.append(_problem('raw_colour', f'{m.group(0)} is a colour literal; write var(--color-primary), var(--color-text), '
                            'var(--color-bg), var(--color-surface), var(--color-muted), var(--color-border) or color-mix() of them', at))
    if _COLOUR_FUNCTIONS.search(bare):
        out.append(_problem('raw_colour', 'a colour function (rgb, hsl, lab, oklch...) writes a colour the contract does not '
                            'hold; use var(--color-*) and color-mix()', at))
    if prop in _COLOUR_PROPS and not out:
        # a named colour is a colour literal too: only the words below may stand in a colour property
        rest = re.sub(r'var\([^)]*\)|[-+]?\d*\.?\d+%?|[(),/]', ' ', bare)
        for word in rest.lower().split():
            if word not in _COLOUR_WORDS:
                out.append(_problem('raw_colour', f'{word!r} in {prop} is a named colour; use the contract\'s tokens', at))
                break
    return out


def _check_font(value: str, families: set[str], at: str) -> list[dict]:
    out = []
    for fam in _split_top(value, ','):
        f = fam.strip()
        if f.lower().startswith('var('):
            continue
        name = f.strip('\'" ').lower()
        if name in GENERIC_FAMILIES or name in families:
            continue
        out.append(_problem('font_off_brief', f"the font {name!r} is not one of the brief's two ({', '.join(sorted(families))})", at))
    return out


def _check_strings(prop: str, value: str, at: str) -> list[dict]:
    out = []
    strings = _STR.findall(value)
    if prop == 'content':
        remaining = _STR.sub(' ', value).strip().lower()
        if re.search(r'\b(attr|var|url|image-set|env|counters?)\s*\(', remaining):
            out.append(_problem('text_painted', 'content may be none, a decorative string or a quote: attr(), var(), url() and '
                                'counter() can paint what the fact sheet never held (a counter draws digits and letters)', at))
        elif remaining and not re.fullmatch(r'(?:open-quote|close-quote|no-open-quote|no-close-quote|none|normal|\s)*',
                                            remaining):
            out.append(_problem('text_painted', f'content: {remaining[:40]!r} is not a form the guard knows', at))
    for s in strings:
        body = s[1:-1]
        if prop in _STRING_FEATURE_PROPS:
            continue
        if '\\' in body or _WORD.search(body):
            out.append(_problem('text_painted', f'the string {s[:40]} in {prop} would paint text (a letter, a digit or an escape): '
                                'only a decorative string may be written, and facts come from the platform', at))
        elif prop not in _STRING_OK_PROPS:
            out.append(_problem('text_painted', f'a string in {prop} has no use there', at))
    return out


# ---- the check -------------------------------------------------------------------------------------------------------
def check(css: str, *, brief: dict, fact_hooks: set[str], max_chars: int = MAX_CHARS, path: str = 'css') -> list[dict]:
    """The problems of a stylesheet ([] = it may be used). `brief` is the validated design brief (its two fonts
    are the only families the stylesheet may write); `fact_hooks` is fact_hooks(html, spans) of the page it
    styles. Never raises on bad CSS: bad CSS is a problem."""
    problems: list[dict] = []
    if not isinstance(css, str):
        return [_problem('shape', 'the stylesheet is not text', path=path)]
    if len(css) > max_chars:
        problems.append(_problem('too_long', f'{len(css)} characters; this stylesheet may carry {max_chars}', css[:60], path))
    if '<' in css:
        problems.append(_problem('no_markup', "'<' in a stylesheet could end the <style> tag and write markup", css[css.index('<'):][:60], path))
    if '\x00' in css:
        problems.append(_problem('no_markup', 'a NUL character', path=path))
    odd = _CONTROL.search(css)
    if odd:
        problems.append(_problem('control_char', f'U+{ord(odd.group(0)):04X} is a control or bidi-control character; a stylesheet is plain text',
                                 path=path))
    text = _strip_comments(css)
    bad = _balanced(text)
    if bad:
        problems.append(_problem('syntax', bad, path=path))
        return _finish(problems)
    families = families_of(brief)
    for m in re.finditer(r'(?i)@import|expression\s*\(|javascript:|(?<![\w-])behavior\s*:|-moz-binding|\burl\s*\(|image-set\s*\(|\bsrc\s*\(', text):
        problems.append(_problem('external', f'{m.group(0).strip()} would load or run something nobody reviewed', text[m.start():][:60], path))
        break
    if re.search(r'!\s*important', text, re.I):
        problems.append(_problem('important', '!important defeats the base layer (focus rings, reduced motion)', path=path))
    unquoted = _STR.sub(' ', text)
    if '\\' in unquoted:
        problems.append(_problem('css_escape', 'a backslash outside a string would spell a property, a selector or a name the guard '
                                 'does not read (cont\\65nt, dis\\play); write the plain name', unquoted[unquoted.index('\\'):][:60], path))
    all_rules = rules(text)
    merged: dict[str, dict] = {}       # the declarations of every rule that names the same selector: a split rule is one rule
    for item in all_rules:
        if 'at' not in item and item['context'] != 'keyframes':
            for one in _split_top(item['selector'], ','):
                merged.setdefault(' '.join(one.split()), {}).update({p: v for p, v in item['declarations']})
    hiding_keyframes = set()          # the @keyframes any step of which hides what it styles (conservative: not only the last step)
    for item in all_rules:
        if item.get('keyframes_name') is not None:
            steps = {p: v for p, v in item['declarations']}
            if any(_hides(p, v, steps) for p, v in item['declarations']):
                hiding_keyframes.add(item['keyframes_name'])
    last_hiding = set()               # the @keyframes whose FINAL step hides: the element stays hidden (a fade-in ends visible)
    steps_of: dict = {}
    for item in all_rules:
        if item.get('keyframes_name') is not None:
            steps_of.setdefault(item['keyframes_name'], []).append(item)
    for name, steps in steps_of.items():
        final = next((st for st in steps if st['selector'].strip().lower() in ('to', '100%')), None)     # no `to`: it ends as the element is
        if final and any(_hides(p, v, {q: w for q, w in final['declarations']}) for p, v in final['declarations']):
            last_hiding.add(name)
    for item in all_rules:
        if 'at' in item:
            if item['at'] not in AT_RULES and not item['at'].endswith('keyframes'):
                problems.append(_problem('at_rule', f"@{item['at']} is not allowed (only {', '.join('@' + a for a in AT_RULES)})",
                                         item['prelude'], path))
            continue
        selector, decls = item['selector'], item['declarations']
        as_dict: dict = {}
        if item['context'] != 'keyframes':
            for one in _split_top(selector, ','):
                as_dict.update(merged.get(' '.join(one.split()), {}))
        as_dict.update({p: v for p, v in decls})
        keyframe = item['context'] == 'keyframes'
        parts_of = _split_top(selector, ',')
        reaches = keyframe or any(_may_reach_a_fact(one, fact_hooks) for one in parts_of)
        # ::first-line and ::first-letter style the text of the element they hang on
        reaches_text = any(re.search(r'::?(?:first-line|first-letter)\s*$', one) and _may_reach_a_fact(_base_of(one), fact_hooks)
                           for one in parts_of)
        pseudo = _is_pseudo(selector)
        base_reaches = any(_may_reach_a_fact(_base_of(one), fact_hooks) for one in parts_of)
        page = _is_page(selector)
        if item['nested'] or '&' in _STR.sub(' ', selector):
            problems.append(_problem('nested_css', 'a nested rule or a `&`: write flat rules, one selector and one body', selector, path))
        for prop, value in decls:
            at = f'{selector} {{ {prop}: {value} }}'
            problems.extend(_check_strings(prop, value, at))
            problems.extend(_check_vars(prop, value, at, path))
            problems.extend(_check_colours(prop, value, at))
            if prop == 'font-family':
                problems.extend(_check_font(value, families, at))
            elif prop == 'font' and not value.strip().lower().startswith('inherit'):
                problems.append(_problem('font_off_brief', 'write font-size, font-weight and font-family (var(--font-family), '
                                         "var(--font-display) or the brief's two) instead of the font shorthand", at))
            if prop in ('direction', 'unicode-bidi', 'writing-mode'):
                problems.append(_problem('rtl_override', f'{prop} changes the page\'s right-to-left setting', at))
            if page and _PAGE_PROPS.fullmatch(prop) and re.sub(r'\s+', ' ', value.strip().lower()) not in _NEUTRAL:
                problems.append(_problem('hides_page', f'{prop} on html, body or :root reaches every fact of the page', at, path))
            if pseudo and prop == 'position' and not keyframe:
                position = value.strip().lower()
                z = _num(str(as_dict.get('z-index', '')).strip().lower())
                if z is not None and z < 0:
                    pass                                   # behind the page's content: a glow or a wash, covers nothing
                elif position == 'fixed':
                    problems.append(_problem('overlay', 'a fixed pseudo-element is a layer over the page', at, path))
                elif position == 'absolute' and _paints(as_dict) and _stretched(as_dict):
                    problems.append(_problem('overlay', 'an absolute pseudo-element with a background or a shadow that covers its element (stretched '
                                             'or sized over half of it both ways) paints over what the element holds; a bar or a dot is fine', at, path))
            if prop in ('box-shadow', '-webkit-box-shadow') and _big_shadow(value):
                problems.append(_problem('overlay', 'a box-shadow with a spread of 50vmax or 2000px paints over the whole page', at, path))
            if not keyframe and prop in ('outline', 'outline-style', 'outline-width', 'outline-color') and any(
                    not _is_pseudo(one) for one in parts_of) and set(re.split(r'[\s,]+', value.strip().lower())) & {
                        'none', 'hidden', '0', '0px', '0rem', '0em', 'transparent'}:
                # any rule, not only a :focus one, and in a list of selectors each one: `.a, .b{outline:thin none}`
                problems.append(_problem('focus_removed', 'a focus ring may be restyled, never removed (outline none, 0, hidden or '
                                         'transparent on any rule)', at))
            if not keyframe and prop in ('outline', 'outline-width') and _thin_outline(value) and any(not _is_pseudo(one) for one in parts_of):
                problems.append(_problem('focus_removed', 'an outline under a pixel is no ring', at))
            if not keyframe and prop == 'position' and value.strip().lower() == 'fixed' and _covers_the_page(as_dict):
                problems.append(_problem('hides_fact', 'a fixed layer that covers the page with a background paints over every fact', at, path))
            named = set(re.findall(r'[\w-]+', value.lower())) if prop in ('animation', 'animation-name') else set()
            if reaches and not keyframe and named and (last_hiding & named or (hiding_keyframes & named and 'infinite' in (
                    value + str(as_dict.get('animation-iteration-count', ''))).lower())):
                problems.append(_problem('hides_fact', 'an animation whose @keyframes end hidden (or hide it for ever), on an element that is, or sits '
                                         'around, a fact: a fact is never animated away (a fade-in that ends visible is fine)', at, path))
            if reaches and not keyframe:
                why = _hides(prop, value, as_dict)
                if why:
                    problems.append(_problem('hides_fact', f"{why} on a selector that is, or sits around, an element with a "
                                             'fact (phone, price, address, hours): a fact the customer gave is never hidden', at, path))
            elif reaches_text and not keyframe and _hides(prop, value, as_dict):
                problems.append(_problem('hides_fact', f'{prop}:{value} on the first line or letter of an element with a fact', at, path))
    return _finish(problems)


def _finish(problems: list[dict]) -> list[dict]:
    seen, out = set(), []
    for p in problems:
        key = (p['code'], p['at'], p['why'][:60])
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out[:MAX_PROBLEMS]


# ---- the facts of a page ---------------------------------------------------------------------------------------------
_VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'}


def _norm(text: str) -> str:
    return ' '.join(str(text).replace(' ', ' ').split())


class _Facts(HTMLParser):
    def __init__(self, spans: list[str]):
        super().__init__(convert_charrefs=True)
        self.spans = [s for s in (_norm(x) for x in spans) if s]
        self.stack: list[dict] = []
        self.hooks: set[str] = set()
        self.in_body = False
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag == 'body':
            self.in_body = True
        if not self.in_body or tag in _VOID:
            return
        if tag in ('script', 'style'):
            self.skip += 1
        a = dict(attrs)
        self.stack.append({'tag': tag, 'classes': (a.get('class') or '').split(), 'id': a.get('id') or '', 'text': []})

    def handle_startendtag(self, tag, attrs):
        pass                                   # a self-closing element (an svg's path) holds no text

    def handle_data(self, data):
        if self.in_body and not self.skip:
            for el in self.stack:
                el['text'].append(data)

    def handle_endtag(self, tag):
        if not self.in_body or tag in _VOID:
            return
        if tag in ('script', 'style'):
            self.skip = max(0, self.skip - 1)
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i]['tag'] == tag:
                el = self.stack.pop(i)
                text = _norm(''.join(el['text']))
                if any(s in text for s in self.spans):
                    self.hooks.add(el['tag'])
                    self.hooks.update(f'.{c}' for c in el['classes'])
                    if el['id']:
                        self.hooks.add(f"#{el['id']}")
                break


def fact_hooks(html: str, spans: list[str]) -> set[str]:
    """The hooks of every element of the page's body whose text holds one of the facts (the sheet's spans): its tag, its
    classes as '.name', its id as '#name'. An element around a fact holds it too, so a section, a wrapper and the body are
    hooks as well -- a rule hiding any of them hides the fact."""
    parser = _Facts(spans)
    parser.feed(html)
    parser.close()
    return parser.hooks | {'html'}          # <html> holds every fact too: a rule on it reaches them
