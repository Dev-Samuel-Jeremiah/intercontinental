"""
Administrator permissions: only the super admin (the developer's account) can limit what a school administrator
may open and do — pages (closed, not just hidden), view-only, and no deleting — and give full access back.
"""
from django.test import Client

from dashboard import menu
from security.models import AuditEvent, MenuRule
from tenants.middleware import set_current_tenant
from users.models import Class, Staff, User

from .factories import TenantTestCase, make_admin, make_class, make_school, make_teacher


class AdminPermissionTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.main = make_admin(self.school)                               # the school's main administrator
        self.boss = User.objects.create_user(username='developer', password='x', tenant=self.school,
                                             is_superuser=True, is_staff=True, is_staff_user=True)
        self.t_user = make_teacher(self.school, username='tolu', full_name='TOLU ADE')
        set_current_tenant(self.school)
        Staff.objects.create(user=self.main, tenant=self.school, full_name='HEAD ADMIN', role='ADMIN')
        self.promoted = Staff.objects.get(user=self.t_user)
        self.promoted.role = 'ADMIN'                                        # a teacher made an administrator
        self.promoted.save(update_fields=['role'])
        make_class(self.school, 'JSS 1A')
        set_current_tenant(self.school)

    def as_user(self, user, method, path, data=None, **kw):
        c = Client()
        c.force_login(user)
        return getattr(c, method)(path, data or {}, HTTP_HOST=self.host(self.school), **kw)

    def limit(self, hide=(), **switches):
        offered = {i['name'] for g in menu.sections_for(menu.ADMIN) for i in g['items']}
        data = {'staff': self.promoted.pk, 'allow': sorted(offered - set(hide))}
        data.update({k: '1' for k, v in switches.items() if v})
        return self.as_user(self.boss, 'post', '/security/administrators/', data)

    def test_only_the_super_admin_opens_it(self):
        self.assertEqual(self.as_user(self.main, 'get', '/security/administrators/').status_code, 302)
        self.assertEqual(self.as_user(self.t_user, 'get', '/security/administrators/').status_code, 302)
        page = self.as_user(self.boss, 'get', '/security/administrators/')
        self.assertContains(page, 'TOLU ADE')
        self.assertContains(page, 'HEAD ADMIN')
        self.assertContains(page, 'Full access')
        self.assertContains(self.as_user(self.boss, 'get', f'/security/administrators/?staff={self.promoted.pk}'),
                            'Can make changes')
        # The link is only in the super admin's menu
        self.assertContains(self.as_user(self.boss, 'get', '/dashboard/', follow=True), 'Administrator Permissions')
        self.assertNotContains(self.as_user(self.main, 'get', '/dashboard/', follow=True), 'Administrator Permissions')

    def test_hidden_pages_are_closed_and_others_open(self):
        self.assertEqual(self.as_user(self.t_user, 'get', '/students/all/').status_code, 200)
        self.limit(hide={'users:all_students'}, can_change=True, can_delete=True)
        self.again()
        rule = MenuRule._default_manager.get(staff=self.promoted)
        self.assertEqual((rule.role, rule.limits), ('ADMIN', {}))
        page = self.as_user(self.t_user, 'get', '/students/all/', follow=True)
        self.assertContains(page, 'The super admin has not given you access to that page.')
        self.assertEqual(self.as_user(self.t_user, 'get', '/classes/arms/').status_code, 200)
        # Other administrators are not affected
        self.assertEqual(self.as_user(self.main, 'get', '/students/all/').status_code, 200)
        self.assertTrue(AuditEvent.objects.filter(action='PERMISSIONS').exists())

    def test_their_dashboard_leaves_out_closed_pages(self):
        button = 'class="db-btn pri" href="/settings/"'
        self.assertContains(self.as_user(self.t_user, 'get', '/dashboard/super-admin/'), button)
        self.limit(hide={'school_settings:home', 'security:audit'}, can_change=True, can_delete=True)
        self.again()
        page = self.as_user(self.t_user, 'get', '/dashboard/super-admin/')
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, button)
        self.assertNotContains(page, 'href="/security/audit/"')
        self.assertContains(page, 'Backups &amp; health')                  # what they still have stays
        self.assertContains(self.as_user(self.main, 'get', '/dashboard/super-admin/'), button)   # others unchanged
        # General Settings is closed to them too, not only left out of the menu
        page = self.as_user(self.t_user, 'get', '/settings/', follow=True)
        self.assertContains(page, 'The super admin has not given you access to that page.')
        self.assertEqual(self.as_user(self.main, 'get', '/settings/').status_code, 200)

    def test_unticking_the_school_settings_section_closes_general_settings(self):
        section = {'school_settings:home', 'platform_school:branding', 'platform_school:campuses',
                   'academics:manage_sessions', 'academics:manage_terms'}
        self.limit(hide=section, can_change=True, can_delete=True)
        self.again()
        page = self.as_user(self.t_user, 'get', '/dashboard/super-admin/')
        for gone in ('href="/settings/"', 'href="/account/sections/"', '> Sections</a>'):
            self.assertNotContains(page, gone)

    def test_view_only(self):
        self.limit()                                                       # no switches ticked = view-only
        self.again()
        self.assertEqual(MenuRule._default_manager.get(staff=self.promoted).limits, {'read_only': True})
        self.assertEqual(self.as_user(self.t_user, 'get', '/classes/arms/').status_code, 200)
        page = self.as_user(self.t_user, 'post', '/classes/arms/', {'action': 'add', 'name': 'JSS 3A'}, follow=True)
        self.assertContains(page, 'view-only access')
        self.again()
        self.assertFalse(Class.objects.filter(name='JSS 3A').exists())

    def test_no_deleting(self):
        self.limit(can_change=True)
        self.again()
        self.assertEqual(MenuRule._default_manager.get(staff=self.promoted).limits, {'no_delete': True})
        self.as_user(self.t_user, 'post', '/classes/arms/', {'action': 'add', 'name': 'JSS 3A'})
        self.again()
        cls = Class.objects.get(name='JSS 3A')
        page = self.as_user(self.t_user, 'post', '/classes/arms/', {'action': 'delete', 'class_id': cls.pk}, follow=True)
        self.assertContains(page, 'not allowed you to delete')
        self.again()
        self.assertTrue(Class.objects.filter(pk=cls.pk).exists())

    def test_full_access_again(self):
        self.limit(hide={'users:all_students'})
        self.as_user(self.boss, 'post', '/security/administrators/', {'staff': self.promoted.pk, 'action': 'reset'})
        self.again()
        self.assertFalse(MenuRule._default_manager.filter(staff=self.promoted).exists())
        self.assertEqual(self.as_user(self.t_user, 'get', '/students/all/').status_code, 200)
        # Ticking everything with both switches on also means full access (no rule kept)
        self.limit(can_change=True, can_delete=True)
        self.again()
        self.assertFalse(MenuRule._default_manager.filter(staff=self.promoted).exists())

    def again(self):
        set_current_tenant(self.school)


class AdminAccountTests(TenantTestCase):
    """The Administrator role is a full administrator account, never a teacher account, and never the super admin."""

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.main = make_admin(self.school)
        self.t_user = make_teacher(self.school, username='tolu', full_name='TOLU ADE')
        set_current_tenant(self.school)
        self.staff = Staff.objects.get(user=self.t_user)

    def as_user(self, user, method, path, data=None, **kw):
        c = Client()
        c.force_login(user)
        return getattr(c, method)(path, data or {}, HTTP_HOST=self.host(self.school), **kw)

    def test_promoting_makes_a_full_admin_account_and_demoting_takes_it_away(self):
        self.assertFalse(self.t_user.is_superuser)
        self.assertRedirects(self.as_user(self.t_user, 'get', '/dashboard/'), '/dashboard/teacher/',
                             fetch_redirect_response=False)
        self.as_user(self.main, 'post', '/security/menu/', {'staff': self.staff.pk, 'action': 'account', 'role': 'ADMIN'})
        self.t_user.refresh_from_db()
        self.assertTrue(self.t_user.is_superuser)
        self.assertFalse(self.t_user.is_staff)                             # never the super admin
        self.assertRedirects(self.as_user(self.t_user, 'get', '/dashboard/'), '/dashboard/super-admin/',
                             fetch_redirect_response=False)
        self.assertRedirects(self.as_user(self.t_user, 'get', '/dashboard/teacher/'), '/dashboard/',
                             fetch_redirect_response=False)                # an old bookmark: not the teacher's
        self.assertEqual(self.as_user(self.t_user, 'get', '/staff/logins/').status_code, 200)
        self.assertEqual(self.as_user(self.t_user, 'get', '/security/administrators/').status_code, 302)  # super admin's
        set_current_tenant(self.school)
        self.as_user(self.main, 'post', '/security/menu/', {'staff': self.staff.pk, 'action': 'account', 'role': 'TEACHER'})
        self.t_user.refresh_from_db()
        self.assertFalse(self.t_user.is_superuser)
        self.assertRedirects(self.as_user(self.t_user, 'get', '/dashboard/'), '/dashboard/teacher/',
                             fetch_redirect_response=False)

    def test_school_admins_cannot_open_the_django_admin(self):
        from django.urls import reverse
        self.assertTrue(self.main.is_superuser and not self.main.is_staff)
        self.assertEqual(self.as_user(self.main, 'get', reverse('admin:index')).status_code, 302)

    def test_only_admins_give_the_admin_role(self):
        Staff.objects.filter(pk=self.staff.pk).update(can_create_staff=True)
        page = self.as_user(self.t_user, 'post', '/staff/create/', {
            'username': 'new.admin', 'email': 'na@example.com', 'password': 'Strong-pass-123', 'full_name': 'NEW ADMIN',
            'role': 'ADMIN', 'is_staff_user': 'on'})
        set_current_tenant(self.school)
        self.assertFalse(User.objects.filter(username='new.admin', is_superuser=True).exists())
