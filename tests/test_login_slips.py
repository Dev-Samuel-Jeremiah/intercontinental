"""
Students › Login Slips: per class, an ID-card-sized slip for each child with the student's and the parent's portal
login, ten to an A4 page, to print or download as a PDF. Only staff who may issue passwords can open it.
"""
from unittest import mock

from tenants.middleware import set_current_tenant
from users.models import Student

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student, make_teacher


class LoginSlipTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.teacher = make_teacher(self.school, username='tolu', full_name='TOLU ADE')
        self.jss1 = make_class(self.school, 'JSS 1')
        self.ada = make_student(self.school, 'A/001', full_name='ADA OBI', school_class=self.jss1,
                                student_password='stud-ada-1', parent_password='par-ada-1')
        self.ben = make_student(self.school, 'A/002', full_name='BEN EZE', school_class=self.jss1,
                                parent_password='')
        self.other = make_student(self.school, 'B/001', full_name='CHI OKO', school_class=make_class(self.school, 'JSS 2'))

    def get(self, path, user=None):
        self.client.force_login(user or self.admin)
        return self.client.get(path, HTTP_HOST=self.host(self.school))

    def test_a_slip_per_child_in_the_class(self):
        page = self.get(f'/students/login-slips/?class={self.jss1.pk}')
        self.assertContains(page, 'ADA OBI')
        self.assertContains(page, 'stud-ada-1')
        self.assertContains(page, 'par-ada-1')
        self.assertContains(page, 'Ask the school office')            # Ben's parent has no password yet
        self.assertNotContains(page, 'CHI OKO')                        # another class
        self.assertContains(page, 'class="ls-card"', count=2)
        self.assertContains(page, 'Download PDF')

    def test_nothing_until_a_class_is_chosen(self):
        page = self.get('/students/login-slips/')
        self.assertContains(page, 'Choose a class to see its login slips')
        self.assertNotContains(page, 'class="ls-card"')

    def test_missing_passwords_can_be_created_without_changing_others(self):
        self.client.force_login(self.admin)
        self.client.post('/students/login-slips/', {'action': 'fill', 'class': self.jss1.pk},
                         HTTP_HOST=self.host(self.school))
        set_current_tenant(self.school)
        self.assertTrue(Student.objects.get(pk=self.ben.pk).parent_term_password)
        ada = Student.objects.select_related('user').get(pk=self.ada.pk)
        self.assertEqual((ada.user.term_password, ada.parent_term_password), ('stud-ada-1', 'par-ada-1'))

    def test_pdf_download(self):
        with mock.patch('lms_project.pdf.html_to_pdf', return_value=b'%PDF-1.4 slips') as make:
            r = self.get(f'/students/login-slips/?class={self.jss1.pk}&download=pdf')
        self.assertEqual(r['Content-Type'], 'application/pdf')
        self.assertIn('login_slips_JSS_1.pdf', r['Content-Disposition'])
        self.assertIn('stud-ada-1', make.call_args[0][0])

    def test_teachers_cannot_see_passwords(self):
        r = self.get(f'/students/login-slips/?class={self.jss1.pk}', user=self.teacher)
        self.assertEqual(r.status_code, 302)
