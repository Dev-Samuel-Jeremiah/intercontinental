"""
Staff Logins: tick several staff and remove them (records kept, can be brought back) or delete them permanently
(typing DELETE). Administrator accounts and your own account are never included.
"""
from tenants.middleware import set_current_tenant
from users.models import Staff, User

from .factories import TenantTestCase, make_admin, make_school, make_teacher


class BulkRemoveStaffTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.a = make_teacher(self.school, username='amina', full_name='AMINA BELLO')
        self.b = make_teacher(self.school, username='bayo', full_name='BAYO OKE')
        self.c = make_teacher(self.school, username='chidi', full_name='CHIDI EZE')
        set_current_tenant(self.school)
        self.ids = {u.username: Staff.objects.get(user=u).pk for u in (self.a, self.b, self.c)}
        self.client.force_login(self.admin)

    def post(self, data, **kw):
        return self.client.post('/staff/remove-several/', data, HTTP_HOST=self.host(self.school), **kw)

    def test_the_confirm_page_lists_the_chosen_staff(self):
        admin_staff = Staff.objects.get(user=self.admin).pk if Staff.objects.filter(user=self.admin).exists() else 0
        page = self.post({'pick': [self.ids['amina'], self.ids['bayo'], admin_staff]})
        self.assertContains(page, 'Remove <em>2 staff members</em>')
        self.assertContains(page, 'AMINA BELLO')
        self.assertNotContains(page, 'CHIDI EZE')
        self.assertContains(page, 'Type <b>DELETE</b> to confirm')
        page = self.client.get('/staff/logins/', HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'Remove or delete the chosen staff')

    def test_remove_keeps_the_records(self):
        self.post({'pick': [self.ids['amina'], self.ids['bayo']], 'action': 'remove'})
        set_current_tenant(self.school)
        self.assertEqual(Staff.everyone.filter(pk__in=[self.ids['amina'], self.ids['bayo']], left_on__isnull=False).count(), 2)
        self.assertFalse(User.objects.get(pk=self.a.pk).is_active)
        self.assertIsNone(Staff.objects.get(pk=self.ids['chidi']).left_on)

    def test_delete_needs_the_word_delete(self):
        page = self.post({'pick': [self.ids['amina'], self.ids['bayo']], 'action': 'delete', 'confirm': 'yes'}, follow=True)
        self.assertContains(page, 'Nothing was deleted')
        set_current_tenant(self.school)
        self.assertEqual(Staff.everyone.filter(pk__in=self.ids.values()).count(), 3)
        page = self.post({'pick': [self.ids['amina'], self.ids['bayo']], 'action': 'delete', 'confirm': 'delete'},
                         follow=True)
        self.assertContains(page, '2 staff members and all their records deleted permanently')
        set_current_tenant(self.school)
        self.assertEqual(list(Staff.everyone.filter(pk__in=self.ids.values()).values_list('full_name', flat=True)),
                         ['CHIDI EZE'])
        self.assertFalse(User.objects.filter(pk__in=[self.a.pk, self.b.pk]).exists())

    def test_admins_and_yourself_are_never_included(self):
        own = Staff.objects.filter(user=self.admin).first()
        if own:
            page = self.post({'pick': [own.pk], 'action': 'delete', 'confirm': 'DELETE'}, follow=True)
            self.assertContains(page, 'Tick the staff you want')
            set_current_tenant(self.school)
            self.assertTrue(Staff.everyone.filter(pk=own.pk).exists())
        teacher = self.client_class()
        teacher.force_login(self.c)
        r = teacher.post('/staff/remove-several/', {'pick': [self.ids['amina']], 'action': 'delete', 'confirm': 'DELETE'},
                         HTTP_HOST=self.host(self.school))
        self.assertEqual(r.status_code, 302)
        set_current_tenant(self.school)
        self.assertTrue(Staff.everyone.filter(pk=self.ids['amina']).exists())
