"""The crew reviewer's `failed/schema`: a text it truly read on the page was refused as SEEN_NOT_ON_PAGE, because the
product's own text lost everything between a `<` of code and the next `>`, and Hebrew kept as \\uXXXX was not text."""
import json
import time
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

    def test_a_quote_the_older_reading_found_is_still_found(self):
        """A script builds markup in pieces: what is between its quotes is not a tag to a strict reading."""
        from omni_prod.site_content import crew_review as CR
        for name, source in (
                ('escaped quotes', 'el.innerHTML="<h1>קמח <b class=\\"x\\">וחמאה</b></h1>"'),
                ('jsx', '<h1>קמח <b className={cls("x")}>וחמאה</b></h1>'),
                ('jsx style', '<h1>קמח <b style={{color:"red"}}>וחמאה</b></h1>'),
                ('f-string', "f'<h1>קמח <b {attrs}>וחמאה</b></h1>'"),
                ('concatenation', "'<h1>קמח <b class=\"x\" '+a+'>וחמאה</b>'"),
                ('jinja', '<h1>קמח <b {% if a %}hidden{% endif %}>וחמאה</b></h1>')):
            self.assertTrue(CR._on_page('קמח וחמאה', CR.product_text({'a.js': source})), name)

    def test_a_long_run_of_unclosed_comments_is_read_in_one_pass(self):
        from omni_prod.site_content import crew_review as CR
        started = time.monotonic()
        CR.norm('<!--' * 30000 + '<' * 100000)
        self.assertLess(time.monotonic() - started, 5)


if __name__ == '__main__':
    unittest.main()
