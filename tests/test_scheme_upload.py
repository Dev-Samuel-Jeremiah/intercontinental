"""
Quality assurance uploads schemes of work (PDF, Word, Excel…) for a subject, term and classes; the teachers of those
classes are told and open them from their Schemes of work page; an Excel scheme also fills in the weekly topics.
"""
import io
from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.utils import timezone

from academics.models import AcademicSession, Term
from curriculum.models import SchemeOfWork
from notifications.models import Notification
from tenants.middleware import set_current_tenant
from users.models import Staff, StaffSubjectClass, Subject

from .factories import TenantTestCase, make_admin, make_class, make_school, make_teacher

PDF = b'%PDF-1.4\n% scheme of work\n'


def xlsx(rows):
    from openpyxl import Workbook
    wb = Workbook()
    for r in rows:
        wb.active.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


class SchemeUploadTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.u_qa = make_teacher(self.school, username='qa', full_name='QUALITY OFFICER')
        self.u_tolu = make_teacher(self.school, username='tolu', full_name='TOLU ADE')
        self.u_bisi = make_teacher(self.school, username='bisi', full_name='BISI OKE')
        set_current_tenant(self.school)
        Staff.objects.filter(user=self.u_qa).update(role='QA')
        self.maths = Subject.objects.create(tenant=self.school, name='Mathematics')
        self.jss1a, self.jss1b = make_class(self.school, 'JSS 1A'), make_class(self.school, 'JSS 1B')
        self.jss2 = make_class(self.school, 'JSS 2A')
        set_current_tenant(self.school)
        StaffSubjectClass.objects.create(tenant=self.school, staff=Staff.objects.get(user=self.u_tolu),
                                         subject=self.maths, school_class=self.jss1a)
        StaffSubjectClass.objects.create(tenant=self.school, staff=Staff.objects.get(user=self.u_bisi),
                                         subject=self.maths, school_class=self.jss2)
        today = timezone.localdate()
        session = AcademicSession.objects.create(tenant=self.school, name='2026/2027', is_active=True,
                                                 start_date=today - timedelta(days=60))
        self.term = Term.objects.create(tenant=self.school, session=session, name='1st Term', is_active=True,
                                        start_date=today - timedelta(days=14), end_date=today + timedelta(days=70))

    def client_for(self, user):
        c = Client()
        c.force_login(user)
        return c

    def upload(self, user, name, data, classes, **extra):
        return self.client_for(user).post('/curriculum/schemes/upload/', {
            'subject': self.maths.pk, 'term': self.term.pk, 'classes': [c.pk for c in classes], 'weeks': 12,
            'document': SimpleUploadedFile(name, data), **extra}, HTTP_HOST=self.host(self.school), follow=True)

    def test_qa_uploads_for_several_classes_and_teachers_see_it(self):
        page = self.upload(self.u_qa, 'JSS1 Maths scheme.pdf', PDF, [self.jss1a, self.jss1b])
        self.assertContains(page, 'Mathematics scheme of work uploaded for 2 classes')
        set_current_tenant(self.school)
        schemes = SchemeOfWork.objects.filter(subject=self.maths, term=self.term)
        self.assertEqual({s.school_class.name for s in schemes}, {'JSS 1A', 'JSS 1B'})
        self.assertEqual(len({s.document.name for s in schemes}), 1)          # one stored file for both
        self.assertTrue(Notification.objects.filter(recipient=self.u_tolu, title__contains='Scheme of work').exists())
        self.assertFalse(Notification.objects.filter(recipient=self.u_bisi).exists())   # JSS 2 teacher
        # The JSS 1A maths teacher sees it and opens it; the JSS 2 teacher does not see it in their list
        tolu = self.client_for(self.u_tolu)
        listing = tolu.get(f'/curriculum/schemes/?term={self.term.pk}', HTTP_HOST=self.host(self.school))
        self.assertContains(listing, 'JSS 1A')
        self.assertContains(listing, 'Document')
        scheme = schemes.get(school_class=self.jss1a)
        doc = tolu.get(f'/curriculum/schemes/{scheme.pk}/document/', HTTP_HOST=self.host(self.school))
        self.assertEqual(doc['Content-Type'], 'application/pdf')
        self.assertEqual(b''.join(doc.streaming_content), PDF)
        detail = tolu.get(f'/curriculum/schemes/{scheme.pk}/', HTTP_HOST=self.host(self.school))
        self.assertContains(detail, 'JSS1 Maths scheme.pdf')
        bisi = self.client_for(self.u_bisi).get(f'/curriculum/schemes/?term={self.term.pk}', HTTP_HOST=self.host(self.school))
        self.assertNotContains(bisi, f'/curriculum/schemes/{scheme.pk}/document/')   # not in their list

    def test_an_excel_scheme_fills_in_the_topics(self):
        data = xlsx([['Mathematics scheme of work'], ['Week', 'Topic', 'Objectives'],
                     [1, 'Whole numbers', 'Read large numbers'], ['Week 2', 'Fractions', ''], [2, 'Decimals', '']])
        page = self.upload(self.u_qa, 'scheme.xlsx', data, [self.jss1a])
        self.assertContains(page, 'with 3 topics filled in week by week')
        set_current_tenant(self.school)
        scheme = SchemeOfWork.objects.get(subject=self.maths, school_class=self.jss1a)
        self.assertEqual([(t.week, t.order, t.topic) for t in scheme.topics.order_by('week', 'order')],
                         [(1, 1, 'Whole numbers'), (2, 1, 'Fractions'), (2, 2, 'Decimals')])
        self.assertEqual(scheme.topics.get(topic='Whole numbers').objectives, 'Read large numbers')

    def test_only_quality_assurance_uploads_and_files_are_checked(self):
        self.upload(self.u_tolu, 'scheme.pdf', PDF, [self.jss1a])
        set_current_tenant(self.school)
        self.assertFalse(SchemeOfWork.objects.exists())
        page = self.upload(self.u_qa, 'scheme.pdf', b'not really a pdf', [self.jss1a])
        self.assertContains(page, 'is not really a PDF file')
        page = self.upload(self.u_qa, 'scheme.exe', b'MZ', [self.jss1a])
        self.assertContains(page, 'Upload a PDF, Word, Excel')
        page = self.upload(self.admin, 'scheme.pdf', PDF, [])
        self.assertContains(page, 'Choose at least one class')
        self.assertFalse(SchemeOfWork.objects.exists())
