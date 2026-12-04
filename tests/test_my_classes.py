"""
My Classes: a teacher's dashboard card opens the list of the classes they teach, and each subject has
an Enter scores button. A teacher can enter scores for their own subjects and classes without the
"Enter scores" permission switch, but not for anyone else's.
"""
from datetime import timedelta

from django.utils import timezone

from academics.models import AcademicSession, Term
from results.models import TermResult
from tenants.middleware import set_current_tenant
from users.models import ClassSubject, Staff, StaffSubjectClass, Subject

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student, make_teacher


class MyClassesTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.user = make_teacher(self.school, username='t.musa', full_name='Musa Bello')
        set_current_tenant(self.school)
        self.teacher = Staff.objects.get(user=self.user)
        self.assertFalse(self.teacher.can_enter_scores)                       # no special permission
        today = timezone.localdate()
        session = AcademicSession.objects.create(tenant=self.school, name='2026/2027',
                                                 start_date=today - timedelta(days=60), is_active=True)
        self.term = Term.objects.create(tenant=self.school, name='1st Term', session=session,
                                        start_date=today - timedelta(days=30), end_date=today + timedelta(days=60),
                                        is_active=True)
        self.jss1, self.jss2 = make_class(self.school, 'JSS 1A'), make_class(self.school, 'JSS 2A')
        self.maths = Subject.objects.create(tenant=self.school, name='Mathematics')
        self.english = Subject.objects.create(tenant=self.school, name='English')
        for c in (self.jss1, self.jss2):
            for s in (self.maths, self.english):
                ClassSubject.objects.create(tenant=self.school, school_class=c, subject=s)
        StaffSubjectClass.objects.create(tenant=self.school, staff=self.teacher, subject=self.maths, school_class=self.jss1)
        self.ada = make_student(self.school, 'STU001', full_name='ADA BELLO', school_class=self.jss1)
        self.bola = make_student(self.school, 'STU002', full_name='BOLA ADE', school_class=self.jss1)

    def get(self, path):
        self.client.force_login(self.user)
        return self.client.get(path, HTTP_HOST=self.host(self.school), follow=True)

    def test_the_dashboard_card_opens_my_classes(self):
        page = self.get('/dashboard/')
        self.assertContains(page, 'href="/teaching/my-classes/"')
        page = self.get('/teaching/my-classes/')
        self.assertContains(page, 'JSS 1A')
        self.assertNotContains(page, 'JSS 2A')                                 # not mine
        self.assertContains(page, 'Mathematics')
        self.assertContains(page, '0 of 2 scores entered')
        self.assertContains(page, f'?class={self.jss1.pk}&amp;subject={self.maths.pk}&amp;term={self.term.pk}')

    def test_a_teacher_enters_scores_for_their_own_class_without_the_permission(self):
        url = f'/results/manual-scores/?class={self.jss1.pk}&subject={self.maths.pk}&term={self.term.pk}'
        page = self.get(url)
        self.assertContains(page, 'ADA BELLO')
        tr = TermResult.objects.get(student=self.ada, subject=self.maths)
        self.client.post('/results/manual-scores/', {'class': self.jss1.pk, 'subject': self.maths.pk,
                                                     'term': self.term.pk, f'ca1_{tr.id}': 8, f'exam_{tr.id}': 50},
                         HTTP_HOST=self.host(self.school))
        tr.refresh_from_db()
        self.assertEqual(tr.exam_score, 50)
        self.assertContains(self.get('/teaching/my-classes/'), '1 of 2 scores entered')

    def test_only_their_own_classes_and_subjects(self):
        page = self.get('/results/manual-scores/')
        self.assertContains(page, 'JSS 1A')
        self.assertNotContains(page, 'JSS 2A')
        page = self.get(f'/results/manual-scores/?class={self.jss1.pk}&subject={self.english.pk}&term={self.term.pk}')
        self.assertContains(page, 'only for the subjects you teach in your own classes')
        self.assertFalse(TermResult.objects.filter(subject=self.english).exists())
        self.get(f'/results/manual-scores/?class={self.jss2.pk}&subject={self.maths.pk}&term={self.term.pk}')
        self.assertFalse(TermResult.objects.filter(class_assigned=self.jss2).exists())
        sheet = self.get(f'/results/scores/sheet/?class={self.jss2.pk}&subject={self.maths.pk}&term={self.term.pk}')
        self.assertNotEqual(sheet.get('Content-Type', ''),
                            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        own = self.get(f'/results/scores/sheet/?class={self.jss1.pk}&subject={self.maths.pk}&term={self.term.pk}')
        self.assertIn('spreadsheetml', own.get('Content-Type', ''))

    def test_a_teacher_with_no_subjects_is_still_refused(self):
        make_teacher(self.school, username='t.none', full_name='No Subjects')
        from users.models import User
        self.client.force_login(User.objects.get(username='t.none'))
        page = self.client.get('/results/manual-scores/', HTTP_HOST=self.host(self.school), follow=True)
        self.assertContains(page, 'No class and subject is assigned to you yet.')
        self.assertContains(self.client.get('/teaching/my-classes/', HTTP_HOST=self.host(self.school), follow=True),
                            'No classes are assigned to you yet')

    def test_administrators_still_enter_any_scores(self):
        self.client.force_login(self.admin)
        page = self.client.get(f'/results/manual-scores/?class={self.jss2.pk}&subject={self.english.pk}&term={self.term.pk}',
                               HTTP_HOST=self.host(self.school), follow=True)
        self.assertNotContains(page, 'only for the subjects you teach')
        self.assertTrue(TermResult.objects.filter(class_assigned=self.jss2, subject=self.english).exists() or
                        not self.jss2.student_set.exists())


class ParentResultsLinkTests(TenantTestCase):
    """A parent's "View Results" opens their dashboard (with the child's report cards), never an error."""

    def test_parent_results_go_to_the_dashboard(self):
        from users.models import User
        school = make_school('alpha')
        set_current_tenant(school)
        kid = make_student(school, 'STU9', full_name='KID ONE', school_class=make_class(school, 'JSS 1A'))
        parent = User.objects.create_user(username=f'parent_{kid.pk}', password='x', tenant=school, is_parent=True,
                                          email='someone-else@example.com')
        self.client.force_login(parent)
        r = self.client.get('/results/term/', HTTP_HOST=self.host(school), follow=True)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.redirect_chain[-1][0], '/results/dashboard/')        # the parent's Results page
        self.assertContains(r, 'KID ONE')
        self.assertContains(r, 'No report card has been published for KID ONE yet')
        # a published report card can be opened from it
        from datetime import date
        from academics.models import AcademicSession, Term
        from results.models import TermResult
        from users.models import ClassSubject, Subject
        set_current_tenant(school)
        session = AcademicSession.objects.create(tenant=school, name='2026/2027', is_active=True)
        term = Term.objects.create(tenant=school, name='1st Term', session=session, is_active=True,
                                   start_date=date(2026, 9, 1))
        maths = Subject.objects.create(tenant=school, name='Maths')
        ClassSubject.objects.create(tenant=school, school_class=kid.class_assigned, subject=maths)
        TermResult.objects.create(tenant=school, student=kid, class_assigned=kid.class_assigned, subject=maths,
                                  term=term, session=session, exam_score=50, published=True)
        r = self.client.get(f'/results/dashboard/?student={kid.pk}', HTTP_HOST=self.host(school))
        self.assertContains(r, f'/results/results/{kid.pk}/{session.pk}/{term.pk}/')
        self.assertContains(r, 'Open 1st Term 2026/2027 report card')


class TeacherCbtScoresTests(MyClassesTests):
    """CBT Scores, like score entry, opens for a teacher's own classes and subjects only."""

    def test_cbt_scores_for_my_own_class(self):
        page = self.get('/results/cbt-scores/')
        self.assertContains(page, 'JSS 1A')
        self.assertNotContains(page, 'JSS 2A')
        page = self.get(f'/results/cbt-scores/?class={self.jss2.pk}&subject={self.maths.pk}&term={self.term.pk}')
        self.assertContains(page, 'only for the subjects you teach')


class HiddenScoreLinkTests(MyClassesTests):
    """Even when the school hides Enter Scores from the teachers' menu, a teacher can still enter scores for
    their own classes from My Classes."""

    def test_hidden_link_still_works_for_own_classes(self):
        from dashboard import menu
        menu.save(self.school, 'TEACHER', ['results:manual_score_entry', 'results:cbt_scores_reference'])
        page = self.get(f'/results/manual-scores/?class={self.jss1.pk}&subject={self.maths.pk}&term={self.term.pk}')
        self.assertContains(page, 'ADA BELLO')
        self.assertNotContains(page, 'has not given your role access')
        other = make_teacher(self.school, username='t.none', full_name='No Subjects')
        self.client.force_login(other)
        page = self.client.get('/results/manual-scores/', HTTP_HOST=self.host(self.school), follow=True)
        self.assertContains(page, 'has not given your role access')


class ClassStudentsTests(MyClassesTests):
    """Opening a class from My Classes shows every student in it, with today's register and this term's scores
    in the teacher's subjects. Only the class's teachers (and administrators) can open it."""

    def test_the_class_page_lists_every_student(self):
        self.get(f'/results/manual-scores/?class={self.jss1.pk}&subject={self.maths.pk}&term={self.term.pk}')
        tr = TermResult.objects.get(student=self.ada, subject=self.maths)
        tr.ca1_score, tr.exam_score = 8, 60
        tr.save()
        page = self.get('/teaching/my-classes/')
        self.assertContains(page, f'href="/teaching/my-classes/{self.jss1.pk}/"')
        self.assertContains(page, 'View students')
        page = self.get(f'/teaching/my-classes/{self.jss1.pk}/')
        self.assertContains(page, 'ADA BELLO')
        self.assertContains(page, 'BOLA ADE')
        self.assertContains(page, '2 students')
        self.assertContains(page, '68')                                          # Ada's Mathematics total
        self.assertContains(page, 'No score yet')                                # Bola's
        self.assertContains(page, '<th class="ce-subj">Mathematics')
        self.assertNotContains(page, '<th class="ce-subj">English')              # not this teacher's subject
        self.assertContains(page, "Today's register has not been taken yet")

    def test_only_the_class_teachers(self):
        page = self.get(f'/teaching/my-classes/{self.jss2.pk}/')                 # does not teach JSS 2A
        self.assertContains(page, 'You do not teach that class')
        self.client.force_login(self.admin)
        page = self.client.get(f'/teaching/my-classes/{self.jss2.pk}/', HTTP_HOST=self.host(self.school), follow=True)
        self.assertNotContains(page, 'You do not teach that class')
