"""What a change to a full page may take away or rewrite: a model reads the request, code verifies, unsure -> one question.

The change's own classification call (autonomous_agents.ChangeClassifierAgent, the call every change already makes) is told
what the site holds and also answers `allows`: [{what, which, action, quote}]. An entry is accepted only when `which` is one of
the stored ids or exact stored texts it was shown and `quote` is in the customer's message, word for word. Everything else that
disappears or changes is a finding of the gate, as before. No answer, a malformed one or an entry that fails a check allows
nothing: code never reads the customer's words for their meaning.
"""
from __future__ import annotations

import logging
import re

_LOG = logging.getLogger(__name__)

ACTIONS = {'fact': ('remove', 'replace'), 'section': ('remove', 'replace'), 'picture': ('remove', 'replace'),
           'look': ('restyle', 'replace', 'remove'), 'whatsapp': ('remove', 'replace'), 'text': ('remove', 'replace')}
NO_WHATSAPP = 'none'              # `which` for a site that has no WhatsApp number yet: the change gives one
QUOTE_MIN = 3
ENTRIES_MAX = 200

SYSTEM = (
    ' The user message also holds `site`: what the page holds today. Add `allows`: a list of what this request asks to take '
    'away or rewrite, each {"what": "fact"|"section"|"picture"|"look"|"whatsapp"|"text", "which": the id or the exact text from '
    '`site`, "action": "remove"|"replace"|"restyle", "quote": the words of `followup` that ask for it, copied character for '
    'character}. One entry per thing: a request that asks for several things gives several entries; a new colour or font names '
    'every token of `site.look` it changes; every entry of `site.texts` the request rewrites, shortens or removes is its own '
    '{"what":"text"} entry with the exact entry as `which` (a text that only gets something added after it needs none); '
    'a new WhatsApp number is {"what":"whatsapp","which": the number in `site.whatsapp` '
    'or "none"}, with the new number inside the quote. Allow nothing the customer did not ask for: adding something, a '
    'question, or "do not remove" allows nothing. When the request is too vague to know what may be taken away (for example '
    '"make it cleaner"), never list a removal: answer category "ambiguous" with one short question as the reason, in the '
    'customer\'s language, or keep `allows` empty and treat it as an addition.')


def _flat(text) -> str:
    return ' '.join(str(text or '').split())


class Scope:
    """One change: what the model is shown, and what code accepted of its answer. Until read() it allows nothing."""

    def __init__(self, followup: str, inventory: dict, on_read=None):
        self.followup, self.inventory, self._on_read = followup or '', inventory, on_read
        self.allows: list[dict] = []
        self.refused: list[str] = []
        self.answered = False

    def _known(self, what: str, which: str) -> bool:
        site = self.inventory
        if what == 'text':
            return which in site.get('texts', ())
        if what == 'fact':
            return which in site.get('facts', ())
        if what in ('section', 'picture'):
            return any(row['id'] == which for row in site.get(what + 's', ()))
        if what == 'look':
            return which in site.get('look', {})
        return which == (site.get('whatsapp') or NO_WHATSAPP)

    def read(self, raw) -> None:
        """The model's `allows`, verified entry by entry."""
        self.allows, self.refused, self.answered = [], [], isinstance(raw, list)
        said = _flat(self.followup)
        for entry in (raw if isinstance(raw, list) else [])[:ENTRIES_MAX]:
            if not isinstance(entry, dict):
                self.refused.append('not an object')
                continue
            what, which, action = (str(entry.get(k) or '') for k in ('what', 'which', 'action'))
            quote = _flat(entry.get('quote'))
            if action not in ACTIONS.get(what, ()):
                why = 'an unknown what or action'
            elif not self._known(what, which):
                why = 'the site holds no such thing'
            elif len(quote) < QUOTE_MIN or quote not in said:
                why = 'the quote is not in the message'
            else:
                why = ''
            number = None
            if not why and what == 'whatsapp' and action == 'replace':
                number = _number_in(quote)
                why = '' if number else 'the quote holds no one phone number'
            if why:
                self.refused.append(f'{what} {which!r}: {why}'[:200])
                continue
            self.allows.append({'what': what, 'which': which, 'action': action, 'quote': quote,
                                **({'number': number} if number else {})})
        if self.refused:
            _LOG.warning('SITE_CHANGE_ALLOWS_REFUSED %s', self.refused[:5])
        if self._on_read is not None:
            self._on_read(self)

    def may(self, what: str, which: str, *actions: str) -> bool:
        return any(a['what'] == what and a['which'] == which and (not actions or a['action'] in actions) for a in self.allows)

    def whatsapp(self, old: str | None) -> str | None:
        """The page's WhatsApp after the change: the stored one unless an accepted entry removes or replaces it."""
        for a in self.allows:
            if a['what'] == 'whatsapp':
                return a.get('number')
        return old

    def evidence(self) -> dict:
        return {'answered': self.answered, 'allows': self.allows, 'refused': self.refused}


def _number_in(quote: str) -> str | None:
    """The one phone number inside the words the model quoted, as a WhatsApp link holds it; None for none or two. The number
    is read as a person writes it (brackets, dots, slashes, any dash, +972 (0)) by the platform's one phone reader."""
    from .. import fact_canon, section_library as L
    text = re.sub(r'(?<=\d)\s*/\s*(?=\d)', '-', quote)
    found = set()
    for m in fact_canon._PHONE.finditer(text):
        read = fact_canon.parse_phone(m.group(0))
        found.add(L.wa(read.e164) if read.ok else (L.wa(m.group(0)) if m.group(0).startswith('+') else None))
    found.discard(None)
    return next(iter(found)) if len(found) == 1 else None
