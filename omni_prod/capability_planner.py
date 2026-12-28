from __future__ import annotations

import logging

import re

from collections import OrderedDict
from collections.abc import Mapping

from .a4 import ITEM_PURPOSE
from .capabilities import CapabilityPlan, CapabilityRequirement
from .capability_registry import CapabilityRegistry
from .intent_terms import ai_agent_intent, has_exact_word, has_hebrew_word, has_term
from .media_pipeline import AssetKind, is_default_hero


# Asset-generation capabilities: activated only when the creative plan requests
# them (decision 2026-10-07 #28).
ASSET_CAPABILITY_KEYS = {
    AssetKind.ICON: "media.image.generate",
    AssetKind.IMAGE: "media.image.generate",
    AssetKind.AUDIO: "media.audio.sfx",
    AssetKind.MUSIC: "media.audio.music",
    AssetKind.VOICE: "media.audio.tts",
    AssetKind.VIDEO: "media.video.generate",
    AssetKind.MODEL3D: "media.3d.mesh.generate",
    AssetKind.TEXTURE: "media.3d.texture",
}


IMAGE_KEY = "media.image.generate"
# Plan notes for an image nothing describes (CapabilityPlan.notes round-trip in the stored contract, so the reason a
# picture is missing stays on the contract). Production 2026-11-23: three owner builds failed after paying for a picture
# drawn from a generic sentence, because only one trigger of an image requirement recorded what it shows.
IMAGE_SUBJECT_UNRESOLVED = "image-subject-unresolved"    # a required image: left out, and the contract asks the customer
IMAGE_NOT_PLANNED = "image-not-planned-no-subject"        # an optional image: left out, never generated
MAX_SUBJECT_CHARS = 300                                   # the alt's own bound (generated_images.alt_text)
MAX_DETAIL_CHARS = 120            # a dish's description in its prompt: the English line is bounded (image_prompt.MAX_CHARS)
IMAGE_ITEMS_UNREAD = "image-items-unread"   # a picture of each item is asked and the brief lists none: the contract asks
# Release review of 550320c (S1): nothing wrote the customer's answer to those two questions where this planner reads,
# so each was asked again on every turn, bounded only by the conversation's cost cap. The supervisor now records the
# answer (discovery.record_picture_answer) and requirements_text writes it into the approved brief as one of these lines,
# which this planner reads. After a question was asked ASK_PICTURE_AT_MOST times without an answer it can read, the
# supervisor records the stated default instead, the plan carries the *_DEFAULTED note and the summary says it.
ASK_PICTURE_AT_MOST = 2
PICTURE_ITEMS_ANSWER = "Picture items (the customer's answer): "
PICTURE_SUBJECT_ANSWER = "Picture subject (the customer's answer): "
PICTURE_ITEMS_DEFAULT = ("Picture items: NOT GIVEN after two questions -- no picture is made per item; the items are shown "
                         "as text.")
PICTURE_SUBJECT_DEFAULT = ("Picture subject: NOT GIVEN after two questions -- the picture nothing describes is left out; "
                           "never drawn from a generic sentence.")
IMAGE_ITEMS_UPLOADED = "image-items-uploaded-photos"      # S3: own photos among the items stand for the first ones
# a photo the approved brief places (discovery.requirements_text's "Uploaded image N ..." line)
_PLACED_UPLOAD = re.compile(r'^Uploaded image (\d{1,2}) attachment: \S+; sha256=[a-f0-9]{64}; '
                            r'src="148ai-asset://upload/\1"; placement: (hero|story|products|gallery);')
ITEM_PHOTO_PLACES = ('products', 'gallery')                  # where the customer's own photo stands for an item
IMAGE_ITEMS_DEFAULTED = "image-items-defaulted-text-only"        # stated in the summary (supervisor) and the contract
IMAGE_SUBJECT_DEFAULTED = "image-subject-defaulted-left-out"     # stated in the summary (supervisor) and the contract
MAX_ANSWER_ITEM_WORDS = 4          # a longer "item" is a sentence ("תעשו מה שנראה לכם"), not an item: not read as one
# words of a sentence addressed to us, never of an item: "תעשו מה שנראה לכם יפה ומתאים" was read as two items
_HANDED_BACK = re.compile(r"(?<![\wא-ת])(?:תעשו|תעשה|תבחרו|תבחר|תחליטו|תחליט|תמליצו|לכם|לך|אתם|אתה|בבקשה|נראה|"
                          r"יודע|יודעת|משנה)(?![\wא-ת])|\b(?:you|your|please|whatever|decide|choose|know)\b|"
                          r"(?<![\w" + "ء-ي" + r"])(?:اختاروا|اختر|قرروا|قرر|أنتم|انتم|لكم|من\s+فضلك|أعرف|اعرف)"
                          r"(?![\w" + "ء-ي" + r"])", re.I)
_APPROVED_BRIEF = re.compile(r"(?m)^--- Approved project brief \(binding; fingerprint [a-f0-9]{16}\) ---$")
_BUSINESS_LINE = "Main action: "
_CONTENT_LINE = "Initial content: "
# the last two items of a list: "קופסאות אחסון ומצתים", "boxes and lighters"
_LAST_AND = re.compile(r"\s+(?:ו-?(?=[א-ת])|and\s+|و\s?(?=[ء-ي]))", re.I)
_NOT_AN_ITEM = {"עוד", "וכו", "וכו׳", "וכו'", "וכדומה", "more", "etc", "etc.", "وغيرها", "إلخ", "الخ"}
_SEGMENTS = re.compile(r"[;|؛]")        # the brief's content segments (and the " | " _record_content joins with)
_ITEM_COMMAS = re.compile(r"[,،]")      # Hebrew/English and Arabic commas
# Labels of an items list besides the item words the picture_per_item reader knows (one_page.ITEMS_HE / ITEMS_EN), in
# Hebrew, English and Arabic (release review S1: "תפריט:", "Menu:", "מוצרי החנות:", "שירותי המספרה:" were missed).
_LABELS_HE_EXTRA = ("תפריט", "תפריטים", "מבחר", "קולקציה", "קולקציות", "טעם", "טעמים")
_LABELS_EN_EXTRA = r"menu|menus|selection|range|line-?up|list\s+of\s+\w+"
_LABELS_AR = ("منتجات", "خدمات", "أطباق", "اطباق", "أصناف", "اصناف", "فئات", "أقسام", "اقسام", "قائمة", "منيو",
              "وجبات", "مأكولات", "عروض", "باقات")
_AR = "ء-ي"


def _semantic_image_words(semantic_decisions) -> str | None:
    """The customer's own words quoted by the approved semantic decision that requires an image: its evidence, checked
    against the customer's message when it was recorded (semantic_capabilities.validate_decisions)."""
    for decision in semantic_decisions or ():
        if isinstance(decision, Mapping) and decision.get("key") == IMAGE_KEY and decision.get("decision") == "required":
            words = " ".join(str(decision.get("evidence") or "").split())
            if words:
                return words[:MAX_SUBJECT_CHARS]
    return None


def _brief_business_line(full_prompt: str) -> str | None:
    """The approved brief's business line: its "Main action:" line (discovery.requirements_text -- the customer's answer
    to "what is the one thing it must do best", or the first business sentence of their request when they left it to
    148AI). Read only from the LAST server-written brief block, the rule semantic_capabilities.read_approved follows, so
    a customer's text that imitates a brief is never read."""
    text = full_prompt or ""
    markers = list(_APPROVED_BRIEF.finditer(text))
    if not markers:
        return None
    for line in text[markers[-1].end():].splitlines():
        if line.startswith(_BUSINESS_LINE):
            words = " ".join(line[len(_BUSINESS_LINE):].split())
            return words[:MAX_SUBJECT_CHARS] or None
    return None


# a category word that is denied or only a neighbour of the business ("not a restaurant", "our office is above a bakery") is not what it is
_NEGATION = re.compile(r"(?<![\wא-ת])(?:לא|בלי|חוץ\s+מ|מלבד|ליד|מעל|מתחת|not|no|without|except|excluding|above|below|near|beside|next\s+to)(?![\wא-ת])", re.I)


def business_category(full_prompt: str) -> str | None:
    """What the business IS, read from the catalogue only when the request is unambiguous (third review of 7538fca1, SF-A):
    the request names exactly ONE distinct catalogue category (`vertical_palettes` entries), in the word of its own
    catalogue entry ("מסעדה"), and that word is not under a negation or a neighbour word in its own sentence ("קורס בישול, לא מסעדה"; "our office is above a bakery"). Two
    categories ("my law firm; our office is above a bakery") or a negated one say nothing sure about what the business is:
    None, and the caller gives the judge no business and the hero its label -- fail closed and cheap. Never a clause of the
    customer's free text (review of b7410b32)."""
    from . import vertical_palettes as VP
    from .site_content.facts import request_text
    text = request_text(full_prompt).lower()
    seen: dict[str, tuple[str, int]] = {}
    for slug, entry in VP.load()["categories"].items():
        for word in entry["words"]:
            hit = re.search(VP._PRE + re.escape(str(word).lower()) + VP._END, text)
            if hit and (slug not in seen or hit.start() < seen[slug][1]):
                seen[slug] = (str(word), hit.start())
    if len(seen) != 1:
        return None
    word, at = next(iter(seen.values()))
    start = max(text.rfind(c, 0, at) for c in ".!?\n;") + 1
    if _NEGATION.search(text[start:at]):
        return None
    return word


def business_subject(full_prompt: str) -> str | None:
    """The explicit default of a picture the customer asked for and never described: the business (business_category,
    only when the request is unambiguous about it) and, when the request writes a menu, its first dishes -- what the page
    is about, never the label of the picture. The dishes alone when the category is not sure (a brief naming a restaurant,
    a cafe and a bar); None when there is neither: the slot then keeps its label, as on main."""
    head = business_category(full_prompt)
    dishes = tuple(name for name, _ in menu_dishes(full_prompt))[:3]
    if not head and not dishes:
        return None
    if not head:
        return ", ".join(dishes)[:MAX_SUBJECT_CHARS]
    return (f"{head}: " + ", ".join(dishes) if dishes else head)[:MAX_SUBJECT_CHARS]


def _picture_per_item(full_prompt: str) -> bool:
    """Does the customer ask for a picture of EACH item? one_page.beyond reads it in the customer's own words (the
    request and the brief lines that quote them, facts.customer_text): the same reader the content route uses to send
    such a request to the path that writes the site's code (law 9: one reader)."""
    from .site_content.facts import customer_text
    from .site_content.one_page import beyond
    return any(kind == "picture_per_item" for kind, _ in beyond(customer_text(full_prompt)))


def _items_label() -> re.Pattern:
    """An items label, case- and spacing-tolerant: a Hebrew item word in its plural or construct form ("מוצרים",
    "מוצרי החנות", "שירותי המספרה") with up to three prefix letters, "תפריט"; an English plural item word or "menu"; an
    Arabic one with its article, conjunction or possessive ("القائمة", "منتجاتنا")."""
    from .site_content.one_page import ITEMS_HE, _ITEMS_EN_PLURAL     # the item words the picture_per_item reader knows
    he = set(ITEMS_HE) | set(_LABELS_HE_EXTRA) | {w[:-2] + "י" for w in ITEMS_HE if w.endswith("ים")}
    he_rx = (r"(?<![\wא-ת])[ובשלמהכ]{0,3}(?:" + "|".join(sorted(map(re.escape, he), key=len, reverse=True))
             + r")(?![\wא-ת])")
    en_rx = r"\b(?:" + _ITEMS_EN_PLURAL + "|" + _LABELS_EN_EXTRA + r")\b"
    ar_rx = (r"(?<![\w" + _AR + r"])(?:و|ف)?(?:ال)?(?:" + "|".join(sorted(_LABELS_AR, key=len, reverse=True))
             + r")(?:نا|ه|ها|كم)?(?![\w" + _AR + r"])")
    return re.compile(he_rx + "|" + en_rx + "|" + ar_rx, re.I)


def _split_items(listed: str) -> list[str]:
    """The items of one written list: commas separate them and "ו"/"and"/"و" joins the last two. Each item once, its
    whitespace collapsed, never a filler word ("וכו", "etc")."""
    parts = [" ".join(p.split()) for p in _ITEM_COMMAS.split(listed)]
    last = list(_LAST_AND.finditer(parts[-1]))
    if last:                                          # "a ו-b": the last element holds the last two items
        parts[-1:] = [parts[-1][:last[-1].start()], parts[-1][last[-1].end():]]
    items = []
    for part in parts:
        item = part.strip(" .")
        if item.lower().startswith("and "):
            item = item[4:].strip()
        if item and item.lower() not in _NOT_AN_ITEM and item not in items:
            items.append(item[:MAX_SUBJECT_CHARS])
    return items


def _approved_lines(full_prompt: str) -> list[str]:
    """The lines of the LAST server-written brief block ([] without one): a customer's text that imitates a brief is
    never read (the rule semantic_capabilities.read_approved follows)."""
    text = full_prompt or ""
    markers = list(_APPROVED_BRIEF.finditer(text))
    return text[markers[-1].end():].splitlines() if markers else []


# Review of 49d61d3 (B1): an unrelated reply was recorded as the picture answer -- "תשנו את הצבע לכחול" and "no idea"
# became items, "הטלפון שלנו 03-5559999" and "גם כתובת: הרצל 5, חיפה" too, and "Also add an opening hours section" became
# what the picture shows. A reply is the answer only when it reads as one (read_picture_answer); when in doubt it is not
# recorded and the question is asked once more, within ASK_PICTURE_AT_MOST.
# "I don't know / skip / you decide" (he, en, ar): the stated default, at once -- never an answer.
_BUILD_WITHOUT = r"(?:תבנ[וה]|בנו|תמשיכ[וי]|תעשו|תעשה)\s+בלי"
_PICTURE_WORD = r"(?:תמונ\S*|צילומ\S*|צילום|איור\S*|אותה|אותן|אותם)"
_DECLINE = re.compile(
    r"(?<![\wא-ת])(?:לא\s+(?:יודע|יודעת|יודעים|בטוח|בטוחה|משנה|צריך|חשוב)|אין\s+לי\s+(?:מושג|רעיון)|אין\s+מושג|"
    r"תחליטו|תחליט|תבחרו|תבחר|דלגו|תדלגו|דלג|מה\s+ש(?:נראה|תרצו|בא|מתאים)|בלי\s+תמונ\S*|"
    r"לא\s+העל(?:יתי|ינו)\s+(?:תמונ\S*|דבר)|" + _BUILD_WITHOUT + r"(?:\s+" + _PICTURE_WORD + r")?(?=\s*(?:$|[.,!;:]))|"
    r"תעשו\s+מה)(?![\wא-ת])"
    r"|\b(?:no\s+idea|not\s+sure|i\s+don'?t\s+know|don'?t\s+know|dunno|idk|skip(?:\s+it)?|whatever|you\s+decide|"
    r"up\s+to\s+you|your\s+call|you\s+choose|no\s+pictures?)\b"
    r"|(?<![\wء-ي])(?:لا\s+أعرف|لا\s+اعرف|لست\s+متأكد\S*|تخط[ىي]|تجاوز|قرروا|اختاروا|لا\s+يهم|بدون\s+صور\S*)"
    r"(?![\wء-ي])", re.I)
# Leaving it to us, the WHOLE answer (production 2026-12-13, bld_85c75f5d: "מה שהבנת" was recorded as the one item and a mountain
# was drawn for it). Only a reply that is nothing but the phrase declines: "מה שהבנתי מהתפריט: שקשוקה, חומוס" and "שקשוקה,
# חומוס, מה שאתה חושב שמתאים" are answers, and "הבנתי" (I understood) is none of it.
_LEFT_TO_US = re.compile(
    r"^(?:(?:כן|בבקשה|תודה|אוקיי|אוקי|טוב|ok|okay)\s+)*(?:"
    r"מה\s+ש(?:הבנת|הבנתם|את/?ה?\s+(?:רואה|חושב\S*|מבינ\S*)|אתם\s+(?:רואים|חושבים|מבינים))|"
    r"כמו\s+ש(?:את/?ה?|אתם)\s+(?:רואה|רואים|חושב\S*|מבינ\S*|מחליט\S*)|"
    r"(?:תחליט|תחליטו)(?:\s+את/ה|\s+אתם|\s+אתה)?|את/ה\s+(?:מחליט\S*|יודע\S*))"
    r"(?:\s+(?:בבקשה|תודה|לבד|אתם|אתה|את))*$")
# A reply that STARTS by handing the choice back ("מה שהבנת מהתפריט", "כמו שכתבתי", "הכל", "מה שהבנת 🙂") and lists nothing
# after it is a hand-back, never one item of the list. With a list separator in it ("מה שהבנתי מהתפריט: שקשוקה, חומוס") it
# is an answer; "הבנתי" ("I understood") is no stem.
_HAND_BACK_STEM = re.compile(
    r"^(?:(?:כן|בבקשה|תודה|אוקיי|אוקי|טוב|ok|okay)\s+)*(?:"
    r"מה\s+ש(?:הבנת(?:ם)?|את/?ה?|אתם|כתבתי|כתוב|בתפריט)|כמו\s+ש(?:את/?ה?|אתם|כתבתי|כתוב|בתפריט)|"
    r"תחליט\S*|את/ה\s+(?:מחליט|יודע)\S*|הכל(?!\s+[א-ת])|כל\s+מה\s+ש\S+)(?![א-ת])")
_LIST_SEPARATOR = re.compile(r"[,،:;]")
_DECLINE_ALONE = re.compile(r"^\s*(?:no|none|nothing|nope|לא|אין|כלום|لا|لا\s+شيء)\s*[.!]*\s*$", re.I)
# A change to the request, not an answer: an imperative edit verb (he / en / ar).
_CHANGE = re.compile(
    r"(?<![\wא-ת])ו?(?:תשנ[וה]|שנו|תוסיפ[וי]|תוסיף|הוסיפו|תוריד[וי]|תוריד|הורידו|תחליפ[וי]|החליפו|תמחק[וי]|מחקו|תעביר[וי]|"
    r"העבירו|אפשר\s+(?:להוסיף|לשנות|להוריד|להחליף)|גם\s+(?:כתובת|טלפון|שעות|מייל))(?![\wא-ת])"
    r"|\b(?:change|add|remove|delete|replace|move|can\s+you|could\s+you|please|also)\b"
    r"|(?<![\wء-ي])(?:غيروا|غيّروا|أضيفوا|اضيفوا|احذفوا|انقلوا|استبدلوا)(?![\wء-ي])", re.I)
# "ח״כל הפריטים תזים תמונות" (production 2026-12-02, bld_d3f15032): "all the items ..." says no item, and was recorded as one
_ALL_OF_THEM = re.compile(r"כל\s+ה?(?:פריט|פריטים|דבר|דברים|מוצר|מוצרים|מנה|מנות|שירות|שירותים)(?![\wא-ת])"
                          r"|\b(?:all|every)\s+(?:the\s+|of\s+the\s+)?(?:items?|products?|dishes|services)\b", re.I)
# "כן, תבנו בלי מפה" while the picture question waits: a "build without" something that is not the picture, with nothing else
# said, answers another question -- not the picture's subject and not a decline (review of 81476d27, S1)
_WITHOUT_OTHER = re.compile(_BUILD_WITHOUT + r"\s+[^,.;!:]+")
_FILLER = re.compile(r"(?<![\wא-ת])(?:כן|לא|אוקיי|אוקי|טוב|בסדר|סבבה|ok|okay|yes|no)(?![\wא-ת])|[\W_]+", re.I)
ALL_THE_ITEMS = 'a phrase for all the items, not a list of them'
_BULLET = re.compile(r'^\s*[•·*\-–]\s*(\S.*)$')
_ITEM_NAME_END = re.compile(r'\s*(?::|\(|\s[–—-]\s|\d|₪)')


def request_items(full_prompt: str) -> tuple[str, ...]:
    """The items the customer listed in their own request under the line that asks for a picture of each of them (review
    of 81476d27, N4): "הטעמים שלנו, עם תמונה, שם, תיאור קצר ומחיר לכל טעם:" and the bullets after it ("• פיסטוק
    סיציליאני: 18 ₪" -> "פיסטוק סיציליאני"). The first such list of at least two items; () when there is none. Read only
    from the request (the text before the approved brief), the customer's own words."""
    from .site_content.facts import request_text
    from .site_content.one_page import _picture_per_item as asks_each
    lines = request_text(full_prompt).splitlines()
    for at, line in enumerate(lines):
        if _BULLET.match(line) or not asks_each(' '.join(line.split())):
            continue
        items = []
        for following in lines[at + 1:]:
            bullet = _BULLET.match(following)
            if not bullet:
                break
            name = _ITEM_NAME_END.split(bullet.group(1), 1)[0].strip(' .,"\'')
            if name and len(name.split()) <= MAX_ANSWER_ITEM_WORDS and name not in items:
                items.append(name)
        if len(items) >= 2:
            return tuple(items)
    for line in lines:                        # no bulleted list under the ask: the menu the request itself writes
        if not _BULLET.match(line) and asks_each(' '.join(line.split())):
            dishes = tuple(name for name, _ in menu_dishes(full_prompt))
            if len(dishes) >= 2:
                return dishes
            break
    return ()


# The menu of the request, as a restaurant writes it (production 2026-12-13, bld_85c75f5d: ~33 dishes under category
# headings, "- שם — תיאור — מחיר", and none was read, so "a picture per dish" became one picture). A dish line is a bullet,
# a table row or a JSON object that carries a PRICE: a bullet without one ("- חייג עכשיו: קישור tel:...") is no dish.
_CUR = r'(?:₪|ש"ח|ש״ח|שח|שקלים|שקל|nis|ils|usd|\$|€)(?![א-ת\w])'
_PRICE = re.compile(r'(?:\d+(?:[.,]\d+)?\s*' + _CUR + r'|(?:₪|\$|€)\s*\d)', re.I)
_PRICE_TAIL = re.compile(r'\s*(?:\d+(?:[.,]\d+)?\s*' + _CUR + r'|(?:₪|\$|€)\s*\d+(?:[.,]\d+)?)[\s\W]*$', re.I)
_BULLET_ANY = re.compile(r'^\s*(?:[•·*\-–]|\d+[.)])\s+(\S.*)$')
_DASH = re.compile(r'\s[–—-]\s')
_TAGS = re.compile(r'[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]+')
MAX_DISH_NAME_WORDS = 8
# the owner's hard cap of pictures in one build, his words in chat 2026-12-13: "תקרה ל,50 תמונות" (the קמח וחמאה brief plans 41). It
# replaces the "no image cap" of 2026-11-26. It bounds the PLAN (hero, icon, gallery, dishes together); a retry of a mismatched
# slot can still exceed it, by at most the number of retries (image_retry's own limit).
MAX_IMAGES_PER_BUILD = 50
MAX_DISHES = 400                     # a bound on the reader's own output, not a cap on the build's pictures
_NAME_KEYS = ('name', 'title', 'dish', 'item', 'שם', 'מנה', 'כותרת')
_DESC_KEYS = ('description', 'desc', 'ingredients', 'details', 'תיאור', 'מרכיבים', 'פירוט')
_PRICE_KEYS = ('price', 'cost', 'מחיר')


# A priced bullet is a dish only under a MENU: a delivery fee, a minimum order, an event package, an extra, a service price
# list or a plan table is priced too and is no dish (review of c9b3d646: "Fail toward fewer dishes, never toward invented
# dishes"). A heading or sentence that names a menu turns the reading on; one that names one of the others turns it off,
# and so does a numbered section marker ("6.") until a menu is named again.
_MENU_WORDS = re.compile(r"תפריט|מנות|מנה(?![א-ת])|ארוחות|ארוחה|שתייה|משקאות|קינוחים|מוצרים|menu|dish(?:es)?\b|drinks|food|products", re.I)
_NOT_MENU = re.compile(r"משלוח|מינימום|חבילות|חבילה|חבילת|תוספות|תוספת|מחירון|מסלולים|מסלול|שירותים|שירות|אירועים|אירוע|דמי|"
                       r"deliver|minimum|packages?|extras?|add-?ons?|price\s*list|pricing|plans?\b|services?\b|events?\b", re.I)
_NOT_A_DISH = re.compile(r"^(?:תוספת|תוספות|משלוח|הזמנת\s+מינימום|מינימום|דמי|חבילה|חבילת|מסלול|plan\b|extra|add-?on|delivery|minimum)|החל\s+מ|"
                         r"מעל\s+\d|לאיש|לסועד|לאדם|per\s+person|\bfrom\s+[\d$€₪]", re.I)
_SECTION_MARK = re.compile(r"^\d+[.)]?$")


def _dish(name: str, detail: str, heading: str):
    name = _TAGS.sub('', name or '')
    name = " ".join(name.split()).strip(' .,"\'-–—:|')
    words = name.split()
    while len(words) > 1 and len(words[-1].strip('-־')) <= 1:   # "3 טאקו ב-45 ₪": the "ב-" belongs to the price, not the name
        words.pop()
    name = " ".join(words).strip(' .,"\'-–—:|')
    detail = " ".join(_PRICE_TAIL.sub('', _TAGS.sub('', detail or '')).split()).strip(' .,"\'-–—:|')
    if not name or len(name.split()) > MAX_DISH_NAME_WORDS or not re.search(r'[^\W\d_]', name):
        return None
    return name, (detail or heading)


def _json_dishes(text: str, in_menu_words: bool = False) -> list[tuple[str, str]]:
    """The dishes of a JSON list in the request: objects with a name key and a price key, nested at most six deep."""
    import json
    found, decoder, at = [], json.JSONDecoder(), 0
    for _ in range(200):                                          # a bound: at most 200 JSON starts are tried
        start = re.compile(r'[\[{]').search(text, at)
        if not start:
            break
        try:
            value, end = decoder.raw_decode(text, start.start())
        except ValueError:
            at = start.start() + 1
            continue
        before = text[max(0, start.start() - 160):start.start()]
        at = end
        if in_menu_words and (not _MENU_WORDS.search(before) or _NOT_MENU.search(before[-60:])):
            continue                                              # a JSON list is a menu only where the request says so
        stack = [(value, 0)]
        while stack and len(found) < MAX_DISHES:
            node, depth = stack.pop(0)
            if isinstance(node, dict):
                low = {str(k).strip().lower(): v for k, v in node.items()}
                name = next((low[k] for k in _NAME_KEYS if isinstance(low.get(k), str)), None)
                if name and any(k in low for k in _PRICE_KEYS):
                    desc = next((low[k] for k in _DESC_KEYS if isinstance(low.get(k), str)), '')
                    dish = _dish(name, desc, '')
                    if dish:
                        found.append(dish)
                    continue
                children = list(node.values())
            elif isinstance(node, list):
                children = node
            else:
                continue
            if depth < 6:
                stack.extend((c, depth + 1) for c in children if isinstance(c, (dict, list)))
    return found


def menu_dishes(full_prompt: str) -> tuple[tuple[str, str], ...]:
    """(name, description) of every dish the customer's request lists under a menu, in order, each name once. Read from
    the request (the text before the approved brief), in three forms: a bullet "שם — תיאור — מחיר" under its category
    heading (the heading is the description of a dish that has none: "אספרסו 11 ₪ · הפוך 14 ₪" under "שתייה"), a table row
    "| שם | תיאור | מחיר |", and a JSON list of objects with a name and a price. A priced line outside a menu section (a delivery
    fee, a minimum order, a package, an extra, a service price list, a plan table) is no dish; nor is an indented
    sub-bullet. () when there is no dish."""
    from .site_content.facts import request_text
    text = request_text(full_prompt)
    dishes: list[tuple[str, str]] = []
    heading, in_menu = '', False
    group: list[tuple[str, str]] = []

    def flush() -> None:
        # a dish list is the list of a menu section: two dishes at least (one priced line under a heading is a fee, a
        # parking place, a plan -- fail toward fewer dishes, never toward an invented one)
        nonlocal group
        if len(group) >= 2:
            dishes.extend(group)
        group = []

    for line in text.splitlines():
        row = " ".join(line.split())
        if not row:
            continue
        bullet = _BULLET_ANY.match(row)
        table = row.startswith('|') and row.count('|') >= 3
        if not bullet and not table:
            flush()                                    # ANY other line ends the list above it, whatever its length or price
            if _SECTION_MARK.match(row):
                in_menu, heading = False, ''
                continue
            plain = re.sub(r'\s*\([^)]*\)', '', row).strip(' :.-–—*#')
            sub = len(plain.split()) <= 5 and not _PRICE.search(row) and not row.endswith((':', '.', '—', '-'))
            if _NOT_MENU.search(row):
                in_menu, heading = False, ''           # a delivery, a package, a service list: never a menu, whatever else it says
            elif _MENU_WORDS.search(row):
                in_menu, heading = True, (plain if sub else '')
            elif in_menu and sub:
                heading = plain                        # a category of the menu (a short label with no price), still the menu
            else:
                in_menu, heading = False, ''
            continue
        if not in_menu or not _PRICE.search(row) or (len(line) - len(line.lstrip()) > 1 and bullet):
            continue
        if table:
            cells = [c.strip() for c in row.strip('|').split('|')]
            if len(cells) >= 2 and not set(''.join(cells)) <= set('-: ') and not _NOT_A_DISH.search(cells[0]):
                dish = _dish(cells[0], ' '.join(c for c in cells[1:-1] if not _PRICE.fullmatch(c)) if len(cells) > 2 else '',
                             heading)
                group += [dish] if dish else []
            continue
        body = bullet.group(1)
        if _NOT_A_DISH.search(body):
            continue
        parts = _DASH.split(body)
        if len(parts) == 1 and ' · ' in body:                     # "אספרסו 11 ₪ · הפוך 14 ₪ · ...": several to a line
            for piece in body.split(' · '):
                dish = _dish(_PRICE_TAIL.sub('', piece), '', heading) if _PRICE.search(piece) else None
                group += [dish] if dish else []
            continue
        priced = _PRICE.search(parts[-1]) is not None
        detail = ' — '.join(parts[1:-1] if priced else parts[1:])
        name = parts[0]
        if _PRICE.search(name):                                  # "שם 46 ₪": the price follows the name directly
            name = _PRICE.split(name)[0]                         # the name stops where the price starts, never mid-word
        dish = _dish(name, detail, heading)
        group += [dish] if dish else []
    flush()
    for name, desc in _json_dishes(text, in_menu_words=True):
        dishes.append((name, desc))
    seen, out = set(), []
    for name, detail in dishes:
        if name not in seen:
            seen.add(name)
            out.append((name, detail))
    if len(out) > MAX_DISHES:
        logging.getLogger(__name__).error("MENU_DISHES_TRUNCATED read=%d kept=%d: the reader's own bound", len(out), MAX_DISHES)
    return tuple(out[:MAX_DISHES])


_LONG_NUMBER = re.compile(r"\d[\d\s\-]{4,}\d")             # a phone or another number, never an item or a picture


_PICTURE_LABEL = re.compile(r"תמונ|picture|image|photo|صور", re.I)
# "6 השירותים", "ו-4 אנשי הצוות", "6 תמונות גלריה של המרפאה": the count and the joining "ו-" are how the customer says the
# list, not part of the item's name (the whole answer stays recorded in the brief, with its counts)
_ITEM_LEAD = re.compile(r"^(?:ו-)?(?:\d+\s*(?:תמונות|תמונה|x|×)?\s+)?")


def _item_name(item: str) -> str:
    return _ITEM_LEAD.sub("", item.strip(), count=1).strip(" -")


# Production 2026-12-17 (the owner's game "קו לילה | NIGHTLINE"): the customer answered "what should the picture show?" with
# a STYLE -- "איור דו-ממדי ברזולוציה גבוהה ובדמויות מספיק גדולות כדי לראות את התנועה וההבעה שלהן במסך טלפון" -- and that
# sentence became what the main picture shows; the generator drew four people round a table, the judge refused it, the
# retry repeated the same subject-less prompt and the build died. A reply that holds only style, format, size or
# resolution words and names no thing is the picture's STYLE (constraints.style), never its subject. A STRONG word is
# style by itself; a WEAK word ("characters", "movement", "a phone screen") is style only beside a strong one, so a lone
# "דמויות" or "תנועה" stays an answer. A letter-run of three or more that is none of them is a thing: a mixed answer
# ("איור דו-ממדי של כדורגלן בלילה") stays the subject.
_HE_PRE = r"(?<![\wא-ת])[ובהלכמש]{0,3}"
_HE_END = r"(?![\wא-ת])"
_STYLE_STRONG = re.compile("|".join([
    _HE_PRE + r"(?:איור\S*|ציור\S*|דו[\s\-]?ממד\S*|תלת[\s\-]?ממד\S*|רזולוציה|סגנון|סגנונות|קריקטור\S*|מצויר\S*|מצוירת|"
    r"ריאליסטי\S*|פיקסל\S*|שטוח\S*|וקטור\S*|מינימליסט\S*|קומיקס|אנימצי\S*|פלט)" + _HE_END,
    r"\b(?:illustrations?|illustrated|2[\s\-]?d|3[\s\-]?d|flat|pixel(?:[\s\-]?art)?|cartoons?|vector|realistic|photo[\s\-]?realistic|"
    r"minimali\w+|resolution|high[\s\-]?res|hd|4k|style|stylized|stylised|drawn|hand[\s\-]?drawn|comic|anime)\b",
    r"(?<![\w\u0621-\u064a])[وبلف]?(?:ال)?(?:رسم|رسوم|رسومات|ثنائي\s+الأبعاد|ثلاثي\s+الأبعاد|دقة|أسلوب|نمط|كرتون\S*|واقعي\S*)(?![\w\u0621-\u064a])",
]), re.I)
_STYLE_WEAK = re.compile("|".join([
    _HE_PRE + r"(?:גבוה\S*|איכות|חד|חדה|חדים|צבעוני\S*|בהיר\S*|דמויות|דמות|גדול\S*|קטנ\S*|מספיק|כדי|לראות|שיראו|תנועה|הבעה|הבעות|"
    r"פרטים|ברור\S*|גודל|מראה|עיצוב|צבעים|מאוד|ממש|יותר|שלהן|שלהם|שלו|שלה)" + _HE_END,
    r"(?:ב|על\s+|ל)?מסך\s+(?:ה)?(?:טלפון|נייד|סלולרי|מובייל)\S*",
    r"\b(?:high|quality|large|big|small|sharp|detailed|details|colou?rful|bright|dark|characters?|size|sized|enough|see|visible|"
    r"movement|motion|expressions?|expressive|phone|mobile|screen|art|drawing|look|looking|clear|clean)\b",
    r"(?<![\w\u0621-\u064a])[وبلف]?(?:ال)?(?:عالية|جودة|شخصيات|كبيرة|ملون\S*|حركة|تعبير\S*|شاشة|هاتف|كافية|واضح\S*)(?![\w\u0621-\u064a])",
    r"\b\d+\s*[x×]\s*\d+\b|\b\d{3,4}\s*p\b",
]), re.I)
_STYLE_FILLER = re.compile(
    _HE_PRE + r"(?:את|של|עם|על|או|גם|אני|רוצה|שיהיה|שתהיה|שיהיו|יהיה|תהיה|זה|זו|כל|כמו|ה|ו)" + _HE_END
    + r"|\b(?:a|an|the|of|in|on|for|to|with|and|or|so|that|be|is|are|i|want|it|should|must|very|really|more|as|at)\b", re.I)


def is_style_only(text: str) -> bool:
    """True when the words say HOW a picture looks (style, format, size, resolution) and name nothing it shows: at least
    one strong style word, and nothing left after every style, size and filler word is taken out."""
    words = " ".join((text or "").split())
    if not _STYLE_STRONG.search(words):
        return False
    rest = _STYLE_FILLER.sub(" ", _STYLE_WEAK.sub(" ", _STYLE_STRONG.sub(" ", words)))
    return not re.search(r"[^\W\d_]{3,}", rest)


def read_picture_answer(text: str, qid: str) -> tuple[str, object]:
    """How the customer's reply to a picture question of the contract reads (one reader for the supervisor, which
    records it, and the planner, which reads what was recorded):
      ('answer', value)  -- the items (a tuple) for image_items, the sentence for image_subject;
      ('decline', None)  -- "I don't know / skip / you decide" (he, en, ar): the stated default, now;
      ('unread', reason) -- not an answer: a question, a change to the request, a phone / address / labelled field, an
                            item that is not a short noun phrase. Never recorded; the question is asked again."""
    if qid not in ('image_items', 'image_subject'):
        raise ValueError(f'not a picture question: {qid!r}')
    text = " ".join((text or "").split())
    if not re.search(r"[^\W\d_]", text):
        return 'unread', 'no words'
    if text.endswith(("?", "؟")):
        return 'unread', 'a question'
    if _DECLINE_ALONE.match(text) or (_DECLINE.search(text) and len(text.split()) <= 12):
        return 'decline', None
    if _LEFT_TO_US.match(re.sub(r"[.,!?;:\"'״]+", " ", text).strip()):      # the WHOLE answer hands the choice back
        return 'decline', None
    bare = " ".join(_TAGS.sub(" ", text).split())
    if _HAND_BACK_STEM.match(bare) and not _LIST_SEPARATOR.search(bare.rstrip(".!?")) and len(bare.split()) <= 8:
        return 'decline', None                                              # it starts by handing the choice back and lists nothing
    if _CHANGE.search(text):
        return 'unread', 'a change to the request'
    if _WITHOUT_OTHER.search(text) and not _FILLER.sub('', _WITHOUT_OTHER.sub(' ', text)):
        return 'unread', 'building without something other than the picture'
    from .fact_canon import fact_spans
    if _LONG_NUMBER.search(text) or fact_spans(text):
        return 'unread', 'a phone, an address or another fact'
    label, colon, listed = text.partition(":")
    if qid == 'image_items' and _ALL_OF_THEM.search(listed if colon else text):     # not the label ("תמונה לכל אחד מאלה:")
        return 'unread', ALL_THE_ITEMS            # the supervisor reads the items from the request (request_items)
    if qid == 'image_subject':
        if colon and not re.search(r"תמונה|picture|image|photo|صورة", label, re.I):
            return 'unread', 'a labelled field'
        return ('answer', text) if len(text) <= MAX_SUBJECT_CHARS else ('unread', 'too long for one sentence')
    if colon:
        # the owner, 2026-11-30: "תמונה לכל אחד מאלה: תמונת פתיחה, 6 השירותים, ..." -- a label that is itself about the
        # pictures ("a picture for each of these") introduces the list the question asks for, like an items word does
        if not _items_label().search(label) and not _PICTURE_LABEL.search(label):
            return 'unread', 'a labelled field that is not an items list'
        text = listed
    items = [_item_name(i) for i in _split_items(text)] if text.strip() else []
    items = list(dict.fromkeys(i for i in items if i))
    if not items:
        return 'unread', 'no items'
    if any(len(item.split()) > MAX_ANSWER_ITEM_WORDS or ":" in item for item in items):
        return 'unread', 'an item that is not a short noun phrase'
    if _HANDED_BACK.search(text):
        return 'unread', 'a sentence addressed to us'
    return 'answer', tuple(items)


def answer_items(answer: str) -> tuple[str, ...]:
    """The items of the customer's answer to the items question, when it reads as one (read_picture_answer), else ()."""
    kind, value = read_picture_answer(answer, 'image_items')
    return value if kind == 'answer' else ()


def _brief_items(full_prompt: str, *, menu: bool = True) -> tuple[str, ...]:
    """The items the approved brief names, read only from its LAST server-written block: the customer's recorded answer
    to the items question (PICTURE_ITEMS_ANSWER) first; else the list after an items label (_items_label: "קטגוריות:",
    "תפריט:", "Menu:", "القائمة:") in its "Initial content:" line (discovery.requirements_text: the customer's content,
    in their words), the first such list of at least two; else the dishes of the request's own menu (menu_dishes).
    () when there is none. A one-item answer never replaces a list the brief itself holds (production 2026-12-13: the
    answer "מה שהבנת" was the one item, and ~33 dishes were never read). `menu=False`: only the labelled lists (the badge
    table's universe, which must not change with the menu reader)."""
    lines = _approved_lines(full_prompt)
    answered: tuple[str, ...] = ()
    for line in lines:
        if line.startswith(PICTURE_ITEMS_ANSWER):
            answered = answer_items(line[len(PICTURE_ITEMS_ANSWER):])
            break
    listed = _listed_items(full_prompt, lines, menu=menu)
    if answered and not (len(answered) < 2 <= len(listed)):
        return answered
    return listed


def _listed_items(full_prompt: str, lines, *, menu: bool = True) -> tuple[str, ...]:
    label_words = _items_label()
    for line in lines:
        if not line.startswith(_CONTENT_LINE):
            continue
        for segment in _SEGMENTS.split(line[len(_CONTENT_LINE):]):
            label, colon, listed = segment.partition(":")
            if not colon or not label_words.search(" ".join(label.split())):
                continue
            items = _split_items(listed)
            if len(items) >= 2:                           # one phrase after a label is a sentence, not a list
                return tuple(items)
    if lines and menu:                                    # a request's own menu is read only with an approved brief
        dishes = tuple(name for name, _ in menu_dishes(full_prompt))
        if len(dishes) >= 2:
            return dishes
    return ()


def item_pictures(full_prompt: str) -> dict:
    """{'own', 'covered', 'generated'}: of the items the approved brief lists (_brief_items), the first `own` -- the
    number of the customer's photos its server-written block places in products or gallery (ITEM_PHOTO_PLACES) --
    are covered by those photos, and a picture is generated for each of the rest. A photo placed as the hero or in the
    story covers no item. Read only from the LAST brief block, never from a marker the customer typed."""
    lines = _approved_lines(full_prompt)
    own = len({m.group(1) for m in (_PLACED_UPLOAD.match(line) for line in lines)
               if m and m.group(2) in ITEM_PHOTO_PLACES})
    listed = _brief_items(full_prompt)
    return {'own': own, 'covered': listed[:own], 'generated': listed[own:]}


def _brief_says(full_prompt: str, line: str) -> bool:
    """Does the approved brief's last block carry this exact line (a recorded default)?"""
    return line in _approved_lines(full_prompt)


def _brief_subject_answer(full_prompt: str) -> str | None:
    """The customer's recorded answer to the picture question (PICTURE_SUBJECT_ANSWER), from the last brief block."""
    for line in _approved_lines(full_prompt):
        if line.startswith(PICTURE_SUBJECT_ANSWER):
            kind, words = read_picture_answer(line[len(PICTURE_SUBJECT_ANSWER):], 'image_subject')
            return words if kind == 'answer' and not is_style_only(words) else None   # a style is no subject (_brief_style_answer)
    return None


MAX_STYLE_CHARS = 160             # the picture's style sentence: one line of the English prompt (image_prompt.MAX_CHARS)
GAME_PLAY_LINE = "Game (what the player does; how they win and lose): "     # discovery.requirements_text writes it
_GAME_NAME = re.compile(
    r"(?:בשם|שנקרא|שמו|שמה|called|named|titled|باسم|اسمها|اسمه)\s*[:\-]?\s*"
    r"(?:[\"“«״]([^\"”»״\n]{2,60})[\"”»״]|((?:[^\s.,;!?\n]+\s+){0,5}[^\s.,;!?\n]+))", re.I)
_NAME_ENDS = frozenset({"שבו", "שבה", "שבא", "שבהם", "שאתה", "שהשחקן", "ש", "where", "in", "that", "which", "and", "with", "is",
                        "ו", "עם", "בו", "בה", "הוא", "היא", "of"})


def _brief_style_answer(full_prompt: str) -> str | None:
    """The customer's recorded answer to the picture question when it says only HOW the picture looks (is_style_only):
    the picture's style, bounded. None when there is no such answer."""
    for line in _approved_lines(full_prompt):
        if line.startswith(PICTURE_SUBJECT_ANSWER):
            kind, words = read_picture_answer(line[len(PICTURE_SUBJECT_ANSWER):], 'image_subject')
            if kind == 'answer' and is_style_only(words):
                return words if len(words) <= MAX_STYLE_CHARS else words[:MAX_STYLE_CHARS].rsplit(" ", 1)[0]
    return None


def recorded_picture_answer(full_prompt: str) -> str | None:
    """The customer's recorded answer to the picture question, whatever it says (a subject or a style), None when there is none
    that reads as an answer."""
    for line in _approved_lines(full_prompt):
        if line.startswith(PICTURE_SUBJECT_ANSWER):
            kind, words = read_picture_answer(line[len(PICTURE_SUBJECT_ANSWER):], 'image_subject')
            return words if kind == 'answer' else None
    return None


def game_subject(full_prompt: str) -> str | None:
    """What a GAME's main picture shows when the customer never said (or said only a style): the game's own name (the
    customer's "בשם ..." / "called ..." in the request) and its play description (the approved brief's game line, else
    its "Main action:" line). None for a brief that is not a game's, or that holds neither."""
    from .intake.families import read_output_type
    text = full_prompt or ""
    play = next((" ".join(line[len(GAME_PLAY_LINE):].split()) for line in _approved_lines(text)
                 if line.startswith(GAME_PLAY_LINE)), "")
    if not play and read_output_type(text) != 'game':
        return None
    from .site_content.facts import request_text
    found = _GAME_NAME.search(request_text(text))
    name = ""
    if found:
        name = (found.group(1) or "").strip()
        if not name:
            words = []
            for word in (found.group(2) or "").split():
                if word in _NAME_ENDS:
                    break
                words.append(word)
            name = " ".join(words)
    play = play or _brief_business_line(text) or ""
    if not name and not play:
        return None
    return (f"{name}: {play}" if name and play else name or play)[:MAX_SUBJECT_CHARS].strip() or None


def asset_capability_status(plan) -> dict[str, str]:
    """Build-level status per asset capability: REQUIRED, OPTIONAL or
    NOT_REQUIRED. NOT_REQUIRED is neither a failure nor a pass; it means the
    product did not ask for that asset and no provider is called for it."""
    in_plan = {r.key: r.required for r in getattr(plan, "requirements", ())}
    out = {}
    for key in sorted(set(ASSET_CAPABILITY_KEYS.values())):
        if key not in in_plan:
            out[key] = "NOT_REQUIRED"
        else:
            out[key] = "REQUIRED" if in_plan[key] else "OPTIONAL"
    return out


class CapabilityPlanner:
    """Compile deterministic product intent into a capability DAG.

    Model output may enrich constraints later, but this layer owns the minimum
    requirements that may never be silently removed.
    """

    def __init__(self, registry: CapabilityRegistry | None = None) -> None:
        self.registry = registry or CapabilityRegistry()

    def plan(self, *, prompt: str, unified_plan, creative_plan, semantic_decisions=(),
             full_prompt: str | None = None, lines: str | None = None, engine_made: frozenset = frozenset()) -> CapabilityPlan:
        # `full_prompt`: the prompt WITH its approved brief (the default hero's subject is the brief's business line);
        # `prompt` stays the customer's own words, which every detector here reads.
        low = " ".join(prompt.lower().split())
        # `lines`: the customer's request with its LINES kept (each negation-stripped alone, product_architect._compile).
        # `prompt` is collapsed to one line by _compile before it gets here, and a list "Single player: no / Multiplayer: yes" then reads
        # as "no ... multiplayer" (review round 3 of #849). Only the multiplayer rule reads it.
        requested: OrderedDict[str, tuple[str, bool]] = OrderedDict()
        # One ask per KIND of picture (icon, hero, gallery), each with its own purpose and requiredness. Before
        # (2026-11-30, bld_28fdcdc4) every image purpose was merged under the one capability key and kept the first
        # purpose: an icon asked first made the hero and the gallery count as "an icon, one picture".
        image_asks: OrderedDict[str, tuple[str, bool]] = OrderedDict()

        def add(key: str, purpose: str, required: bool = True) -> None:
            if not self.registry.contains(key):
                raise ValueError(f"planner requested unknown capability: {key}")
            if key == IMAGE_KEY:
                from .generated_images import _kind
                kind = _kind(purpose)
                old = image_asks.get(kind)
                image_asks[kind] = (old[0], old[1] or required) if old else (purpose, required)
            if key in requested:
                old_purpose, old_required = requested[key]
                requested[key] = (old_purpose, old_required or required)
            else:
                requested[key] = (purpose, required)

        # Every real product build gets the same minimum software lifecycle.
        for key in (
            "software.plan",
            "software.architecture",
            "software.code.generate",
            "software.dependencies.install",
            "software.build",
            "software.test",
            "software.repair",
            "software.preview",
            "software.export",
        ):
            add(key, "minimum real-product build lifecycle")

        from .intake.families import plans_3d
        explicit_2d = any(term in low for term in ("2d game", "2-d game", "משחק 2d", "משחק דו ממד"))
        for target in unified_plan.targets:
            if target == "web":
                add("target.web", "web product target")
            elif target == "android":
                add("target.android.source", "Android source target")
                if self._has_any(low, "publish", "release", "signed", "play store", "aab", "פרסום", "חתום"):
                    add("target.android.build", "Android release/build target")
            elif target == "ios":
                add("target.ios.source", "iOS source target")
                if self._has_any(low, "publish", "release", "signed", "app store", "ipa", "פרסום", "חתום"):
                    add("target.ios.build", "iOS release/build target")
            elif target == "game3d" and not explicit_2d and plans_3d(prompt.split("--- Approved project brief")[0]):
                # 2026-12-20 ("שליח הכוכבים"): every game was a "3D game target", so a 2D phone game was told a 3D game cannot be
                # built. The unified plan's `game3d` means "a game"; the 3D target is planned only when the customer's words ask for 3D.
                add("target.game.3d", "3D game target")

        # The owner, 2026-12-20: every game is built in 2D by the game kit on the web target. A game that SAYS "2D" was given the unpriced
        # target.game.2d and told "a 2D game cannot be built" (the review of #840); it is planned exactly as any other game.
        if "saas" in low:
            add("target.saas", "SaaS product target")
        if self._has_any(low, "backend", "api", "rest api", "graphql", "ממשק api") or has_exact_word(low, "server"):
            add("target.backend", "backend/API target")
        if self._has_any(low, "database", "postgres", "mysql", "sqlite", "db", "מסד נתונים"):
            add("target.database", "database target")
        if self._has_any(low, "desktop", "windows app", "mac app", "electron", "תוכנת מחשב"):
            add("target.desktop.source", "desktop product target")
        if ai_agent_intent(low):
            add("target.agent", "AI agent product target")
            add("ai.agent.tools", "agent tool execution")
            if self._has_any(low, "memory", "persistent context", "long-term memory", "זיכרון"):
                add("ai.agent.memory", "agent persistent memory")
            add("ai.agent.eval", "agent evaluation", required=False)
        if self._has_any(low, "automation", "workflow", "zapier", "אוטומציה", "תהליך אוטומטי"):
            add("target.automation", "automation product target")

        asset_map = ASSET_CAPABILITY_KEYS
        for asset in creative_plan.requests:
            capability_key = asset_map.get(asset.kind)
            if capability_key:
                add(capability_key, asset.purpose, asset.required)
        default_hero = any(is_default_hero(asset) for asset in creative_plan.requests)

        if self._has_any(low, "speech to text", "stt", "transcrib", "microphone", "listens", "listen to", "תמלול", "מיקרופון", "מאזין"):
            add("media.audio.stt", "speech input/transcription")
        if self._has_any(low, "realtime voice", "real-time voice", "live voice", "voice chat", "שיחה קולית", "קול בזמן אמת"):
            add("media.audio.realtime_voice", "real-time bidirectional voice")

        if (self._asks_multiplayer("\n".join(" ".join(ln.split()) for ln in lines.lower().split("\n"))) if lines
                else self._has_any(low, "multiplayer", "multi-player", "online multiplayer", "רב משתתפים", "מרובה משתתפים")):
            add("game.multiplayer", "multiplayer gameplay")
        # "לובי" as a whole word: as a substring it was found in "שילובי מכות" (combos) and blocked a fighting game (2026-12-24)
        if self._has_any(low, "matchmaking", "match making", "lobby", "שידוך שחקנים") or has_hebrew_word(low, "לובי", "לובים", "לוביים"):
            add("game.matchmaking", "player matchmaking")

        unified_capability_map = {
            "maps": "integration.maps",
            "payments": "integration.payment",
            "messaging": "integration.messaging",
        }
        for capability in unified_plan.capabilities:
            mapped = unified_capability_map.get(capability)
            if mapped:
                add(mapped, f"integration required by {capability}")

        if self._has_any(low, "github", "gitlab", "source control", "git repo"):
            add("integration.source_control", "source control integration")
        if self._has_any(low, "oauth", "google login", "google sign-in", "apple login", "sign in with apple"):
            add("integration.oauth", "OAuth identity integration")
        if self._has_any(low, "analytics", "telemetry", "product analytics"):
            add("integration.analytics", "analytics integration")

        if self._has_any(low, "publish", "deploy", "go live", "production url", "העלה לאוויר") or has_exact_word(low, "publish"):
            add("software.deploy.web", "requested production web deployment")
            add("publish.web", "requested public web publishing")

        # Only the confirmed, evidence-validated semantic decisions bound into
        # the approved Brief may amend ambiguous keyword interpretations.
        # This acts BEFORE DAG dependency closure and keeps the same registries.
        from .semantic_capabilities import overrides
        semantic = overrides(semantic_decisions, prompt=prompt)
        for key, outcome in semantic.items():
            if not self.registry.contains(key):
                continue
            if outcome == "not_required":
                requested.pop(key, None)
                if key == IMAGE_KEY:
                    image_asks.clear()
            elif outcome == "required":
                add(key, "approved semantic customer intent")
        for key in engine_made:                  # the product's own engine makes it, whatever the words or the model's reading say (universal_brain)
            requested.pop(key, None)
        # An agent requirement cannot survive removing its whole target.
        if semantic.get("target.agent") == "not_required":
            for key in ("ai.agent.tools", "ai.agent.eval", "ai.agent.memory"):
                if semantic.get(key) != "required":
                    requested.pop(key, None)

        # Every image says what it shows (the owner, 2026-11-26), from the trigger that made it (_image_subject). An
        # image nothing describes is never generated from a generic sentence: an optional one is not planned, a
        # required one becomes the contract's question (product_architect), and validate_plan refuses any image
        # requirement without a subject.
        image_subjects: dict[str, str] = {}
        image_notes = ()
        # The request WITH its lines: `prompt` is the detectors' one long line, on which a picture's clause runs on into
        # the next line ("... של אחת המנות שם העסק: ..." took the business name for the picture's description) while the
        # approved brief keeps each line apart, as generated_images.describe reads it at install.
        from .site_content.facts import request_text
        lined = request_text(full_prompt) if full_prompt else prompt
        left_out: tuple[str, ...] = ()               # pictures left out before anything is paid (generated_images.left_out_note)
        from .image_match import judgeable
        if IMAGE_KEY in requested:
            for kind, (image_purpose, image_required) in tuple(image_asks.items()):
                subject = self._image_subject(image_purpose, lined, semantic_decisions,
                                              default_hero=default_hero and kind == "hero" or kind == "gallery",
                                              full_prompt=full_prompt)
                if subject is not None:
                    image_subjects[kind] = subject
                    continue
                del image_asks[kind]
                defaulted = image_required and _brief_says(full_prompt or "", PICTURE_SUBJECT_DEFAULT)
                note = ((IMAGE_SUBJECT_DEFAULTED if defaulted else IMAGE_SUBJECT_UNRESOLVED) if image_required
                        else IMAGE_NOT_PLANNED)
                if note not in image_notes:
                    image_notes += (note,)
                logging.getLogger(__name__).warning("%s purpose=%s: nothing the customer said describes the picture",
                                                    note, image_purpose)
            if not image_asks:
                requested.pop(IMAGE_KEY)
        # A picture of EACH item the customer named (the owner, 2026-11-26: every item its own picture; capped since 2026-12-13 at MAX_IMAGES_PER_BUILD): one requirement per item,
        # its own words its subject (_image_requirements). Asked in the customer's words (_picture_per_item); the items
        # are the list the approved brief's "Initial content:" line labels (_brief_items). Asked with no list to read:
        # the contract asks for the list. Never when the approved decisions exclude images.
        item_subjects = ()
        item_details: dict[str, str] = {}
        text = full_prompt if full_prompt is not None else prompt
        if semantic.get(IMAGE_KEY) != "not_required" and _picture_per_item(text):
            # S3 (release review of 550320c): the customer's own photos are the items' pictures -- founder decision
            # #28 (media_pipeline), the check a4.pictures and media_pipeline.default_hero already make. Said in the
            # contract's notes, never a silent drop.
            # Review SF1 (49d61d3): only the photos the approved brief places among the items (products, gallery)
            # count, read from its server-written block; they stand for the first items as listed, the summary says
            # which, and a picture is generated for each item after them (item_pictures).
            split = item_pictures(text)
            item_subjects = split['generated']
            item_details = dict(menu_dishes(text))        # a dish's own description, for the prompt (never the alt)
            # an item nobody can judge a picture of (under three letters, name and description together) is left out HERE,
            # before anything is paid, and said: the vision check would fail it closed after the money was spent
            unjudgeable = tuple(i for i in item_subjects if not judgeable(i, item_details.get(i, "")))
            if unjudgeable:
                from .generated_images import LEFT_OUT_UNJUDGEABLE, left_out_note
                logging.getLogger(__name__).error("IMAGE_ITEM_LEFT_OUT_UNJUDGEABLE items=%s: under three letters", unjudgeable)
                left_out += tuple(left_out_note(picture="dish", subject=i, why=LEFT_OUT_UNJUDGEABLE) for i in unjudgeable)
                item_subjects = tuple(i for i in item_subjects if i not in unjudgeable)
            if split['own']:
                image_notes += (IMAGE_ITEMS_UPLOADED,)
                logging.getLogger(__name__).info("%s: %d own photo(s) among the items; generated for %d item(s)",
                                                 IMAGE_ITEMS_UPLOADED, split['own'], len(item_subjects))
            if item_subjects:
                requested.setdefault(IMAGE_KEY, (ITEM_PURPOSE, True))
            elif split['own'] or split['covered']:
                pass                                        # the customer's own photos stand for the items
            elif _brief_says(text, PICTURE_ITEMS_DEFAULT):
                image_notes += (IMAGE_ITEMS_DEFAULTED,)      # asked twice, no list: the stated default, not a question
                logging.getLogger(__name__).warning("%s: no item list after %d questions; items shown as text",
                                                    IMAGE_ITEMS_DEFAULTED, ASK_PICTURE_AT_MOST)
            else:
                image_notes += (IMAGE_ITEMS_UNREAD,)
                logging.getLogger(__name__).warning("%s: a picture of each item is asked and the brief lists none",
                                                    IMAGE_ITEMS_UNREAD)

        # Requiredness propagates backwards through definition dependencies so an
        # optional child never makes a dependency mandatory unless another required
        # request needs it.
        required_by_key = {key: required for key, (_, required) in requested.items()}
        changed = True
        while changed:
            changed = False
            for key, required in tuple(required_by_key.items()):
                for dependency in self.registry.get(key).dependency_keys:
                    previous = required_by_key.get(dependency, False)
                    next_value = previous or required
                    if dependency not in required_by_key or next_value != previous:
                        required_by_key[dependency] = next_value
                        changed = True

        ordered_keys = self.registry.dependency_closure(tuple(requested))
        id_by_key = {key: self._requirement_id(key) for key in ordered_keys}
        requirements = []
        dropped: list[str] = []
        for key in ordered_keys:
            definition = self.registry.get(key)
            purpose, explicit_required = requested.get(
                key, (f"dependency required by capability DAG for {key}", False)
            )
            if key == IMAGE_KEY:
                requirements.extend(self._image_requirements(
                    id_by_key[key], tuple((kind, asked, bool(asked_required or required_by_key.get(key, False)),
                                           image_subjects[kind])
                                          for kind, (asked, asked_required) in image_asks.items()
                                          if kind in image_subjects), prompt, items=item_subjects,
                                          details=item_details, lined=lined, left_out=dropped,
                                          picture_style=_brief_style_answer(full_prompt or "")))
                left_out += tuple(dropped)
                continue
            requirements.append(
                CapabilityRequirement(
                    id=id_by_key[key],
                    key=key,
                    purpose=purpose,
                    required=required_by_key.get(key, explicit_required),
                    quantity=self._picture_count(key, purpose, prompt)["count"],
                    constraints=self._image_constraints(key, purpose, prompt,
                                                        picture_style=_brief_style_answer(full_prompt or "")),
                    dependency_ids=tuple(id_by_key[dep] for dep in definition.dependency_keys),
                )
            )

        target_keys = tuple(key for key in ordered_keys if key.startswith("target."))
        result = CapabilityPlan(
            requirements=tuple(requirements),
            target_keys=target_keys,
            notes=("deterministic-minimum-requirements",) + (("approved-semantic-evidence",) if semantic else ())
            + image_notes + left_out,
        )
        self.registry.validate_plan(result)
        return result

    # 2026-12-20 (the owner's live game, "multiplayer gameplay" blocked a plan for a single-player football game): a
    # mention of multiplayer that the customer EXCLUDES is not a request. `intake.contract.strip_negated` reads only
    # "בלי/ללא/אין/without/no"; "לא משחק מרובה משתתפים", "not multiplayer", "single player" and "(not a multiplayer game)"
    # passed it and added an unpriced external capability.
    # Review rounds 1-2 of #849 (a window of characters, then a walk that stopped at the first negator, silenced real
    # requests: "not only single player but multiplayer", "why not multiplayer?"): the rule is now NARROW and closed. A
    # mention is an exclusion only in ONE shape: inside its own clause, a negator, then at most closed filler words
    # ("any kind of online or offline"), then the term; before the negator only the clause's own subject words
    # ("we do", "there will be", "the game is") may stand. Anything else -- another word between, a word before the
    # negator ("why", "make", "that"), two negators in a row, a question mark, a negator in another clause -- is a
    # request. A doubt is a request (the plan is blocked and shown), never a silent drop. "Team play" ("لعب جماعي")
    # is not a term: it is football's own word (round 2). ARABIC is not read at all (round 3): main never read it, and
    # an Arabic exclusion without a comma ("... ثنائية الأبعاد بدون متعدد اللاعبين") would be blocked by this closed rule;
    # until Arabic has its own negation reader, an Arabic request for multiplayer is not detected (as on main).
    _MULTI_TERMS = re.compile(
        r"(?<![a-z0-9])multi[\s\-]*players?(?![a-z0-9])|רב[\s\-]?משתתפים|מרובה\s+משתתפים|מרובי\s+(?:משתתפים|שחקנים)",
        re.I)
    _MULTI_CLAUSE_END = re.compile(r"[.,;:!?()\n\u060c\u061b]|\s[-\u2013\u2014]+\s")
    _MULTI_SENTENCE_END = re.compile(r"[.!?;\n]")
    _MULTI_NEGATORS = frozenset((
        "no", "not", "non", "never", "without", "isn't", "aren't", "don't", "doesn't", "won't", "can't", "cannot",
        "בלי", "ללא", "אין", "לא", "אל", "בלעדי"))
    _MULTI_FILLER = frozenset((
        "any", "kind", "kinds", "of", "type", "types", "sort", "sorts", "online", "offline", "local", "network", "or", "and", "a", "an",
        "the", "game", "games", "mode", "modes", "play", "want", "wanted", "need", "include", "have", "support", "add", "make",
        "build", "be", "to", "gameplay", "do",
        "משחק", "מצב", "שום", "כל", "סוג", "של", "אונליין", "או", "צריך", "רוצה", "רוצים", "צריכים", "תוסיפו", "תכללו",
        "תבנו", "תעשו", "לבנות", "להוסיף", "מסוג", "ברשת"))
    _MULTI_SUBJECT = frozenset((
        "we", "i", "you", "do", "does", "will", "there", "be", "is", "are", "this", "it", "the", "game", "please", "and", "also",
        "אני", "אנחנו", "אנו", "המשחק", "זה", "הוא", "יהיה", "גם"))

    @classmethod
    def _asks_multiplayer(cls, low: str) -> bool:
        """True unless EVERY mention of multiplayer is excluded in the one closed shape of _MULTI_TERMS' comment."""
        low = low.replace("\u2019", "'").replace("\u2018", "'")            # a phone keyboard's apostrophe: "don\u2019t"
        for m in cls._MULTI_TERMS.finditer(low):
            starts = [e.end() for e in cls._MULTI_CLAUSE_END.finditer(low, 0, m.start())]
            clause = low[(starts[-1] if starts else 0):m.start()]
            after = cls._MULTI_CLAUSE_END.search(low, m.end())
            if after and after.group().strip() == "?":
                return True                                                  # a question is a doubt: a request
            words = [w for w in re.split(r"[\s\-\"\u201c\u201d]+", clause) if w]

            def bare(w):                                                     # Hebrew "ו" (and): "ולא", "ובלי"
                return w[1:] if w[0] == "\u05d5" and len(w) > 1 else w

            i = len(words)
            while i and words[i - 1] in cls._MULTI_FILLER:
                i -= 1                                                       # the closed filler words next to the term
            if not i or not (words[i - 1] in cls._MULTI_NEGATORS or bare(words[i - 1]) in cls._MULTI_NEGATORS):
                return True                                                  # no negator reached: a request
            before = words[:i - 1]
            # A DOUBLE negation is a doubt (round 6: "I don't want a non-multiplayer game", "an offline, non-multiplayer",
            # "לא משחק לא מרובה משתתפים"): any other negator earlier in the same SENTENCE (closed by . ! ? ; or a new line,
            # not by a comma) makes the mention a request, unless the term's own negator is joined to it by a Hebrew "ו" or
            # by and / or / nor ("לא אונליין ולא מרובה משתתפים").
            sent_start = max((e.end() for e in cls._MULTI_SENTENCE_END.finditer(low, 0, m.start())), default=0)
            sent = [w for w in re.split(r"[\s\-()\"\u201c\u201d]+", low[sent_start:m.start()]) if w]
            gi = len(sent) - len(words) + i - 1                               # index of the term's own negator in the sentence
            if gi < 0 or sent[len(sent) - len(words):] != words:
                return True                                                  # the clause is not the sentence's tail: a doubt
            joined = gi > 0 and sent[gi - 1].strip(",") in ("and", "or", "nor") or (
                sent[gi][0] == "\u05d5" and sent[gi] not in cls._MULTI_NEGATORS)
            # a token that is only commas ("game , not") is no word: skipped, not read (round 7: bare("") raised IndexError)
            if not joined and any(w.strip(",") in cls._MULTI_NEGATORS or bare(w.strip(",")) in cls._MULTI_NEGATORS
                                  for w in sent[:gi] if w.strip(",")):
                return True
            if any(not (w in cls._MULTI_SUBJECT or w in cls._MULTI_FILLER or w in cls._MULTI_NEGATORS
                        or bare(w) in cls._MULTI_NEGATORS or bare(w) in cls._MULTI_FILLER) for w in before):
                return True                                                  # "why not", "make ... that is not": a request
        return False

    @staticmethod
    def _has_any(text: str, *terms: str) -> bool:
        # Token-aware: "api" must not match "rapid", "db" must not match "feedback".
        return has_term(text, *terms)

    @staticmethod
    def _picture_count(key: str, purpose: str, prompt: str, *, gallery_asked: bool = False) -> dict:
        """How many pictures the image requirement generates: A4 decides (a4.pictures; the owner, 2026-11-17). An
        icon is always one, and so is every capability that is not an image. A gallery has the number the customer
        stated; with a gallery asked apart, the hero is the one main picture (2026-11-30: each kind its own count)."""
        if key != "media.image.generate":
            return {"asked": 1, "uploaded": 0, "count": 1}
        from .a4 import pictures
        from .generated_images import _kind
        kind = _kind(purpose)
        if kind == "icon" or (kind == "hero" and gallery_asked):
            return {"asked": 1, "uploaded": 0, "count": 1}
        return pictures(prompt)

    @staticmethod
    def _image_subject(purpose: str, prompt: str, semantic_decisions, *, default_hero: bool,
                       full_prompt: str | None) -> str | None:
        """What the picture shows, from the trigger that made the requirement, the first found in this order (the
        owner, 2026-11-26): the customer's own clause that names the picture (generated_images.describe); else the
        customer's own words quoted by the approved semantic decision that requires it; else the customer's recorded
        answer to the picture question (release review S1); else, for the default hero of a content site (DECISIONS
        5), the approved brief's business line. None when none of them exists.

        A source that is only a LABEL ("תמונה ראשית": generated_images.is_label) says what kind of picture it is and nothing
        it shows, so it is skipped for the next source (production 2026-12-13, bld_85c75f5d: it was the hero's subject, and
        the picture was fabric). When the customer asked for the picture and every source is silent or a label, the
        subject is the explicit default `business_subject` -- the business and its menu -- never the label."""
        from .generated_images import asked_without_subject, describe, is_label, label_clause
        text = full_prompt if full_prompt is not None else prompt
        clause = describe(prompt, purpose)
        if clause:
            return clause     # the customer's own words win (third review of 7538fca1: no rule overwrites a clause they wrote)
        quoted = _semantic_image_words(semantic_decisions)
        if quoted and not is_label(quoted):
            return quoted
        answered = _brief_subject_answer(text)
        if answered and not is_label(answered):    # the customer's answer to the picture question (recorded by the supervisor)
            return answered
        if _brief_style_answer(text):
            # the answer said how the picture looks and not what it shows (production 2026-12-17): the subject is the
            # game's own name and play, else the business, never the style sentence; with neither, the sources below
            own = game_subject(text) or business_subject(text)
            if own:
                return own
        if asked_without_subject(prompt, purpose):
            # asked, never said what it shows: the named business and its menu, else the slot keeps its label as on main
            return business_subject(text) or label_clause(prompt, purpose)
        if default_hero:
            business = _brief_business_line(text)
            if business and not is_label(business):
                return business
        return None

    @staticmethod
    def _image_constraints(key: str, purpose: str, prompt: str, subject: str | None = None,
                           detail: str | None = None, picture_style: str | None = None) -> dict:
        """#324 (Michael 2026-11-13): a generated image is made FROM THE BRIEF -- the same clause of the approved
        request that becomes its alt (generated_images.describe), and an aspect ratio for its purpose. Before, only
        the purpose reached the provider and FLUX drew a generic "hero/brand visual" whatever the request said."""
        if key != "media.image.generate":
            return {}
        from .generated_images import aspect_ratio, describe, stated_style
        constraints = {"aspect_ratio": aspect_ratio(purpose)}
        # `subject`: what plan() settled (_image_subject); a direct call without one reads the customer's clause
        subject = subject or describe(prompt, purpose)
        if subject:
            constraints["subject"] = subject
        if detail and detail.strip() and detail.strip() != subject:
            # a dish's own description (the menu line): what the prompt draws it from. The subject stays the name, which
            # is the image's alt, what the page's rules locate it by (a4.rules) and what the review is asked about.
            words = " ".join(detail.split())
            constraints["detail"] = words if len(words) <= MAX_DETAIL_CHARS else words[:MAX_DETAIL_CHARS].rsplit(" ", 1)[0]
        # the plan's style direction (the brief's "Design:" line): the image matches the page it is made for
        design = re.search(r"Design: style ([^;\n]+)", prompt or "")
        if design:
            constraints["style"] = design.group(1).strip()
        colours = re.search(r"requested colour description '([^'\n]+)'", prompt or "")
        if colours:
            constraints["colours"] = colours.group(1).strip()
        # without the plan's line, the customer's own style and colour words (production 2026-11-13)
        said_style, said_colours = stated_style(prompt)
        if said_style and "style" not in constraints:
            constraints["style"] = said_style
        if said_colours and "colours" not in constraints:
            constraints["colours"] = said_colours
        from .generated_images import _kind
        if picture_style and _kind(purpose) in ("hero", "icon"):
            constraints["style"] = picture_style      # the customer's answer about how the main picture looks (not its subject)
        return constraints

    def _image_requirements(self, rid: str, asks: tuple[tuple[str, str, bool, str], ...], prompt: str, *,
                            items: tuple[str, ...], details: dict | None = None,
                            lined: str | None = None, left_out: list | None = None,
                            picture_style: str | None = None) -> list[CapabilityRequirement]:
        """One requirement per generated picture (the owner, 2026-11-26: every picture its own; the cap of 2026-12-13, MAX_IMAGES_PER_BUILD, covers every kind), per KIND of
        picture (2026-11-30): `asks` is (kind, purpose, required, subject) for the hero, the icon and the gallery, each
        with its own A4 count and its own subject. The hero keeps the plain capability id (the page's main picture);
        an icon is `<id>-icon` beside a hero (the plain id when it is the only one), the gallery's pictures are
        `<id>-gallery-<n>`; then one per item the approved brief names when the customer asked for a picture of each,
        that item's own words its subject. Every picture is generated, checked and placed on its own, so no
        provider's batch size (num_outputs) bounds how many a build has; MAX_IMAGES_PER_BUILD and the build's cost ceiling
        do. Each loop is bounded by its own list: the asks (three kinds), A4's count, the items."""
        out = []
        kinds = {kind for kind, *_ in asks}
        from .generated_images import gallery_subjects
        from .image_match import judgeable
        for kind, purpose, required, subject in asks:
            count = self._picture_count(IMAGE_KEY, purpose, prompt, gallery_asked="gallery" in kinds)["count"]
            # the gallery the request lists in brackets ("(חלל המסעדה, קפה, מאפים)") shows those, in turn -- not N takes of
            # the first (production 2026-12-13, bld_85c75f5d)
            listed = gallery_subjects(lined or prompt) if kind == "gallery" else ()
            for n in range(1, count + 1):
                slot = listed[(n - 1) % len(listed)] if listed else subject
                if not judgeable(slot):
                    # a gallery slot nobody can judge ("תה") is left out before it is paid for, and said
                    from .generated_images import LEFT_OUT_UNJUDGEABLE, left_out_note
                    logging.getLogger(__name__).error("IMAGE_LEFT_OUT_UNJUDGEABLE kind=%s subject=%r: under three letters", kind, slot)
                    if left_out is not None:
                        left_out.append(left_out_note(picture=kind, subject=slot, why=LEFT_OUT_UNJUDGEABLE))
                    continue
                if kind == "gallery":
                    pid = f"{rid}-gallery-{n}"
                elif kind == "icon" and "hero" in kinds:
                    pid = f"{rid}-icon"
                else:
                    pid = rid if n == 1 else f"{rid}-{n}"
                out.append(CapabilityRequirement(
                    id=pid, key=IMAGE_KEY, purpose=purpose, required=required, quantity=1,
                    constraints=self._image_constraints(IMAGE_KEY, purpose, prompt, subject=slot,
                                                        picture_style=picture_style)))
        room = max(MAX_IMAGES_PER_BUILD - len(out), 0)
        if len(items) > room:
            # the owner's hard cap (MAX_IMAGES_PER_BUILD pictures in one build): the dishes past it are left out, said by name
            from .generated_images import LEFT_OUT_OVER_CAP, left_out_note
            logging.getLogger(__name__).error("IMAGE_ITEMS_OVER_CAP planned=%d cap=%d left_out=%d", len(out) + len(items),
                                              MAX_IMAGES_PER_BUILD, len(items) - room)
            if left_out is not None:
                left_out.extend(left_out_note(picture="dish", subject=i, why=LEFT_OUT_OVER_CAP) for i in items[room:])
            items = items[:room]
        if len(out) > MAX_IMAGES_PER_BUILD:
            # the cap covers every kind (third review of 7538fca1, SF-B): the hero and the icon stay, the gallery slots past it
            # are left out, said by name, after the dishes (above) went first
            from .generated_images import LEFT_OUT_OVER_CAP, left_out_note
            keep, over = [], []
            for req in out:
                (over if "-gallery-" in req.id and len(keep) >= MAX_IMAGES_PER_BUILD else keep).append(req)
            logging.getLogger(__name__).error("IMAGE_GALLERY_OVER_CAP planned=%d cap=%d left_out=%d", len(out), MAX_IMAGES_PER_BUILD, len(over))
            if left_out is not None:
                left_out.extend(left_out_note(picture="gallery", subject=str(r.constraints.get("subject") or r.id), why=LEFT_OUT_OVER_CAP)
                                for r in over)
            out = keep
        for n, item in enumerate(items, start=1):
            out.append(CapabilityRequirement(
                id=f"{rid}-item-{n}", key=IMAGE_KEY, purpose=ITEM_PURPOSE, required=True, quantity=1,
                constraints=self._image_constraints(IMAGE_KEY, ITEM_PURPOSE, prompt, subject=item,
                                                    detail=(details or {}).get(item))))
        return out

    @staticmethod
    def _requirement_id(key: str) -> str:
        return "cap-" + key.replace(".", "-")
