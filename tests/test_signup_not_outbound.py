"""2026-12-06: an e-mail signup field and a contact address are not outbound delivery.

Production builds bld_1fbc7773e2b64cb594189abe4ddf4d79 and bld_5ec116055c92465ba340cbe1d9a3cde4 (project
prj_ew8oU7NcHpnytw) stopped with `outbound=NOT_CONFIGURED`. Root cause: _requires_outbound_delivery matched the channel
word "אימייל" (a contact line) and the action word "שליחת" ("וואטסאפ לשליחת האישור") anywhere in the whole brief.
The fixture is the production prompt, read-only from Neon (project_briefs.brief_json->>'prompt'), 6309 characters."""
import hashlib
import re
import unittest
from pathlib import Path

from omni_prod.product_architect import ProductArchitect, _infer_infrastructure, _requires_outbound_delivery

FIXTURE = Path(__file__).parent / "fixtures" / "restaurant_signup_brief_prj_ew8oU7NcHpnytw.txt"
FIXTURE_SHA256 = "694bca915b5023249ae3c71c2e19ac26b8d440b32c74f0ccd8727fa5b923aa02"
BRIEF = FIXTURE.read_text(encoding="utf-8")


def compiled(text):
    c = ProductArchitect().compile(text, project_id="prj_signup", contract_version=1)
    return {r.kind for r in c.infrastructure}, set(c.required_integrations)


class ProductionBrief(unittest.TestCase):
    def test_fixture_is_the_production_prompt(self):
        self.assertEqual(hashlib.sha256(FIXTURE.read_bytes()).hexdigest(), FIXTURE_SHA256)

    def test_the_real_brief_needs_no_outbound(self):
        self.assertFalse(_requires_outbound_delivery(BRIEF))
        self.assertNotIn("outbound", {r.kind for r in _infer_infrastructure(BRIEF, ())})

    def test_the_build_contract_has_no_outbound(self):
        kinds, integrations = compiled(BRIEF)
        self.assertNotIn("outbound", kinds)
        self.assertNotIn("email", integrations)

    def test_only_newlines_separate_the_lines(self):
        # no section numbers and no full stops: nothing but the line breaks keeps "אימייל:" apart from "לשליחת האישור"
        plain = "\n".join(re.sub(r"^\d+\.\s*", "", l).rstrip(".") for l in BRIEF.split("\n"))
        kinds, integrations = compiled(plain)
        self.assertNotIn("outbound", kinds)
        self.assertNotIn("email", integrations)

    def test_a_line_break_separates_a_contact_line_from_a_confirmation(self):
        # no full stop anywhere: only the line break keeps the contact line apart from the button text
        text = "אתר מסעדה עם הזמנת שולחן, ההזמנות נשמרות במסד נתונים\nאימייל: hello@example.co.il\nכפתור וואטסאפ לשליחת האישור"
        self.assertFalse(_requires_outbound_delivery(text))
        kinds, integrations = compiled(text)
        self.assertNotIn("outbound", kinds)
        self.assertNotIn("email", integrations)

    def test_an_address_or_link_never_makes_a_channel_or_a_sending_word(self):
        for text in ("Email: send@example.com", "Email: info@example.com, https://example.com/notify-us",
                     "אימייל: notify@kemach.co.il\nהרשמה לעדכונים: שדה אחד."):
            self.assertFalse(_requires_outbound_delivery(text), text)


class ExplicitSendingStaysOutbound(unittest.TestCase):
    def assertOutbound(self, text):
        self.assertTrue(_requires_outbound_delivery(text), text)
        kinds, integrations = compiled(text)
        self.assertIn("outbound", kinds, text)

    def test_same_sentence(self):
        self.assertOutbound("Restaurant booking site; bookings saved in a database. We send an email to every customer after booking.")
        self.assertOutbound("הרשמה לעדכונים: שדה אימייל אחד בתחתית. להתריע בהודעת SMS על כל הזמנה.")

    def test_next_sentence_points_back(self):
        self.assertOutbound("Restaurant booking site. Bookings are saved in a database. After booking, we send a confirmation. "
                            "It goes to the customer's email.")
        self.assertOutbound("Restaurant booking site; bookings saved in a database. Notify the owner of every booking! "
                            "By email, please.")
        self.assertOutbound("אתר הזמנת שולחנות למסעדה, ההזמנות נשמרות במסד נתונים. אחרי כל הזמנה נשלח ללקוח אישור. "
                            "האישור מגיע לתיבת המייל שלו.")

    def test_list_under_a_heading_line(self):
        self.assertOutbound("אתר להזמנת שולחנות במסעדה. ההזמנות נשמרות במסד נתונים.\nהתראות:\n- מייל ללקוח כשההזמנה מאושרת\n")
        self.assertOutbound("Booking site with saved bookings\nNotifications:\n- email to the customer when a booking is approved\n")

    def test_brief_with_a_real_request_added_to_it(self):
        self.assertOutbound(BRIEF + "\nכל נרשם יקבל מייל אישור: נשלח לו מייל אוטומטי.")
        self.assertOutbound(BRIEF + "\nשליחת ניוזלטר חודשי לנרשמים.")


if __name__ == "__main__":
    unittest.main()
