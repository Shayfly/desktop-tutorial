"""2026-12-23, the owner's own English game brief: the plan screen locked the build with "a capability has no price: an
extra capability". Four readings asked for things nobody asked for: an instruction to the builder ("use ... development
agents to produce ... assets") read as an AI-agent product, "Efficient memory management" as agent memory, "World
selection map" (a game screen) as a maps integration, "Mobile browser" as an Android app. Each is read here through the
real ProductArchitect().compile, beside the real requests the same words must still make."""
import unittest

from omni_prod import build_readiness as R
from omni_prod.capability_registry import CapabilityRegistry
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
    return {k for k in keys if k.startswith(('ai.', 'integration.', 'target.')) and k != 'target.web'}, integrations


class BuilderInstructionsAndGameScreensAreNotCapabilities(unittest.TestCase):
    def assert_nothing_extra(self, sentence):
        self.assertEqual(extra(GAME + sentence), (set(), set()), sentence)

    def test_instruction_to_use_development_agents(self):
        for sentence in (AGENT,
                         'You may use AI agents to create the artwork and animations.',
                         'Please leverage coding agents.',
                         'השתמשו בכל מודל ובסוכן AI כדי לייצר גרפיקה ואנימציות איכותיות.'):
            self.assert_nothing_extra(sentence)

    def test_technical_memory_management(self):
        self.assert_nothing_extra(MEMORY)
        keys, _ = compiled('Build an AI agent for our support team. Efficient memory management and low memory usage.')
        self.assertIn('target.agent', keys)
        self.assertNotIn('ai.agent.memory', keys)

    def test_game_screen_map(self):
        for sentence in (MAP, 'A level map and a mini-map.', 'The game has a map.', 'מפת עולמות לבחירת שלב.'):
            self.assert_nothing_extra(sentence)
        self.assertEqual(extra('A website for our studio with a clear site map and a product roadmap.'), (set(), set()))

    def test_mobile_browser_is_a_screen(self):
        for sentence in (MOBILE, 'Mobile-friendly, with mobile controls.', 'Works on mobile and desktop.',
                         'Runs in Android and iOS browsers.', 'A mobile web app.', 'Test it in desktop browsers.',
                         'שיעבוד טוב בדפדפן במובייל.'):
            self.assert_nothing_extra(sentence)
        self.assertEqual(extra('Our web app must work in a mobile browser.'), (set(), set()))

    def test_the_whole_brief(self):
        self.assert_nothing_extra(' '.join((AGENT, MEMORY, MAP, MOBILE)))


class RealRequestsStillCount(unittest.TestCase):
    def test_an_ai_agent_product(self):
        for prompt in ('Build me an AI agent that answers customers and has long-term memory.',
                       'אני רוצה סוכן AI שעונה ללקוחות, עם זיכרון לשיחות קודמות.'):
            keys, _ = compiled(prompt)
            self.assertLessEqual({'target.agent', 'ai.agent.tools', 'ai.agent.memory'}, keys, prompt)
        self.assertIn('target.agent', compiled('Use an AI agent to make the site chat with visitors.')[0])
        self.assertIn('target.agent', compiled('Use an AI agent to create code reviews for my developers.')[0])
        self.assertIn('target.agent', compiled('Use an AI agent to answer our customers on the site.')[0])
        self.assertIn('target.agent', compiled(AGENT + ' The product is an AI agent for players.')[0])

    def test_a_map(self):
        for prompt in ('A website for my cafe with a map showing our location.',
                       'אתר למספרה עם מפה והוראות הגעה.',
                       'A game shop site with a map showing our branches.',
                       GAME + 'Players walk in their real neighbourhood using GPS and a map.'):
            keys, integrations = compiled(prompt)
            self.assertIn('integration.maps', keys, prompt)
            self.assertIn('maps', integrations, prompt)

    def test_a_desktop_program(self):
        self.assertIn('target.desktop.source', compiled('A desktop app for my accounting.')[0])

    def test_an_android_app(self):
        for prompt in ('Build an Android app for booking haircuts.',
                       'A mobile app for our club, and it also has a mobile browser version.',
                       'Build an app for mobile devices that tracks workouts.',
                       'אפליקציה לאנדרואיד לניהול משימות.'):
            self.assertIn('target.android.source', compiled(prompt)[0], prompt)


class WhenUnsureTheRequestIsKept(unittest.TestCase):
    """The coordinating session's review of ff66e373: cuts that dropped what was asked. A visible lock is better."""

    def test_a_bulleted_brief(self):
        brief = GAME + '\n- ' + '\n- '.join(s.rstrip('.') for s in (AGENT, MEMORY, MAP, MOBILE))
        self.assertEqual(extra(brief), (set(), set()))
        # joined into one line, the next line's users would speak for the instruction
        self.assertEqual(extra('Use development agents to produce high-quality assets\nUsers see a leaderboard'), (set(), set()))

    def test_a_request_on_the_line_after_an_instruction(self):
        for first in ('Use development agents to produce high-quality assets', AGENT):
            keys, _ = compiled(first + '\nBuild an AI agent that answers customers')
            self.assertIn('target.agent', keys, first)

    def test_an_instruction_that_names_who_it_serves(self):
        for prompt in ('Use a chatbot to build the website chat that answers customers',
                       'השתמשו בסוכן AI כדי לייצר גרפיקה ללקוחות לפי בקשה',
                       'Use development agents to create quality code and an AI agent for the game.'):
            self.assertIn('target.agent', compiled(prompt)[0], prompt)

    def test_agent_memory(self):
        for prompt in ('Build an AI agent with memory management across sessions',
                       'אני רוצה סוכן AI לעסק עם שימוש בזיכרון של שיחות קודמות'):
            self.assertIn('ai.agent.memory', compiled(prompt)[0], prompt)

    def test_maps_of_real_places(self):
        for prompt in ('A crime heat map of the city for residents', 'משחק חיפוש מטמון בעיר עם מפה',
                       GAME + 'Players walk around Tel Aviv on a real city map',
                       'A site where users select maps of neighbourhoods'):
            keys, integrations = compiled(prompt)
            self.assertIn('integration.maps', keys, prompt)
            self.assertIn('maps', integrations, prompt)

    def test_mobile_products(self):
        for prompt in ('A fitness tracker for mobile devices', 'An Android browser app that blocks ads',
                       'אני רוצה דפדפן לאנדרואיד'):
            self.assertIn('target.android.source', compiled(prompt)[0], prompt)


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
