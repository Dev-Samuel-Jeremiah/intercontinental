"""
The school's heads: Head of School, Principal, Head Teacher, Head of Islamiyya and Head of Darunnor. Each lands on
the school overview, can give tasks to staff, sees quality assurance, can teach, and has its own page on Module
Permissions.
"""
from django.test import Client

from dashboard import menu
from tenants.middleware import set_current_tenant
from users import bulk_import
from users.models import Staff

from .factories import TenantTestCase, make_admin, make_school, make_teacher

HEADS = ['HEAD_SCHOOL', 'PRINCIPAL', 'HEAD_TEACHER', 'HEAD_ISLAMIYYA', 'HEAD_DARUNNOR']


class LeadershipRoleTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.heads = {}
        for i, role in enumerate(HEADS):
            user = make_teacher(self.school, username=f'head{i}', full_name=f'HEAD {i}')
            set_current_tenant(self.school)
            Staff.objects.filter(user=user).update(role=role)
            self.heads[role] = user

    def get(self, user, path):
        c = Client()
        c.force_login(user)
        return c.get(path, HTTP_HOST=self.host(self.school))

    def test_the_roles_exist(self):
        labels = dict(Staff.ROLE_CHOICES)
        self.assertEqual([labels[r] for r in HEADS],
                         ['Head of School', 'Principal', 'Head Teacher', 'Head of Islamiyya', 'Head of Darunnor'])
        for role in HEADS:
            self.assertIn(role, Staff.TEACHERS)                       # they can be given classes and subjects

    def test_each_head_lands_on_the_school_overview(self):
        for role, user in self.heads.items():
            self.assertRedirects(self.get(user, '/dashboard/'), '/dashboard/admin/', fetch_redirect_response=False,
                                 msg_prefix=role)
            page = self.get(user, '/dashboard/admin/')
            self.assertEqual(page.status_code, 200, role)
            self.assertContains(page, 'Task Desk', msg_prefix=role)
            self.assertContains(page, 'QA Dashboard', msg_prefix=role)

    def test_heads_give_tasks_and_see_quality_assurance(self):
        user = self.heads['PRINCIPAL']
        self.assertEqual(self.get(user, '/tasks/').status_code, 200)
        self.assertEqual(self.get(user, '/quality/').status_code, 200)
        # An ordinary teacher still cannot
        teacher = make_teacher(self.school, username='tolu', full_name='TOLU ADE')
        self.assertNotEqual(self.get(teacher, '/quality/').status_code, 200)

    def test_each_role_has_its_own_permissions_page(self):
        for role in HEADS:
            self.assertTrue(menu.sections_for(role), role)
            page = self.get(self.admin, f'/security/menu/?role={role}')
            self.assertEqual(page.status_code, 200, role)
            self.assertContains(page, dict(menu.ROLES)[role], msg_prefix=role)

    def test_staff_import_understands_the_titles(self):
        options = Staff.ROLE_CHOICES
        for text, role in (('Principal', 'PRINCIPAL'), ('Head Teacher', 'HEAD_TEACHER'), ('Headmistress', 'HEAD_TEACHER'),
                           ('Head of School', 'HEAD_SCHOOL'), ('Head of Islamiyya', 'HEAD_ISLAMIYYA'),
                           ('Head of Darunnor', 'HEAD_DARUNNOR')):
            self.assertEqual(bulk_import._choice(text, options, 'role'), role, text)
