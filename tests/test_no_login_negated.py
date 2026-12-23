"""A request that says "you cannot order without signing in" asks for a sign-in. It was read as "no sign-in"
(product_architect._NO_LOGIN matched the words "without login" and not the refusal in front of them), so the product was
planned with no sessions: the opposite of what the customer asked for. The real function and the real infrastructure step."""
import unittest

from omni_prod.product_architect import _infer_infrastructure, no_login_requested

ASKS_FOR_SIGN_IN = (
    'אי אפשר לראות מחירים או להזמין בלי התחברות', 'אי אפשר לראות מחירים, להזמין או לשלם בלי התחברות', 'לא ניתן להיכנס ללא הרשמה.',
    'הלקוחות לא יכולים להזמין בלי להתחבר', 'אני לא רוצה אתר בלי התחברות', 'אין גישה למסמכים ללא סיסמה',
    'אתר חנות. התפריט פתוח לכולם. אי אפשר להזמין בלי התחברות',
    'You cannot see prices or order without login.', 'Customers can\u2019t book without sign-in', 'No one can order without login',
    "I don't want a site without login", 'Prices, stock or orders are never shown without login')
NO_SIGN_IN = (
    'אתר תדמית, בלי התחברות', 'אתר ללא הרשמה', 'לא צריך התחברות', 'אי אפשר לשלם באתר. הזמנה בלי התחברות',
    'אי אפשר לשלם באתר, הזמנת תור בלי התחברות', 'אי אפשר לבטל תור אבל קובעים בלי התחברות', 'אי אפשר לשלם באתר והכניסה בלי התחברות',
    'A site without login', 'No login. Customers cannot pay.', 'You cannot pay on the site and booking is without login',
    'You cannot pay here, but booking is without login')


class NoLoginNegated(unittest.TestCase):
    def test_a_refusal_without_sign_in_asks_for_one(self):
        for request in ASKS_FOR_SIGN_IN:
            with self.subTest(request):
                self.assertFalse(no_login_requested(request))
                self.assertIn('auth_session', {r.kind for r in _infer_infrastructure(request, ())})

    def test_a_request_with_no_sign_in_is_read_as_before(self):
        for request in NO_SIGN_IN:
            with self.subTest(request):
                self.assertTrue(no_login_requested(request))
                self.assertNotIn('auth_session', {r.kind for r in _infer_infrastructure(request, ())})

    def test_a_request_that_says_both_keeps_the_sign_in(self):
        self.assertFalse(no_login_requested('את התפריט רואים בלי התחברות. אי אפשר להזמין בלי התחברות.'))

    def test_the_line_of_the_approved_brief_decides(self):
        self.assertTrue(no_login_requested('אי אפשר להזמין בלי התחברות\nSign-in: NONE. Do not add login, sessions, or accounts.'))


if __name__ == '__main__':
    unittest.main()
