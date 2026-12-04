"""Report PDFs: a teacher uploads learners' PDF reports (matched by the name in the file name), chooses when to
send them, and only then does the family see, open and download them."""
from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from academics.models import AcademicSession, Term
from notifications.models import Notification
from results import report_pdfs as rp
from results.models import ReportDocument
from tenants.middleware import set_current_tenant
from users.models import Staff, StaffSubjectClass, Subject, User

from .factories import TenantTestCase, make_class, make_school, make_student, make_teacher

PDF = b'%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n'


def pdf(name):
    return SimpleUploadedFile(name, PDF, content_type='application/pdf')


class ReportPdfTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.kg = make_class(self.school, 'PRE KG DISCOVERY DOTS')
        self.other = make_class(self.school, 'GRADE 2')
        self.fatima = make_student(self.school, 'K/1', full_name='FATIMA ABDUL MALIK SANI', school_class=self.kg,
                                   parent_email='sani@example.com')
        self.fatima2 = make_student(self.school, 'K/2', full_name='FATIMA BELLO', school_class=self.kg,
                                    parent_email='bello@example.com')
        self.zed = make_student(self.school, 'G/1', full_name='ZAINAB ALI', school_class=self.other)
        self.teacher_user = make_teacher(self.school, username='risikat', full_name='RISIKAT ALABI')
        set_current_tenant(self.school)
        today = timezone.localdate()
        session = AcademicSession.objects.create(tenant=self.school, name='2026/2027', is_active=True)
        self.term = Term.objects.create(tenant=self.school, name='1st Term', session=session, is_active=True,
                                        start_date=today - timedelta(days=60))
        staff = Staff.objects.get(user=self.teacher_user)
        StaffSubjectClass.objects.create(tenant=self.school, staff=staff, school_class=self.kg,
                                         subject=Subject.objects.create(tenant=self.school, name='Literacy'))
        self.parent = User.objects.create_user(username=f'parent_{self.fatima.pk}', password='x', tenant=self.school,
                                               is_parent=True)
        self.h = self.host(self.school)

    def post(self, data, files=None):
        self.client.force_login(self.teacher_user)
        return self.client.post('/results/report-pdfs/', {'class': self.kg.pk, 'term': self.term.pk, **data,
                                                           **(files or {})}, HTTP_HOST=self.h)

    def test_matching_by_name(self):
        students = [self.fatima, self.fatima2]
        self.assertEqual(rp.match('Fatima_Abdul_Malik_Sani_Updated_Progress_Report (2).pdf', students), self.fatima)
        self.assertEqual(rp.match('fatima-bello report.pdf', students), self.fatima2)
        self.assertIsNone(rp.match('Fatima_Progress_Report.pdf', students))          # not a whole name

    def test_upload_send_and_the_family_sees_it(self):
        self.post({'action': 'upload_many'}, {'files': [pdf('Fatima_Abdul_Malik_Sani_Progress_Report.pdf'),
                                                        pdf('Somebody_Else.pdf')]})
        set_current_tenant(self.school)
        doc = ReportDocument.objects.get()
        self.assertEqual((doc.student, doc.sent), (self.fatima, False))
        # not sent: the family cannot see or open it
        self.client.force_login(self.parent)
        self.assertNotContains(self.client.get('/results/dashboard/', HTTP_HOST=self.h), 'Progress report')
        self.assertEqual(self.client.get(f'/results/report-pdfs/{doc.pk}/', HTTP_HOST=self.h).status_code, 404)
        # sent: told, listed, opened and downloaded
        self.post({'action': 'send', 'doc': doc.pk})
        set_current_tenant(self.school)
        self.assertTrue(Notification.objects.filter(title__contains='progress report is ready').exists())
        self.client.force_login(self.parent)
        page = self.client.get('/results/dashboard/', HTTP_HOST=self.h)
        self.assertContains(page, 'Progress report')
        self.assertContains(page, f'/results/report-pdfs/{doc.pk}/?download=1')
        r = self.client.get(f'/results/report-pdfs/{doc.pk}/?download=1', HTTP_HOST=self.h)
        self.assertEqual(r['Content-Type'], 'application/pdf')
        self.assertIn('attachment', r['Content-Disposition'])
        self.assertTrue(b''.join(r.streaming_content).startswith(b'%PDF-'))
        dash = self.client.get('/parent/dashboard/', HTTP_HOST=self.h)
        self.assertContains(dash, f'/results/report-pdfs/{doc.pk}/')                # beside View results

    def test_others_cannot_open_it_and_bad_files_are_refused(self):
        self.post({'action': 'upload_one', 'student': self.fatima.pk, 'send': '1'}, {'file': pdf('report.pdf')})
        set_current_tenant(self.school)
        doc = ReportDocument.objects.get()
        stranger = User.objects.create_user(username=f'parent_{self.fatima2.pk}', password='x', tenant=self.school,
                                            is_parent=True)
        self.client.force_login(stranger)
        self.assertEqual(self.client.get(f'/results/report-pdfs/{doc.pk}/', HTTP_HOST=self.h).status_code, 404)
        self.post({'action': 'upload_one', 'student': self.fatima2.pk},
                  {'file': SimpleUploadedFile('fake.pdf', b'not a pdf', content_type='application/pdf')})
        set_current_tenant(self.school)
        self.assertFalse(ReportDocument.objects.filter(student=self.fatima2).exists())
        # a learner outside the teacher's classes cannot be given a report
        self.client.force_login(self.teacher_user)
        self.client.post('/results/report-pdfs/', {'class': self.other.pk, 'term': self.term.pk, 'action': 'upload_one',
                                                   'student': self.zed.pk, 'file': pdf('z.pdf')}, HTTP_HOST=self.h)
        set_current_tenant(self.school)
        self.assertFalse(ReportDocument.objects.filter(student=self.zed).exists())

    def test_take_back_and_remove(self):
        self.post({'action': 'upload_one', 'student': self.fatima.pk, 'send': '1'}, {'file': pdf('report.pdf')})
        set_current_tenant(self.school)
        doc = ReportDocument.objects.get()
        self.post({'action': 'take_back', 'doc': doc.pk})
        set_current_tenant(self.school)
        doc.refresh_from_db()
        self.assertFalse(doc.sent)
        self.post({'action': 'remove', 'doc': doc.pk})
        set_current_tenant(self.school)
        self.assertFalse(ReportDocument.objects.exists())
