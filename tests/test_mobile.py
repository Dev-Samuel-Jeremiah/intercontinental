"""
Phones: every page carries the phone-fit script (wide tables scroll sideways, squeezed columns stack), and a bare
"access only" refusal is shown as the school's own access page, which fits the phone.
"""
from django.test import Client

from tenants.middleware import set_current_tenant

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student


class PhoneFitTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.ada = make_student(self.school, 'A/001', full_name='ADA OBI', school_class=make_class(self.school, 'JSS 1'))
        set_current_tenant(self.school)

    def get(self, user, path):
        c = Client()
        c.force_login(user)
        return c.get(path, HTTP_HOST=self.host(self.school))

    def test_staff_and_portal_pages_fit_phones(self):
        page = self.get(self.admin, '/dashboard/super-admin/')
        self.assertContains(page, 'name="viewport"')
        self.assertContains(page, 'Phones: whatever a page lays out wider than the screen')
        from users.models import User
        parent = User.objects.create_user(username=f'parent_{self.ada.id}', password='x', tenant=self.school,
                                          is_parent=True)
        portal = self.get(parent, '/transport/family/')                 # a parent portal page with its own layout
        self.assertContains(portal, 'Phones: whatever a page lays out wider than the screen')

    def test_a_bare_refusal_becomes_the_school_access_page(self):
        page = self.get(self.ada.user, '/communications/')
        self.assertEqual(page.status_code, 403)
        self.assertContains(page, 'Communications staff access only.', status_code=403)
        self.assertContains(page, 'name="viewport"', status_code=403)
        self.assertContains(page, 'Access denied', status_code=403)
