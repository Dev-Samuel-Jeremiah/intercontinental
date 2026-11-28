"""Teachers & Classes: each teacher with the classes and subjects they teach and their form classes, or each class
with its form teacher and the teacher of each subject (gaps shown). Administrators only; Excel and CSV downloads."""
from tenants.middleware import set_current_tenant
from users.models import ClassSubject, Staff, StaffSubjectClass, Subject

from .factories import TenantTestCase, make_admin, make_class, make_school, make_teacher


class TeacherClassesTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.u_tolu = make_teacher(self.school, username='tolu', full_name='TOLU ADE')
        self.u_bisi = make_teacher(self.school, username='bisi', full_name='BISI OKE')
        self.jss1, self.jss2 = make_class(self.school, 'JSS 1A'), make_class(self.school, 'JSS 2A')
        set_current_tenant(self.school)
        tolu = Staff.objects.get(user=self.u_tolu)
        maths, english = Subject.objects.create(tenant=self.school, name='Mathematics'), \
            Subject.objects.create(tenant=self.school, name='English')
        for cls in (self.jss1, self.jss2):
            ClassSubject.objects.create(tenant=self.school, school_class=cls, subject=maths)
            ClassSubject.objects.create(tenant=self.school, school_class=cls, subject=english)
            StaffSubjectClass.objects.create(tenant=self.school, staff=tolu, subject=maths, school_class=cls)
        self.jss1.form_teachers.add(tolu)
        self.client.force_login(self.admin)

    def get(self, q=''):
        return self.client.get('/curriculum/teachers-and-classes/' + q, HTTP_HOST=self.host(self.school))

    def test_by_teacher(self):
        page = self.get()
        self.assertContains(page, 'TOLU ADE')
        self.assertContains(page, 'Form teacher · JSS 1A')
        self.assertContains(page, '2 classes')
        self.assertContains(page, 'BISI OKE')
        self.assertContains(page, 'No classes assigned')
        page = self.get('?q=bisi')
        self.assertNotContains(page, 'TOLU ADE')

    def test_by_class_shows_the_gaps(self):
        page = self.get('?view=class')
        self.assertContains(page, 'Form teacher: TOLU ADE')
        self.assertContains(page, 'No teacher')                  # English has nobody
        self.assertContains(page, '<b style="color:#f87171">2</b>', html=False)
        page = self.get(f'?view=class&class={self.jss2.pk}')
        self.assertNotContains(page, 'Form teacher: TOLU ADE')

    def test_downloads_and_access(self):
        r = self.get('?view=class&format=csv')
        self.assertIn('text/csv', r['Content-Type'])
        self.assertIn('NO TEACHER', r.content.decode('utf-8-sig'))
        self.assertIn('spreadsheetml', self.get('?format=xlsx')['Content-Type'])
        self.client.force_login(self.u_tolu)
        self.assertEqual(self.get().status_code, 302)
