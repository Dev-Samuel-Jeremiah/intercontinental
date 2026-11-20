"""
Quality assurance: the HOD and QA roles; lesson plans and notes checked by the HOD and tracked by QA (submitted, on
time, late, missing, approved first time); book inspections; HOD monitoring; development plans with check-ins;
training recommended and logged; the QA score and dashboard; the HOD desk.
"""
from datetime import date, timedelta

from django.test import Client
from django.utils import timezone

from academics.models import AcademicSession, Term
from curriculum.models import Department, LessonNote
from hr.models import TrainingRecord
from notifications.models import Notification
from quality import services as svc
from quality.models import BookCheck, DevelopmentPlan, Training, TrainingSeat
from tenants.middleware import set_current_tenant
from users.models import Staff, StaffSubjectClass, Subject

from .factories import TenantTestCase, make_admin, make_class, make_school, make_teacher


class QualityTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.u_qa = make_teacher(self.school, username='qa', full_name='QUALITY OFFICER')
        self.u_hod = make_teacher(self.school, username='hod', full_name='HEAD MATHS')
        self.u_tolu = make_teacher(self.school, username='tolu', full_name='TOLU ADE')
        self.u_other = make_teacher(self.school, username='other', full_name='OTHER TEACHER')
        set_current_tenant(self.school)
        Staff.objects.filter(user=self.u_qa).update(role='QA')
        Staff.objects.filter(user=self.u_hod).update(role='HOD')
        self.qa, self.hod = Staff.objects.get(user=self.u_qa), Staff.objects.get(user=self.u_hod)
        self.tolu, self.other = Staff.objects.get(user=self.u_tolu), Staff.objects.get(user=self.u_other)
        self.maths = Subject.objects.create(tenant=self.school, name='Mathematics')
        self.english = Subject.objects.create(tenant=self.school, name='English')
        self.jss1 = make_class(self.school, 'JSS 1')
        set_current_tenant(self.school)
        StaffSubjectClass.objects.create(tenant=self.school, staff=self.tolu, subject=self.maths, school_class=self.jss1)
        StaffSubjectClass.objects.create(tenant=self.school, staff=self.other, subject=self.english, school_class=self.jss1)
        dept = Department.objects.create(tenant=self.school, name='Mathematics', hod=self.hod)
        dept.subjects.add(self.maths)
        session = AcademicSession.objects.create(tenant=self.school, name='2026/2027', is_active=True)
        today = timezone.localdate()
        monday = today - timedelta(days=today.weekday())
        self.term = Term.objects.create(tenant=self.school, session=session, name='1st Term', is_active=True,
                                        start_date=monday - timedelta(weeks=2), end_date=monday + timedelta(weeks=10))

    def as_user(self, user, method, path, data=None, **kw):
        c = Client()
        c.force_login(user)
        return getattr(c, method)(path, data or {}, HTTP_HOST=self.host(self.school), **kw)

    def again(self):
        set_current_tenant(self.school)

    def note(self, week, kind, submitted_at, status=LessonNote.APPROVED, returns=0):
        return LessonNote.objects.create(tenant=self.school, teacher=self.tolu, subject=self.maths, school_class=self.jss1,
                                         term=self.term, week=week, kind=kind, title=f'W{week} {kind}', content='x' * 30,
                                         status=status, submitted_at=submitted_at, first_submitted_at=submitted_at,
                                         returns=returns, reviewed_by=self.hod)

    def test_roles_and_dashboards(self):
        self.assertRedirects(self.as_user(self.u_qa, 'get', '/dashboard/'), '/quality/', fetch_redirect_response=False)
        self.assertRedirects(self.as_user(self.u_hod, 'get', '/dashboard/'), '/dashboard/teacher/', fetch_redirect_response=False)
        teacher_page = self.as_user(self.u_hod, 'get', '/dashboard/teacher/')
        self.assertContains(teacher_page, 'HOD desk')
        self.assertContains(self.as_user(self.u_qa, 'get', '/quality/'), 'Teaching &amp; learning <em>quality</em>')
        self.assertContains(self.as_user(self.u_hod, 'get', '/quality/hod/'), 'TOLU ADE')
        self.assertNotContains(self.as_user(self.u_hod, 'get', '/quality/hod/'), 'OTHER TEACHER')   # not in maths
        # Teachers and HODs do not get the QA pages
        for user in (self.u_tolu, self.u_hod):
            self.assertRedirects(self.as_user(user, 'get', '/quality/'), '/dashboard/', fetch_redirect_response=False)
        # HOD and QA count as teachers (e.g. for lesson observations and pick lists)
        self.assertIn('HOD', Staff.TEACHING_ROLES)
        self.assertIn('QA', Staff.TEACHING_ROLES)

    def test_planning_tracker_counts(self):
        cfg = svc.settings_for(self.school)
        due1, due2 = svc.due_at(self.term, 1, cfg), svc.due_at(self.term, 2, cfg)
        self.note(1, 'PLAN', due1 - timedelta(hours=5))                                  # on time
        self.note(1, 'NOTE', due1 + timedelta(hours=30), returns=1)                      # late, approved after a return
        self.note(2, 'PLAN', due2 - timedelta(hours=1), status=LessonNote.RETURNED, returns=1)
        plan = svc.planning(self.school, self.term, cfg)
        self.assertEqual(plan['weeks'][:2], [1, 2])
        p = plan['people'][self.tolu.pk]
        expected = len(plan['weeks']) * 2                                                # plan + note each week
        self.assertEqual((p['expected'], p['submitted'], p['on_time'], p['late']), (expected, 3, 2, 1))
        self.assertEqual((p['approved'], p['first_time'], p['returned'], p['missing']), (2, 1, 1, expected - 3))
        page = self.as_user(self.u_qa, 'get', '/quality/planning/')
        self.assertContains(page, 'TOLU ADE')
        self.assertContains(page, 'Not submitted')
        # The HOD's return is counted on the note
        n = self.note(3 if 3 in plan['weeks'] else 2, 'NOTE', timezone.now(), status=LessonNote.SUBMITTED)
        self.as_user(self.u_hod, 'post', f'/curriculum/notes/{n.pk}/', {'action': 'return', 'comment': 'Add objectives'})
        self.again()
        n.refresh_from_db()
        self.assertEqual((n.status, n.returns), (LessonNote.RETURNED, 1))

    def test_book_inspection(self):
        cfg = svc.settings_for(self.school)
        crit = cfg.book_criteria.splitlines()
        data = {'teacher': self.tolu.pk, 'subject': self.maths.pk, 'school_class': self.jss1.pk, 'books_seen': 5,
                'strengths': 'Neat books', 'improvements': 'Mark weekly', 'shared': '1',
                **{f'c{i}': '3' for i in range(len(crit))}}
        # The maths HOD can inspect a maths teacher; not a teacher outside the department
        self.as_user(self.u_hod, 'post', '/quality/books/new/', data)
        self.again()
        b = BookCheck.objects.get()
        self.assertEqual((b.teacher, b.overall, b.inspector), (self.tolu, 75, self.u_hod))
        self.as_user(self.u_hod, 'post', '/quality/books/new/', {**data, 'teacher': self.other.pk})
        self.again()
        self.assertEqual(BookCheck.objects.count(), 1)
        # The teacher is told, sees it and marks it read; another teacher cannot open it
        self.assertTrue(Notification.objects.filter(recipient=self.u_tolu, title='Book inspection feedback').exists())
        self.assertContains(self.as_user(self.u_tolu, 'get', f'/quality/books/{b.pk}/'), 'Mark weekly')
        self.as_user(self.u_tolu, 'post', f'/quality/books/{b.pk}/')
        self.again()
        b.refresh_from_db()
        self.assertIsNotNone(b.acknowledged_at)
        self.assertEqual(self.as_user(self.u_other, 'get', f'/quality/books/{b.pk}/').status_code, 404)
        # Every score is needed
        page = self.as_user(self.u_qa, 'post', '/quality/books/new/', {**data, 'c0': ''}, follow=True)
        self.assertContains(page, 'from 1 to 4')

    def test_hod_monitoring_and_review(self):
        cfg = svc.settings_for(self.school)
        old = timezone.now() - timedelta(hours=cfg.review_target_hours + 10)
        LessonNote.objects.create(tenant=self.school, teacher=self.tolu, subject=self.maths, school_class=self.jss1,
                                  term=self.term, week=1, title='Waiting', content='x' * 30, status=LessonNote.SUBMITTED,
                                  submitted_at=old, first_submitted_at=old)
        rows = svc.hod_metrics(self.school, self.term, cfg)
        self.assertEqual((rows[0]['hod'], rows[0]['pending'], rows[0]['overdue']), (self.hod, 1, 1))
        self.assertContains(self.as_user(self.u_qa, 'get', '/quality/hods/'), 'HEAD MATHS')
        crit = cfg.hod_criteria.splitlines()
        self.as_user(self.u_qa, 'post', '/quality/hods/review/', {'hod': self.hod.pk, 'actions': 'Clear the queue',
                                                                    'shared': '1', **{f'c{i}': '2' for i in range(len(crit))}})
        self.again()
        self.assertContains(self.as_user(self.u_hod, 'get', '/quality/hod/'), 'QA reviews of my department')

    def test_development_plan_and_training(self):
        today = timezone.localdate()
        self.as_user(self.u_qa, 'post', '/quality/development/plans/new/', {
            'staff': self.tolu.pk, 'areas': ['ASSESSMENT', 'PLANNING'], 'reason': 'Books 40%',
            'targets': 'Mark weekly\nSubmit plans by Monday', 'coach': self.hod.pk,
            'review_on': (today + timedelta(days=14)).isoformat(), 'ends_on': (today + timedelta(days=42)).isoformat()})
        self.again()
        p = DevelopmentPlan.objects.get()
        self.assertEqual((p.staff, p.coach, p.target_list), (self.tolu, self.hod, ['Mark weekly', 'Submit plans by Monday']))
        self.assertTrue(Notification.objects.filter(recipient=self.u_hod, title__contains='coaching').exists())
        # The coach records a check-in; the teacher adds a reflection; QA closes it
        self.as_user(self.u_hod, 'post', f'/quality/development/plans/{p.pk}/', {'action': 'checkin', 'progress': 3, 'note': 'Books marked'})
        self.as_user(self.u_tolu, 'post', f'/quality/development/plans/{p.pk}/', {'action': 'reflect', 'note': 'It helps'})
        self.as_user(self.u_qa, 'post', f'/quality/development/plans/{p.pk}/', {'action': 'close', 'status': 'COMPLETED', 'outcome': 'Met'})
        self.again()
        p.refresh_from_db()
        self.assertEqual((p.status, p.checkins.count()), ('COMPLETED', 2))
        self.assertEqual(self.as_user(self.u_other, 'get', f'/quality/development/plans/{p.pk}/').status_code, 404)
        # Training: recommended (they are told), marked attended (goes on their HR record), reflected on
        self.as_user(self.u_qa, 'post', '/quality/development/training/new/', {
            'title': 'Assessment for learning', 'date': today.isoformat(), 'area': 'ASSESSMENT', 'hours': '2',
            'staff': [self.tolu.pk], 'reason': 'After your book inspection'})
        self.again()
        t = Training.objects.get()
        seat = TrainingSeat.objects.get()
        self.assertTrue(Notification.objects.filter(recipient=self.u_tolu, title__contains='Training recommended').exists())
        self.as_user(self.u_qa, 'post', f'/quality/development/training/{t.pk}/', {'action': 'mark', 'seat': seat.pk, 'status': 'ATTENDED', 'impact': '4'})
        self.again()
        self.assertTrue(TrainingRecord.objects.filter(staff=self.tolu, title='Assessment for learning').exists())
        self.as_user(self.u_tolu, 'post', '/quality/mine/', {'action': 'reflect', 'seat': seat.pk, 'reflection': 'Use exit tickets'})
        self.again()
        self.assertEqual(TrainingSeat.objects.get().reflection, 'Use exit tickets')

    def test_scores_and_dashboard(self):
        cfg = svc.settings_for(self.school)
        crit = cfg.book_criteria.splitlines()
        BookCheck.objects.create(tenant=self.school, teacher=self.tolu, inspector=self.u_qa, overall=40,
                                 scores=[{'criterion': c, 'score': 2} for c in crit])
        rows = {r['staff'].pk: r for r in svc.teacher_profiles(self.school, self.term, cfg)}
        self.assertEqual(rows[self.tolu.pk]['books'], 40)
        self.assertEqual(rows[self.tolu.pk]['rag'], 'red')                        # nothing submitted, poor books
        page = self.as_user(self.u_qa, 'get', '/quality/')
        self.assertContains(page, 'Teachers who need help')
        self.assertContains(page, 'TOLU ADE')
        report = self.as_user(self.u_qa, 'get', '/quality/teachers/?band=red')
        self.assertContains(report, 'TOLU ADE')
        self.assertContains(self.as_user(self.u_qa, 'get', f'/quality/teachers/{self.tolu.pk}/'), 'Quality profile')
        # QA observes any teacher
        from curriculum.staffing import may_observe
        self.assertTrue(may_observe(self.u_qa, self.other))
        self.assertFalse(may_observe(self.u_hod, self.other))                    # not in the HOD's department

    def test_lesson_plan_kind(self):
        page = self.as_user(self.u_tolu, 'get', '/curriculum/notes/new/?kind=PLAN')
        self.assertContains(page, 'value="PLAN" style="width:auto" checked')
        self.assertContains(self.as_user(self.u_tolu, 'get', '/curriculum/notes/'), 'New lesson plan')
