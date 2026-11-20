"""
The sidebar's arrangement: every link lives in one sensible section with its own name, nobody sees
an empty section, and the main administrator can reach every module.
"""
from django.urls import reverse

from dashboard import menu
from tenants.middleware import set_current_tenant
from users.models import Staff, User

from .factories import TenantTestCase, make_admin, make_school, make_teacher


class SidebarLayoutTests(TenantTestCase):

    def where(self):
        return {i['name']: g['id'] for g in menu.sidebar() for i in g['items']}

    def test_each_link_sits_in_one_section_under_its_own_name(self):
        names = [i['name'] for g in menu.sidebar() for i in g['items']]
        labels = [i['label'] for g in menu.sidebar() for i in g['items']]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(sorted(set(labels)), sorted(labels))

    def test_links_sit_with_their_subject(self):
        where = self.where()
        for name in ('users:create_staff', 'users:import_staff', 'safety:staff_attendance', 'safety:staff_leave'):
            self.assertEqual(where[name], 'grp-hr', name)
        # Every settings page is under Settings: how modules work, and who can open what
        for name in ('safety:staff_hours', 'users:attendance_settings', 'safety:settings', 'admissions:settings',
                     'results:assessment', 'results:grading', 'communications:settings', 'assistant:settings',
                     'payroll:settings', 'welfare:settings', 'facilities:settings'):
            self.assertEqual(where[name], 'grp-module-settings', name)
        for name in ('security:menu_access', 'security:roles', 'security:admin_access'):
            self.assertEqual(where[name], 'grp-access', name)
        for name in ('users:all_students', 'users:register_student', 'users:promote_students', 'curriculum:clubs'):
            self.assertEqual(where[name], 'grp-people', name)
        self.assertEqual(where['users:assign_subjects'], 'grp-classes')
        self.assertEqual(where['family:tickets'], 'grp-family')
        self.assertEqual(where['studentlife:wellbeing'], 'grp-welfare')
        self.assertEqual(where['idcards:gate_scan_log'], 'grp-gate')
        self.assertEqual(where['results:broadsheet'], 'grp-results')

    def test_sections_sit_inside_modules_like_edves(self):
        html = open('dashboard/templates/dashboard/base.html').read()
        modules = html.split('<div class="nav-module')[1:]
        self.assertIn('Academics', modules[1])
        inside = {gid for m in modules for gid in __import__('re').findall(r'id="(grp-[\w-]+)"', m)}
        every = {g['id'] for g in menu.sidebar()} | menu.PORTAL_GROUPS
        self.assertEqual(every - inside, {'grp-main'})                  # Home stays as plain links on top
        finance = next(m for m in modules if 'id="mod-finance"' in m)
        for gid in ('grp-finance', 'grp-accounts', 'grp-payroll', 'grp-shop'):
            self.assertIn(f'id="{gid}"', finance)

    def test_the_main_administrator_sees_every_module(self):
        school = make_school('alpha')
        page = self.client
        page.force_login(make_admin(school))
        home = page.get('/dashboard/super-admin/', HTTP_HOST=self.host(school))
        for gid in ('grp-welfare', 'grp-transport', 'grp-library', 'grp-facilities', 'grp-hr'):
            self.assertContains(home, f'id="{gid}"')
        self.assertContains(home, f'href="{reverse("transport:home")}"')
        self.assertNotContains(home, f'href="{reverse("safety:phone_clock")}"')       # needs a staff profile


class NoEmptySectionTests(TenantTestCase):

    def test_people_only_see_sections_with_something_in_them(self):
        school = make_school('alpha')
        teacher = make_teacher(school)
        set_current_tenant(school)
        clerk = User.objects.create_user(username='clerk', password='x', tenant=school, is_staff_user=True)
        Staff.objects.create(user=clerk, tenant=school, full_name='Clerk One', role='ACCOUNT')
        for user, path in ((teacher, '/dashboard/teacher/'), (clerk, '/dashboard/admin/')):
            self.client.force_login(user)
            html = self.client.get(path, HTTP_HOST=self.host(school)).content.decode()
            for part in html.split('<div class="nav-group" id="')[1:]:
                self.assertIn('class="nav-item"', part, part[:30])


class ClosingFollowsTheLinksTests(TenantTestCase):
    """Moving a link between sections must not reopen a page or change a teacher's starting menu."""

    def test_an_apps_other_pages_close_with_its_links(self):
        offered = {i['name'] for g in menu.sections_for('TEACHER') for i in g['items']}
        library = {n for n in offered if n.startswith('library:')}
        self.assertFalse(menu.blocked('TEACHER', set(), 'library:loan_detail'))
        self.assertTrue(menu.blocked('TEACHER', library, 'library:loan_detail'))
        self.assertFalse(menu.blocked('TEACHER', library - {'library:home'}, 'library:loan_detail'))

    def test_shared_apps_stay_open(self):
        users = {i['name'] for g in menu.sections_for('TEACHER') for i in g['items'] if i['name'].startswith('users:')}
        self.assertFalse(menu.blocked('TEACHER', users, 'users:my_profile'))

    def test_gate_links_stay_on_for_teachers_by_default(self):
        hidden = menu.default_hidden('TEACHER')
        self.assertIn('idcards:id_card_directory', hidden)
        self.assertNotIn('idcards:gate_scan_log', hidden)
        self.assertNotIn('safety:pickup_desk', hidden)
        self.assertIn('safety:visitor_desk', hidden)
