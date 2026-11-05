"""
Maintenance mode: a super admin (a superuser who can open the Django admin) turns it on from the
Django admin home page; everyone else, school administrators included, then sees the maintenance
pop-up until it is turned off.
"""
from django.conf import settings
from django.core.cache import cache

from maintenance import services
from maintenance.models import MaintenanceMode
from users.models import User

from .factories import TenantTestCase, make_admin, make_school, make_teacher

ADMIN = '/' + settings.ADMIN_URL


class MaintenanceTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        cache.clear()
        self.school = make_school('alpha')
        self.dev = User.objects.create_user(username='developer', password='dev-pass-1', tenant=self.school,
                                            is_superuser=True, is_staff=True)
        self.school_admin = make_admin(self.school)
        self.teacher = make_teacher(self.school)

    def tearDown(self):
        cache.clear()
        super().tearDown()

    def get(self, path, user=None, **kw):
        if user:
            self.client.force_login(user)
        else:
            self.client.logout()
        return self.client.get(path, HTTP_HOST=self.host(self.school), **kw)

    def switch(self, state, user=None, **extra):
        self.client.force_login(user or self.dev)
        return self.client.post(ADMIN + 'maintenance/switch/', {'state': state, **extra},
                                HTTP_HOST=self.host(self.school), follow=True)

    def test_the_button_is_on_the_admin_home_page_for_the_super_admin(self):
        page = self.get(ADMIN, self.dev)
        self.assertContains(page, 'id="maintenanceSwitch"')
        self.assertContains(page, 'Turn on maintenance mode')

    def test_on_closes_the_site_to_everyone_else_and_off_opens_it(self):
        self.assertEqual(self.get('/').status_code, 200)
        page = self.switch('on', contact_phone='+234 801 234 5678', contact_email='dev@example.com')
        self.assertContains(page, 'Maintenance mode is ON')
        self.assertContains(page, 'Turn off and open the site')
        self.assertTrue(MaintenanceMode.objects.get().is_on)
        for who in (None, self.teacher, self.school_admin):
            with self.subTest(who=getattr(who, 'username', 'visitor')):
                closed = self.get('/', who)
                self.assertEqual(closed.status_code, 503)
                self.assertContains(closed, 'Under maintenance', status_code=503)
                self.assertContains(closed, 'please contact the developer', status_code=503)
                self.assertContains(closed, 'https://wa.me/2348012345678', status_code=503)
                self.assertContains(closed, 'mailto:dev@example.com', status_code=503)
                self.assertEqual(self.get('/dashboard/', who).status_code, 503)
        api = self.get('/notifications/', self.teacher, HTTP_ACCEPT='application/json')
        self.assertEqual(api.json()['maintenance'], True)
        own = self.get('/blog/', self.dev)                                # the super admin still works on the site
        self.assertEqual(own.status_code, 200)
        self.assertContains(own, 'Maintenance mode is ON: only super admins can see the site')
        self.assertEqual(self.get(ADMIN + 'login/').status_code, 200)    # so the admin can sign in to turn it off
        self.assertContains(self.switch('off'), 'The site is open to everyone again')
        self.assertEqual(self.get('/').status_code, 200)
        self.assertNotContains(self.get('/blog/', self.dev), 'Maintenance mode is ON')

    def test_school_administrators_and_staff_cannot_switch_it(self):
        for user in (self.school_admin, self.teacher):
            with self.subTest(user=user.username):
                self.switch('on', user=user)
                self.assertFalse(services.is_on())
                self.assertFalse(MaintenanceMode.objects.filter(is_on=True).exists())
        self.assertNotContains(self.get(ADMIN, self.school_admin, follow=True), 'id="maintenanceSwitch"')
        self.client.force_login(self.dev)
        self.assertEqual(self.client.get(ADMIN + 'maintenance/switch/', HTTP_HOST=self.host(self.school)).status_code, 405)

    def test_the_message_can_be_changed_and_previewed(self):
        self.switch('off', title='Upgrading results', message='Back at 6 pm.')
        m = MaintenanceMode.objects.get()
        self.assertEqual((m.title, m.message, m.is_on), ('Upgrading results', 'Back at 6 pm.', False))
        preview = self.get(ADMIN + 'maintenance/preview/', self.dev)
        self.assertContains(preview, 'Upgrading results')
        self.assertContains(preview, 'Preview: this is what visitors see')
        self.assertIn(self.get(ADMIN + 'maintenance/preview/', self.school_admin).status_code, (302, 403))
        self.switch('off', title='', message='')                          # empty brings the defaults back
        m.refresh_from_db()
        self.assertEqual(m.title, 'We’ll be back soon')
        self.assertIn('contact the developer', m.message)
