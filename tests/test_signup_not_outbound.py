"""2026-12-06: an e-mail signup field and a contact address are not outbound delivery.

Production builds bld_1fbc7773e2b64cb594189abe4ddf4d79 and bld_5ec116055c92465ba340cbe1d9a3cde4 (project
prj_ew8oU7NcHpnytw) stopped with `outbound=NOT_CONFIGURED`. Root cause: _requires_outbound_delivery matched the channel
word "אימייל" (a contact line) and the action word "שליחת" ("וואטסאפ לשליחת האישור") anywhere in the whole brief.
The fix removes the e-mail words that only label an address, a mailto link or a visitor's field, then reads the rest as
before. The fixture is the production prompt, read-only from Neon (project_briefs.brief_json->>'prompt')."""
import hashlib
import unittest
from pathlib import Path

from omni_prod.product_architect import ProductArchitect, _requires_outbound_delivery

FIXTURE = Path(__file__).parent / "fixtures" / "restaurant_signup_brief_prj_ew8oU7NcHpnytw.txt"
FIXTURE_SHA256 = "694bca915b5023249ae3c71c2e19ac26b8d440b32c74f0ccd8727fa5b923aa02"
BRIEF = FIXTURE.read_text(encoding="utf-8")

# Explicit requests to send, each outbound on main before this change (the reviewer's differential, 2026-12-06).
MUST_STAY_OUTBOUND = (
    'Restaurant booking site; bookings are saved in a database. After each booking the system sends a confirmation. The customer gets it by email.',
    'Clinic appointment app with saved appointments. Send a reminder to every patient the day before. Use email for this.',
    'אתר הזמנת שולחנות למסעדה, ההזמנות נשמרות במסד נתונים. אחרי כל הזמנה נשלח אישור ללקוח. הלקוח מקבל אותו במייל.',
    'Booking site with saved bookings\nNotifications:\n- booking approved\n- email the customer',
    'Booking site with saved bookings\n## Notifications\n- Email the customer when a booking is approved',
    'Booking site with saved bookings\n**Notifications:**\n- email to the customer when a booking is approved',
    'אתר להזמנת שולחנות, ההזמנות נשמרות במסד נתונים\n**התראות:**\n- מייל ללקוח כשההזמנה מאושרת',
    'אתר להזמנת שולחנות, ההזמנות נשמרות במסד נתונים\nהתראות\n- מייל ללקוח כשההזמנה מאושרת',
    'Booking site with saved bookings\nNotifications:\nEmail to the customer when a booking is approved',
    'Booking site with saved bookings. Notify the customer (e.g. by email) when a booking is approved.',
    'Booking site with saved bookings. Notify the customer, e.g. by email, when a booking is approved.',
    "Booking site with saved bookings. Send confirmations etc. to each customer's email.",
    'Booking site with saved bookings. Send the owner a daily summary at 9 a.m. by email.',
    'Booking site with saved bookings.\nSend a confirmation to every customer.\nChannel: email.',
    'Booking site with saved bookings; when approved send a confirmation -> email',
    "Booking site with saved bookings: on approval, send a confirmation\nto the customer's email address",
    'אתר הזמנות עם מסד נתונים. שליחת אישור ללקוח לאחר כל הזמנה. ערוץ: מייל.',
    'Booking site with saved bookings. Email notifications: yes.',
    'Booking site with saved bookings.\nEmail:\n- send a confirmation to every customer',
    'Booking site with saved bookings.\n1. Notifications\n   Email the customer when a booking is approved.',
    "Booking site with saved bookings. We want to send booking confirmations! Customers' email addresses are collected in the form.",
    'Shop with orders saved in a database. Order receipts are sent automatically. Each receipt goes to the buyer by e-mail.',
    'Shop with orders saved in a database. Send each buyer an order receipt.\n\nReceipt delivery: e-mail.',
)


def compiled(text):
    c = ProductArchitect().compile(text, project_id="prj_signup", contract_version=1)
    return {r.kind for r in c.infrastructure}, set(c.required_integrations)


class ProductionBrief(unittest.TestCase):
    def test_fixture_is_the_production_prompt(self):
        self.assertEqual(hashlib.sha256(FIXTURE.read_bytes()).hexdigest(), FIXTURE_SHA256)

    def test_the_real_brief_needs_no_outbound(self):
        self.assertFalse(_requires_outbound_delivery(BRIEF))

    def test_the_build_contract_has_no_outbound(self):
        kinds, integrations = compiled(BRIEF)
        self.assertNotIn("outbound", kinds)
        self.assertNotIn("email", integrations)

    def test_real_requests_added_to_the_brief_still_need_outbound(self):
        for extra in ("\nשליחת ניוזלטר חודשי לנרשמים.", "\nכל נרשם יקבל מייל אישור: נשלח לו מייל אוטומטי.",
                      "\nNotify the owner of every booking by email."):
            kinds, _ = compiled(BRIEF + extra)
            self.assertIn("outbound", kinds, extra)


class RolesThatAreNotDelivery(unittest.TestCase):
    """Each role needs a sending word nearby, so that only the role stripper keeps the answer False."""
    SEND = "\nכפתור לשליחת האישור."

    def assertNotOutbound(self, text):
        self.assertFalse(_requires_outbound_delivery(text), text)

    def test_contact_label_with_an_address(self):
        for label in ("אימייל: hello@example.co.il", "Email: hello@example.com", "מייל - hello@example.co.il",
                      "E-mail: send@example.com"):
            self.assertNotOutbound(label + self.SEND)

    def test_bare_address_and_link(self):
        self.assertNotOutbound("צרו קשר ב-email@example.co.il" + self.SEND)
        self.assertNotOutbound("Contact https://example.com/email-us" + self.SEND)

    def test_mailto_link(self):
        self.assertNotOutbound("כל הכפתורים גם בדף צור קשר, עם אימייל כקישור mailto." + self.SEND)
        self.assertNotOutbound("The email as a link mailto:info@example.com." + self.SEND)

    def test_visitor_signup_field(self):
        self.assertNotOutbound("הרשמה לעדכונים: שדה אימייל אחד בתחתית." + self.SEND)
        self.assertNotOutbound("Footer with one email field." + self.SEND)


class ExplicitSendingStaysOutbound(unittest.TestCase):
    def test_every_request_that_was_outbound_on_main_still_is(self):
        self.assertGreaterEqual(len(MUST_STAY_OUTBOUND), 16)
        for text in MUST_STAY_OUTBOUND:
            self.assertTrue(_requires_outbound_delivery(text), text)
            self.assertIn("outbound", compiled(text)[0], text)

    def test_a_role_word_next_to_a_real_request_changes_nothing(self):
        for text in ("Contact: email: info@example.com\nSend a confirmation to every customer by email.",
                     "הרשמה לעדכונים: שדה אימייל אחד.\nשלחו ניוזלטר שבועי לנרשמים.",
                     "אימייל כקישור mailto. נשלח ללקוח אישור במייל."):
            self.assertTrue(_requires_outbound_delivery(text), text)


if __name__ == "__main__":
    unittest.main()
