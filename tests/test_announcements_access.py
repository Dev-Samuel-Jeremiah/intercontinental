"""The Announcements pages open for school administrators and staff, not only for the developer's account."""
from tenants.middleware import set_current_tenant
from users.models import User

from .factories import TenantTestCase, make_admin, make_school, make_teacher


class AnnouncementAccessTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)                 # a school administrator (is_staff is False)
        self.teacher = make_teacher(self.school, username='tolu', full_name='TOLU ADE')
        set_current_tenant(self.school)
        self.parent = User.objects.create_user(username='parent_1', password='x', tenant=self.school, is_parent=True)

    def get(self, user, path):
        self.client.force_login(user)
        return self.client.get(path, HTTP_HOST=self.host(self.school))

    def test_admin_and_staff_can_open_the_announcements_page(self):
        self.assertFalse(self.admin.is_staff)
        for user in (self.admin, self.teacher):
            self.assertEqual(self.get(user, '/announcement/').status_code, 200)
        self.assertContains(self.get(self.admin, '/announcement/'), 'id="compose"')      # administrators can post
        self.assertRedirects(self.get(self.admin, '/announcement/create/'), '/announcement/#compose',
                             fetch_redirect_response=False)

    def test_parents_read_announcements_there_too(self):
        self.assertEqual(self.get(self.parent, '/announcement/').status_code, 200)
        self.assertNotContains(self.get(self.parent, '/announcement/'), 'id="compose"')
