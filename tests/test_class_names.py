"""
One page for classes (Classes & Arms): add a class with any name, add a level with its arms,
and delete a class only when nothing would be lost. The old Manage Classes address forwards there.
"""
from users.models import Class
from tenants.middleware import set_current_tenant

from .factories import TenantTestCase, make_admin, make_school, make_student, make_teacher

URL = '/classes/arms/'


class ClassesPageTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.client.force_login(self.admin)
        set_current_tenant(self.school)

    def post(self, **data):
        return self.client.post(URL, data, HTTP_HOST=self.host(self.school), follow=True)

    def create(self, name):
        return self.post(action='add', name=name)

    def test_any_name_is_accepted_and_tidied(self):
        self.assertContains(self.create('  Bright   Sparks 2  '), 'Bright Sparks 2 created.')
        self.assertTrue(Class.objects.filter(tenant=self.school, name='Bright Sparks 2').exists())
        self.create('JSS 1A')
        jss = Class.objects.get(name='JSS 1A')
        self.assertEqual((jss.level, jss.arm), ('JSS 1', 'A'))

    def test_one_page_with_suggestions_and_the_old_address_forwards(self):
        page = self.client.get(URL, HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'list="classSuggestions"')
        self.assertContains(page, '<option value="JSS 1">')
        self.assertContains(page, 'Add a level with arms')
        self.assertNotContains(page, 'href="/classes/manage/"')
        self.assertRedirects(self.client.get('/classes/manage/', HTTP_HOST=self.host(self.school)), URL,
                             fetch_redirect_response=False)

    def test_duplicates_blank_and_long_names_are_refused(self):
        self.create('Nursery 1')
        self.assertContains(self.create('nursery  1'), 'A class called &quot;nursery 1&quot; already exists.')
        self.assertContains(self.create('   '), 'Type the name of the class.')
        self.assertContains(self.create('x' * 51), 'That name is too long')
        self.assertEqual(Class.objects.filter(tenant=self.school).count(), 1)

    def test_another_schools_class_does_not_block_the_name(self):
        other = make_school('beta')
        set_current_tenant(other)
        Class.objects.create(tenant=other, name='Year 7')
        set_current_tenant(self.school)
        self.assertContains(self.create('Year 7'), 'Year 7 created.')

    def test_only_an_empty_class_can_be_deleted(self):
        empty = Class.objects.create(tenant=self.school, name='Spare')
        self.assertContains(self.post(action='delete', class_id=empty.pk), 'Spare deleted.')
        self.assertFalse(Class.objects.filter(pk=empty.pk).exists())

        full = Class.objects.create(tenant=self.school, name='Full')
        make_student(self.school, 'A1', 'Ada Obi', school_class=full)
        page = self.post(action='delete', class_id=full.pk)
        self.assertContains(page, 'still has 1 student')
        self.assertTrue(Class.objects.filter(pk=full.pk).exists())

    def test_the_old_delete_link_no_longer_deletes(self):
        cls = Class.objects.create(tenant=self.school, name='Spare')
        self.client.get(f'/classes/delete/{cls.pk}/', HTTP_HOST=self.host(self.school))
        self.assertTrue(Class.objects.filter(pk=cls.pk).exists())

    def test_teachers_cannot_add_or_delete(self):
        cls = Class.objects.create(tenant=self.school, name='Spare')
        self.client.force_login(make_teacher(self.school))
        self.post(action='add', name='Sneaky')
        self.post(action='delete', class_id=cls.pk)
        self.assertFalse(Class.objects.filter(name='Sneaky').exists())
        self.assertTrue(Class.objects.filter(pk=cls.pk).exists())
