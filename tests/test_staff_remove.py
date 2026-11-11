"""
Editing and removing staff (school administrators): removing closes the account and takes the person off
staff lists and their classes, but keeps their records; they can be brought back; deleting permanently
erases them and needs the username typed to confirm.
"""
from security.models import AuditEvent
from tenants.middleware import set_current_tenant
from users.models import Class, Staff, StaffSubjectClass, Subject, User

from .factories import TenantTestCase, make_admin, make_class, make_school, make_teacher


class StaffRemoveTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        set_current_tenant(self.school)
        self.user = make_teacher(self.school, username='t.musa', full_name='Musa Bello')
        self.staff = Staff.objects.get(user=self.user)
        self.jss = make_class(self.school, 'JSS 1A')
        self.jss.form_teachers.add(self.staff)
        maths = Subject.objects.create(tenant=self.school, name='Mathematics')
        StaffSubjectClass.objects.create(tenant=self.school, staff=self.staff, subject=maths, school_class=self.jss)

    def post(self, path, data, user=None):
        self.client.force_login(user or self.admin)
        return self.client.post(path, data, HTTP_HOST=self.host(self.school), follow=True)

    def get(self, path, user=None):
        self.client.force_login(user or self.admin)
        return self.client.get(path, HTTP_HOST=self.host(self.school), follow=True)

    def test_the_buttons_are_on_staff_logins(self):
        page = self.get('/staff/logins/')
        self.assertContains(page, f'href="/staff/{self.staff.pk}/edit/"')
        self.assertContains(page, f'href="/staff/{self.staff.pk}/delete/"')

    def test_edit_details(self):
        page = self.post(f'/staff/{self.staff.pk}/edit/', {'full_name': 'Musa Bello Kano', 'role': 'ACCOUNT',
                                                           'username': 'm.kano', 'email': 'm.kano@example.com',
                                                           'phone': '0803 111 2222'})
        self.assertContains(page, 'details are saved')
        self.staff.refresh_from_db()
        self.user.refresh_from_db()
        self.assertEqual((self.staff.full_name, self.staff.role, self.user.username, self.user.email),
                         ('MUSA BELLO KANO', 'ACCOUNT', 'm.kano', 'm.kano@example.com'))
        self.assertEqual(self.staff.record.phone, '0803 111 2222')
        make_teacher(self.school, username='taken', full_name='Other')
        page = self.post(f'/staff/{self.staff.pk}/edit/', {'full_name': 'X', 'role': 'TEACHER', 'username': 'taken'})
        self.assertContains(page, 'already taken')

    def test_remove_keeps_records_and_restore_brings_back(self):
        self.assertEqual(self.client.get(f'/staff/{self.staff.pk}/delete/', HTTP_HOST=self.host(self.school)).status_code, 302)
        page = self.get(f'/staff/{self.staff.pk}/delete/')                    # a confirmation page, nothing removed
        self.assertContains(page, 'Remove from staff')
        self.staff.refresh_from_db()
        self.assertIsNone(self.staff.left_on)
        page = self.post(f'/staff/{self.staff.pk}/delete/', {'action': 'remove'})
        self.assertContains(page, 'has been removed')
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)                                  # cannot sign in
        self.assertFalse(Staff.objects.filter(pk=self.staff.pk).exists())       # off every staff list
        self.assertTrue(Staff.everyone.filter(pk=self.staff.pk).exists())       # but kept
        self.assertFalse(StaffSubjectClass.objects.filter(staff_id=self.staff.pk).exists())
        self.assertFalse(Class.objects.get(pk=self.jss.pk).form_teachers.exists())
        self.assertContains(page, 'Removed staff (1)')
        self.assertTrue(AuditEvent.objects.filter(summary__contains='removed from staff').exists())
        self.client.logout()
        self.assertFalse(self.client.login(username='t.musa', password='teach-pass-1'))
        page = self.post(f'/staff/{self.staff.pk}/delete/', {'action': 'restore'})
        self.assertContains(page, 'is back on the staff list')
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)
        self.assertTrue(Staff.objects.filter(pk=self.staff.pk).exists())

    def test_delete_permanently_needs_the_username(self):
        page = self.post(f'/staff/{self.staff.pk}/delete/', {'action': 'delete', 'confirm_username': 'wrong'})
        self.assertContains(page, 'type the username exactly')
        self.assertTrue(Staff.everyone.filter(pk=self.staff.pk).exists())
        page = self.post(f'/staff/{self.staff.pk}/delete/', {'action': 'delete', 'confirm_username': 't.musa'})
        self.assertContains(page, 'deleted permanently')
        self.assertFalse(Staff.everyone.filter(pk=self.staff.pk).exists())
        self.assertFalse(User.objects.filter(username='t.musa').exists())

    def test_safeguards(self):
        admin_staff = Staff.objects.create(tenant=self.school, user=self.admin, full_name='Head', role='ADMIN')
        page = self.post(f'/staff/{admin_staff.pk}/delete/', {'action': 'remove'})
        self.assertContains(page, 'cannot remove or delete your own account')
        other = make_teacher(self.school, username='t.other', full_name='Other Teacher')
        page = self.post(f'/staff/{self.staff.pk}/delete/', {'action': 'remove'}, user=other)
        self.assertNotContains(page, 'has been removed')
        self.staff.refresh_from_db()
        self.assertIsNone(self.staff.left_on)
