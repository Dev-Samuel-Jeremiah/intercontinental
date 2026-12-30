"""
The school's 30th anniversary (lms_project/anniversary.py): the seal and the caption on the home page, the sign-in
pages, the dashboards, the report cards and the emails, a page to share at /30-years/, all gone after
ANNIVERSARY_UNTIL (or when it is empty).
"""
from datetime import date

from django.core import mail
from django.test import override_settings

from lms_project import anniversary
from tenants.middleware import set_current_tenant

from .factories import TenantTestCase, make_admin, make_school

SEAL = 'images/anniversary/30-dark'
CAPTION = 'Celebrating 30 Years of Excellence'


@override_settings(ANNIVERSARY_UNTIL='2027-12-31')
class AnniversaryTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        set_current_tenant(self.school)
        self.h = self.host(self.school)

    def test_runs_until_the_end_of_2027(self):
        self.assertIsNotNone(anniversary.current(date(2027, 12, 31)))
        self.assertIsNone(anniversary.current(date(2028, 1, 1)))
        with override_settings(ANNIVERSARY_UNTIL=''):
            self.assertIsNone(anniversary.current(date(2027, 1, 1)))

    def test_the_home_page_celebrates_and_shares_well(self):
        page = self.client.get('/', HTTP_HOST=self.h)
        self.assertContains(page, SEAL)
        self.assertContains(page, 'id="anniversary"')
        self.assertContains(page, CAPTION)
        self.assertContains(page, 'images/anniversary/30-share.jpg')     # the picture WhatsApp and Facebook show
        self.assertContains(page, '/30-years/')

    def test_the_sign_in_pages_show_the_seal(self):
        for url in ('/staff/login/', '/parent/login/'):
            page = self.client.get(url, HTTP_HOST=self.h, follow=True)
            self.assertContains(page, 'anniv-seal', msg_prefix=url)
            self.assertContains(page, CAPTION, msg_prefix=url)

    def test_the_page_to_share(self):
        page = self.client.get('/30-years/', HTTP_HOST=self.h)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, anniversary.CELEBRATION['caption'])
        self.assertContains(page, 'og:image')
        self.assertContains(page, 'wa.me')

    def test_the_dashboards_carry_the_badge_and_banner(self):
        self.client.force_login(self.admin)
        page = self.client.get('/dashboard/', HTTP_HOST=self.h, follow=True)
        self.assertContains(page, 'anniv-pill')
        self.assertContains(page, 'id="annivBanner"')

    @override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
    def test_emails_end_with_the_anniversary(self):
        from communications.services import send_email
        ok, _ = send_email('parent@example.com', 'Hello', '<html><body><p>Hi</p></body></html>')
        self.assertTrue(ok)
        html = mail.outbox[-1].alternatives[0][0]
        self.assertIn(CAPTION, html)
        self.assertIn('30-light-240.png', html)
        self.assertLess(html.index(CAPTION), html.index('</body>'))
        self.assertEqual(anniversary.with_band(html), html)                 # never twice

    @override_settings(ANNIVERSARY_UNTIL='2026-01-01')
    def test_after_the_celebration_nothing_shows(self):
        self.assertNotContains(self.client.get('/', HTTP_HOST=self.h), SEAL)
        self.assertRedirects(self.client.get('/30-years/', HTTP_HOST=self.h), '/', fetch_redirect_response=False)
        self.client.force_login(self.admin)
        self.assertNotContains(self.client.get('/dashboard/', HTTP_HOST=self.h, follow=True), 'annivBanner')
        self.assertEqual(anniversary.with_band('<html><body>x</body></html>'), '<html><body>x</body></html>')
