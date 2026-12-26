"""The motion pack of a generated site: press and lift on buttons and cards, the items INSIDE a section arriving one after the other,
numbers of the approved fact sheet counting up, and a slow zoom on the hero picture the site already has (owner order 2026-12-21: maximum
animation; first on his account only, as OMNI_SITE_ART and OMNI_GAME_FREE_ART are).

Behind OMNI_SITE_MOTION=owner and pricing.owner_account. Any other account, or the flag off, builds exactly the page main builds: nothing in this
module is called for it, the content dict has no `motion_pack` key and section_library.page writes the same bytes
(tests/test_site_motion.py::TestOtherAccountsAreMain compares the whole rendered page).

What it adds, and the rules each part keeps:
  press / lift   transform only (a button and a card; opacity is the stagger's). The focus-visible and focus-within states give a keyboard user the
                 same lift a mouse gets on hover; `:active` presses. Hover only where the device hovers.
  stagger        the items of a section (cards, list rows, steps, price groups) arrive in turn when the section comes into view, instead of the whole
                 section at once. Like motion.js: nothing is hidden until the visitor first scrolls, a section already on the screen is left alone, no
                 script and no scroll means everything shows.
  counters       only a number the sheet already holds and the library already prints in the numbers strip: ONE plain number, optionally with a trailing
                 % or +. The final text is in the HTML the server sends and is NEVER replaced: while counting it stays in the page (transparent) and the
                 running number is a pseudo-element (data-tick), so a reader of the DOM (a fact check, a crawler, visual_qa's audit) sees the final number
                 at every moment. Each number carries data-count-state: "done" at once for a number on the first screen, under reduced motion and without
                 IntersectionObserver; "idle" then "counting" then "done" for one below the first screen, which counts only after the visitor's first
                 scroll brings it into view. So a screenshot without a scroll (visual_qa's two-viewport check) always shows the final numbers. The page's own
                 text is written back untouched at the end, or at once when the tab is hidden. A year, a number with a unit or a word, a range, a
                 phone-like or zero-led run, a zero: never counted (`count_attr`). The ticker only ever shows numbers from 0 up to the real one.
  Ken Burns      a slow `scale` on the hero picture the page has (never added: no picture, no rule), through the `scale` property so it composes with the
                 GSAP parallax's `transform` on the same element. Paused while the page is hidden.
  reduced motion every rule is inside prefers-reduced-motion: no-preference and the script returns at once under reduce.

No picture is drawn here; nothing is loaded; the script is inline (the page already carries one) so no asset file of the site server changes.
"""
from __future__ import annotations

import os
import re

SITE_MOTION_FLAG = 'OMNI_SITE_MOTION'
SITE_MOTION_MODES = ('off', 'owner')

# the repeated items of a section, by the library's own markup (section_library: services cards and rows, process steps, price groups)
ITEM_SELECTOR = '.cards>.card,.svc-list>li,.steps>li,.price-group'
# the owner's folded menu (2026-12-25, section_library.pricelist with menu_accordion) has groups of its own class: they stagger too
STAGGER_MARKERS = ('class="cards"', 'class="svc-list"', 'class="steps', 'class="price-group"', 'class="price-group price-group--cards"', 'class="price-group price-group--fold"')

COUNT_MAX = 9_999_999
_COUNTABLE = re.compile(r'^([1-9]\d{0,2}(?:,\d{3})+|[1-9]\d*)([%+]?)$')


def site_motion_mode(env=None) -> str:
    raw = ((os.environ if env is None else env).get(SITE_MOTION_FLAG) or 'off').strip().lower()
    if raw not in SITE_MOTION_MODES:
        raise ValueError(f'{SITE_MOTION_FLAG} must be one of {list(SITE_MOTION_MODES)}, not {raw!r}')
    return raw


def site_motion_enabled(account_id, env=None) -> bool:
    """May THIS account's site get the motion pack? Only the owner's own account (pricing.owner_account, hard-coded), and only with the flag
    on. The account is checked FIRST, as site_art does: the flag is read only for the owner, so a typo in it can fail only the owner's build."""
    from .pricing import owner_account
    if not owner_account(account_id):
        return False
    return site_motion_mode(env) != 'off'


def count_attr(value: str) -> str:
    """` data-count="N"` (and ` data-suffix`) for a numbers-strip value the counter may animate, else ''. The value must be, character for
    character, ONE plain number: digits with optional thousands commas, optionally followed by one % or +. Anything else stays still: a bare run of
    four or more digits with no comma and no suffix (a year such as 2008 or 1850, the Hebrew year 5785, the rest of a phone number: it is not a count),
    a number with a word or unit ("1,200 לקוחות", "3-5"), a zero-led run, a zero, a number past COUNT_MAX."""
    m = _COUNTABLE.match((value or '').strip())
    if not m or value != value.strip():
        return ''
    digits, suffix = m.group(1), m.group(2)
    number = int(digits.replace(',', ''))
    if number > COUNT_MAX or (not suffix and ',' not in digits and len(digits) >= 4):
        return ''
    return f' data-count="{number}"' + (f' data-suffix="{suffix}"' if suffix else '')


def mark_sections(body: str) -> str:
    """The sections after the hero: one that holds repeated items arrives item by item (data-stagger), any other fades in whole
    (data-reveal, motion.js's own marker)."""
    parts = body.split('<section class="section')
    out = [parts[0]]
    for part in parts[1:]:
        staggered = any(k in part.split('</section>', 1)[0] for k in STAGGER_MARKERS)
        out.append(('<section data-stagger class="section' if staggered else '<section data-reveal class="section') + part)
    return ''.join(out)


def css(*, hero_picture: bool) -> str:
    """The pack's rules, appended to the page's own style. Library tokens only (--motion-*). The Ken Burns rule is written only for a page that has a
    hero picture; on any other page there is no such rule at all."""
    kb = ('.hero-bg .hero-img,.panel--photo>.panel-photo{animation:mp-kb 32s ease-in-out infinite alternate}'
          '@keyframes mp-kb{from{scale:1}to{scale:1.08}}'
          'html[data-mp-hidden] .hero-bg .hero-img,html[data-mp-hidden] .panel--photo>.panel-photo{animation-play-state:paused}') if hero_picture else ''
    return ('@media (prefers-reduced-motion:no-preference){'
            '.btn:focus-visible{transform:translateY(-2px)}'
            '.card{transition:transform var(--motion-base) var(--motion-ease)}'
            '.card:focus-within{transform:translateY(-4px)}'
            '@media (hover:hover){.btn:hover{transform:translateY(-2px)}.card:hover{transform:translateY(-4px)}}'
            '.btn:active{transform:translateY(1px) scale(.98)}'
            '[data-mp-armed] [data-mp-i]:not([data-mp-in]){opacity:0;transform:translateY(1rem);transition:none}'
            '[data-mp-i][data-mp-in]{transition:opacity var(--motion-base) var(--motion-ease),transform var(--motion-base) var(--motion-ease)}'
            '.mp-counting{position:relative}'
            '.mp-final{opacity:0}'
            '.mp-counting::after{content:attr(data-tick);content:attr(data-tick) / "";position:absolute;inset:0;font-variant-numeric:tabular-nums}'
            f'{kb}}}')


SCRIPT = (
    '<script>(function(){var d=document,w=window,r=d.documentElement,A=Array.prototype.forEach,cs=d.querySelectorAll("[data-count]");'
    # every number is "done" (its final text is in the page and stays) unless it is below the first screen and the visitor scrolls to it
    'function st(el,v){el.setAttribute("data-count-state",v)}'
    'function seen(el){var b=el.getBoundingClientRect();return b.bottom>0&&b.top<w.innerHeight}'
    'if(w.matchMedia&&w.matchMedia("(prefers-reduced-motion: reduce)").matches||!("IntersectionObserver" in w)){A.call(cs,function(el){st(el,"done")});return}'
    'function v(){d.hidden?r.setAttribute("data-mp-hidden",""):r.removeAttribute("data-mp-hidden")}'
    'd.addEventListener("visibilitychange",v);v();'
    # counters: only after the first scroll, only for a number still below the screen then; the page text (.mp-final) is never replaced while counting,
    # the ticker is a pseudo-element (data-tick), and data-count-state is "done" at the end
    'var todo=[];A.call(cs,function(el){if(seen(el))st(el,"done");else{st(el,"idle");todo.push(el)}});'
    'function count(el){var end=Number(el.getAttribute("data-count")),sfx=el.getAttribute("data-suffix")||"",txt=el.textContent,grp=txt.indexOf(",")>-1;'
    'if(!isFinite(end)||end<1){st(el,"done");return}'
    'function f(n){return(grp?n.toLocaleString("en-US"):String(n))+sfx}'
    'var io=new IntersectionObserver(function(es){es.forEach(function(x){if(!x.isIntersecting)return;io.disconnect();go()})},{threshold:.4});io.observe(el);'
    'function go(){if(d.hidden){st(el,"done");return}var fin=d.createElement("span"),t0=null,over=0;'
    'fin.className="mp-final";fin.textContent=txt;el.textContent="";el.appendChild(fin);el.setAttribute("data-tick",f(0));el.classList.add("mp-counting");st(el,"counting");'
    'function done(){if(over)return;over=1;el.classList.remove("mp-counting");el.removeAttribute("data-tick");el.textContent=txt;st(el,"done")}'
    'w.addEventListener("pagehide",done);setTimeout(done,1800);'
    'function s(n){if(over)return;if(d.hidden){done();return}if(t0===null)t0=n;var p=Math.min(1,(n-t0)/1100);'
    'if(p>=1){done();return}el.setAttribute("data-tick",f(Math.floor(end*(1-Math.pow(1-p,3)))));w.requestAnimationFrame(s)}'
    'w.requestAnimationFrame(s)}}'
    # stagger: armed on the first scroll; a section already on the screen is left alone. EVERY ITEM is watched on its own (threshold 0): a section of
    # twelve groups of thirty dishes is taller than eight screens and never reaches any share of itself on a phone, so watching the section left its items
    # hidden for good (reviewer, 2026-12-22). An item that is already above the screen when the observer reports is shown at once.
    'var on=0;function arm(){if(on)return;on=1;todo.forEach(count);A.call(d.querySelectorAll("[data-stagger]"),function(sec){'
    f'var its=sec.querySelectorAll("{ITEM_SELECTOR}");'
    'if(!its.length||sec.getBoundingClientRect().top<w.innerHeight)return;'
    'A.call(its,function(it,i){it.setAttribute("data-mp-i",i)});sec.setAttribute("data-mp-armed","");'
    'var io=new IntersectionObserver(function(es){var n=0;es.forEach(function(x){var it=x.target;if(!x.isIntersecting&&x.boundingClientRect.top>=0)return;'
    'io.unobserve(it);it.style.transitionDelay=(n++%8*70)+"ms";it.setAttribute("data-mp-in","");'
    'setTimeout(function(){it.style.transitionDelay=""},1500)})},{threshold:0});'
    'A.call(its,function(it){io.observe(it)})})}'
    'w.addEventListener("scroll",arm,{passive:true,once:true})})()</script>')
