"""
My Class: a sidebar section for form teachers — a class overview with actions, shortcuts that open each page on
their own class, switching between form classes, and a message to the class's parents.
"""
from notifications.models import Notification
from tenants.middleware import set_current_tenant
from users.models import Staff

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student, make_teacher


class MyClassTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.u_tolu = make_teacher(self.school, username='tolu', full_name='TOLU ADE')
        self.u_bisi = make_teacher(self.school, username='bisi', full_name='BISI OKE')
        self.jss1, self.jss2 = make_class(self.school, 'JSS 1A'), make_class(self.school, 'JSS 2A')
        set_current_tenant(self.school)
        tolu = Staff.objects.get(user=self.u_tolu)
        self.jss1.form_teachers.add(tolu)
        self.jss2.form_teachers.add(tolu)
        make_student(self.school, 'A/001', full_name='ADA OBI', school_class=self.jss1)
        self.client.force_login(self.u_tolu)

    def get(self, path, **kw):
        return self.client.get(path, HTTP_HOST=self.host(self.school), **kw)

    def test_the_sidebar_and_overview(self):
        page = self.get('/teaching/class/')
        self.assertContains(page, 'My Class · JSS 1A')
        self.assertContains(page, "Take Today's Register")
        self.assertContains(page, 'Message parents')
        self.assertContains(page, 'register not marked yet')
        # A teacher who is not a form teacher has no My Class section
        self.client.force_login(self.u_bisi)
        self.assertNotContains(self.get('/dashboard/teacher/'), 'id="mod-myclass"')

    def test_shortcuts_open_my_class(self):
        self.assertRedirects(self.get('/teaching/my-class/register/'), f'/mark/{self.jss1.pk}/',
                             fetch_redirect_response=False)
        self.assertRedirects(self.get('/teaching/my-class/remarks/'), f'/teaching/comments/remarks/?class={self.jss1.pk}',
                             fetch_redirect_response=False)
        # Switch to the other form class: the shortcuts follow
        self.get(f'/teaching/my-class/choose/{self.jss2.pk}/')
        self.assertRedirects(self.get('/teaching/my-class/attendance/'), f'/view/{self.jss2.pk}/',
                             fetch_redirect_response=False)
        self.assertContains(self.get('/teaching/class/'), 'My Class · JSS 2A')

    def test_message_the_parents(self):
        r = self.client.post('/teaching/my-class/message/', {'title': 'Excursion on Friday', 'body': 'Bring ₦2,000',
                                                             'students': '1'}, HTTP_HOST=self.host(self.school), follow=True)
        self.assertContains(r, 'Message sent to the parents and students of JSS 1A')
        set_current_tenant(self.school)
        self.assertEqual(set(Notification.objects.filter(title='Excursion on Friday', school_class=self.jss1)
                             .values_list('audience', flat=True)), {Notification.CLASS_PARENTS, Notification.CLASS_STUDENTS})

    def test_not_a_form_teacher(self):
        self.client.force_login(self.u_bisi)
        r = self.get('/teaching/my-class/register/')
        self.assertRedirects(r, '/dashboard/', fetch_redirect_response=False)
