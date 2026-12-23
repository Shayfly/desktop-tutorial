"""The look of a game's pictures by the customer's own words (owner 2026-12-22): arcade of the 90s, realistic 3D, or none (the pictures of today, byte for byte).
Only the HTTP transport to Google is a fake: the real connector, game_studio_art, the free builder, the worker's wiring and the real conversation run."""
import hashlib
import json
import re
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from omni_prod import discovery as d
from omni_prod import game_hero_preview as HP
from omni_prod import game_look as GL
from omni_prod import game_studio_art as GA
from omni_prod.game_free import builder as B
from omni_prod.memory_adapters import MemoryArtifactStore
from omni_prod.pricing import OWNER_ACCOUNT_ID
from tests import test_game_free_art as FA
from tests import test_game_free_sprites as SP
from tests.test_game_free_sheets import SheetTransport

ARCADE = (
    'מראה של מכונות ארקייד',
    'professional art like 90s arcade cabinets',
    'תצייר כמו באולמות הארקייד',
    'don’t draw realistic blood, 90s arcade look',
    'ציור ארקייד של שנות ה-90 עם מכות ריאליסטיות',
    'סגנון ארקייד שנות ה-90, אבל לא משחק ארקייד פשוט',
    '90s arcade art. Not an arcade cabinet',
    '90s arcade art with realistic punches',
    'גרפיקת ארקייד',
    'ציורי ארקייד',
    'רטרו ארקייד',
    'retro arcade fighter',
    'ארקייד 1994',
    'ציור ארקייד שנות ה-90, פחות ריאליסטי',
    'ציור ארקייד שנות ה-90 בלי דם',
    'I want it to look like a 90s arcade, not realistic',
    'without realistic violence, 90s arcade style',
    'ארקייד קלאסי, ציור יד מקצועי שנות התשעים',
    '90s arcade fighter',
    'I want 90s-style arcade art, not 3D',
    'I want a game. It should not look realistic. Use 1990s arcade graphics.',
    'رسم أركيد احترافي من التسعينات',
    'משחק קרב ברחוב בסגנון ארקייד של שנות ה-90',
    'אני רוצה ציור ארקייד מקצועי בשנות ה-90',
    'משחק מכות עם גרפיקה של ארקייד',
    'משחק ארקייד משנות התשעים',
    'A 1990s arcade style fighting game',
    "a '90s arcade fighting game",
    'hand-drawn arcade art, like the nineties',
    'in the style of a classic arcade game',
    'لعبة قتال بأسلوب أركيد التسعينات',
    'لعبة قتال برسوم أركيد',
    'ציור ארקייד ולא תלת ממד ריאליסטי',
    'arcade art instead of realistic 3D',
    'ארקייד של שנות ה90',
    'ציור מקצועי של משחקי ארקייד',
    'ارسمها بأسلوب ألعاب الأركيد في التسعينيات',
)
REALISTIC = (
    'משחק קרב רחוב ריאליסטי',
    'משחק מרוצי מכוניות ריאליסטי',
    'a realistic football game for my kid',
    'avoid cartoon and make it realistic',
    'רקעים ריאליסטיים',
    'דמויות גדולות וריאליסטיות',
    'רקע ריאליסטי של אצטדיון',
    'תוריד את המוזיקה ותעשה מראה ריאליסטי',
    'realistic characters please',
    'the background should be realistic',
    'אני מעדיף ריאליסטי',
    'ממש ריאליסטי בבקשה',
    'I would love a realistic street fight game',
    'משחק עם לוחמים ריאליסטיים ברחוב',
    'I want realistic people fighting in a street',
    'أريد لعبة كرة قدم واقعية',
    'הדמות שלי תהיה ריאליסטית',
    'A one-on-one street fighting game with realistic 3D fighters and a realistic night street',
    'תלת ממד ריאליסטי, בלי דם ריאליסטי',
    'realistic 3D look, but no realistic blood',
    'תלת ממד ריאליסטי. הפיזיקה לא תהיה ריאליסטית',
    'מראה ריאלסטי',
    'תלת ממד ריאלי',
    'hyperrealistic fighters',
    'lifelike 3D graphics',
    'משחק מכות ריאליסטי',
    'realistic driving game',
    'a realistic fighting game with fast punches',
    'שהדמויות ייראו באופן ריאליסטי',
    'the fighters are drawn realistically',
    'אני לא רוצה משחק רגיל אני רוצה מראה ריאליסטי',
    'מכות חזקות ומראה ריאליסטי',
    'היפר ריאליסטי',
    'תלת מימד ריאליסטי עם מכות חזקות',
    'רוצה גרפיקה ריאליסטית ולא מצוירת',
    'realistic 3D, not a cartoon',
    'משחק ריאליסטי לא לילדים',
    'אני רוצה משחק כדורסל ריאליסטי עם הבן שלי כגיבור',
    'realistic 3D graphics, but not too violent',
    'תלת ממד ריאליסטי, לא מפחיד מדי',
    'לא רוצה מצויר, רוצה ריאליסטי',
    'זה לא צריך להיות קל, אבל שיהיה ריאליסטי',
    'I do not need music but I want realistic graphics',
    'as realistic as possible',
    'realistic sound and realistic graphics',
    'לא אוהב ארקייד, תעשה ריאליסטי',
    'לא ארקייד אלא מראה ריאליסטי',
    'אני רוצה שהלוחמים ייראו אמיתיים, ריאליסטיים לגמרי',
    'משחק כדורגל: שוער ריאליסטי ואצטדיון ריאליסטי',
    'סימולטור טיסה ריאליסטי',
    'realistic goalkeeper and a realistic stadium',
    'משחק ארקייד עם דמויות ריאליסטיות',
    'أريد لعبة قتال برسوم واقعية ثلاثية الأبعاد',
    'משחק קרב תלת ממד ריאליסטי',
    'מי שרוצה מתחת מימד ריאליסטי',
    'משחק קרב בתלת־ממד ריאליסטי כמו Tekken',
    'משחק מכות עם גרפיקה תלת ממדית ריאליסטית',
    'משחק קרב במראה ריאליסטי',
    'שהדמויות ייראו ריאליסטיות',
    'A fighting game with a realistic 3D look',
    'a photo-realistic fighting game',
    'make the characters look realistic',
    'لعبة قتال ثلاثية الأبعاد واقعية',
    'لعبة قتال بمظهر واقعي',
    'לא ארקייד אלא תלת ממד ריאליסטי',
    'not a 90s arcade look but realistic 3D graphics',
    'סגנון ארקייד.\nבעצם לא ארקייד, אני רוצה מראה ריאליסטי',
    'לא רק מראה ריאליסטי, גם צבעוני',
    'אני רוצה ריאליסטי',
    'שיהיה ריאליסטי',
    'make it realistic',
    'أريد مظهرا واقعيا',
    'أريدها واقعية وليس كرتون',
)
NONE = (
    'השחקנים משחקים באופן ריאליסטי',
    'הגיבור מתקדם בצורה ריאליסטית',
    'אל תעשה לי את זה ריאליסטי',
    'תוריד את המראה הריאליסטי',
    'נמאס לי ממשחקים ריאליסטיים',
    'יצא לי ריאליסטי בצורה מוגזמת',
    'avoid realistic graphics',
    'drop the realistic look',
    'tone down the realistic look',
    'stop making it realistic',
    "I'm tired of realistic games",
    'the ball should look round and the bounce realistic',
    'do not make the hero realistic',
    'הגיבור מטפס באופן ריאליסטי',
    'the cars brake realistically',
    'משחק כדורגל פחות ריאליסטי',
    'a less realistic game',
    'יותר מדי ריאליסטי',
    'too realistic',
    'אני שונא גרפיקה ריאליסטית',
    'I hate realistic graphics',
    'ריאליסטי זה לא מה שאני רוצה',
    'גרפיקה ריאליסטית לא מתאימה לילדים',
    'לא רוצה בכלל שום דבר שהוא ריאליסטי',
    "I don't want anything in this game that is realistic",
    'لا أريد أي شيء في هذه اللعبة يكون واقعي',
    'realistic is not what I want',
    'realistic graphics are not for kids',
    'أكره الرسوم الواقعية',
    'الرسوم الواقعية لا تناسب الأطفال',
    'ריאליסטי מדי',
    'משחק עם מכות ריאליסטיות',
    'פגיעות ריאליסטיות',
    'נזק ריאליסטי',
    'ריבאונד ריאליסטי',
    'שהכדור יתנהג באופן ריאליסטי',
    'realistic punches',
    'realistic damage',
    'enemies react realistically',
    'סימולטור כלכלי ריאליסטי',
    'قيزياء اللعبة واقعية',
    'فيزياء اللعبة واقعية',
    'حركة الكرة واقعية',
    'הפיזיקה לא תהיה ריאליסטית',
    'משחק קרב עם צלילי ארקייד של שנות ה-90',
    'מכונת ארקייד ברקע משנות ה-90',
    'a 90s arcade machine in the background',
    'arcade sounds from the 90s',
    'כמו סטריט פייטר 2',
    'Mortal Kombat 11',
    'טקן 8',
    'Build a retro arcade game with pixel art',
    'משחק אגרוף עם בעיטות ריאליסטיות',
    'ארקייד שנות ה-90 זה לא מה שאני רוצה',
    'not too realistic',
    'הגיבור זז באופן ריאליסטי',
    'realistic. no, not realistic',
    'לא חייב להיות ריאליסטי',
    'זה לא צריך להיראות ריאליסטי',
    'realistic difficulty and cartoon graphics',
    'the physics should be very realistic',
    'لا أريد رسوما واقعية',
    'an arcade game, art by my son',
    'תקציב ריאליסטי ומשחק מצויר',
    'no realistic graphics, please make it cartoon',
    'משחק קרב לא ריאליסטי',
    'משחק קרב בלי מראה ארקייד',
    'בלי סגנון ארקייד של שנות ה-90',
    'a game that is not realistic',
    'no arcade style please',
    "I don't want a realistic look",
    'لعبة قتال بدون أسلوب أركيد',
    'لعبة غير واقعية',
    'a non-realistic game',
    'משחק ארקייד לטלפון',
    'an arcade game for my phone',
    'משחק מירוצים בתלת מימד',
    'משחק כדורגל עם פיזיקה ריאליסטית',
    'a football game with realistic ball physics',
    'תנועה ריאליסטית של הדמויות',
    'סגנון ארקייד של שנות ה-80',
    'arcade style controls',
    'משחק ארקייד עם גרפיקה צבעונית',
    'משחק כדורגל עם הבן שלי',
    '',
    'משחק במציאות מדומה',
    'לא ייראה ריאליסטי',
    'semi-realistic characters',
    'משחק ארקייד של 90 שניות',
    'a 90 second arcade game',
    'משחק ארקייד עם מוזיקה משנות ה-90',
    'an arcade game with 90s music',
    'שהפיזיקה תהיה ריאליסטית',
    'משחק מצויר ולא ריאליסטי',
    'cartoon, nothing realistic',
    'אל תעשה את זה ריאליסטי',
    "the look shouldn't be realistic",
    'it isn’t a realistic game',
)
TWO = ('משחק קרב בסגנון ארקייד שנות ה-90 עם גרפיקה תלת ממד ריאליסטית', 'a 90s arcade look with realistic 3D characters', 'لعبة بأسلوب أركيد التسعينات وجرافيك واقعي')

# "realistic" about what happens in the game (a punch, a throw) or about a noun that no list knows: the look stays as it was, and the report says it was read
DOUBT = (
    ('Fights should feel realistic', None),
    ('זריקות ריאליסטיות לסל', None),
    ('realistic tackles', None),
    ('realistic shots on goal', None),
    ('קרבות ריאליסטיים', None),
    ('חבטות ריאליסטיות', None),
    ('חבטות השחקן ריאליסטיות', None),
    ('realistic player combos', None),
    ('realistic combat', None),
    ('קומבו ריאליסטי', None),
    ('ציור ארקייד של שנות ה-90 עם קרבות ריאליסטיים', 'arcade-90s'),
    ('ציור ארקייד שנות ה-90 וחבטות ריאליסטיות', 'arcade-90s'),
    ('90s arcade art with realistic combat', 'arcade-90s'),
    ('90s arcade style. Fights should feel realistic', 'arcade-90s'),
    ('90s arcade art with realistic combos', 'arcade-90s'),
)

# the separate review's sentences, each after the look it was said beside ("" when alone), and sentences written after the rule was, to see that it is a rule and not a list
REVIEWED = (
    ('משחק קרב. סגנון הציור: ציור ארקייד מקצועי של שנות ה-90.', 'arcade-90s', (
        'רחוב ריאליסטי.',
        'הרחוב ריאליסטי מאוד.',
        'דם ריאליסטי.',
        'בלי דם ריאליסטי.',
        'הלוחמים זזים בצורה ריאליסטית.',
        'הבעיטות מרגישות ריאליסטיות.',
        'קהל ריאליסטי שצועק.',
        'נשק ריאליסטי.',
        'האויבים חכמים וריאליסטיים.',
        'חבטות ריאליסטיות.',
        'קרבות ריאליסטיים.',
        'קומבו ריאליסטי.',
        'אגרוף חזק וריאליסטי.',
        'לא יותר מדי ריאליסטי.',
        'בלי תלת ממד.',
        'פחות ריאליסטי ויותר מצויר.',
        'קצב מהיר כמו משחק ארקייד אמיתי.',
        'לא משחק ארקייד ישן.',
        'אפקטים ריאליסטיים של אש.',
        'תאורה ריאליסטית.',
        'גשם ריאליסטי.',
    )),
    ('Street fighting game. Art style: professional 1990s arcade drawing.', 'arcade-90s', (
        'Realistic combat.',
        'Realistic fights.',
        'Realistic weapons.',
        'Realistic city street.',
        'Realistic combos.',
        'Realistic crowd noise.',
        'Not too realistic.',
        'No realistic gore.',
        'Realistic lighting on the street.',
        'Fights should feel realistic.',
        'Realistic AI opponents.',
    )),
    ('משחק קרב. סגנון הציור: תלת ממד ריאליסטי.', 'realistic-3d', (
        'בלי דם ריאליסטי.',
        'לא מצויר.',
        'בלי מראה של ארקייד.',
        'שלא ייראה כמו ציור.',
        'הנזק לא ריאליסטי.',
        'הבעיטות לא צריכות להיות ריאליסטיות.',
        'מכות פחות ריאליסטיות.',
        'הרחוב לא חייב להיות ריאליסטי.',
        'הקרבות לא ריאליסטיים.',
        'משחק ארקייד מהיר.',
        'כמו משחקי ארקייד של פעם.',
        'קצב של ארקייד משנות ה-90.',
        'מכונת ארקייד ברחוב.',
        'לא ריאליסטי מדי באלימות.',
        'הכוח של הדמויות לא ריאליסטי.',
    )),
    ('Street fighting game. Art style: realistic 3D.', 'realistic-3d', (
        'The jumps are not realistic.',
        'No realistic gore.',
        'Fights are less realistic, more fun.',
        'The damage is too realistic in other games.',
        'Fast like an arcade game.',
        'Not a cartoon.',
        'The power moves are not realistic.',
        'Arcade feel from the 90s.',
        'The street need not be realistic.',
    )),
    ('', None, (
        'עדיף שלא יהיה ריאליסטי',
        'קצת פחות ריאליסטי מהפעם הקודמת',
        'זה יצא ריאליסטי מדי',
        'it came out way too realistic for me',
        'avoid realistic graphics',
        "it doesn't have to be realistic",
        'בלי שום גרפיקה ריאליסטית בבקשה',
        'מכוניות עם נזק ריאליסטי מהתנגשות',
        'משחק כדורגל עם בעיטות ריאליסטיות לשער',
        'realistic ball physics',
        'משחק ארקייד של כדורגל',
    )),
    ('', 'arcade-90s', (
        'draw it like the arcades of the nineties',
        'גרפיקה של ארקייד משנות ה-90, מצויר ביד',
        'לא תלת ממד, ארקייד מצויר של שנות ה-90',
        'ארקייד של פעם, שנות ה-90, ציור מקצועי',
        'כמו משחקי מכות במכונות ארקייד של שנות ה-90, ציור מקצועי',
        '90s arcade hall fighting game art',
        'אני רוצה ציור ארקייד בשנות ה-90 של לוחם',
    )),
    ('', 'realistic-3d', (
        'תלת מימד ריאליסטי',
        'גרפיקה תלת-ממדית ריאליסטית כמו בקונסולה',
        'לא ציור, תלת ממד ריאליסטי אמיתי',
        'realistic 3D fighters on a real street',
        'I want realistic 3D not arcade',
        'תלת ממד ריאליסטי ולא ארקייד',
        'הדמויות והרחוב בתלת ממד ריאליסטי',
        'לוחמים ריאליסטיים ורחוב ריאליסטי',
    )),
    ('', 'realistic-3d', (
        'משחק מרוצים עם מכוניות ריאליסטיות',
        'הבן שלי ריאליסטי',
        'מכוניות ריאליסטיות',
        'a racing game with realistic cars',
        'משחק כדורגל עם דשא ריאליסטי וקהל',
    )),
    ('', 'arcade-90s', (
        '90s arcade graphics, my son as a realistic hero',
        'גרפיקת ארקייד שנות ה-90, הגשם ריאליסטי',
        'I want a 90s arcade vibe',
        'arcade machine art from the 90s, realistic buildings',
        'رسم أركيد التسعينات مع شارع واقعي',
        '90s arcade drawing. the cars should look realistic',
        'סגנון הציור: ארקייד של שנות ה-90',
    )),
    ('', 'realistic-3d', (
        'משחק כדורסל עם קהל ריאליסטי ותאורה יפה',
        'game with a realistic dog that runs',
        'realistic graphics, 90s arcade vibe',
        'גרפיקה ריאליסטית עם אווירת ארקייד של שנות ה-90',
        'realistic 3D cars, no arcade look',
        'משחק ריאליסטי, הרחוב לא חייב להיות ריאליסטי',
        'גרפיקה ריאליסטית אבל לא ריאליסטי מדי במכות',
        'اريد سيارات واقعية',
        'the cars should look realistic',
        'סגנון הציור: ריאליסטי',
        'הדמות של הבן שלי ריאליסטית',
    )),
    ('', None, (
        'משחק עם ריבאונדים ריאליסטיים',
        'the enemies should not be realistic',
        'no realistic graphics, but realistic cars',
        'מכוניות עם פיזיקה ריאליסטית',
        'add a 90s arcade machine in the corner of the room',
        'יש ברחוב מכונת ארקייד משנות ה-90',
        'أريد ضربات واقعية',
        'הזריקות של השחקן ריאליסטיות',
        'realistic car handling',
    )),
)
# the second review's hard sentences that are read as its reviewer expected; the twelve that are not were not read so before either (the pull request names them)
HARD = (
    ('', 'realistic-3d', (
        'אני לא רוצה קריקטורה אני רוצה ריאליסטי',
        "I don't want a cartoon I want it realistic",
        'לא בא לי משהו ילדותי תעשה ריאליסטי',
        'בלי קומיקס, ריאליסטי',
        'not a comic, make it realistic',
        'I want a ninja fight and make it realistic',
        'משחק נינג׳ות, הכי ריאליסטי שאפשר',
        'משחק נינג׳ות הכי ריאליסטי שאפשר',
        'משחק עם דרקונים ריאליסטי',
        'משחק חלל ריאליסטי',
        'משחק טניס ריאליסטי לשני שחקנים',
        'A realistic tennis game',
        'realistic zombie survival game',
        'a zombie game, realistic',
        'a zombie game that looks realistic',
        'I want the game to look realistic',
        'שהמשחק ייראה ריאליסטי',
        'שהכל ייראה ריאליסטי כמו בסרט',
        'תעשה את המשחק הזה הרבה יותר ריאליסטי',
        'הקריקטורה לא טובה, תעבור לריאליסטי',
        'תחליף את הסגנון לריאליסטי',
        'change the pictures to realistic',
        'התמונות צריכות להיות ריאליסטיות',
        'תמונות ריאליסטיות',
        'realistic pictures',
        'realistic images',
        'realistic visuals please',
        'ציורים ריאליסטיים',
        'realistic textures',
        'טקסטורות ריאליסטיות',
        'realistic quality',
        'באיכות ריאליסטית',
        'רמה ריאליסטית',
        'רינדור ריאליסטי',
        'realistic rendering',
        'realistic render',
        'realistic sprites',
        'realistic design',
        'קונספט ריאליסטי',
        'realistic models',
        'לוחם נינג׳ה ריאליסטי',
        'חייל ריאליסטי',
        'realistic soldiers',
        'realistic zombies',
        'realistic dinosaurs',
        'דינוזאורים ריאליסטיים',
        'הבן שלי כלוחם ריאליסטי',
        'אבא שלי ריאליסטי בתור מתאגרף',
        'ריאליסטי בבקשה',
        'אני רוצה את זה ריאליסטי',
        'רוצה ריאליסטי, לא ארקייד',
        'realistic please, no arcade',
        'במקום ארקייד של שנות ה-90 תעשה תלת ממד ריאליסטי',
        'replace the 90s arcade art with realistic 3D',
        'תחליף את ציור הארקייד של שנות ה-90 בתלת ממד ריאליסטי',
        'instead of 90s arcade art, realistic 3D',
    )),
    ('', None, (
        'אל תצייר את זה בסגנון ריאליסטי',
        'לא בא לי ריאליסטי',
        'אין צורך בגרפיקה ריאליסטית',
        'ממש לא ריאליסטי',
        'הכול חוץ מריאליסטי',
        'anything but realistic',
        'I would rather not have realistic graphics',
        'תפסיק עם הריאליסטי',
        'ריאליסטי? לא תודה',
        'realistic? no thanks',
        'תחליף את המראה הריאליסטי למצויר',
        'change the realistic look to a cartoon',
        'לא משחק ריאליסטי',
        'ציור ארקייד של שנות ה-90 וגם תלת ממד ריאליסטי',
        '90s arcade art mixed with realistic 3D graphics',
        'סגנון הציור: ציור ארקייד מקצועי של שנות ה-90. סגנון הציור: תלת ממד ריאליסטי.',
    )),
    ('', 'arcade-90s', (
        'ארקייד של שנות ה-90 ולא גרפיקה ריאליסטית',
        'instead of realistic, 90s arcade art',
        'במקום ריאליסטי תעשה ציור ארקייד של שנות ה-90',
        'תוותר על הריאליסטי, ציור ארקייד של שנות ה-90',
        'replace the realistic 3D with 90s arcade art',
    )),
    ('סגנון הציור: ציור ארקייד מקצועי של שנות ה-90.', 'arcade-90s', (
        'הלוחם ריאליסטי.',
        'לוחמים ריאליסטיים.',
        'פרצופים ריאליסטיים.',
        'הבן שלי ריאליסטי.',
        'טירה ריאליסטית.',
        'נינג׳ה ריאליסטי.',
        'קראטה ריאליסטי.',
        'דריבל ריאליסטי.',
        'אצטדיון ריאליסטי.',
        'לא רוצה ריאליסטי.',
        'בלי מראה ריאליסטי.',
        'בעיטות ריאליסטיות ובלי דם.',
        'כמו ארקייד.',
        'בלי מכונת ארקייד ברקע.',
        'הקצב כמו בארקייד.',
        'לא סתם ארקייד אלא מקצועי.',
    )),
    ('סגנון הציור: תלת ממד ריאליסטי.', 'realistic-3d', (
        'הדמויות לא ריאליסטיות מדי.',
        'הדם לא ריאליסטי.',
        'לא קריקטורה.',
        'לא ציור.',
        'לא בסגנון ארקייד.',
        'משחק ארקייד.',
        'אווירת ארקייד.',
        'מהלכי ארקייד מהירים.',
        'לוחם מצויר ביד על החולצה.',
        'העצים לא חייבים להיות ריאליסטיים.',
        'אבל לא מכות ריאליסטיות.',
        'זה לא חייב להיות משחק ריאליסטי בחוקים.',
        'בלי ציור.',
        'ולא ארקייד של שנות ה-90.',
    )),
    ('Art style: professional 1990s arcade drawing.', 'arcade-90s', (
        'Realistic faces.',
        'Realistic castle.',
        'Realistic karate.',
        'No realistic look.',
        'My son as a realistic fighter.',
    )),
    ('Art style: realistic 3D.', 'realistic-3d', (
        'No cartoon look.',
        'Not arcade style.',
        'The trees are not realistic.',
        'Arcade gameplay.',
        'No realistic wounds.',
        'The rules are not realistic.',
    )),
)
# a noun no list has: alone it picks the realistic look, as it always did, and the report says by which words
NO_LIST_HAS = ('the crowd noise should be realistic', 'טירה ריאליסטית', 'realistic karate', 'טקסטורות ריאליסטיות')

# one thing that is drawn is realistic: a look when the request names no other, and never against the look it names
A_THING = (
    ('realistic weapons', '90s arcade art, realistic weapons'),
    ('מכוניות ריאליסטיות', 'ציור ארקייד של שנות ה-90 עם מכוניות ריאליסטיות'),
    ('הבן שלי ריאליסטי', 'ציור ארקייד של שנות ה-90, הבן שלי ריאליסטי'),
    ('شخصيات واقعية', 'لعبة بأسلوب أركيد التسعينات وشخصيات واقعية'),
)


# ---- the words -------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize('look,texts', [('arcade-90s', ARCADE), ('realistic-3d', REALISTIC), (None, NONE)], ids=['arcade', 'realistic', 'none'])
def test_the_look_is_read_from_real_sentences_in_three_languages(look, texts):
    wrong = [(t, GL.read(t)) for t in texts if GL.read(t).look != look or 'asks for' in (GL.read(t).note or '')]
    assert wrong == []


def test_realistic_about_anything_else_changes_no_look_and_the_report_says_it():
    wrong = [(t, GL.read(t)) for t, look in DOUBT if GL.read(t).look != look or 'not read as a look' not in (GL.read(t).note or '')]
    assert wrong == []


@pytest.mark.parametrize('base,look,texts', REVIEWED, ids=[f'group{n}' for n in range(len(REVIEWED))])
def test_the_reviews_sentences_are_read_beside_the_look_they_were_said_with(base, look, texts):
    wrong = [(t, GL.read(f'{base} {t}')) for t in ('', *texts) if (base or t) and GL.read(f'{base} {t}').look != look]
    assert wrong == []


@pytest.mark.parametrize('base,look,texts', HARD, ids=[f'group{n}' for n in range(len(HARD))])
def test_the_second_reviews_sentences(base, look, texts):
    wrong = [(t, GL.read(f'{base} {t}')) for t in texts if GL.read(f'{base} {t}').look != look]
    assert wrong == []


def test_a_noun_no_list_has_picks_the_look_alone_and_never_against_another():
    for text in NO_LIST_HAS:
        alone, beside = GL.read(text), GL.read('ציור ארקייד של שנות ה-90. ' + text)
        assert alone.look == 'realistic-3d' and 'not in the lists' in alone.note, text
        assert beside.look == 'arcade-90s' and 'said of one thing in the picture' in beside.note, text


@pytest.mark.parametrize('text,look', [
    ('תצייר מכונת ארקייד ברקע', None), ('realistic is too much', None), ('נזק על מכונית ריאליסטית', 'realistic-3d'), ('realistic business management', None), ('a realistic economic simulator', None),
    ('change the pictures to realistic with many colors', 'realistic-3d'), ('תשנה לסגנון ריאליסטי בבקשה', 'realistic-3d'), ('change the realistic hero to a girl', 'realistic-3d'),
    ('תחליף מארקייד לריאליסטי', 'realistic-3d'), ('from the realistic look to 90s arcade art', 'arcade-90s'), ('realistic street fight', 'realistic-3d')])
def test_the_edges_of_the_rules(text, look):
    assert GL.read(text).look == look


def test_a_realistic_thing_is_a_look_alone_and_never_against_the_look_that_was_asked_for():
    for alone, beside in A_THING:
        assert GL.read(alone).look == 'realistic-3d' and GL.read(alone).note is None, alone
        both = GL.read(beside)
        assert (both.look, both.wanted, both.hinted) == ('arcade-90s', ('arcade-90s',), ('realistic-3d',)) and 'said of one thing in the picture' in both.note, beside


def test_a_realistic_thing_beside_an_arcade_look_is_taken_out_of_a_persons_request():
    assert GL.for_a_person('arcade-90s', '90s arcade drawing of a boxer on a realistic street') == (True, ('90s arcade drawing of a boxer on street',))


def test_two_looks_in_one_request_choose_none_and_say_so():
    for text in TWO:
        asked = GL.read(text)
        assert asked.look is None and asked.wanted == ('realistic-3d', 'arcade-90s') and 'asks for 2 looks' in asked.note, text


def test_a_later_message_takes_back_a_look_and_a_later_wish_brings_one():
    assert GL.read('ציור ארקייד של שנות ה-90\nבעצם לא ארקייד').look is None
    assert GL.read('בלי ארקייד\nטוב, בכל זאת ציור ארקייד').look == 'arcade-90s'


def test_an_unknown_look_raises_and_is_never_drawn_as_something_else():
    with pytest.raises(ValueError, match='the look must be one of'):
        GA.style_anchor('a football game', 'pixel')


def test_only_the_customers_words_are_read_not_the_platforms_brief():
    brief = 'משחק כדורגל\n' + d.BRIEF_MARKER + ' (binding; fingerprint 0123456789abcdef) ---\nDesign: style realistic 3D look; a 90s arcade look\n'
    assert GL.asked(brief) == GL.Asked()
    from omni_prod.capability_planner import PICTURE_SUBJECT_ANSWER
    assert GL.asked(brief + PICTURE_SUBJECT_ANSWER + 'שוער בלילה, ציור ארקייד\n').look == 'arcade-90s'          # their recorded answer about the picture is their words


# ---- the prompts -----------------------------------------------------------------------------------------------------------------------
def every_prompt(look=None):
    e = 'a football game with my son.'
    out = [GA.style_anchor(e, look), GA.hero_prompt(e, look)] + [GA.stage_prompt(e, n, 5, look) for n in range(1, 6)]
    out += [GA.sprite_prompt(e, k, 'a purple bat', reference=r, art_look=look) for k in GA.SPRITE_KINDS for r in (False, True) if k != 'pose' or r]
    return out + [GA.sheet_prompt(e, a, look) for a in sorted(GA.SHEET_ACTIONS)]


def test_with_no_look_every_prompt_is_mains_byte_for_byte():
    # the digest of the same 28 prompts, made by main's own game_studio_art.py (c3463f24) on 2026-12-22
    assert len(every_prompt()) == 28
    assert hashlib.sha256('\0'.join(every_prompt()).encode()).hexdigest() == '2fd8951068c5d3ae9315bb813e5c36e884230bcca7241b60c1895c21328e1459'


@pytest.mark.parametrize('look', list(GL.LOOKS))
def test_every_kind_of_picture_opens_with_the_look_and_keeps_no_word_of_the_cartoon(look):
    for prompt in every_prompt(look):
        assert GL.LOOKS[look]['style'] in prompt.split('\n')[0], prompt[:200]
        rest = prompt.lower().replace(GL.LOOKS[look]['style'].lower(), '')
        assert not [w for w in ('cartoon', 'cel shading', 'thick clean', 'big head', 'painted', 'painterly', 'illustrated', 'bright saturated') if w in rest], prompt


# ---- the pictures a build really asks Google for -------------------------------------------------------------------------------------
KINDS = [{'role': 'pilot', 'kind': 'hero', 'look': 'a girl pilot'}, {'role': 'pilot-jump', 'kind': 'pose', 'look': 'the girl pilot mid-jump'}, {'role': 'bat', 'kind': 'enemy', 'look': 'a purple bat'},
         {'role': 'king', 'kind': 'boss', 'look': 'a bat king'}, {'role': 'rock', 'kind': 'obstacle', 'look': 'a grey rock'}, {'role': 'star', 'kind': 'collectible', 'look': 'a gold star'}]


def sent(transport):
    return [c['body']['contents'][0]['parts'][0]['text'] for c in transport.calls]


def build(monkeypatch, **plan):
    monkeypatch.setenv('OMNI_GAME_SHEETS', 'on')
    t = SheetTransport()
    s = B.FreeState(build_id='b9', art_plan=GA.ArtPlan(SP.provider(t), lambda x: x, **plan))
    s.request = 'a space courier game'
    files = {f.path: f.content for f in B.FreeGenerator(SP.Gateway([SP.answer(sprites_=KINDS)]), s).generate(None)}
    return s, sent(t), files


@pytest.mark.parametrize('look', list(GL.LOOKS))
def test_a_build_asks_the_hero_rivals_poses_sheets_backgrounds_and_objects_in_one_look(monkeypatch, look):
    plain, usual, _ = build(monkeypatch)
    s, texts, files = build(monkeypatch, look=look)
    assert len(texts) == len(usual) and s.art.report['cost'] == plain.art.report['cost']                    # the same number of pictures at the same quote
    for part in ('Stage 1 of', 'the hero (the character', 'in another pose', 'an enemy', 'a boss enemy', 'an obstacle', 'a collectible item', 'A character animation sheet'):
        assert [t for t in texts if part in t], part
    assert {t.split('\n')[0] for t in texts} == {GA.style_anchor('a space courier game', look)}              # one first line for the whole set
    assert s.art.report['look'] == {'look': look, 'note': None}
    assert json.loads(files['.omni/design.json'])['generated_art']['look']['look'] == look


def test_a_build_with_no_look_says_nothing_about_one(monkeypatch):
    s, texts, files = build(monkeypatch)
    assert {t.split('\n')[0] for t in texts} == {f'Art style for every picture of this game (a space courier game): {GA.STYLE}.'}
    assert 'look' not in s.art.report and 'look' not in json.loads(files['.omni/design.json'])['generated_art']


def test_the_hero_from_the_photo_is_drawn_in_the_look():
    t = FA.Transport()
    GA.run_plan(GA.ArtPlan(FA.provider(t), lambda x: x, FA.PHOTO, FA.CONSENT, look='arcade-90s'), build_id='b1', description='a karate game')
    hero = [b['contents'][0]['parts'][0]['text'] for b in t.bodies if FA.inline_images(b)]
    assert len(hero) == 1 and hero[0].split('\n')[0] == GA.style_anchor('a karate game', 'arcade-90s') and 'the person in the attached photo' in hero[0]


@pytest.mark.parametrize('reference', ['off', 'player'])
def test_a_customers_photo_never_becomes_a_realistic_figure_and_the_report_says_it(reference):
    """The recorded consent is for a cartoon: the hero of the photo and its poses stay in the usual look, everything else is realistic and never carries that person's picture."""
    t = SP.Transport()
    prov = SP.provider(t)
    art = GA.run_plan(GA.ArtPlan(prov, lambda x: x, SP.PHOTO, SP.CONSENT, look='realistic-3d'), build_id='b1', description='a karate game')
    GA.draw_sprites(prov, art, build_id='b1', reference=reference, consent=SP.CONSENT,
                    sprites=[{'role': 'hero-jump', 'kind': 'pose', 'look': 'the boy mid-jump'}, {'role': 'bat', 'kind': 'enemy', 'look': 'a purple bat'}])
    with_picture = [c['body']['contents'][0]['parts'] for c in t.calls if any('inlineData' in p for p in c['body']['contents'][0]['parts'])]
    without = [x for c, x in zip(t.calls, sent(t)) if not any('inlineData' in p for p in c['body']['contents'][0]['parts'])]
    assert len(with_picture) == 2 and {parts[0]['text'].split('\n')[0] for parts in with_picture} == {GA.style_anchor('a karate game')}         # the hero and its pose
    assert len(without) == GA.STAGES + 1 and {x.split('\n')[0] for x in without} == {GA.style_anchor('a karate game', 'realistic-3d')}
    assert art.report['look']['look'] == 'realistic-3d' and 'the recorded consent is for a cartoon' in art.report['look']['note']


REAL_DESCRIPTION = 'A street fighting game drawn as a photorealistic 3D render, with realistic skin, lifelike faces like a real photo, and a boxer as the hero'
LOOK_WORDS = re.compile(r'(?i)realis|lifelike|\b3d\b|render\b|real photo')


@pytest.mark.parametrize('reference', ['off', 'player'])
@pytest.mark.parametrize('look', ['realistic-3d', None], ids=['asked', 'two-looks-none-chosen'])
def test_a_realistic_description_brings_no_realistic_word_into_a_request_that_carries_the_person(look, reference):
    """The review of 6ea97399, B1: the translated description stands twice in the hero's request, and the model's own words in a pose's: both said "photorealistic" beside the photo."""
    t = SP.Transport()
    prov = SP.provider(t)
    art = GA.run_plan(GA.ArtPlan(prov, lambda x: x, SP.PHOTO, SP.CONSENT, look=look), build_id='b1', description=REAL_DESCRIPTION)
    GA.draw_sprites(prov, art, build_id='b1', reference=reference, consent=SP.CONSENT,
                    sprites=[{'role': 'hero-jump', 'kind': 'pose', 'look': 'a photorealistic boxer mid-jump'}, {'role': 'bat', 'kind': 'enemy', 'look': 'a purple bat'}])
    parts = [c['body']['contents'][0]['parts'] for c in t.calls]
    person = [p[0]['text'] for p in parts if any('inlineData' in x for x in p)]
    assert len(person) == (3 if look is None and reference == 'player' else 2)          # the hero, its pose, and (the usual look, reference on) the enemy drawn after the hero's cartoon
    for text in person:
        assert text.endswith('\n' + GL.CARTOON_ONLY) and 'boxer' in text and not LOOK_WORDS.search(text[:-len(GL.CARTOON_ONLY)]), text
    others = [p[0]['text'] for p in parts if not any('inlineData' in x for x in p)]
    assert others and all(REAL_DESCRIPTION in x and GL.CARTOON_ONLY not in x for x in others)          # the rest of the game keeps the customer's words


@pytest.mark.parametrize('phrase', ['not a cartoon', 'no cartoon look', 'true likeness', 'exactly like in the photo', 'photo quality', 'photo-like', 'live action', 'film still', 'shot on a DSLR', 'real-life'])
def test_no_phrase_that_asks_for_the_photo_itself_or_refuses_the_cartoon_stands_beside_the_person(phrase):
    t = FA.Transport()
    GA.run_plan(GA.ArtPlan(FA.provider(t), lambda x: x, FA.PHOTO, FA.CONSENT), build_id='b1', description=f'A street fight, {phrase}, with a boxer')
    text = next(b['contents'][0]['parts'][0]['text'] for b in t.bodies if FA.inline_images(b))
    assert phrase not in text and text.count('A street fight, with a boxer') == 2 and ',,' not in text and ', ,' not in text and text.endswith(GL.CARTOON_ONLY), text


@pytest.mark.parametrize('request_look', ['', ' סגנון הציור: ציור ארקייד מקצועי של שנות ה-90.'], ids=['no-look', 'arcade'])
def test_a_realistic_portrait_of_a_person_is_a_cartoon_whatever_look_was_read(request_look):
    t, asked = FA.Transport(), 'משחק אגרוף, פורטרט ריאליסטי של הבן שלי כמתאגרף, עם עור ושיער ריאליסטיים.' + request_look
    english = 'A boxing game, realistic portrait of my son as the boxer, realistic skin and hair'
    GA.run_plan(GA.ArtPlan(FA.provider(t), lambda x: english, FA.PHOTO, FA.CONSENT, look=GL.read(asked).look), build_id='b1', description=asked)
    text = next(b['contents'][0]['parts'][0]['text'] for b in t.bodies if FA.inline_images(b))
    assert 'portrait of my son as the boxer' in text and not LOOK_WORDS.search(text[:-len(GL.CARTOON_ONLY)]) and text.endswith('\n' + GL.CARTOON_ONLY), text


@pytest.mark.parametrize('text', ['cartoon boxer, not drawn too big', 'a card without drawn borders', 'a hero not animated yet', 'not a cartoon cat but a dog', 'football with realistic ball physics', 'a 3D maze'])
def test_words_that_are_not_about_the_look_leave_the_persons_request_alone(text):
    assert GL.for_a_person(None, text) == (False, (text,))


def test_a_refused_realism_beside_a_person_keeps_its_no():
    assert GL.for_a_person(None, 'a boxer with no realistic blood') == (True, ('a boxer with no realistic blood',))


def test_the_models_own_hebrew_words_about_the_person_are_cleaned_too():
    assert GL.for_a_person(None, 'ילד קופץ, לא מצויר') == (True, ('ילד קופץ',))


def test_a_description_that_asks_for_no_realistic_look_reaches_the_persons_request_word_for_word():
    for text in ('a karate game', 'a football game with realistic ball physics', 'a 3D maze'):
        assert GL.for_a_person(None, text) == (False, (text,)) == GL.for_a_person('arcade-90s', text)


@pytest.mark.parametrize('look', [None, *GL.LOOKS])
def test_the_model_that_writes_the_game_is_told_the_look_and_nothing_when_there_is_none(look):
    state = B.FreeState(build_id='b9', art_plan=GA.ArtPlan(SP.provider(SP.Transport()), lambda x: x, look=look))
    state.art = GA.ArtResult(english='a game', look=look)
    note = B._sprite_note(state)
    assert ('look_rule' in note) == (look is not None)
    if look:
        assert GL.LOOKS[look]['style'] in note['look_rule'] and 'no style word' in note['look_rule'] and list(note).index('look_rule') > 0


def test_the_preview_of_a_realistic_game_is_the_cartoon_and_says_why():
    store, t = MemoryArtifactStore(), FA.Transport()
    out = make(store, t, 'realistic-3d')
    assert t.bodies[0]['contents'][0]['parts'][0]['text'].split('\n')[0] == GA.style_anchor('a karate game') and 'the recorded consent is for a cartoon' in out['note']
    assert HP.other_look_note(store, project_id='prj_x', photo_sha=out['photo_sha256'], look='realistic-3d') is None          # not said twice: this is the look it should be in


# ---- the worker ----------------------------------------------------------------------------------------------------------------------
ON = {'OMNI_GAME_FREE': 'owner', 'OMNI_GAME_FREE_ART': 'owner'}


def plan_of(monkeypatch, prompt, env=ON, user=FA.OWNER):
    return FA.worker_engine(monkeypatch, dict(FA.GAME, prompt=prompt, user_id=user), env, image_provider=object())[1].get('art_plan')


def test_the_worker_passes_the_look_of_the_request_to_the_pictures(monkeypatch):
    assert plan_of(monkeypatch, 'משחק קרב בציור ארקייד של שנות ה-90').look == 'arcade-90s'
    assert plan_of(monkeypatch, 'משחק קרב תלת ממד ריאליסטי').look == 'realistic-3d'
    plain = plan_of(monkeypatch, 'משחק כדורגל')
    assert plain.look is None and plain.look_note is None
    two = plan_of(monkeypatch, TWO[0])
    assert two.look is None and 'asks for 2 looks' in two.look_note


def test_with_the_art_flag_off_no_look_is_read(monkeypatch):
    def never(*a):
        raise AssertionError('the look was read')
    monkeypatch.setattr(GL, 'asked', never)
    assert plan_of(monkeypatch, 'משחק קרב תלת ממד ריאליסטי', dict(ON, OMNI_GAME_FREE_ART='off')) is None


# ---- the hero preview --------------------------------------------------------------------------------------------------------------------
def make(store, transport, look=None):
    return HP.preview(FA.provider(transport), store=store, translate=lambda s: s, account_id=FA.OWNER, project_id='prj_x', build_id='pv', description='a karate game', photo=FA.PHOTO, role='person', look=look)


def test_the_preview_draws_the_hero_in_the_look_and_the_approval_finds_it():
    store, t = MemoryArtifactStore(), FA.Transport()
    out = make(store, t, 'arcade-90s')
    assert GL.LOOKS['arcade-90s']['style'] in t.bodies[0]['contents'][0]['parts'][0]['text'] and out['note'] is None
    HP.approve(store, project_id='prj_x', photo_sha=out['photo_sha256'], hero_sha=out['hero_sha256'])
    assert HP.approved_hero(store, project_id='prj_x', photo_sha=out['photo_sha256'])[0] == out['hero_png']
    assert HP.other_look_note(store, project_id='prj_x', photo_sha=out['photo_sha256'], look='arcade-90s') is None


def test_a_kept_hero_in_another_look_is_not_paid_for_again_and_it_is_said():
    store, t = MemoryArtifactStore(), FA.Transport()
    make(store, t)
    again = make(store, t, 'arcade-90s')
    assert len(t.bodies) == 1 and again['reused'] is True and 'already drawn in the look usual' in again['note'] and 'the look arcade-90s' in again['note']


def test_the_worker_says_that_an_approved_hero_is_in_another_look(monkeypatch):
    from omni_prod import investor_app
    store, t = MemoryArtifactStore(), FA.Transport()
    out = make(store, t)
    sha = out['photo_sha256']
    store.put_bytes(HP.approved_key('p1', sha), json.dumps({'photo_sha256': sha, 'hero_sha256': out['hero_sha256']}).encode())
    store.put_bytes(HP.hero_key('p1', sha), out['hero_png'])
    monkeypatch.setattr(investor_app, '_v28', SimpleNamespace(engine=SimpleNamespace(workspace=SimpleNamespace(storage=store))), raising=False)
    plan = plan_of(monkeypatch, 'משחק קרב בציור ארקייד של שנות ה-90 ' + FA.binding())
    assert plan.ready_hero[0] == out['hero_png'] and plan.look == 'arcade-90s' and 'already drawn in the look usual' in plan.look_note


def test_a_look_that_cannot_be_read_is_said_and_never_stops_the_build(monkeypatch, caplog):
    from omni_prod import investor_app
    monkeypatch.setattr(HP, 'is_rejected', lambda *a, **k: False)
    monkeypatch.setattr(HP, 'approved_hero', lambda *a, **k: (b'png', 'image/png'))
    monkeypatch.setattr(investor_app, '_v28', SimpleNamespace(engine=SimpleNamespace(workspace=SimpleNamespace(storage=object()))), raising=False)
    plan = plan_of(monkeypatch, 'משחק קרב בציור ארקייד של שנות ה-90 ' + FA.binding())
    assert plan.ready_hero[0] == b'png' and plan.look == 'arcade-90s' and plan.look_note == 'the look of the approved hero could not be read'
    assert 'HERO_LOOK_UNREAD' in caplog.text


def test_the_preview_route_reads_the_look_from_the_whole_request_not_only_from_the_photos_message(monkeypatch):
    from omni_prod import investor_app as IA
    from tests.test_game_hero_preview import BODY, URL, _client
    client, _store, t = _client(monkeypatch)
    row = SimpleNamespace(brief=d.Brief(prompt='משחק קרב\nציור ארקייד של שנות ה-90'))
    monkeypatch.setattr(IA, '_brief_repo', lambda: SimpleNamespace(latest=lambda project_id: row if project_id == 'prj_x' else None))
    assert client.post(URL, json=BODY).status_code == 200
    assert GL.LOOKS['arcade-90s']['style'] in t.bodies[0]['contents'][0]['parts'][0]['text']


def test_the_preview_route_says_when_the_request_could_not_be_read(monkeypatch):
    from omni_prod import investor_app as IA
    from tests.test_game_hero_preview import BODY, URL, _client
    client, _store, t = _client(monkeypatch)

    def broken():
        raise RuntimeError('db')
    monkeypatch.setattr(IA, '_brief_repo', broken)
    got = client.post(URL, json=dict(BODY, description='a karate game with 90s arcade art')).json()
    assert 'the saved request could not be read' in got['note'] and GL.LOOKS['arcade-90s']['style'] in t.bodies[0]['contents'][0]['parts'][0]['text']


# ---- the real road: the conversation, the approved brief, the look -------------------------------------------------------------------------
GAME = 'בנה לי משחק קרב לטלפון. מנצחים כשמפילים את היריב ומפסידים כשנגמרים החיים. 3 שלבים. שליטה בכפתורים על המסך.'


def approved_prompt(first, later=None):
    from tests import test_star_courier_intake as SC

    def script(n, message, led, brief):
        if later and n == 1:
            return SC.LC.reply('עדכנתי.', ready=True, changes=[later])
        return SC.LC.reply('הבנתי, משחק קרב. מה עוד חשוב לכם?') if n == 0 else SC.LC.reply('מצוין, אסכם.', ready=True)
    with SC.T._env('owner_led', **SC.LC.ENV, **SC.T.GAME_ENV):
        sup = SC.R._Supervisor(SC.LC.LedModel(script))
        sup.admission = SC.real_admission
        turns = [sup.turn(project_id=SC.LC.PROJECT, account_id=OWNER_ACCOUNT_ID, message=m, lang='he') for m in (first, later or 'תחליטו אתם')]
    assert any(a['type'] == 'approve_spec' for a in turns[-1].actions), turns[-1].reply              # the request is not blocked
    return d.build_prompt(sup.briefs.latest(SC.LC.PROJECT).brief)[0], turns[-1].reply


@pytest.mark.parametrize('words,look', [('אני רוצה ציור ארקייד מקצועי בשנות ה-90.', 'arcade-90s'), ('המראה תלת ממד ריאליסטי.', 'realistic-3d'), ('', None)], ids=['arcade', 'realistic', 'none'])
def test_the_words_of_the_first_message_reach_the_pictures_through_the_real_conversation(monkeypatch, words, look):
    prompt, _ = approved_prompt(f'{GAME} {words}'.strip())
    assert plan_of(monkeypatch, prompt).look == look


@pytest.mark.parametrize('words,look', [('תעשה את הציור בסגנון ארקייד של שנות ה-90', 'arcade-90s'), ('שהמראה יהיה תלת ממד ריאליסטי', 'realistic-3d')], ids=['arcade', 'realistic'])
def test_a_look_asked_later_in_the_conversation_reaches_the_pictures_too(monkeypatch, words, look):
    prompt, _ = approved_prompt(GAME, words)
    assert plan_of(monkeypatch, prompt).look == look


# ---- one source -------------------------------------------------------------------------------------------------------------------------
def test_the_sample_and_the_games_read_one_text_of_each_look():
    from scripts import google_video_sample as sample
    assert list(sample.LOOKS) == list(GL.LOOKS)
    for look, words in GL.LOOKS.items():
        assert {k: sample.LOOKS[look][k] for k in words} == words
    source = open(sample.__file__, encoding='utf-8').read()
    assert not [w for words in GL.LOOKS.values() for w in (words['style'], words['keep']) if w in source]                 # no second copy
