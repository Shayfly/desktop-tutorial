"""Sentences for tests/test_design_language.py: what a customer wrote, and what a director who understood it writes back.
The first groups are the review of 2026-12-25 (30 of its 74 phrasings were read wrongly by a word list)."""
SHARP, ROUND, NO_SHADOW, CALM = ['square'], ['round', 'soft'], ['outlined', 'flat'], ['still', 'gentle']
NOT_SHARP = ['soft', 'round']

# (the customer's sentence, axis, the choices it leaves, the words it rests on)
WISHES = (
    ('sharp corners instead of rounded corners', 'corners', SHARP, 'sharp corners instead of rounded corners'),
    ('I hate rounded corners', 'corners', SHARP, 'hate rounded corners'),
    ('מעדיף פינות חדות על פני פינות עגולות', 'corners', SHARP, 'מעדיף פינות חדות'),
    ('אני שונא פינות חדות', 'corners', NOT_SHARP, 'שונא פינות חדות'),
    ('פינות חדות זה לא בשבילנו', 'corners', NOT_SHARP, 'פינות חדות זה לא בשבילנו'),
    ('sharp corners? no thanks', 'corners', NOT_SHARP, 'sharp corners? no thanks'),
    ('no flashy animations', 'motion', CALM, 'no flashy animations'),
    ('בלי אנימציות מוגזמות', 'motion', CALM, 'בלי אנימציות מוגזמות'),
    ('no shadow', 'surface', NO_SHADOW, 'no shadow'),
    ('avoid shadows', 'surface', NO_SHADOW, 'avoid shadows'),
    ('zero shadows', 'surface', NO_SHADOW, 'zero shadows'),
    ('אל תשימו צללים', 'surface', NO_SHADOW, 'אל תשימו צללים'),
    ('תורידו את הצללים', 'surface', NO_SHADOW, 'תורידו את הצללים'),
    ('בלי שום צל', 'surface', NO_SHADOW, 'בלי שום צל'),
    ('עיצוב שטוח', 'surface', ['flat'], 'עיצוב שטוח'),
    ('rounded buttons', 'corners', ROUND, 'rounded buttons'),
    ('פינות רכות', 'corners', ROUND, 'פינות רכות'),
    # the author's own
    ('sharp corners only, no shadows', 'corners', SHARP, 'sharp corners only'),
    ('אתר עם פינות חדות ובלי צללים', 'surface', NO_SHADOW, 'בלי צללים'),
    ('without shadows and sharp corners', 'surface', NO_SHADOW, 'without shadows'),
    ('הפינות לא עגולות', 'corners', SHARP, 'הפינות לא עגולות'),
    ('The corners should not be rounded', 'corners', SHARP, 'corners should not be rounded'),
    ('rounded corners please.\nactually sharp corners', 'corners', SHARP, 'actually sharp corners'),
    ('A website with rounded corners.', 'corners', ROUND, 'rounded corners'),
    ('כרטיסים עם צל עדין', 'surface', ['raised'], 'צל עדין'),
    ('דף לא צפוף, הרבה אוויר', 'density', ['airy'], 'הרבה אוויר'),
    ('כותרות ענקיות', 'type', ['dramatic'], 'כותרות ענקיות'),
    ('We don’t like “square” corners', 'corners', NOT_SHARP, 'don\'t like "square" corners'),
)

# what the net under a silent director reads, and nothing else of the above
NET = {'אתר עם פינות חדות ובלי צללים': {'corners': SHARP, 'surface': NO_SHADOW},
       'A website with rounded corners.': {'corners': ROUND}}

# the code reads the first sentence and does not understand the second: a director who quotes the words that take it back wins; under a
# silent one the wish taken back stands (a known limit)
TAKEN_BACK = 'sharp corners on the site. just kidding, rounded'
TAKEN_BACK_TOO = (('sharp corners on the site. Actually, make it rounded', 'actually, make it rounded'),
                  ('A website with sharp corners.\nOn second thought, rounded edges please', 'on second thought, rounded edges'),
                  ('A website with sharp corners. No, rounded', 'no, rounded'), ('אתר עם פינות חדות. לא, עגול', 'לא, עגול'),
                  ('A website with sharp corners. Actually sharp. Actually, rounded', 'actually, rounded'),
                  ('אתר עם פינות חדות. בעצם עדיף מעוגל', 'בעצם עדיף מעוגל'))

# a clear, final wish for sharp corners and a WRONG director who quotes other words of the same text for round ones: the wish stands
CLEAR = 'A website with sharp corners.'
WRONG_DIRECTOR = (
    (CLEAR, 'a website'), (CLEAR, 'with sharp corners'), (f'We want rounded edges everywhere. No, wait. {CLEAR}', 'rounded edges'),
    (f'I do not want soft edges. {CLEAR}', 'soft edges'), (f'Our competitor has a soft rounded look. {CLEAR}', 'soft rounded look'),
    (f'Our site today is all curves and we are tired of it. {CLEAR}', 'all curves'), (f'Actually, rounded edges are for others. {CLEAR}', 'actually, rounded edges'),
    # after the wish: a competitor, a product, words about something else, a changed mind about something else
    (f'{CLEAR} Our competitor has a soft rounded look.', 'soft rounded look'), (f'{CLEAR} We sell round tables.', 'round tables'),
    (f'{CLEAR} Actually we open at nine.', 'actually we open'), (f'{CLEAR} Actually we open at nine. We sell round tables.', 'round tables'),
    (f'{CLEAR} Actually our competitor has a soft rounded look.', 'soft rounded look'), (f'{CLEAR} We actually sell round tables.', 'round tables'),
    (f'{CLEAR} Actually rounded edges are for others.', 'actually rounded edges'),
    (f'{CLEAR} Actually no rounded edges at all.', 'rounded edges'), (f'Actually rounded edges. {CLEAR}', 'actually rounded edges'),
    # the last word wins, and a take-back stands right after the wish
    (f'{CLEAR} Actually, rounded. No, wait. {CLEAR}', 'actually, rounded'), (f'{CLEAR} Actually rounded. Actually sharp.', 'actually rounded'),
    (f'{CLEAR} We sell square cakes. Actually round', 'actually round'), ('אתר עם פינות חדות. השולחנות שלנו מרובעים. בעצם עגולות', 'בעצם עגולות'),
    (f'{CLEAR} Actually rounded. We open at nine. Actually sharp.', 'actually rounded'),
    (f'{CLEAR} No rounded edges.', 'no rounded edges'), ('אתר עם פינות חדות. לא עגול', 'לא עגול'),
    (f'{CLEAR} On second thought, sharp.', 'on second thought, sharp'),
    # changed back in words the code does not read: it names the other look, or is nothing but a "never mind" right after
    (f'{CLEAR} Actually rounded. No wait, sharp', 'actually rounded'), (f'{CLEAR} Actually rounded. No, keep it sharp', 'actually rounded'),
    (f'{CLEAR} Actually rounded. Forget it, sharp is better', 'actually rounded'), (f'{CLEAR} Actually rounded. Scratch that', 'actually rounded'),
    (f'{CLEAR} Actually rounded. We open at nine. Let us stay with the square ones', 'actually rounded'), (f'{CLEAR} Actually rounded. Never mind.', 'actually rounded'),
    (f'{CLEAR} Actually rounded. {CLEAR}', 'actually rounded'),
    # a look they ask for, though a "not" or a "too" is near it
    *((f'{CLEAR} Actually rounded. {said}', 'actually rounded') for said in ('Not rounded, sharp', 'Why not sharp', 'It is not sharp enough', 'Rounded is too soft, sharp please')),
    *((f'אתר עם פינות חדות. בעצם עגול. {said}', 'בעצם עגול') for said in ('למה לא חד', 'אז למה לא חד?', 'לא, חד', 'לא עגול, חד', 'זה לא חד מספיק', 'עגול זה רך מדי, תשאירו חד')),
    ('אתר עם פינות חדות. בעצם עגול. לא משנה, תשאירו חד', 'בעצם עגול'), ('אתר עם פינות חדות. לא, עגול. סתם', 'לא, עגול'),
)
# ... and what does not change it back: other words, the same look, a "never mind" about something else
STILL_BACK = (*((f'{CLEAR} Actually rounded. {said}', 'actually rounded') for said in (
                  'Not sharp', 'No more sharp', "I don't want sharp", 'Without sharp edges', 'Too sharp for us', 'Sharp feels too cold for a bakery', 'Rounded, not sharp')),
              *((f'אתר עם פינות חדות. בעצם עגול. {said}', 'בעצם עגול') for said in ('לא חד', 'לא רוצה חד', 'בלי חד', 'חד זה קר מדי', 'חד נראה קר מדי')),
              (f'{CLEAR} Actually rounded. We open at nine.', 'actually rounded'), (f'{CLEAR} Actually rounded. We sell round tables.', 'actually rounded'),
              (f'{CLEAR} Actually rounded. We open at nine. Forget it', 'actually rounded'), ('אתר עם פינות חדות. בעצם עגול. המאפייה נפתחה מחדש, בחדר חדש', 'בעצם עגול'))

BUSINESS = (
    'אריחים. פינות ישרות, ללא צללים. משלוח חינם', 'Glass shelves. Rounded corners and no shadows',
    'we make tables with rounded corners', 'שולחנות עם פינות מעוגלות', 'פינות אוכל עגולות', 'corner protectors for sharp corners',
    'haircut with straight edges', 'lamps that leave no shadows', 'מנורות ללא צללים', 'the play has no shadows',
    'soft shadows eye makeup', 'נעליים עם הרבה אוויר', 'ריקוד בלי אנימציות',
    # the author's own
    'No shadows.', 'ללא צללים', 'Rounded corners.', 'פינות חדות', 'פינות עגולות, ללא ברגים', 'Bright light, no shadows, long life',
    'a shadow boxing club', 'גינה עם צל נעים ואולם מרווח', 'פינות ישיבה נעימות', 'a sharp-looking barber', 'פינת קפה עם צללים',
    'We photograph products with no shadows', 'צילום מוצרים בלי צללים', 'Phone cases with rounded corners and no shadows',
    'Business cards, rounded corners, 350 gsm', 'כרטיסי ביקור עם פינות עגולות', 'We round the corners of glass tables',
    'ליטוש פינות חדות בזכוכית', 'Our studio makes animations for children', 'סטודיו לאנימציה', 'סרטים בלי אנימציות',
    'A film with no animations and no shadows', 'Square corners for picture frames', 'מסגרות עם פינות ישרות',
    'The corners of the room stay sharp', 'חדרים עם פינות חדות ובלי צללים', 'Sunglasses for people without shadows under the eyes',
    'קונסילר ללא צללים', 'A site for tables with rounded corners', 'אתר לשולחנות עם פינות עגולות', 'אתר למנורות בלי צללים',
    'a website for a lamp with no shadows', 'Is the website with rounded corners?', 'Compact kitchens', 'מטבחים צפופים וקטנים',
    'Large titles from our book shop', 'ספרים עם כותרות גדולות', 'Flat roofs', 'גגות שטוחים', 'Children safety: no sharp corners',
    'ריהוט בטיחותי, בלי פינות חדות', 'Quiet dance classes', 'התעמלות עדינה בלי קפיצות',
)
