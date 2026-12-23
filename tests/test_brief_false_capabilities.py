"""2026-12-23, the owner's own English game brief: the plan screen locked the build with "a capability has no price: an
extra capability". Only a few exact forms are cut from what the detectors read (intent_terms.without_non_requests): the
coordinating session's two reviews showed that anything cleverer drops real requests. Everything else is read as before."""
import unittest

from omni_prod import build_readiness as R
from omni_prod.capability_registry import CapabilityRegistry
from omni_prod.intent_terms import without_non_requests
from omni_prod.product_architect import ProductArchitect

AGENT = 'Use all available AI models, creative tools, animation systems, and development agents to produce high-quality game assets.'
MEMORY = 'Efficient memory management.'
MAP = 'World selection map.'
MOBILE = 'It must run smoothly in a Mobile browser on any smartphone.'
GAME = 'Build a 2D platformer game. '


def compiled(prompt):
    c = ProductArchitect().compile(prompt, project_id='p', contract_version=1)
    return {r['key'] for r in c.capability_plan.to_dict()['requirements']}, set(c.required_integrations)


def extra(prompt):
    keys, integrations = compiled(prompt)
    return {k for k in keys if k.startswith(('ai.', 'integration.', 'target.', 'game.')) and k != 'target.web'}, integrations


class TheBriefsFourForms(unittest.TestCase):
    def assert_nothing_extra(self, prompt):
        self.assertEqual(extra(prompt), (set(), set()), prompt)

    def test_instruction_to_use_development_agents(self):
        for sentence in (AGENT, 'You may use AI agents to create the artwork and animations.',
                         'Please leverage coding agents.', 'השתמשו בסוכני פיתוח.', 'השתמשו בסוכן AI כדי לייצר גרפיקה ואנימציות איכותיות.'):
            self.assert_nothing_extra(GAME + sentence)

    def test_memory_and_screens(self):
        for sentence in (MEMORY, MAP, 'A level select map.', 'מפת בחירת השלבים.', MOBILE, 'Mobile-friendly, with mobile controls.',
                         'Runs on mobile and desktop browsers.', 'Platform:\nMobile browser'):
            self.assert_nothing_extra(GAME + sentence)

    def test_the_whole_brief_in_lines(self):
        self.assert_nothing_extra(GAME + '\n- ' + '\n- '.join((AGENT, MEMORY, MAP, MOBILE)))

    def test_a_refusal_written_as_a_label(self):
        self.assert_nothing_extra('A booking site for my salon.\nMultiplayer: no\nMap: no\nAndroid app: no\nAI agent: no')
        self.assert_nothing_extra('אתר למספרה שלי\nמפה: לא\nאפליקציה לאנדרואיד: לא\nסוכן AI: לא')
        self.assert_nothing_extra('A booking site for my salon. There is no iPhone or\nAndroid app')

    def test_the_contract_keeps_every_word(self):
        brief = GAME + AGENT + '\nMap: no'
        self.assertEqual(ProductArchitect().compile(brief, project_id='p', contract_version=1).prompt, brief)


# The reviews' sentences: none may be touched, so each is read exactly as it was before this change.
DOUBTFUL = (
    'Use a chatbot to build the website chat that answers customers', 'השתמשו בסוכן AI כדי לייצר גרפיקה ללקוחות לפי בקשה',
    'Use an AI agent to create graphics for shop owners.', 'Use an AI agent to answer patients.',
    'השתמשו בסוכן AI כדי לייצר סיפורים לילדים', 'Use an AI agent to make the site chat with visitors.',
    'Build an AI agent with memory management across sessions', 'An AI agent with efficient memory of customer preferences',
    'An AI agent with memory management for each customer', 'סוכן AI עם ניהול זיכרון לכל לקוח',
    'אני רוצה סוכן AI לעסק עם שימוש בזיכרון של שיחות קודמות',
    'Visitors explore a map of Tel Aviv', 'אתר עם מפה של תל אביב', 'A heat map of house prices in Israel',
    'Map locations for my real estate listings', 'A road map of hiking trails', 'A crime heat map of the city for residents',
    'משחק חיפוש מטמון בעיר עם מפה', 'Players walk around Tel Aviv on a real city map', 'Users select maps of neighbourhoods',
    'A level map of the parking garage', 'A fitness tracker for mobile devices', 'An Android browser app that blocks ads',
    'אני רוצה דפדפן לאנדרואיד', 'Build a mobile browser with an ad blocker', 'A desktop app for my accounting.',
    'Use development tools and build an AI agent that answers customers',
    'An AI agent with efficient memory management.',
    'website with a world map showing our offices', 'אתר עם מפת העולמות שבהם אנחנו פועלים',
    'An AI assistant with efficient memory management.', 'עוזר אישי עם ניהול זיכרון יעיל',
    'An app that works in a mobile browser', 'A mobile-friendly app for my customers', 'אפליקציה שעובדת בדפדפן נייד',
)
# in a game request too: the sentence asks for more than our own tools
DOUBTFUL_IN_A_GAME = (
    'Use AI agents to create graphics for shop owners.',
    'Use an AI agent that chats with players to produce game assets.',
    'Use an AI agent to help players to create graphics.',
    'Use an AI agent for shop owners and AI models to produce assets.',
    'השתמשו בסוכן AI שמדבר עם שחקנים כדי לייצר גרפיקה.',
)
# outside a game request these are not cut
NOT_A_GAME = ('Use an AI agent to produce game assets.', 'Please leverage coding agents.',
              'A studio tool. Use development agents to create high-quality art.')


class DoubtfulRequestsAreUntouched(unittest.TestCase):
    def test_reviewed_sentences(self):
        for sentence in DOUBTFUL:
            self.assertEqual(without_non_requests(sentence), sentence)

    def test_more_than_tools_in_a_game(self):
        for sentence in DOUBTFUL_IN_A_GAME:
            self.assertEqual(without_non_requests(GAME + sentence), GAME + sentence)

    def test_instructions_outside_a_game(self):
        for sentence in NOT_A_GAME:
            self.assertEqual(without_non_requests(sentence), sentence)

    def test_a_request_beside_an_instruction(self):
        for prompt in ('Use development agents to produce high-quality assets\nBuild an AI agent that answers customers',
                       'Use development agents to create quality code and an AI agent for the game.'):
            self.assertIn('target.agent', compiled(prompt)[0], prompt)


class TheBlockedMessageNamesTheItem(unittest.TestCase):
    def test_every_registry_key_has_customer_words(self):
        for definition in CapabilityRegistry().all():
            for lang, generic in (('he', 'יכולת נוספת'), ('en', 'an extra capability')):
                name = R.display_name(definition.key, lang)
                self.assertNotEqual(name, generic, definition.key)
                self.assertNotIn('.', name, definition.key)

    def test_the_message(self):
        preview = {'can_build': False, 'status': 'READY',
                   'blockers': [{'code': 'cost_quote_unknown', 'capability_keys': ['target.android.source']}]}
        self.assertIn('אפליקציית אנדרואיד', R.primary_blocker(preview, 'he')['message'])
        self.assertIn('an Android app', R.primary_blocker(preview, 'en')['message'])


if __name__ == '__main__':
    unittest.main()
