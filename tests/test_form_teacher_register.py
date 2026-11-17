"""
A form teacher takes the register of their own class without the school-wide "Mark attendance" switch;
the switch (or being an administrator) still covers every class. Other teachers are told why they cannot.
"""
from django.urls import reverse
from django.utils import timezone

from dashboard import access
from tenants.middleware import set_current_tenant
from users.models import Attendance, Staff

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student, make_teacher


class FormTeacherRegisterTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.form_user = make_teacher(self.school, username='formt', full_name='FORM TEACHER')
        self.other_user = make_teacher(self.school, username='othert', full_name='OTHER TEACHER')
        self.mine = make_class(self.school, 'JSS 1A')
        self.theirs = make_class(self.school, 'JSS 2A')
        set_current_tenant(self.school)
        self.form = Staff.objects.get(user=self.form_user)
        self.other = Staff.objects.get(user=self.other_user)
        self.mine.form_teachers.set([self.form])
        self.ada = make_student(self.school, 'A/001', full_name='ADA OBI', school_class=self.mine)
        self.ben = make_student(self.school, 'A/002', full_name='BEN EZE', school_class=self.theirs)
        set_current_tenant(self.school)

    def get(self, user, path, **kw):
        self.client.force_login(user)
        return self.client.get(path, HTTP_HOST=self.host(self.school), **kw)

    def post(self, user, path, data):
        self.client.force_login(user)
        return self.client.post(path, data, HTTP_HOST=self.host(self.school))

    def mark(self, user, cls, student):
        return self.post(user, reverse('users:mark_attendance', args=[cls.pk]),
                         {'date': timezone.localdate().isoformat(), f'status_{student.pk}': 'P'})

    def test_form_teacher_takes_their_own_register_without_the_switch(self):
        self.assertFalse(self.form.can_mark_attendance)
        page = self.get(self.form_user, reverse('users:select_class_mark'))      # one class: straight to it
        self.assertRedirects(page, reverse('users:mark_attendance', args=[self.mine.pk]), fetch_redirect_response=False)
        self.assertEqual(self.get(self.form_user, reverse('users:mark_attendance', args=[self.mine.pk])).status_code, 200)
        self.mark(self.form_user, self.mine, self.ada)
        set_current_tenant(self.school)
        self.assertEqual(Attendance.objects.get(student=self.ada, subject=None).status, 'P')

    def test_but_not_another_class(self):
        page = self.get(self.form_user, reverse('users:mark_attendance', args=[self.theirs.pk]), follow=True)
        self.assertContains(page, 'only for your own class')
        self.mark(self.form_user, self.theirs, self.ben)
        set_current_tenant(self.school)
        self.assertFalse(Attendance.objects.filter(student=self.ben).exists())

    def test_a_teacher_with_no_class_is_told_why(self):
        page = self.get(self.other_user, reverse('users:select_class_mark'), follow=True)
        self.assertContains(page, 'Ask an administrator to make you its form teacher')
        self.assertNotContains(self.get(self.other_user, '/dashboard/teacher/'), reverse('users:select_class_mark'))
        self.assertContains(self.get(self.form_user, '/dashboard/teacher/'), reverse('users:select_class_mark'))

    def test_the_switch_still_opens_every_class(self):
        Staff.objects.filter(pk=self.other.pk).update(can_mark_attendance=True)
        page = self.get(self.other_user, reverse('users:select_class_mark'))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'JSS 2A')
        self.mark(self.other_user, self.theirs, self.ben)
        set_current_tenant(self.school)
        self.assertTrue(Attendance.objects.filter(student=self.ben).exists())

    def test_attendance_shows_in_the_form_teachers_menu(self):
        access.forget(self.form_user, self.school)
        access.forget(self.other_user, self.school)
        self.assertNotIn('users:attendance_home', access.closed_to(self.form_user, self.school, self.form))
        self.assertIn('users:attendance_home', access.closed_to(self.other_user, self.school, self.other))
        self.assertEqual(self.get(self.form_user, reverse('users:attendance_home')).status_code, 200)
