"""
Staff Logins: school administrators see every staff member's username and the password the office gave
them while it still works; a password a staff member chose is never shown; new passwords can be issued.
"""
from security.models import AuditEvent
from users import staff_logins as svc
from users.models import Staff, User

from .factories import TenantTestCase, make_admin, make_school, make_teacher

PAGE = '/staff/logins/'


class StaffLoginsTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.teacher = make_teacher(self.school, username='t.musa', full_name='Musa Bello')
        self.staff = Staff.objects.get(user=self.teacher)

    def get(self, user=None, **params):
        self.client.force_login(user or self.admin)
        return self.client.get(PAGE, params, HTTP_HOST=self.host(self.school), follow=True)

    def post(self, data, user=None):
        self.client.force_login(user or self.admin)
        return self.client.post(PAGE, data, HTTP_HOST=self.host(self.school), follow=True)

    def test_only_administrators(self):
        page = self.get(self.teacher)
        self.assertNotContains(page, 'Staff <em>logins</em>')
        self.assertContains(self.get(), 'Staff <em>logins</em>')
        self.assertContains(self.get(), 'href="/staff/logins/"')              # in the administrator's menu
        self.post({'staff_id': self.staff.pk}, user=self.teacher)
        self.teacher.refresh_from_db()
        self.assertEqual(self.teacher.term_password, '')

    def test_issue_a_password_see_it_and_sign_in_with_it(self):
        page = self.get()
        self.assertContains(page, 't.musa')
        self.assertContains(page, 'Not on record')
        page = self.post({'staff_id': self.staff.pk})
        self.teacher.refresh_from_db()
        password = self.teacher.term_password
        self.assertEqual(len(password), 10)
        self.assertContains(page, f'New password for MUSA BELLO (t.musa): {password}')
        self.assertContains(self.get(), f'data-copy="{password}"')
        self.assertTrue(User.objects.get(pk=self.teacher.pk).check_password(password))   # it really works
        self.assertTrue(AuditEvent.objects.filter(summary__contains='New password issued for staff t.musa').exists())

    def test_a_password_the_staff_member_chose_stays_private(self):
        password = svc.issue(self.teacher)
        self.teacher.set_password('my-own-secret-99')
        self.teacher.save()
        page = self.get()
        self.assertNotContains(page, password)
        self.assertNotContains(page, 'my-own-secret-99')
        self.teacher.refresh_from_db()
        self.assertEqual((self.teacher.term_password, self.teacher.term_password_hash), ('', ''))   # forgotten

    def test_many_at_once_and_ask_to_change(self):
        other = make_teacher(self.school, username='a.ade', full_name='Ade Bisi')
        page = self.post({'pick': [self.staff.pk, Staff.objects.get(user=other).pk], 'must_change': '1', 'bulk': '1'})
        self.assertContains(page, 'New passwords issued for 2 staff')
        for u in (self.teacher, other):
            u.refresh_from_db()
            self.assertTrue(u.term_password)
            self.assertTrue(u.must_change_password)
        self.assertContains(page, 'Will choose their own at next sign-in', count=2)

    def test_administrator_accounts_are_not_reset_here(self):
        admin_staff = Staff.objects.create(tenant=self.school, user=self.admin, full_name='Head Admin', role='ADMIN')
        before = self.admin.password
        self.post({'staff_id': admin_staff.pk})
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.password, before)
        self.assertContains(self.get(), 'Administrator account')

    def test_a_password_set_when_creating_staff_is_kept(self):
        page = self.post({})                                                    # nothing chosen
        self.assertContains(page, 'Choose at least one staff member')
        self.client.force_login(self.admin)
        self.client.post('/staff/create/', {'username': 'n.new', 'email': 'n@example.com', 'password': 'Start-Here-42',
                                            'is_staff_user': 'on', 'full_name': 'New Person', 'role': 'TEACHER'},
                         HTTP_HOST=self.host(self.school))
        user = User.objects.get(username='n.new')
        self.assertEqual(svc.current(user), 'Start-Here-42')
        self.assertContains(self.get(), 'Start-Here-42')

    def test_search_and_role(self):
        make_teacher(self.school, username='z.zed', full_name='Zainab Zed')
        page = self.get(q='musa')
        self.assertContains(page, '<span class="sl-user">t.musa</span>')
        self.assertNotContains(page, '<span class="sl-user">z.zed</span>')   # not in the list (only in the suggestions)
        self.assertContains(self.get(role='ACCOUNT'), 'No staff match.')
