"""2026-12-06: an e-mail signup field and a contact address are not outbound delivery.

Production builds bld_1fbc7773e2b64cb594189abe4ddf4d79 and bld_5ec116055c92465ba340cbe1d9a3cde4 (project
prj_ew8oU7NcHpnytw) stopped with `outbound=NOT_CONFIGURED`. Root cause: _requires_outbound_delivery matched the channel
word "אימייל" (contact line) and the action word "שליחת" ("וואטסאפ לשליחת האישור") anywhere in the whole brief.
BRIEF holds the owner's brief verbatim for the sections that matter (sections 1, 2, 4, 6, 7)."""
import unittest

from omni_prod.product_architect import ProductArchitect, _infer_infrastructure, _requires_outbound_delivery

BRIEF = 'אתר מסעדה חלבית כשרה — "קמח וחמאה"\n\n1. העסק\nשם: קמח וחמאה — מסעדה חלבית כשרה.\nכתובת: דיזנגוף 118, תל אביב.\nטלפון: 03-524-0148. וואטסאפ: 050-524-0148.\nאימייל: hello@kemach-vehemah.co.il\nשעות: א׳–ה׳ 08:00–23:00 · ו׳ 08:00–15:00 · מוצ״ש משעה אחרי צאת השבת עד 24:00.\n\n2. שפה ועיצוב\nנייד קודם. בלי התחברות ובלי הרשמה לגולשים.\n\n4. כפתורי פעולה (חייבים לעבוד באמת)\n- חייג עכשיו: קישור tel:+97235240148\n- וואטסאפ: https://wa.me/972505240148?text=שלום, אשמח להזמין שולחן ב"קמח וחמאה"\nכל הכפתורים גם בדף "צור קשר", עם אימייל כקישור mailto.\n\n6. הזמנת שולחן (חייבת לעבוד באמת)\nשדות: תאריך, שעה, מספר סועדים (1–12), שם, טלפון, הערות (כיסא תינוק, נגישות).\nאחרי שליחה: מסך אישור עם פרטי ההזמנה, מספר הזמנה וכפתור וואטסאפ לשליחת האישור.\nההזמנות נשמרות במסד נתונים אמיתי.\n\n7. שאר הדפים\n- צור קשר: טופס, כל כפתורי הפעולה, כתובת, מפה, שעות.\n- הרשמה לעדכונים: שדה אימייל אחד בתחתית.\n'


class SignupIsNotOutbound(unittest.TestCase):
    def test_the_real_brief_needs_no_outbound(self):
        self.assertFalse(_requires_outbound_delivery(BRIEF))
        self.assertNotIn("outbound", {r.kind for r in _infer_infrastructure(BRIEF, ())})

    def test_the_build_contract_has_no_outbound(self):
        contract = ProductArchitect().compile(BRIEF, project_id="prj_signup", contract_version=1)
        self.assertNotIn("outbound", {r.kind for r in contract.infrastructure})

    def test_explicit_sending_stays_outbound(self):
        for text in (BRIEF + "\nכל נרשם יקבל מייל אישור: נשלח לו מייל אוטומטי.",
                     BRIEF + "\nשליחת ניוזלטר חודשי לנרשמים.",
                     "We send an email to every customer after booking.",
                     "הרשמה לעדכונים: שדה אימייל אחד בתחתית. להתריע בהודעת SMS על כל הזמנה."):
            self.assertTrue(_requires_outbound_delivery(text), text)


if __name__ == "__main__":
    unittest.main()
