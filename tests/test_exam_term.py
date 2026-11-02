"""
Students only see exams for the active session and term, so the Create Exam form starts on them,
says which session each term belongs to, and refuses a term from a different session.
"""
from datetime import date

from django.urls import reverse

from academics.models import AcademicSession, Term
from cbt.models import Exam
from tenants.middleware import set_current_tenant
from users.models import Subject

from .factories import TenantTestCase, make_admin, make_class, make_school


class ExamTermTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        set_current_tenant(self.school)
        self.old = AcademicSession.objects.create(tenant=self.school, name='2025/2026')
        self.now = AcademicSession.objects.create(tenant=self.school, name='2026/2027', is_active=True)
        self.old_term = Term.objects.create(tenant=self.school, session=self.old, name='1st Term',
                                            start_date=date(2025, 9, 1), end_date=date(2025, 12, 15))
        self.term = Term.objects.create(tenant=self.school, session=self.now, name='1st Term', is_active=True,
                                        start_date=date(2026, 9, 1), end_date=date(2026, 12, 15))
        self.cls = make_class(self.school, 'Grade 1')
        self.subject = Subject.objects.create(tenant=self.school, name='English')
        self.client.force_login(self.admin)

    def post(self, term, follow=True):
        return self.client.post(reverse('cbt:cbt_create_exam'), {
            'title': 'First Term English Exam', 'exam_type': 'EXAM', 'part_type': 'CBT', 'subject': self.subject.pk,
            'session': self.now.pk, 'term': term.pk, 'duration_minutes': 60, 'start_date': '2026-11-02',
            'end_date': '2026-11-07', 'start_time': '06:00', 'end_time': '06:00', 'classes': [self.cls.pk],
        }, HTTP_HOST=self.host(self.school), follow=follow)

    def test_the_form_starts_on_the_active_term_and_names_each_terms_session(self):
        page = self.client.get(reverse('cbt:cbt_create_exam'), HTTP_HOST=self.host(self.school)).content.decode()
        self.assertRegex(page, rf'value="{self.term.pk}" data-session="{self.now.pk}" selected')
        self.assertNotRegex(page, rf'value="{self.old_term.pk}" data-session="{self.old.pk}" selected')
        self.assertIn('1st Term (2025/2026)', ' '.join(page.split()))

    def test_a_term_from_another_session_is_refused(self):
        page = self.post(self.old_term)
        self.assertContains(page, 'That term belongs to a different session')
        self.assertFalse(Exam.objects.exists())

    def test_the_right_term_saves(self):
        self.post(self.term, follow=False)
        self.assertEqual(Exam.objects.get().term, self.term)
