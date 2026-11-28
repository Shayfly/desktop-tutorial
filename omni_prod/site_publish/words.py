"""The customer's sentences (spec section 2.2), Hebrew and English. A failure always carries a sentence that says what is
true and what to do; a code is never shown. Hebrew is plural or neutral, never gendered. The banned words of the spec
(deploy, server, domain, DNS, hosting, version, build, URL, link) appear in none of them (tests/test_site_publish.py)."""
from __future__ import annotations

LANGS = ('he', 'en')

WORDS = {
    # success and state
    'published': ('האתר באוויר. זו הכתובת שלו:', 'Your site is live. This is its address:'),
    'unpublished': ('האתר ירד מהאוויר. הכתובת שמורה לכם.', 'The site is down. The address is kept for you.'),
    'not_live': ('האתר עוד לא באוויר.', 'The site is not live yet.'),
    # failures of the publish itself
    'failed_nothing_live': ('הפרסום לא הצליח ושום דבר לא עלה לאוויר. אפשר לנסות שוב.',
                            'Publishing did not work and nothing went live. You can try again.'),
    'failed_site_kept': ('הפרסום לא הצליח. האתר שהיה באוויר נשאר בדיוק כמו שהיה. אפשר לנסות שוב.',
                         'Publishing did not work. The site that was live is exactly as it was. You can try again.'),
    'busy': ('פרסום קודם של האתר עוד נמשך. אפשר לנסות שוב בעוד רגע.',
             'An earlier publish of this site is still running. You can try again in a moment.'),
    # not ready
    'not_ready': ('אי אפשר לפרסם עדיין. צריך לתקן:', 'It cannot be published yet. This needs fixing:'),
    'not_approved': ('אי אפשר לפרסם עדיין. האתר צריך לעבור את הבדיקות לפני הפרסום. אפשר להמשיך לעבוד ולראות אותו כאן.',
                     'It cannot be published yet. The site has to pass its checks first. You can keep working and see it here.'),
    'not_a_content_site': ('אתר ששומר פרטים של מבקרים עוד אי אפשר לפרסם. אפשר להמשיך לעבוד עליו ולראות אותו כאן.',
                           "A site that keeps visitors' details cannot be published yet. You can keep working on it and see it here."),
    'secrets': ('בעמוד יש סיסמה או מפתח סודי. מסירים אותו ומפרסמים שוב.',
                'The page contains a password or a secret key. Remove it and publish again.'),
    'not_configured': ('פרסום האתר עוד לא פעיל. אפשר להמשיך לעבוד ולראות את האתר כאן.',
                       'Publishing is not switched on yet. You can keep working and see the site here.'),
    'suspended': ('האתר הושעה ואי אפשר לפרסם אותו כרגע. אפשר לפנות אלינו.',
                  'The site was suspended and cannot be published right now. Please contact us.'),
    # the address
    'name_required': ('צריך לבחור כתובת לאתר. בכתובת אפשר להשתמש באותיות באנגלית, בספרות ובמקף.',
                      'Please choose an address for the site. An address can use English letters, digits and a hyphen.'),
    'name_taken': ('הכתובת הזאת תפוסה. הכתובת הפנויה הקרובה:', 'That address is taken. The closest free one:'),
    'name_not_allowed': ('בכתובת אפשר להשתמש באותיות באנגלית, בספרות ובמקף.',
                         'An address can use English letters, digits and a hyphen.'),
    'name_reserved': ('הכתובת הזאת שמורה ואי אפשר להשתמש בה. אפשר לבחור כתובת אחרת.',
                      'That address is reserved and cannot be used. Please choose another one.'),
    'name_locked': ('הכתובת של האתר כבר נקבעה ואי אפשר להחליף אותה.',
                    'The address of the site is already set and cannot be changed.'),
    # what a visitor reads
    'visitor_down': ('האתר הזה לא זמין כרגע.', 'This site is not available right now.'),
    'visitor_unknown': ('אין אתר בכתובת הזאת.', 'There is no site at this address.'),
    'visitor_broken': ('האתר הזה לא זמין כרגע. נסו שוב בעוד רגע.',
                       'This site is not available right now. Please try again in a moment.'),
}


def say(code: str, lang: str = 'he') -> str:
    if lang not in LANGS:
        raise ValueError(f'unknown language {lang!r}')
    return WORDS[code][LANGS.index(lang)]


def both(code: str) -> dict:
    """{'message': Hebrew, 'message_en': English} for a response body."""
    return {'message': say(code, 'he'), 'message_en': say(code, 'en')}
