"""Creating a class: any name the school likes, tidied, never a second class with the same name."""
from users.models import Class
from tenants.middleware import set_current_tenant

from .factories import TenantTestCase, make_admin, make_school

URL = '/classes/manage/'


class ClassNameTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.client.force_login(make_admin(self.school))
        set_current_tenant(self.school)

    def create(self, name):
        return self.client.post(URL, {'name': name}, HTTP_HOST=self.host(self.school), follow=True)

    def test_any_name_is_accepted_and_tidied(self):
        page = self.create('  Bright   Sparks 2  ')
        self.assertContains(page, 'Bright Sparks 2 created successfully!')
        cls = Class.objects.get(tenant=self.school)
        self.assertEqual(cls.name, 'Bright Sparks 2')
        self.create('JSS 1A')
        jss = Class.objects.get(name='JSS 1A')
        self.assertEqual((jss.level, jss.arm), ('JSS 1', 'A'))

    def test_the_box_is_typed_with_suggestions(self):
        page = self.client.get(URL, HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'list="classSuggestions"')
        self.assertContains(page, '<option value="JSS 1">')

    def test_duplicates_blank_and_long_names_are_refused(self):
        self.create('Nursery 1')
        page = self.create('nursery  1')
        self.assertContains(page, 'A class called &quot;nursery 1&quot; already exists.')
        self.assertContains(self.create('   '), 'Type the name of the class.')
        self.assertContains(self.create('x' * 51), 'That name is too long')
        self.assertEqual(Class.objects.filter(tenant=self.school).count(), 1)

    def test_another_schools_class_does_not_block_the_name(self):
        other = make_school('beta')
        set_current_tenant(other)
        Class.objects.create(tenant=other, name='Year 7')
        set_current_tenant(self.school)
        self.assertContains(self.create('Year 7'), 'Year 7 created successfully!')
