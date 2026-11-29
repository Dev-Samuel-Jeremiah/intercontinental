"""
Quality assurance, part two: every lesson shows a video (observations ask for it and score it, lesson plans need one,
the lesson QR asks when a lesson ends, video use counts in the QA score) and differentiation; no chalkboard;
photo evidence in book inspections; reports HOD → QA → principal; KPIs teachers are appraised on; 2-weekly learner
progress reports and the open-day report for parents.
"""
from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.utils import timezone

from academics.models import AcademicSession, Term
from curriculum.models import Department, LessonNote, LessonObservation, ObservationTemplate
from curriculum import staffing as sf
from notifications.models import Notification
from quality import progress as pg
from quality import services as svc
from quality.models import (BookCheck, BookEvidence, KPIFramework, OpenDayReport, ProgressEntry, ProgressReport,
                            QualityReport)
from tenants.middleware import set_current_tenant
from users.models import Staff, StaffSubjectClass, Subject

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student, make_teacher

PNG = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde\x00'
       b'\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82')


class _Setup(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.u_qa = make_teacher(self.school, username='qa', full_name='QUALITY OFFICER')
        self.u_hod = make_teacher(self.school, username='hod', full_name='HEAD MATHS')
        self.u_tolu = make_teacher(self.school, username='tolu', full_name='TOLU ADE')
        self.u_head = make_teacher(self.school, username='head', full_name='MRS PRINCIPAL')
        set_current_tenant(self.school)
        Staff.objects.filter(user=self.u_qa).update(role='QA')
        Staff.objects.filter(user=self.u_hod).update(role='HOD')
        Staff.objects.filter(user=self.u_head).update(role='PRINCIPAL')
        self.qa, self.hod = Staff.objects.get(user=self.u_qa), Staff.objects.get(user=self.u_hod)
        self.tolu, self.head = Staff.objects.get(user=self.u_tolu), Staff.objects.get(user=self.u_head)
        self.maths = Subject.objects.create(tenant=self.school, name='Mathematics')
        self.jss1 = make_class(self.school, 'JSS 1')
        set_current_tenant(self.school)
        StaffSubjectClass.objects.create(tenant=self.school, staff=self.tolu, subject=self.maths, school_class=self.jss1)
        Department.objects.create(tenant=self.school, name='Mathematics', hod=self.hod).subjects.add(self.maths)
        session = AcademicSession.objects.create(tenant=self.school, name='2026/2027', is_active=True)
        today = timezone.localdate()
        monday = today - timedelta(days=today.weekday())
        self.term = Term.objects.create(tenant=self.school, session=session, name='1st Term', is_active=True,
                                        start_date=monday - timedelta(weeks=2), end_date=monday + timedelta(weeks=10))
        self.ada = make_student(self.school, 'A/1', full_name='ADA OBI', school_class=self.jss1)
        self.ben = make_student(self.school, 'A/2', full_name='BEN EZE', school_class=self.jss1)
        set_current_tenant(self.school)
        self.h = self.host(self.school)

    def as_user(self, user, method, path, data=None, **kw):
        c = Client()
        c.force_login(user)
        return getattr(c, method)(path, data or {}, HTTP_HOST=self.h, **kw)


class QAMoreTests(_Setup):

    # ── 1. Video and differentiation ─────────────────────────────────────────
    def test_no_chalkboard_and_video_and_differentiation_are_observed(self):
        criteria = sf.template_for(self.school).criteria_list
        self.assertFalse(any('chalk' in c.lower() for c in criteria))
        self.assertTrue(any('video' in c.lower() for c in criteria))
        self.assertTrue(any('differentiation' in c.lower() for c in criteria))

    def test_an_existing_template_loses_the_chalkboard(self):
        from importlib import import_module
        from django.apps import apps
        tpl = ObservationTemplate.objects.create(tenant=self.school, criteria='Subject knowledge\nUse of the chalkboard / whiteboard\nAssignment and follow-up')
        import_module('curriculum.migrations.0008_lessonnote_video_link_lessonnote_video_title_and_more') \
            .video_and_differentiation(apps, None)
        tpl.refresh_from_db()
        lines = tpl.criteria.splitlines()
        self.assertEqual(lines[0], 'Subject knowledge')
        self.assertIn('video', lines[1].lower())
        self.assertIn('ifferentiation', lines[2])
        self.assertEqual(lines[-1], 'Assignment and follow-up')

    def observe(self, video):
        criteria = sf.template_for(self.school).criteria_list
        data = {'teacher': self.tolu.pk, 'subject': self.maths.pk, 'school_class': self.jss1.pk, 'video_shown': video,
                'differentiation_note': 'Easier sheet for two learners', 'share': '1'}
        data.update({f'score_{i}': '4' for i, _c in enumerate(criteria)})
        r = self.as_user(self.u_qa, 'post', '/curriculum/observations/new/', data)
        self.assertEqual(r.status_code, 302, r.content[:400])
        set_current_tenant(self.school)
        return LessonObservation.objects.latest('id')

    def test_no_video_scores_the_video_line_1(self):
        no = self.observe('no')
        video_line = next(s for s in no.scores if 'video' in s['criterion'].lower())
        self.assertEqual((no.video_shown, video_line['score']), (False, 1))
        yes = self.observe('yes')
        self.assertGreater(yes.percent, no.percent)                      # a lesson with a video is rated higher
        page = self.as_user(self.u_tolu, 'get', f'/curriculum/observations/{no.pk}/')
        self.assertContains(page, 'No video was shown')
        self.assertContains(page, 'Easier sheet for two learners')

    def test_a_lesson_plan_needs_a_video_to_be_sent(self):
        data = {'kind': 'PLAN', 'subject': self.maths.pk, 'school_class': self.jss1.pk, 'week': 1, 'title': 'Fractions',
                'content': 'A full lesson plan with steps and assessment.', 'submit': '1'}
        self.as_user(self.u_tolu, 'post', '/curriculum/notes/new/', data)
        set_current_tenant(self.school)
        note = LessonNote.objects.get()
        self.assertEqual(note.status, LessonNote.DRAFT)                   # refused: no video
        data.update(video_title='Adding fractions for kids', video_link='youtube.com/watch?v=abc')
        self.as_user(self.u_tolu, 'post', f'/curriculum/notes/{note.pk}/edit/', data)
        note.refresh_from_db()
        self.assertEqual((note.status, note.video_link), (LessonNote.SUBMITTED, 'https://youtube.com/watch?v=abc'))

    def test_video_use_counts_in_the_qa_score(self):
        from timetable.models import LessonCheckIn
        now = timezone.now()
        for shown in (True, True, False):
            LessonCheckIn.objects.create(tenant=self.school, school_class=self.jss1, subject=self.maths, teacher=self.tolu,
                                         started_at=now, ended_at=now, video_shown=shown, ended_how='SCAN')
        row = next(r for r in svc.teacher_profiles(self.school, self.term, svc.settings_for(self.school))
                   if r['staff'].pk == self.tolu.pk)
        self.assertEqual((row['video'], row['video_lessons']), (67, 3))

    # ── 2. Book inspection evidence ──────────────────────────────────────────
    def test_book_inspection_with_photos(self):
        criteria = svc.settings_for(self.school).book_criteria.splitlines()
        data = {'teacher': self.tolu.pk, 'books_seen': 5, 'evidence_caption': 'Corrections done', 'evidence_verdict': 'GOOD',
                'shared': '1',
                'evidence': [SimpleUploadedFile('page1.png', PNG, 'image/png'), SimpleUploadedFile('page2.png', PNG, 'image/png')]}
        data.update({f'c{i}': '3' for i, _c in enumerate(criteria)})
        r = self.as_user(self.u_qa, 'post', f'/quality/books/new/?teacher={self.tolu.pk}', data)
        self.assertEqual(r.status_code, 302, r.content[:300])
        set_current_tenant(self.school)
        b = BookCheck.objects.get()
        self.assertEqual(b.evidence.count(), 2)
        e = b.evidence.first()
        self.assertEqual((e.verdict, e.caption), (BookEvidence.GOOD, 'Corrections done'))
        page = self.as_user(self.u_tolu, 'get', f'/quality/books/{b.pk}/')               # shared with the teacher
        self.assertContains(page, 'Good practice')
        img = self.as_user(self.u_tolu, 'get', f'/quality/books/evidence/{e.pk}/')
        self.assertEqual(img.status_code, 200)
        other = make_teacher(self.school, username='nosy', full_name='NOSY TEACHER')
        self.assertEqual(self.as_user(other, 'get', f'/quality/books/evidence/{e.pk}/').status_code, 404)

    # ── 3. Reports up the line ───────────────────────────────────────────────
    def test_hod_to_qa_to_the_principal(self):
        today = timezone.localdate()
        r = self.as_user(self.u_hod, 'post', '/quality/reports/new/', {
            'period_start': (today - timedelta(days=13)).isoformat(), 'period_end': today.isoformat(),
            'summary': 'Reviewed 12 lesson plans and observed two lessons in Mathematics.',
            'findings': 'Video use is improving.', 'actions': 'Support Mr Ade with differentiation.', 'send': '1'})
        self.assertEqual(r.status_code, 302)
        set_current_tenant(self.school)
        hod_report = QualityReport.objects.get(kind=QualityReport.HOD)
        self.assertEqual((hod_report.status, list(hod_report.recipients.all())), (QualityReport.SENT, [self.qa]))
        self.assertTrue(Notification.objects.filter(recipient=self.u_qa, title__startswith='New report from').exists())
        r = self.as_user(self.u_qa, 'post', '/quality/reports/compile/', {'hod_reports': [hod_report.pk]})
        set_current_tenant(self.school)
        qa_report = QualityReport.objects.get(kind=QualityReport.QA)
        self.assertIn('Reviewed 12 lesson plans', qa_report.summary)
        self.assertIn('Lessons observed', qa_report.figures)
        self.assertEqual(list(qa_report.recipients.all()), [self.head])          # the principal by default
        self.as_user(self.u_qa, 'post', f'/quality/reports/{qa_report.pk}/', {'action': 'send'})
        page = self.as_user(self.u_head, 'get', f'/quality/reports/{qa_report.pk}/')
        self.assertContains(page, 'Support Mr Ade with differentiation.')
        self.as_user(self.u_head, 'post', f'/quality/reports/{qa_report.pk}/', {'action': 'respond', 'response': 'Well done.'})
        set_current_tenant(self.school)
        self.assertEqual(qa_report.reads.get().response, 'Well done.')
        self.assertEqual(self.as_user(self.u_tolu, 'get', f'/quality/reports/{qa_report.pk}/').status_code, 404)

    # ── 4. KPIs ──────────────────────────────────────────────────────────────
    def test_qa_publishes_kpis_and_appraisals_use_them(self):
        self.as_user(self.u_qa, 'post', '/quality/kpis/', {
            'title': 'Teacher KPIs', 'name': ['Punctuality', 'Dressing', 'Class management'],
            'description': ['On time every day', 'Neat and professional', 'Orderly class'], 'weight': ['40', '20', '40'],
            'published': '1'})
        set_current_tenant(self.school)
        k = KPIFramework.objects.get()
        self.assertEqual((k.published, k.total_weight), (True, 100))
        page = self.as_user(self.u_tolu, 'get', '/quality/kpis/')
        self.assertContains(page, 'Neat and professional')
        page = self.as_user(self.u_qa, 'get', '/hr/appraisals/')
        self.assertContains(page, 'Punctuality: 40')
        today = timezone.localdate()
        self.as_user(self.u_qa, 'post', '/hr/appraisals/', {'title': 'Term 1', 'opens': today.isoformat(),
                                                            'closes': (today + timedelta(days=14)).isoformat(),
                                                            'criteria': 'Punctuality: 40\nDressing: 20\nClass management: 40'})
        from hr.models import Appraisal
        set_current_tenant(self.school)
        a = Appraisal.objects.get(staff=self.tolu)
        page = self.as_user(self.u_tolu, 'get', f'/hr/appraisals/{a.pk}/')
        self.assertContains(page, 'On time every day')                      # the teacher sees what each KPI means

    # ── 5. 2-weekly progress and open day ────────────────────────────────────
    def test_progress_reports_and_the_open_day_report(self):
        n = pg.current_fortnight(self.term)
        url = f'/quality/progress/write/?class={self.jss1.pk}&subject={self.maths.pk}&f={n}'
        page = self.as_user(self.u_tolu, 'get', url)
        self.assertContains(page, 'ADA OBI')
        r = self.as_user(self.u_tolu, 'post', url, {'class': self.jss1.pk, 'subject': self.maths.pk, 'f': n,
                                                    f'rating_{self.ada.pk}': 'GOOD', 'submit': '1'})
        set_current_tenant(self.school)
        report = ProgressReport.objects.get()
        self.assertEqual(report.status, ProgressReport.DRAFT)                   # Ben was not rated
        self.as_user(self.u_tolu, 'post', url, {
            'class': self.jss1.pk, 'subject': self.maths.pk, 'f': n, f'rating_{self.ada.pk}': 'EXCELLENT',
            f'progress_{self.ada.pk}': 'Adds fractions confidently', f'rating_{self.ben.pk}': 'SUPPORT',
            f'target_{self.ben.pk}': 'Practise times tables', 'submit': '1'})
        report.refresh_from_db()
        self.assertEqual((report.status, report.entries.count(), report.hod), (ProgressReport.SUBMITTED, 2, self.hod))
        self.assertTrue(Notification.objects.filter(recipient=self.u_hod, title__startswith='Progress report to review').exists())
        page = self.as_user(self.u_qa, 'get', f'/quality/progress/tracker/?f={n}')
        self.assertContains(page, 'With the HOD')
        # The HOD approves it and sends it to the principal; quality assurance always gets it
        self.assertContains(self.as_user(self.u_hod, 'get', '/quality/progress/review/'), 'TOLU ADE')
        self.as_user(self.u_hod, 'post', f'/quality/progress/{report.pk}/', {'action': 'approve', 'heads': [self.head.pk],
                                                                               'comment': 'Well done'})
        report.refresh_from_db()
        self.assertEqual((report.status, list(report.forwarded_to.all())), (ProgressReport.APPROVED, [self.head]))
        self.assertContains(self.as_user(self.u_head, 'get', '/quality/progress/received/'), 'JSS 1')
        self.assertContains(self.as_user(self.u_qa, 'get', '/quality/progress/print/'), 'Adds fractions confidently')
        self.as_user(self.u_qa, 'post', f'/quality/open-day/{self.ada.pk}/', {'term': self.term.pk,
                                                                            'summary': 'A strong term.', 'share': '1'})
        set_current_tenant(self.school)
        od = OpenDayReport.objects.get(student=self.ada)
        self.assertTrue(od.shared_at)
        printed = self.as_user(self.u_qa, 'get', f'/quality/open-day/print/?class={self.jss1.pk}&term={self.term.pk}')
        self.assertContains(printed, 'Adds fractions confidently')
        self.assertContains(printed, 'A strong term.')
        self.assertEqual(self.as_user(self.u_tolu, 'get', '/quality/open-day/').status_code, 302)   # QA only


class QAMoreAITests(_Setup):
    """AI help: progress comments for the teacher, report drafts for the HOD and quality assurance; and sending back."""

    def test_ai_suggests_progress_comments(self):
        from unittest import mock
        reply = {'learners': [{'id': self.ada.pk, 'rating': 'GOOD', 'progress': 'Reads fluently', 'conduct': 'Polite',
                               'target': 'Practise spelling'}, {'id': 9999, 'rating': 'GOOD'}]}
        with mock.patch('quality.ai.complete', return_value=__import__('assistant.providers', fromlist=['AIResult'])
                        .AIResult(text='{}', provider='groq', model='x', data=reply)) as ai:
            r = self.as_user(self.u_tolu, 'post', '/quality/progress/suggest/',
                             {'class': self.jss1.pk, 'subject': self.maths.pk, f'rating_{self.ben.pk}': 'SUPPORT'})
        d = r.json()
        self.assertTrue(d['ok'])
        self.assertEqual(d['learners'][str(self.ada.pk)]['progress'], 'Reads fluently')
        self.assertNotIn('9999', d['learners'])                       # only this class's learners
        self.assertEqual(ai.call_args.args[1], 'progress_comments')
        self.assertIn('ADA', ai.call_args.args[3].upper())
        other = make_teacher(self.school, username='nosy', full_name='NOSY TEACHER')
        r = self.as_user(other, 'post', '/quality/progress/suggest/', {'class': self.jss1.pk, 'subject': self.maths.pk})
        self.assertEqual(r.status_code, 403)

    def test_ai_drafts_hod_and_qa_reports(self):
        from unittest import mock
        from assistant.providers import AIResult
        today = timezone.localdate()
        draft = {'summary': 'Twelve plans reviewed this fortnight.', 'findings': '- Video use improved',
                 'actions': '- Support new teachers'}
        with mock.patch('quality.ai.complete', return_value=AIResult(text='{}', provider='groq', model='x', data=draft)) as ai:
            r = self.as_user(self.u_hod, 'post', '/quality/reports/draft-with-ai/', {
                'period_start': (today - timedelta(days=13)).isoformat(), 'period_end': today.isoformat(),
                'notes': 'Lab projector broken'})
        self.assertEqual(r.json()['summary'], 'Twelve plans reviewed this fortnight.')
        prompt = ai.call_args.args[3]
        self.assertIn('Lab projector broken', prompt)
        self.assertIn('Teachers in the department', prompt)
        self.assertEqual(self.as_user(self.u_tolu, 'post', '/quality/reports/draft-with-ai/', {}).status_code, 403)

    def test_hod_sends_a_report_back(self):
        n = pg.current_fortnight(self.term)
        report = pg.report_for(self.tolu, self.jss1, self.maths, self.term, n, create=True)
        from django.http import QueryDict
        data = QueryDict(mutable=True)
        data.update({f'rating_{self.ada.pk}': 'GOOD', f'rating_{self.ben.pk}': 'FAIR'})
        pg.save(report, data, submit=True, user=self.u_tolu)
        r = self.as_user(self.u_hod, 'post', f'/quality/progress/{report.pk}/', {'action': 'return', 'comment': ''})
        report.refresh_from_db()
        self.assertEqual(report.status, ProgressReport.SUBMITTED)      # a comment is needed to send it back
        self.as_user(self.u_hod, 'post', f'/quality/progress/{report.pk}/', {'action': 'return',
                                                                             'comment': 'Add next steps'})
        report.refresh_from_db()
        self.assertEqual(report.status, ProgressReport.RETURNED)
        page = self.as_user(self.u_tolu, 'get', f'/quality/progress/write/?class={self.jss1.pk}&subject={self.maths.pk}&f={n}')
        self.assertContains(page, 'Add next steps')
        # Another teacher cannot open it
        nosy = make_teacher(self.school, username='nosy', full_name='NOSY TEACHER')
        self.assertEqual(self.as_user(nosy, 'get', f'/quality/progress/{report.pk}/').status_code, 404)
