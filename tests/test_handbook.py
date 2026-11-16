"""
The staff handbook: administrators upload it (General Settings or the handbook page); staff read it in the
portal, download it, and confirm that they accept it; administrators see who has. Only staff can open it.
"""
import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings

from hr.models import HandbookAcknowledgement, StaffHandbook
from notifications.models import Notification
from users.models import Staff, User

from .factories import TenantTestCase, make_admin, make_school, make_student, make_teacher

MEDIA = tempfile.mkdtemp()
PDF = b'%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n'


def pdf(name='handbook.pdf', data=PDF):
    return SimpleUploadedFile(name, data, content_type='application/pdf')


@override_settings(MEDIA_ROOT=MEDIA, PRIVATE_MEDIA_ROOT=MEDIA)
class HandbookTests(TenantTestCase):

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.teacher = make_teacher(self.school, username='t.musa', full_name='Musa Bello')

    def post(self, data, user=None, path='/hr/handbook/'):
        self.client.force_login(user or self.admin)
        return self.client.post(path, data, HTTP_HOST=self.host(self.school), follow=True)

    def get(self, path='/hr/handbook/', user=None, **kw):
        self.client.force_login(user or self.admin)
        return self.client.get(path, HTTP_HOST=self.host(self.school), **kw)

    def upload(self, **extra):
        return self.post({'action': 'upload', 'handbook': pdf(), 'title': 'Staff Handbook', 'version': '2026', **extra})

    def test_upload_from_settings_and_staff_read_and_download(self):
        settings_page = self.get('/settings/')
        self.assertContains(settings_page, 'id="handbook"')
        page = self.upload(next='/settings/#handbook')
        self.assertContains(page, 'is uploaded')
        self.assertEqual(page.redirect_chain[-1][0], '/settings/#handbook')
        book = StaffHandbook.objects.get()
        self.assertTrue(Notification.objects.filter(audience=Notification.ALL_STAFF, title__contains='Staff Handbook').exists())
        page = self.get(user=self.teacher)
        self.assertContains(page, f'/hr/handbook/{book.pk}/file/')
        self.assertContains(page, 'Download PDF')
        self.assertContains(self.get('/dashboard/', user=self.teacher, follow=True), 'href="/hr/handbook/"')
        inline = self.get(f'/hr/handbook/{book.pk}/file/', user=self.teacher)
        self.assertEqual(inline['Content-Type'], 'application/pdf')
        self.assertEqual(inline['X-Frame-Options'], 'SAMEORIGIN')
        self.assertEqual(b''.join(inline.streaming_content), PDF)
        download = self.get(f'/hr/handbook/{book.pk}/file/?download=1', user=self.teacher)
        self.assertIn('attachment', download['Content-Disposition'])

    def test_staff_accept_and_admins_see_who(self):
        self.upload()
        self.assertContains(self.get(user=self.teacher), 'Declaration of acceptance')
        page = self.post({'action': 'acknowledge', 'agree': '1', 'signed_name': 'Musa Bello'}, user=self.teacher)
        self.assertContains(page, 'acceptance of the staff handbook is recorded')
        self.assertContains(page, 'signed as <b>Musa Bello</b>')
        staff = Staff.objects.get(user=self.teacher)
        self.assertTrue(HandbookAcknowledgement.objects.filter(staff=staff).exists())
        admin_page = self.get()
        self.assertContains(admin_page, '1</b> of 1 staff have accepted')
        self.post({'action': 'upload', 'handbook': pdf('v2.pdf'), 'title': 'Staff Handbook', 'version': 'v2'})
        self.assertContains(self.get(user=self.teacher), 'I accept')                  # a new version: accept again

    def test_problems_and_who_can_see_it(self):
        self.assertContains(self.post({'action': 'upload', 'handbook': pdf('notes.docx')}), 'must be a PDF')
        self.assertContains(self.post({'action': 'upload', 'handbook': pdf(data=b'hello')}), 'not a real PDF')
        self.assertFalse(StaffHandbook.objects.exists())
        self.post({'action': 'upload', 'handbook': pdf()}, user=self.teacher)          # staff cannot upload
        self.assertFalse(StaffHandbook.objects.exists())
        self.upload()
        book = StaffHandbook.objects.get()
        student = make_student(self.school, 'S1', 'ADA OBI').user
        self.assertEqual(self.get(f'/hr/handbook/{book.pk}/file/', user=student).status_code, 404)
        parent = User.objects.create_user(username='mum', password='x', tenant=self.school, is_parent=True)
        self.assertEqual(self.get(f'/hr/handbook/{book.pk}/file/', user=parent).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(f'/hr/handbook/{book.pk}/file/', HTTP_HOST=self.host(self.school)).status_code, 302)
        page = self.post({'action': 'remove'})
        self.assertContains(page, 'was removed')
        self.assertFalse(StaffHandbook.objects.exists())
