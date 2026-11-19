"""
User activity: the school's main administrator sees when each person signed in and out and what they
did. Pages opened and forms sent are recorded (never what was typed); nobody else can open the page.
"""
from django.urls import reverse

from security.models import ActivityLog, UserSession
from tenants.middleware import set_current_tenant
from users.models import Staff

from .factories import TenantTestCase, make_admin, make_school, make_student, make_teacher

URL = '/security/activity/'


class UserActivityTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.teacher = make_teacher(self.school, username='ada', full_name='ADA OBI')
        set_current_tenant(self.school)

    def host(self, school=None):
        return super().host(school or self.school)

    def sign_in(self, username, password):
        return self.client.post(reverse('users:staff_login'), {'username': username, 'password': password},
                                HTTP_HOST=self.host(), REMOTE_ADDR='10.1.1.5', HTTP_USER_AGENT='Mozilla/5.0 (Linux; Android 14) Chrome/120')

    def as_admin(self, path=URL, **params):
        self.client.force_login(self.admin)
        return self.client.get(path, params, HTTP_HOST=self.host())

    def test_pages_and_forms_are_recorded_but_not_what_was_typed(self):
        self.client.force_login(self.admin)
        self.client.get('/classes/arms/', HTTP_HOST=self.host())
        self.client.get('/classes/arms/', HTTP_HOST=self.host())                    # reopened at once: one visit
        self.client.post('/classes/arms/', {'action': 'add', 'name': 'Secret Class'}, HTTP_HOST=self.host())
        self.client.get('/static/x.css', HTTP_HOST=self.host())
        rows = list(ActivityLog.objects.filter(user=self.admin).order_by('at'))
        self.assertEqual([r.method for r in rows], ['GET', 'POST'])
        self.assertEqual(rows[0].summary, 'Opened Classes & Arms')
        self.assertEqual(rows[1].summary, 'Pressed “add” on Classes & Arms')
        self.assertNotIn('Secret', ' '.join(r.summary + r.path for r in rows))

    def test_the_overview_lists_who_signed_in_and_what_they_did(self):
        self.sign_in('ada', self._password())
        self.client.get('/my-profile/', HTTP_HOST=self.host())
        page = self.as_admin()
        self.assertContains(page, 'ADA OBI')
        self.assertGreaterEqual(page.context['stats']['signins'], 1)
        row = next(r for r in page.context['rows'] if r['user'] == self.teacher)
        self.assertEqual(row['signins'], 1)
        self.assertGreaterEqual(row['pages'], 1)
        self.assertEqual(row['device'], 'Chrome on Android')

    def _password(self):
        self.teacher.set_password('Ada-pass-123')
        self.teacher.save()
        return 'Ada-pass-123'

    def test_one_persons_timeline(self):
        self.sign_in('ada', self._password())
        self.client.post('/classes/arms/', {'action': 'add', 'name': 'JSS 9'}, HTTP_HOST=self.host())   # refused to a teacher
        page = self.as_admin(user=self.teacher.pk, period='7')
        self.assertContains(page, 'Sign-in sessions')
        self.assertContains(page, 'Signed in')
        self.assertContains(page, 'Chrome on Android')
        self.assertContains(page, 'on Classes &amp; Arms')
        self.assertEqual(page.context['totals']['signins'], 1)
        csv = self.as_admin(user=self.teacher.pk, period='7', csv='1')
        self.assertIn('ada', csv.content.decode())

    def test_filters(self):
        self.client.force_login(self.teacher)
        self.client.get('/my-profile/', HTTP_HOST=self.host())
        student = make_student(self.school, 'A1', 'BOLA ADE')
        self.client.force_login(student.user)
        self.client.get('/my-profile/', HTTP_HOST=self.host())
        names = lambda **p: {r['user'].pk for r in self.as_admin(**p).context['rows']}
        self.assertEqual(names(kind='student'), {student.user.pk})
        self.assertEqual(names(kind='staff'), {self.teacher.pk})
        self.assertEqual(names(q='Ada'), {self.teacher.pk})

    def test_only_the_superuser_can_open_it(self):
        office = make_teacher(self.school, username='office', full_name='OFFICE ADMIN')
        Staff.objects.filter(user=office).update(role='ADMIN')
        for user in (self.teacher, office):
            self.client.force_login(user)
            self.assertEqual(self.client.get(URL, HTTP_HOST=self.host()).status_code, 302)
            self.assertNotContains(self.client.get('/dashboard/', HTTP_HOST=self.host(), follow=True), f'href="{URL}"')
        self.assertContains(self.as_admin('/dashboard/super-admin/'), f'href="{URL}"')

    def test_another_schools_people_are_not_shown(self):
        other = make_school('beta')
        outsider = make_teacher(other, username='out', full_name='OUT SIDER')
        self.client.force_login(outsider)
        self.client.get('/my-profile/', HTTP_HOST=self.host(other))
        set_current_tenant(self.school)
        page = self.as_admin(period='30')
        self.assertNotContains(page, 'OUT SIDER')
        self.assertEqual(self.as_admin(user=outsider.pk).context.get('who'), None)
