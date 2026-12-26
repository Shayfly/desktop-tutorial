"""The plan says who chose that anyone with the link sees people's details, and says it in the open when the platform chose."""
import unittest

from omni_prod.planning import feasibility_words as FW


class WhoChoseThatTheLinkIsOpen(unittest.TestCase):
    """2026-12-26: after "you decide" the plan said "you chose this explicitly", and only inside a closed list."""
    def finding(self, value, source):
        from omni_prod import discovery as D
        from omni_prod.intake import contract as C
        from omni_prod.planning import feasibility as F
        fields = {'personal_data': {'value': 'yes', 'source': 'answer'}, 'login': {'value': 'none', 'source': 'default'},
                  'access_scope': {'value': value, 'source': source}}
        found = [f.to_dict() for f in F.assess(C.from_brief(D.Brief(prompt='אתר עם טופס הרשמה', fields=fields))).findings
                 if f.item.startswith('personal data')]
        self.assertEqual(len(found), 1, found)
        self.assertEqual(found[0]['outcome'], F.WITH_CONSTRAINTS)                   # it never stops a build
        return FW.attach(found)[0]

    def test_the_sentence_says_who_chose_in_every_language(self):
        chose = {'he': ('בחרתם בזה במפורש', 'אנחנו בחרנו בזה, לא אתם'), 'ar': ('لقد اخترتم ذلك صراحة', 'نحن اخترنا ذلك، وليس أنتم'),
                 'en': ('you chose this explicitly', 'we chose this, not you')}
        for lang, (customer, platform) in chose.items():
            for source, why in (('answer', customer), ('message', customer), ('delegated', platform), ('default', platform)):
                self.assertEqual(self.finding('internal_link', source)['words'][lang]['why'], why, source)

    def test_only_what_the_platform_chose_is_said_outside_the_list(self):
        self.assertNotIn('shown', self.finding('internal_link', 'answer'))
        self.assertIs(self.finding('internal_link', 'delegated')['shown'], True)

    def test_the_declared_default_does_not_say_that_anyone_sees_the_details(self):
        from omni_prod.intake import lead as L
        said = self.finding(L.ACCESS_DEFAULT, 'default')
        self.assertIs(said['shown'], True)
        self.assertEqual(said['words']['he']['what'], 'הפרטים שהמבקרים ימלאו יישמרו, והאתר לא יציג אותם')
        self.assertEqual(said['words']['en']['why'], 'this is a default we set, not you')
