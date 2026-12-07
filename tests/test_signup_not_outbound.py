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
MUST_STAY_OUTBOUND += (
    'הרשמה לניוזלטר: שדה אימייל; נשלח ניוזלטר חודשי',
    'Contact: info@x.com — send booking confirmations to customers by email',
    'אימייל: a@b.co.il. כל הזמנה תישלח אליכם במייל',
    'טופס הרשמה עם שדה אימייל, ושליחת עדכון לנרשמים',
    'Booking site with saved bookings. Send a confirmation to the address in the email field.',
    'אתר הזמנות עם מסד נתונים. שדה אימייל בטופס, ואחרי כל הזמנה לשלוח אישור ללקוח.',
    'Newsletter-free site. Email field for guests; dispatch emails? no. Send each guest a confirmation.',
    "Booking site with saved bookings; send a confirmation to each customer's email field value",
    'Restaurant site with saved reservations. Field: email. Send the guest a confirmation after booking.',
    'Restaurant site with saved reservations. Email (field) in the form. Send the guest a confirmation.',
    'אתר עם הזמנות שנשמרות. אימייל -> שליחת אישור ללקוח אחרי כל הזמנה',
    'Booking site with saved bookings. Email-send confirmations to customers.',
    'Booking site with saved bookings. E-mail: yes, send confirmations to customers.',
    'Bookings saved in DB. https://x.com/book is the booking page; email each customer a confirmation and send reminders.',
    'Bookings saved. email field + send confirmation',
    'Email notification:owner@x.com on every booking',
)

MUST_STAY_OUTBOUND += (
    'Signup form with an email field like name@domain.com and send a welcome message to each new member',
    'שדה אימייל בטופס, למשל dana@gmail.com, ושליחת קוד אימות לנרשמים',
    'Email: noreply@shop.com, used to send order receipts to buyers',
    'אימייל: orders@shop.co.il — משמש לשליחת קבלות לקונים',
    'Password reset: email: support@x.com sends the reset link',
    'Sign up to receive weekly deals: email field in the footer',
    'Subscribe form with an email field for the weekly digest',
    'הרשמה לקבלת מבצעים שבועיים: שדה אימייל בתחתית',
    'רוצה שהלקוחות יוכלו לקבל טיפים שבועיים דרך שדה אימייל בדף הבית',
    'Each customer fills an email field; the system sends them a receipt',
    'Notify customers at their email field address when the order ships',
    'שדה אימייל — אליו נשלח אישור הזמנה',
    'Send a confirmation to the email field value, e.g. a@b.com',
    'Email (from: bookings@x.com) — send a confirmation after every booking',
    'Booking confirmations are sent automatically; e-mail - bookings@x.com is the sender',
)

# The reviewer's round-6 probes (abbreviations, glued punctuation, label-as-request, lines, markdown), outbound on main
# and asking to send: read through compile(), which collapses the white space.
MUST_STAY_OUTBOUND_COMPILED = (
    'Booking site with saved bookings. We send e.g. a welcome note to whatever the visitor types in the email field.',
    'Booking site with saved bookings. We send i.e. a receipt to the email field address.',
    'Booking site with saved bookings. Send at 9 a.m. a reminder to the address in the email field.',
    'Booking site with saved bookings. Send a reminder approx. 2 hours before, to the email field value.',
    'Booking site with saved bookings. Send confirmations etc. to the email field address.',
    "Booking site with saved bookings. Send confirmations to Dr. Cohen's email: drcohen@clinic.com",
    'Booking site with saved bookings. Notify the owner, i.e. Mr. Levi, at email: levi@rest.co.il',
    'Booking site with saved bookings. Send No. 1 confirmations from email: no-reply@x.com',
    'Booking site with saved bookings. Send v2. receipts to the email field.',
    'Booking site with saved bookings. Send a confirmation to the guest! Email field is required.',
    'Booking site with saved bookings. Should we send confirmations? Yes, to the email field address.',
    "אתר הזמנות עם מסד נתונים. שליחת אישור לכל לקוח וכו'. לכתובת בשדה אימייל.",
    'אתר הזמנות עם מסד נתונים. שליחת אישור בשעה 9:00 בבוקר וכו׳. אל שדה אימייל של הלקוח.',
    'מערכת של חברת כ.ה. בע"מ. שליחת אישור ללקוח! שדה אימייל בטופס.',
    'מערכת של חברת כהן בע"מ. שליחת קבלה אל: שדה אימייל בטופס',
    'Booking site with saved bookings. Send 2.5 hours before a reminder to the email field address.',
    'Booking site with saved bookings. Send via www.x.com. a reminder to the email field address.',
    'Booking site with saved bookings. See https://x.com/a.b. Send a confirmation to the email field address.',
    'Reservations are stored in a database. The tablet shows a notification for each reservation. Email the daily reservation list to: owner@restaurant.com',
    'Reservations are stored in a database. Each reservation triggers a notification on the tablet. Email booking confirmations to: guest@x.com',
    'Reservations are stored in a database. The kitchen gets a notification. Email a daily summary - owner@rest.com',
    'כל הזמנה נשמרת במסד נתונים ושולחת התראה לטאבלט של המארחת. מייל לרשימת ההזמנות היומית: owner@rest.co.il',
    'כל הזמנה נשמרת במסד נתונים ושולחת התראה לטאבלט. מייל לבעלים: owner@rest.co.il',
    'Orders saved in DB, kitchen notification on screen. Email the owner: owner@shop.com',
    'Orders saved in DB, kitchen notification on screen. Email us at orders@shop.com with each new order',
    'Orders saved in DB, kitchen notification on screen. E-mail every order to: kitchen@shop.com',
    'Bookings saved in DB. POST every new booking to https://hooks.zapier.com/hooks/catch/123/webhook',
    'Bookings saved in DB. Forward every new booking to https://hook.eu1.make.com/webhook-abc',
    'Bookings saved in DB. Every booking goes to our endpoint https://api.rest.com/webhooks/booking',
    'הזמנות נשמרות במסד. כל הזמנה חדשה נשלחת ל-https://hooks.zapier.com/webhook/1',
    'Bookings saved in DB. Every booking is pushed to https://x.com/sms-gateway for the guest',
    'Bookings saved in DB. Subscribers are managed at https://x.com/newsletter/signup',
    'Bookings saved in DB. Booking alerts go to alerts@x.com and newsletter@x.com',
    'Bookings saved in DB. Copy each booking to sms@gateway.com',
    'Bookings saved. Email: a@b.com,send a confirmation to every guest',
    'Bookings saved. אימייל: a@b.co.il,ושליחת אישור לכל אורח',
    'Bookings saved. Contact https://x.com/contact;send confirmation by email field',
    'Bookings saved. Email field→send confirmation',
    'Bookings saved. Email field>send confirmation',
    'Bookings saved. Email:send@x.com—notify every guest by mail',
    'Booking site with saved bookings. Send a confirmation to every guest via [email](mailto:bookings@x.com).',
    'Booking site with saved bookings. Notify guests by [e-mail](https://x.com/mail).',
    'Booking site with saved bookings. [Email us](mailto:a@b.com). Send confirmations to guests.',
    'אתר הזמנות עם מסד נתונים. הרשמה לעדכונים: שדה האימייל בתחתית. כפתור לשליחת האישור.',
    'אתר הזמנות. שדות האימייל והטלפון בטופס. כפתור לשליחת הטופס.',
    'موقع حجوزات. Email: info@x.com. send a confirmation to every customer',
    'מסעדה. Email: info@x.com. שליחת אישור לכל לקוח',
    'מסעדה. אימייל: info@x.com\nשליחת אישור לכל לקוח',
    'Email: info@x.com send a confirmation to every customer',
    'Email: info@x.com, we send a confirmation to every customer',
    'אימייל: info@x.co.il - נשלח אישור לכל לקוח',
    'Email field; we notify each subscriber',
    'Restaurant site with saved reservations\nEmail: hello@rest.com\nWhatsApp button to send the confirmation',
    'Restaurant site with saved reservations\nSend a confirmation to the guest\nEmail field in the form',
    'Restaurant site with saved reservations\nSend the guest a confirmation\nto their email: guest@x.com',
    'Restaurant site with saved reservations\nSend the confirmation\nto the email field',
    'מסעדה עם הזמנות שמורות\nשליחת אישור לאורח\nלכתובת בשדה אימייל',
    'Bookings saved. Receive weekly deals - email: deals@x.com',
    'Bookings saved. Weekly report; email: owner@x.com',
    'Bookings saved. לקבל עדכונים: מייל: hello@x.co.il',
    'Bookings saved. The owner will receive a daily report to email: owner@x.com',
    'Bookings saved. Subscribe: email field in footer. Monthly digest sent to subscribers.',
    'Bookings saved. Send a monthly digest. Subscribe via the email field.',
    'Bookings saved. Mailing list signup: email field in the footer.',
    'Bookings saved. Email field for the mailing list.',
    'Bookings saved. Notifications. Email field.',
    'Bookings saved. Notify. Email: a@b.com',
    'אתר למסעדה. מייל להזמנות: hello@x.co.il. כפתור וואטסאפ לשליחת האישור.',
    'אתר למסעדה. מייל של המסעדה: hello@x.co.il. כפתור וואטסאפ לשליחת האישור.',
    'אתר למסעדה. אימייל (לפניות עסקיות): hello@x.co.il. כפתור וואטסאפ לשליחת האישור.',
    'אתר למסעדה. דוא"ל המסעדה: hello@x.co.il. כפתור וואטסאפ לשליחת האישור.',
    'Restaurant site. Email for reservations: hello@x.com. WhatsApp button to send the confirmation.',
    'Restaurant site. Email (general): hello@x.com. WhatsApp button to send the confirmation.',
    'Restaurant site. Contact email: hello@x.com. WhatsApp button to send the confirmation.',
    'Restaurant site. Email address: hello@x.com. WhatsApp button to send the confirmation.',
    'אתר למסעדה. כפתור וואטסאפ לשליחת האישור https://wa.me/972501234567. אימייל: hello@x.co.il.',
    'Restaurant site. WhatsApp button sends the confirmation via wa.me/972501234567. Email: hello@x.com.',
    'Restaurant site. We send confirmations 24/7. Email: hello@x.com.',
    'Booking site with saved bookings. Send a confirmation... to the address in the email field.',
    'Booking site with saved bookings. Send a confirmation?! to the address in the email field.',
    "אתר הזמנות עם מסד נתונים. שליחת אישור ללקוח וכד'. לכתובת שבשדה אימייל.",
    'אתר הזמנות עם מסד נתונים. שליחת אישור ללקוח בערך. לכתובת שבשדה אימייל.',
    'Booking site with saved bookings. Send a confirmation to the guest (approx. 1 min after). Email field required.',
    'מסעדה עם הזמנות שמורות\nשליחת אישור הזמנה\nאל שדה האימייל של האורח',
    'מסעדה עם הזמנות שמורות\nנשלח אישור\nלכתובת בשדה אימייל',
    'Restaurant with saved reservations\nSend the confirmation\nTo the email field address',
    'Restaurant with saved reservations\nSend the confirmation\n(to the email field address)',
    'Restaurant with saved reservations\nSend the confirmation\n- to the email field address',
    'Restaurant with saved reservations\nWhatsApp button to send the confirmation\nemail: hello@rest.com',
    'אתר למסעדה\nבלי הרשמה\nתפריט, מחירים ושעות\nאימייל: hello@x.co.il\nכפתור וואטסאפ לשליחת האישור',
    'Restaurant site\nNo login\nMenu, prices and hours\nEmail: hello@x.com\nWhatsApp button to send the confirmation',
    'אתר למסעדה\nתפריט, מחירים ושעות\nאימייל: hello@x.co.il\nכפתור וואטסאפ לשליחת האישור',
    'Bookings saved. Email: a@b.com;send a confirmation to every guest',
    'Bookings saved. Email: a@b.com,,send a confirmation',
    'Bookings saved. Email: a@b.com,1 send a confirmation',
    'Orders saved. Email us at orders@shop.com and we send a confirmation',
    'Orders saved; kitchen notification. Email us at orders@shop.com or call',
    'מסעדה؟ Email: info@x.com؟ send a confirmation to every customer',
    'מסעדה עם הזמנות שמורות\nשליחת אישור\nמיד אחרי ההזמנה\nלכתובת בשדה אימייל',
    'Restaurant with saved reservations\nSend the confirmation\nRight after the booking\nTo the email field address',
    'Booking site with saved bookings. Send a confirmation... right after booking... to the email field address.',
    'Booking site with saved bookings. Send a confirmation! Right after booking! To the email field address!',
    'אתר הזמנות. שליחת אישור ללקוח. מיד לאחר ההזמנה. לכתובת שבשדה אימייל.',
    'אתר למסעדה\nצור קשר\nטלפון: 03-1234567\nאימייל: hello@x.co.il\nוואטסאפ: כפתור לשליחת הודעה',
    'Restaurant site\nContact\nPhone: 03-1234567\nEmail: hello@x.com\nWhatsApp: tap to send us a message',
    'אתר למסעדה\nטופס הרשמה לעדכונים: שם ושדה אימייל\nכפתור שליחה',
    'Restaurant site\nFooter signup: one email field\nSubmit button sends the form',
    'אתר למסעדה\nאימייל: hello@x.co.il\nכפתור וואטסאפ לשליחת האישור',
    'אתר למסעדה. אימייל: hello@x.co.il. כפתור וואטסאפ לשליחת האישור.',
    'Restaurant site\r\nSend the confirmation\r\nto the email field address',
    'Restaurant site\nEmail: hello@x.com\nMenu\nSend every guest a confirmation e-mail',
    'אתר למסעדה\nאימייל: hello@x.co.il\nתפריט\nנשלח לכל אורח מייל אישור',
    'Restaurant site. Email field in the form. Menu. Hours. Email the guest a confirmation after booking and notify the owner.',
    'Restaurant site\nEmail field in the form\nMenu\nHours\nNotify the owner of every booking at owner@rest.com',
    'אתר למסעדה\nשדה אימייל בטופס ההזמנה\nתפריט\nשעות\nשליחת התראה לבעלים על כל הזמנה לכתובת owner@rest.co.il',
    'Restaurant site\nEmail: hello@rest.com\nMenu\nHours\nSend each new booking to owner@rest.com',
    "Restaurant site\nEmail: hello@rest.com\nMenu\nHours\nSend each new booking to the owner's inbox",
    'Restaurant site\nEmail field in the form\nMenu\nHours\nNotify the owner of every booking by e-mail at owner@rest.com',
)

# False on main, so they must stay False: a link or an address in the sentence is not a reason to read one more request.
MUST_STAY_NOT_OUTBOUND = (
    'Weekly specials, write to info@x.com. Contact by email',
    'Visitors can receive directions at www.site.co.il or contact us by email',
    'Guests receive a printed menu, see https://site.co.il/menu, questions by email',
    'לקבל הצעת מחיר: https://site.co.il/quote או לפנות במייל',
    'Weekly specials listed at www.site.com/specials. Contact by email',
    'weekly menu at www.site.co.il, contact email',
    'תפריט שבועי מתעדכן באתר www.kemach.co.il, ולשאלות אפשר לכתוב לנו במייל',
    'Receive your voucher at the desk or write to info@x.co.il by email',
    'אפשר לקבל את התפריט בכתובת hello@x.co.il או במייל אחר',
    'מבצע שבועי - פרטים ב-https://x.co.il/deals ובמייל של המסעדה',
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
    # a blank line between: a send request in the same block would make the label part of its chain
    SEND = "\n\nכפתור לשליחת האישור."

    def assertNotOutbound(self, text):
        self.assertFalse(_requires_outbound_delivery(text), text)
        self.assertNotIn("outbound", compiled(text)[0], text)       # compile() collapses the lines first

    def test_contact_label_with_an_address(self):
        for label in ("אימייל: hello@example.co.il", "Email: hello@example.com", "מייל - hello@example.co.il",
                      "E-mail: send@example.com"):
            self.assertNotOutbound(label + self.SEND)

    def test_gaps_of_the_labels(self):
        for text in ("דוא״ל: office@x.co.il", "Email address: hello@x.com", "Email us at hello@x.com",
                     "מייל ליצירת קשר: hello@x.co.il", "**Email:** hello@x.com"):
            self.assertNotOutbound(text + self.SEND)

    def test_a_word_glued_before_the_label_is_not_a_sending_word(self):
        self.assertFalse(_requires_outbound_delivery("sendemail: a@b.com. Contact email for questions."))

    def test_bare_address_and_link(self):
        self.assertNotOutbound("צרו קשר ב-email@example.co.il" + self.SEND)
        self.assertNotOutbound("Contact https://example.com/email-us" + self.SEND)

    def test_mailto_link(self):
        self.assertNotOutbound("כל הכפתורים גם בדף צור קשר, עם אימייל כקישור mailto." + self.SEND)
        self.assertNotOutbound("The email as a link mailto:info@example.com." + self.SEND)

    def test_visitor_signup_field(self):
        self.assertNotOutbound("הרשמה לעדכונים: שדה אימייל אחד בתחתית." + self.SEND)
        self.assertNotOutbound("Footer with one email field." + self.SEND)


class Round6(unittest.TestCase):
    def test_requests_that_main_read_as_outbound_stay_outbound_through_compile(self):
        self.assertGreaterEqual(len(MUST_STAY_OUTBOUND_COMPILED), 100)
        for text in MUST_STAY_OUTBOUND_COMPILED:
            self.assertIn("outbound", compiled(text)[0], text)

    def test_lines_reach_the_check_through_compile(self):
        text = "Restaurant site with saved reservations\nEmail: hello@rest.com\n\nWhatsApp button to send the confirmation"
        self.assertNotIn("outbound", compiled(text)[0])
        self.assertNotIn("email", compiled(text)[1])

    def test_abbreviations_do_not_end_a_sentence(self):
        for text in ("We send e.g. a welcome note to whatever the visitor types in the email field.",
                     "Send at 9 a.m. a reminder to the address in the email field.",
                     "שליחת אישור לכל לקוח וכו'. לכתובת בשדה אימייל.",
                     "שליחת אישור לכל לקוח, לדוג. לכתובת שבשדה אימייל."):
            self.assertTrue(_requires_outbound_delivery("Booking site with saved bookings. " + text), text)

    def test_a_label_is_only_a_label_with_a_closed_list_of_words(self):
        for text in ("Email booking confirmations to: guest@x.com", "E-mail every order to: kitchen@shop.com",
                     "Email a daily summary - owner@rest.com", "מייל לרשימת ההזמנות היומית: owner@rest.co.il"):
            self.assertTrue(_requires_outbound_delivery("Reservations are stored in a database. The tablet shows a "
                                                        "notification for each reservation. " + text), text)

    def test_a_label_with_other_words_is_a_request_even_far_from_any_send_word(self):
        # the label sentence holds no send word of its own; the request is far away, and the label's words are not on
        # the closed list ("Footer: email list of orders: ..."), so the e-mail word stays and the check reads it
        pad = ("Orders are saved in a database.\nThe kitchen screen shows a bell sound, send it to the tablet.\n"
               "Opening hours are on the home page.\nThe menu has prices.\n")
        text = pad + "- Footer: email list of orders: kitchen@shop.com"
        self.assertTrue(_requires_outbound_delivery(text), text)
        self.assertIn("outbound", compiled(text)[0], text)
        self.assertFalse(_requires_outbound_delivery(pad.replace("send", "show") + "- Footer: email list of orders: kitchen@shop.com"))

    def test_a_word_glued_to_an_address_or_link_stays_a_word(self):
        for text in ("Bookings saved. Email: a@b.com,send a confirmation to every guest",
                     "Bookings saved. Email: a@b.co.il,ושליחת אישור לכל אורח",
                     "Bookings saved. Contact https://x.com/contact;send confirmation by email field",
                     "Bookings saved. Email:send@x.com\u2014notify every guest by mail",
                     "Restaurant site\u3002Email: info@x.com\u3002Send a confirmation to every customer"):
            self.assertTrue(_requires_outbound_delivery(text), text)

    def test_a_line_about_not_having_a_login_does_not_take_the_next_line_with_it(self):
        # strip_negated reads across a line end on the collapsed text; the lines are stripped one by one
        for text in ("No login\nSend email confirmations to every customer after booking; bookings saved in a database.",
                     "אתר למסעדה\nבלי הרשמה\nשליחת אישור במייל לכל לקוח"):
            self.assertIn("outbound", compiled(text)[0], text)

    def test_the_neighbouring_sentence_decides_too(self):
        # a send request in the sentence before or after makes the label or field part of it (errs toward outbound)
        for text in ("Restaurant with saved reservations\nWhatsApp button to send the confirmation\nemail: hello@rest.com",
                     "מסעדה עם הזמנות שמורות\nשליחת אישור לאורח\nלכתובת בשדה אימייל",
                     "Booking site with saved bookings. Send a confirmation... to the address in the email field.",
                     "Booking site with saved bookings. Send a confirmation?! to the address in the email field.",
                     "אתר הזמנות עם מסד נתונים. שליחת אישור ללקוח וכד'. לכתובת שבשדה אימייל."):
            self.assertIn("outbound", compiled(text)[0], text)

    def test_the_definite_field(self):
        self.assertFalse(_requires_outbound_delivery("הרשמה לעדכונים: שדה האימייל בתחתית.\n\nכפתור לשליחת האישור."))

    def test_a_word_inside_an_address_or_link_still_counts(self):
        for text in ("Bookings saved in DB. Booking alerts go to alerts@x.com and newsletter@x.com",
                     "Bookings saved in DB. Every booking is pushed to https://x.com/sms-gateway for the guest",
                     "Bookings saved in DB. Copy each booking to sms@gateway.com"):
            self.assertTrue(_requires_outbound_delivery(text), text)


class Round8(unittest.TestCase):
    def test_a_request_with_an_address_or_an_inbox_is_a_request_to_send_mail(self):
        for text in ("Restaurant site\nNotify the owner of every booking at owner@rest.com",
                     "Restaurant site\nEmail: hello@rest.com\nMenu\nHours\nSend each new booking to owner@rest.com",
                     "Restaurant site\nEmail: hello@rest.com\nMenu\nHours\nSend each new booking to the owner's inbox",
                     "אתר למסעדה\nשדה אימייל בטופס ההזמנה\nתפריט\nשעות\nשליחת התראה לבעלים על כל הזמנה לכתובת owner@rest.co.il",
                     "Restaurant site\nEmail field in the form\nMenu\nHours\nNotify the owner of every booking by e-mail at owner@rest.com",
                     "אתר למסעדה\nשליחת התראה לבעלים על כל הזמנה לתיבת דואר של המסעדה",
                     "אתר למסעדה\nשליחת עדכון לכל נרשם לתיבה שלו"):
            self.assertTrue(_requires_outbound_delivery(text), text)
            self.assertIn("outbound", compiled(text)[0], text)

    def test_an_address_that_is_no_address_or_is_ours_asks_for_nothing(self):
        for text in ("Restaurant site\nan @mention in the note notifies a person",
                     "הבנתי: מספרה בחיפה עם הזמנת תור. אפשר לשלוח לנו הודעה ב-WhatsApp או ל-info@barber.co.il",
                     "Restaurant site\nSend us a message at hello@rest.com"):
            self.assertFalse(_requires_outbound_delivery(text), text)

    def test_a_request_reaches_through_the_lines_that_follow_it(self):
        for text in ("מסעדה עם הזמנות שמורות\nשליחת אישור\nמיד אחרי ההזמנה\nלכתובת בשדה אימייל",
                     "Restaurant with saved reservations\nSend the confirmation\nRight after the booking\nTo the email field address",
                     "Booking site with saved bookings. Send a confirmation... right after booking... to the email field address.",
                     "Booking site with saved bookings. Send a confirmation! Right after booking! To the email field address!",
                     "אתר הזמנות. שליחת אישור ללקוח. מיד לאחר ההזמנה. לכתובת שבשדה אימייל."):
            self.assertIn("outbound", compiled(text)[0], text)

    def test_a_request_reaches_back_to_the_field_or_label_two_lines_above_it(self):
        for text in ("אתר למסעדה עם הזמנות שמורות\nשדה אימייל בטופס\nמיד אחרי ההזמנה\nשליחת אישור ללקוח",
                     "Restaurant with saved reservations\nThe email field of the form\nright after the booking\nSend the confirmation to the guest"):
            self.assertIn("outbound", compiled(text)[0], text)

    def test_a_request_does_not_reach_forward_over_a_blank_line_or_a_label_line(self):
        for text in ("Restaurant site\nSend the confirmation\n\nEmail field in the form",
                     "Restaurant site\nSend the confirmation\nPhone: 03-1234567\nEmail field in the form"):
            self.assertNotIn("outbound", compiled(text)[0], text)

    def test_the_chain_stops_at_a_blank_line_and_at_a_label_line(self):
        for text in ("אתר למסעדה\nאימייל: hello@x.co.il\n\nכפתור וואטסאפ לשליחת האישור",
                     "אתר למסעדה\nאימייל: hello@x.co.il\nטלפון: 03-1234567\nכפתור וואטסאפ לשליחת האישור",
                     "Restaurant site\nFooter: one email field\n\nSubmit button sends the form",
                     "אתר למסעדה\nאימייל: hello@x.co.il.\n\nכפתור וואטסאפ לשליחת האישור"):
            self.assertNotIn("outbound", compiled(text)[0], text)

    def test_a_line_that_starts_with_the_mail_word_and_three_words_is_a_label(self):
        for label in ("מייל להזמנות", "מייל של המסעדה", "Email for bookings", "Email for table bookings"):
            text = "Restaurant with saved reservations\n" + label + ": hello@rest.com\n\nWhatsApp button to send the confirmation"
            self.assertNotIn("outbound", compiled(text)[0], text)

    def test_a_negation_alone_on_a_line_negates_the_next_line(self):
        for text in ("אתר למסעדה עם הזמנות שמורות\nבלי\nשליחת מיילים ללקוחות",
                     "Restaurant with saved reservations\nNo\nemail notifications to customers",
                     "Restaurant with saved reservations\nWithout:\n- email notifications\n- payments",
                     "אתר למסעדה עם הזמנות שמורות\nללא:\n- שליחת מיילים\n- תשלום"):
            self.assertNotIn("outbound", compiled(text)[0], text)
        self.assertIn("outbound", compiled("Restaurant with saved reservations\nNo login\nSend email confirmations to every customer")[0])


class NoNewOutbound(unittest.TestCase):
    def test_a_link_or_address_never_makes_a_text_outbound_that_main_read_as_not(self):
        for text in MUST_STAY_NOT_OUTBOUND:
            self.assertFalse(_requires_outbound_delivery(text), text)
            self.assertNotIn("outbound", compiled(text)[0], text)

    def test_a_long_token_is_read_in_linear_time(self):
        # the ratio of two sizes, not a clock limit: a slow shared runner scales both sizes alike
        import time

        def best(text):
            runs = []
            for _ in range(2):
                t0 = time.perf_counter()
                _requires_outbound_delivery(text)
                runs.append(time.perf_counter() - t0)
            return min(runs)

        for make in (lambda n: "email-" * n + "@", lambda n: "a" * (6 * n), lambda n: "email:" * n, lambda n: ".!?" * (2 * n), lambda n: "?." * (3 * n), lambda n: "..." * (2 * n),
                     lambda n: "a:" * (3 * n)):
            small, large = best(make(2000)), best(make(8000))      # four times the text
            self.assertLess(large, max(small, 0.002) * 9, (make(1)[:8], small, large))   # linear ~4, quadratic ~16
        t0 = time.perf_counter()
        ProductArchitect().compile("Booking site. " + "a" * 63000, project_id="prj_signup", contract_version=1)
        self.assertLess(time.perf_counter() - t0, 10.0)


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
