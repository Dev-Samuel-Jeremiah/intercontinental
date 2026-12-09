"""The head of school's remark is written for the head when there is none: the school's comment for the average
(the Head Teacher's Comments guide), and never replaces one the head wrote."""
from datetime import timedelta

from django.core.management import call_command
from django.utils import timezone

from academics.models import AcademicSession, Term
from results import head_remarks
from results.models import HosRemark, TermResult
from tenants.middleware import set_current_tenant
from users.models import ClassSubject, Subject

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student


class HeadRemarkTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.g1 = make_class(self.school, 'GRADE ONE')
        self.aisha = make_student(self.school, 'A/1', full_name='AISHA ADAMU', school_class=self.g1)
        self.isah = make_student(self.school, 'A/2', full_name='ISAH IBRAHIM', school_class=self.g1)
        self.new = make_student(self.school, 'A/3', full_name='NEW PUPIL', school_class=self.g1)
        set_current_tenant(self.school)
        today = timezone.localdate()
        self.session = AcademicSession.objects.create(tenant=self.school, name='2026/2027', is_active=True,
                                                      start_date=today - timedelta(days=60))
        self.term = Term.objects.create(tenant=self.school, name='1st Term', session=self.session, is_active=True,
                                        start_date=today - timedelta(days=30), end_date=today + timedelta(days=30))
        maths, english = (Subject.objects.create(tenant=self.school, name=n) for n in ('Maths', 'English'))
        for s in (maths, english):
            ClassSubject.objects.create(tenant=self.school, school_class=self.g1, subject=s)
        for st, (m, e) in ((self.aisha, (90, 0)), (self.isah, (30, 40))):      # Aisha's English not entered yet
            for subj, exam in ((maths, m), (english, e)):
                TermResult.objects.create(tenant=self.school, student=st, class_assigned=self.g1, subject=subj,
                                          term=self.term, session=self.session, exam_score=exam)

    def test_the_school_s_comment_for_each_band(self):
        for average, comment in ((93, 'An excellent result. Keep it up.'), (80, 'An excellent result. Keep it up.'),
                                 (79.9, 'A very good result. Keep it up.'), (70, 'A very good result. Keep it up.'),
                                 (65, 'A good result. You can do better.'), (50, 'A fair result. Try harder.'),
                                 (49, 'Below average. Please sit up.'), (0, 'Below average. Please sit up.')):
            self.assertEqual(head_remarks.remark_for('AISHA', average), comment)

    def test_refresh_rewords_the_portal_s_earlier_remarks_only(self):
        HosRemark.objects.create(tenant=self.school, student=self.aisha, term=self.term, session=self.session,
                                 remark='Outstanding performance, AISHA. Keep shining!')         # the earlier wording
        HosRemark.objects.create(tenant=self.school, student=self.isah, term=self.term, session=self.session,
                                 remark='An excellent result')                                    # typed by the head
        self.assertEqual(head_remarks.refresh(self.term, self.session), (1, 0, 1))
        self.assertEqual(HosRemark.objects.get(student=self.aisha).remark, 'An excellent result. Keep it up.')
        self.assertEqual(HosRemark.objects.get(student=self.isah).remark, 'An excellent result')

    def test_the_command_fills_the_term_and_keeps_the_heads_own(self):
        HosRemark.objects.create(tenant=self.school, student=self.isah, term=self.term, session=self.session,
                                 remark='Written by the head.')
        call_command('fill_head_remarks')
        set_current_tenant(self.school)
        aisha = HosRemark.objects.get(student=self.aisha).remark
        self.assertEqual(aisha, 'An excellent result. Keep it up.')                         # 90 scored → excellent
        self.assertEqual(HosRemark.objects.get(student=self.isah).remark, 'Written by the head.')
        self.assertFalse(HosRemark.objects.filter(student=self.new).exists())              # no scores, no remark

    def test_the_report_writes_one_when_missing(self):
        self.client.force_login(self.admin)
        page = self.client.get(f'/results/term/?student={self.isah.pk}&term={self.term.pk}', HTTP_HOST=self.host(self.school))
        set_current_tenant(self.school)
        remark = HosRemark.objects.get(student=self.isah).remark
        self.assertEqual(remark, 'Below average. Please sit up.')                           # (30 + 40) / 2 = 35
        self.assertContains(page, remark)
