"""
Term Results › skills & behaviour and remarks, and Enter Scores: what a teacher ticks or types always goes to the
learner, subject and term on the screen.

- A term goes with its own session: a save that names another session is filed under the term's session, and the
  report card reads it back from there (an old "1st Term" picked with this year's session no longer hides ticks).
- Taking a tick off clears the rating (it used to save the same rating again); a rating is 1 to 5.
- Unknown learners, terms or skills are refused.
- The term list says which session each term is in and which is current; previous / next learner links.
- Enter Scores saves only the rows of the sheet being saved, under the chosen term's session.
"""
import json
from datetime import timedelta

from django.utils import timezone

from academics.models import AcademicSession, Term
from results.models import HosRemark, Skill, SkillAssessment, SubjectTeacherRemark, TeacherRemark, TermResult
from tenants.middleware import set_current_tenant
from users.models import ClassSubject, Subject

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student


class _Base(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.jss1 = make_class(self.school, 'JSS 1')
        self.ada = make_student(self.school, 'A/001', full_name='ADA OBI', school_class=self.jss1)
        self.ben = make_student(self.school, 'A/002', full_name='BEN EZE', school_class=self.jss1)
        set_current_tenant(self.school)
        today = timezone.localdate()
        self.old = AcademicSession.objects.create(tenant=self.school, name='2025/2026',
                                                  start_date=today - timedelta(days=400))
        self.now = AcademicSession.objects.create(tenant=self.school, name='2026/2027', is_active=True,
                                                  start_date=today - timedelta(days=60))
        self.old_term = Term.objects.create(tenant=self.school, name='1st Term', session=self.old,
                                            start_date=today - timedelta(days=390))
        self.term = Term.objects.create(tenant=self.school, name='1st Term', session=self.now, is_active=True,
                                        start_date=today - timedelta(days=30), end_date=today + timedelta(days=30))
        self.neat = Skill.objects.create(tenant=self.school, name='Neatness', category='behaviour')
        self.maths = Subject.objects.create(tenant=self.school, name='Mathematics')
        self.english = Subject.objects.create(tenant=self.school, name='English')
        for s in (self.maths, self.english):
            ClassSubject.objects.create(tenant=self.school, school_class=self.jss1, subject=s)
        self.h = self.host(self.school)
        self.client.force_login(self.admin)

    def skill(self, score, student=None, session=None):
        return self.client.post(self.url('save_skill_assessment'),
                                data=json.dumps({'student': (student or self.ada).pk, 'skill': self.neat.pk,
                                                 'term': self.term.pk, 'session': (session or self.now).pk,
                                                 'score': score}),
                                content_type='application/json', HTTP_HOST=self.h)

    def url(self, name):
        from django.urls import reverse
        return reverse(f'results:{name}')

    def rating(self, student=None):
        set_current_tenant(self.school)
        a = SkillAssessment.objects.filter(student=student or self.ada, skill=self.neat).first()
        return (a.score, a.session_id) if a else None


class ReportCardSaveTests(_Base):

    def test_tick_change_and_take_off(self):
        self.assertEqual(self.skill('4').json()['status'], 'saved')
        self.assertEqual(self.rating(), (4, self.now.pk))
        self.skill('2')
        self.assertEqual(self.rating(), (2, self.now.pk))
        self.skill('')                                                   # the tick taken off
        self.assertIsNone(self.rating())
        self.assertIsNone(self.rating(self.ben))                         # Ben was never touched

    def test_the_session_is_always_the_terms_own(self):
        self.skill('5', session=self.old)                                # the session box said last year
        self.assertEqual(self.rating(), (5, self.now.pk))
        page = self.client.get(f'/results/term/?class={self.jss1.pk}&student={self.ada.pk}&term={self.term.pk}'
                               f'&session={self.old.pk}', HTTP_HOST=self.h)
        self.assertEqual(page.context['session'], self.now)
        self.assertEqual(page.context['assessment_dict'], {self.neat.pk: 5})

    def test_bad_saves_are_refused(self):
        self.assertEqual(self.skill('9').status_code, 400)
        r = self.client.post(self.url('save_skill_assessment'), data=json.dumps(
            {'student': 99999, 'skill': self.neat.pk, 'term': self.term.pk, 'session': self.now.pk, 'score': 3}),
            content_type='application/json', HTTP_HOST=self.h)
        self.assertEqual(r.status_code, 400)
        self.assertIsNone(self.rating())

    def test_remarks_go_to_the_learner_subject_and_term(self):
        common = {'student_id': self.ada.pk, 'term_id': self.term.pk, 'session_id': self.old.pk}
        self.client.post(self.url('save_subject_remark'), {**common, 'subject_id': self.english.pk,
                                                           'remark': 'Reads well'}, HTTP_HOST=self.h)
        self.client.post(self.url('save_teacher_remark'), {**common, 'remark': 'A good term'}, HTTP_HOST=self.h)
        self.client.post(self.url('save_hos_remark'), {**common, 'remark': 'Well done'}, HTTP_HOST=self.h)
        set_current_tenant(self.school)
        r = SubjectTeacherRemark.objects.get()
        self.assertEqual((r.student, r.subject, r.term, r.session, r.remark),
                         (self.ada, self.english, self.term, self.now, 'Reads well'))
        self.assertEqual(TeacherRemark.objects.get(student=self.ada).session, self.now)
        self.assertEqual(HosRemark.objects.get(student=self.ada).session, self.now)
        bad = self.client.post(self.url('save_subject_remark'), {**common, 'subject_id': 99999, 'remark': 'x'},
                               HTTP_HOST=self.h)
        self.assertEqual(bad.status_code, 400)

    def test_term_list_names_the_session_and_next_learner(self):
        page = self.client.get(f'/results/term/?class={self.jss1.pk}&student={self.ada.pk}&term={self.term.pk}',
                               HTTP_HOST=self.h)
        self.assertContains(page, '1st Term · 2026/2027 (current)')
        self.assertContains(page, '1st Term · 2025/2026')
        self.assertContains(page, 'Ticks and remarks save to <b>ADA OBI</b>')
        self.assertContains(page, f'student={self.ben.pk}&term={self.term.pk}')    # Next learner
        self.assertContains(page, 'onchange="filterNow(this)"')

    def test_no_term_chosen_shows_the_current_term_only(self):
        set_current_tenant(self.school)
        TermResult.objects.create(tenant=self.school, student=self.ada, class_assigned=self.jss1,
                                  subject=self.maths, term=self.old_term, session=self.old, exam_score=40)
        TermResult.objects.create(tenant=self.school, student=self.ada, class_assigned=self.jss1,
                                  subject=self.maths, term=self.term, session=self.now, exam_score=55)
        page = self.client.get(f'/results/term/?class={self.jss1.pk}&student={self.ada.pk}', HTTP_HOST=self.h)
        self.assertEqual([r.term_id for r in page.context['results']], [self.term.pk])
        page = self.client.get(f'/results/term/?class={self.jss1.pk}&student={self.ada.pk}&session={self.old.pk}',
                               HTTP_HOST=self.h)
        self.assertEqual(page.context['term'], self.old_term)
        self.assertEqual([r.term_id for r in page.context['results']], [self.old_term.pk])


class ScoreSheetTests(_Base):
    """Enter Scores: the sheet's own rows only, under the chosen term's session."""

    def sheet(self, subject, term=None):
        return self.client.get(f'/results/manual-scores/?class={self.jss1.pk}&subject={subject.pk}'
                               f'&term={(term or self.term).pk}', HTTP_HOST=self.h)

    def test_scores_stay_on_their_own_sheet(self):
        self.sheet(self.maths)
        self.sheet(self.english)
        set_current_tenant(self.school)
        maths_ada = TermResult.objects.get(student=self.ada, subject=self.maths)
        eng_ada = TermResult.objects.get(student=self.ada, subject=self.english)
        # a stale Maths page posting while English is named in the form: the Maths row is not touched
        self.client.post(f'/results/manual-scores/?class={self.jss1.pk}&subject={self.english.pk}&term={self.term.pk}',
                         {'class': self.jss1.pk, 'subject': self.english.pk, 'term': self.term.pk,
                          f'exam_{maths_ada.pk}': '50', f'exam_{eng_ada.pk}': '45'}, HTTP_HOST=self.h)
        set_current_tenant(self.school)
        maths_ada.refresh_from_db()
        eng_ada.refresh_from_db()
        self.assertEqual((maths_ada.exam_score, eng_ada.exam_score), (0, 45))

    def test_a_subject_nobody_has_on_their_list_is_open_to_everyone(self):
        from users.models import StudentSubject
        set_current_tenant(self.school)
        for st in (self.ada, self.ben):                       # lists made before English came to the class
            StudentSubject.objects.create(tenant=self.school, student=st, subject=self.maths)
        self.sheet(self.english)
        set_current_tenant(self.school)
        self.assertFalse(TermResult.objects.filter(subject=self.english, is_not_offering=True).exists())
        # a sheet opened before the fix (everyone marked Not Offering, no marks) is put right when it opens
        TermResult.objects.filter(subject=self.english).update(is_not_offering=True, grade='ABS')
        page = self.sheet(self.english)
        set_current_tenant(self.school)
        self.assertFalse(TermResult.objects.filter(subject=self.english, is_not_offering=True).exists())
        self.assertNotContains(page, 'Every learner is marked Not Offering')
        # but a learner whose list leaves Maths out, while others have it, does not offer Maths
        StudentSubject.objects.filter(student=self.ben).delete()
        StudentSubject.objects.create(tenant=self.school, student=self.ben, subject=self.english)
        page = self.sheet(self.maths)
        set_current_tenant(self.school)
        ben = TermResult.objects.get(student=self.ben, subject=self.maths)
        self.assertTrue(ben.is_not_offering)
        self.assertContains(page, f'name="exam_{ben.pk}"')            # boxes are there, ready to switch on
        self.assertContains(page, 'Not Offering This Subject')

    def test_an_older_term_uses_its_own_session(self):
        page = self.sheet(self.maths, self.old_term)
        self.assertContains(page, '1st Term · 2025/2026')
        self.assertContains(page, 'onchange="sheetChange(this)"')
        set_current_tenant(self.school)
        self.assertEqual(set(TermResult.objects.filter(term=self.old_term).values_list('session_id', flat=True)),
                         {self.old.pk})


class OwnClassesTests(_Base):
    """A teacher sees, and saves on, the report sheets of their own classes only; leaders see every class."""

    def setUp(self):
        super().setUp()
        from users.models import Staff, StaffSubjectClass
        from .factories import make_teacher
        self.jss2 = make_class(self.school, 'JSS 2')
        self.cy = make_student(self.school, 'A/003', full_name='CY OKON', school_class=self.jss2)
        self.tolu = make_teacher(self.school, username='tolu', full_name='TOLU ADE')
        set_current_tenant(self.school)
        self.staff = Staff.objects.get(user=self.tolu)
        StaffSubjectClass.objects.create(tenant=self.school, staff=self.staff, subject=self.maths,
                                         school_class=self.jss1)
        self.client.force_login(self.tolu)

    def test_only_my_classes_and_learners(self):
        page = self.client.get('/results/term/', HTTP_HOST=self.h)
        self.assertEqual([c.name for c in page.context['classes']], ['JSS 1'])
        self.assertEqual({s.full_name for s in page.context['students']}, {'ADA OBI', 'BEN EZE'})
        page = self.client.get(f'/results/term/?class={self.jss2.pk}&student={self.cy.pk}', HTTP_HOST=self.h)
        self.assertIsNone(page.context['student'])
        self.assertNotContains(page, 'CY OKON')

    def test_form_teacher_sees_the_form_class(self):
        set_current_tenant(self.school)
        self.jss2.form_teachers.add(self.staff)
        page = self.client.get('/results/term/', HTTP_HOST=self.h)
        self.assertEqual([c.name for c in page.context['classes']], ['JSS 1', 'JSS 2'])

    def test_saves_for_my_learners_only(self):
        self.assertEqual(self.skill('4').status_code, 200)
        self.assertEqual(self.rating(), (4, self.now.pk))
        self.assertEqual(self.skill('4', student=self.cy).status_code, 403)
        self.assertIsNone(self.rating(self.cy))

    def test_leaders_see_every_class(self):
        from users.models import Staff
        set_current_tenant(self.school)
        Staff.objects.filter(pk=self.staff.pk).update(role='PRINCIPAL')
        page = self.client.get('/results/term/', HTTP_HOST=self.h)
        self.assertEqual({c.name for c in page.context['classes']}, {'JSS 1', 'JSS 2'})

    def test_enter_scores_lists_my_classes_and_subjects_even_with_the_score_permission(self):
        from users.models import Staff
        set_current_tenant(self.school)
        Staff.objects.filter(pk=self.staff.pk).update(can_enter_scores=True)
        page = self.client.get('/results/manual-scores/', HTTP_HOST=self.h)
        self.assertEqual([c.name for c in page.context['classes']], ['JSS 1'])
        page = self.client.get(f'/results/manual-scores/?class={self.jss1.pk}&term={self.term.pk}', HTTP_HOST=self.h)
        self.assertEqual([x.name for x in page.context['subjects']], ['Mathematics'])
        self.assertEqual(page.context['selected_subject'], str(self.maths.pk))       # the only subject opens
        page = self.client.get(f'/results/manual-scores/?class={self.jss1.pk}&subject={self.english.pk}'
                               f'&term={self.term.pk}', HTTP_HOST=self.h)
        self.assertEqual(page.status_code, 302)                                     # not their subject
        self.client.force_login(self.admin)
        page = self.client.get('/results/manual-scores/', HTTP_HOST=self.h)
        self.assertEqual({c.name for c in page.context['classes']}, {'JSS 1', 'JSS 2'})

    def test_term_attendance_for_my_classes_only(self):
        from results.models import StudentTermAttendance
        page = self.client.get('/results/attendance/', HTTP_HOST=self.h)
        self.assertEqual(page.status_code, 200)
        self.assertEqual([c.name for c in page.context['classes']], ['JSS 1'])
        q = f'?class={self.jss1.pk}&term={self.term.pk}&session={self.now.pk}'
        self.client.post('/results/attendance/' + q, {'class': self.jss1.pk, 'term': self.term.pk,
                                                       'session': self.now.pk, f'days_{self.ada.pk}': '60'},
                         HTTP_HOST=self.h)
        q2 = f'?class={self.jss2.pk}&term={self.term.pk}&session={self.now.pk}'
        self.client.post('/results/attendance/' + q2, {'class': self.jss2.pk, 'term': self.term.pk,
                                                        'session': self.now.pk, f'days_{self.cy.pk}': '60'},
                         HTTP_HOST=self.h)
        set_current_tenant(self.school)
        self.assertEqual(StudentTermAttendance.objects.get(student=self.ada).days_present, 60)
        self.assertFalse(StudentTermAttendance.objects.filter(student=self.cy).exists())    # not their class


class MovedLearnerScoreSheetTests(TenantTestCase):
    """A learner moved to another class keeps their result for a subject; opening the new class's sheet never
    fails trying to add a second one (it used to crash with a duplicate-key error)."""

    def test_moved_learner_sheet_opens(self):
        from datetime import timedelta
        from django.utils import timezone
        from academics.models import AcademicSession, Term
        from results.models import TermResult
        from users.models import ClassSubject, Subject
        from tests.factories import make_admin, make_class, make_school, make_student
        from tenants.middleware import set_current_tenant
        school = make_school('alpha'); admin = make_admin(school)
        old, new = make_class(school, 'GRADE ONE BIXBY'), make_class(school, 'GRADE ONE SPARKLES')
        kid = make_student(school, 'INT/2536', full_name='ISRAEL ABRAHAM', school_class=old)
        set_current_tenant(school)
        session = AcademicSession.objects.create(tenant=school, name='2026/2027', is_active=True)
        term = Term.objects.create(tenant=school, name='1st Term', session=session, is_active=True,
                                   start_date=timezone.localdate() - timedelta(days=30))
        french = Subject.objects.create(tenant=school, name='FRENCH')
        for c in (old, new):
            ClassSubject.objects.create(tenant=school, school_class=c, subject=french)
        TermResult.objects.create(tenant=school, student=kid, class_assigned=old, subject=french, term=term,
                                  session=session, exam_score=40)
        kid.class_assigned = new; kid.save()
        self.client.force_login(admin)
        r = self.client.get(f'/results/manual-scores/?class={new.pk}&subject={french.pk}&term={term.pk}',
                            HTTP_HOST=self.host(school))
        self.assertEqual(r.status_code, 200)
        set_current_tenant(school)
        tr = TermResult.objects.get(student=kid, subject=french)
        self.assertEqual((tr.class_assigned_id, tr.exam_score), (new.pk, 40))     # kept, now in the new class
