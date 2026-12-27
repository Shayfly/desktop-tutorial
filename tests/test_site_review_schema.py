"""The crew reviewer's `failed/schema`: a text it truly read on the page was refused as SEEN_NOT_ON_PAGE, because the
product's own text lost everything between a `<` of code and the next `>`, and Hebrew kept as \\uXXXX was not text."""
import json
import unittest


class TheSchemaFailureOfTheReview(unittest.TestCase):
    """A text the reviewer read on the page was refused when the source had a `<` of code before it and a `>` after it."""

    def test_code_is_not_eaten_as_markup_and_escaped_hebrew_is_text(self):
        from omni_prod.site_content import crew_review as CR
        for name, source in (('a script', 'for(let i=0;i<n;i++){}\nel.textContent="קמח וחמאה"; go=()=>1'),
                             ('python', 'if a < b:\n    title = "קמח וחמאה"\n    def f() -> None: pass'),
                             ('json.dumps', json.dumps({'title': 'קמח וחמאה'}))):
            self.assertTrue(CR._on_page('קמח וחמאה', CR.product_text({'app.py': source})), name)
        self.assertTrue(CR._on_page('קמח וחמאה', CR.product_text({'i.html': '<h1 class="a">קמח <span data-x=1>וחמאה</span></h1>'})))


if __name__ == '__main__':
    unittest.main()
