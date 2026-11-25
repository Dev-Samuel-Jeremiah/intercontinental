"""
Results › Assessment structure › Classes with no CA: a class switched to "exam only" uses the exam alone out of 100 —
at score entry, on uploaded sheets and on report cards — while other classes keep the school's CA structure.
"""
from results.models import AssessmentScheme, TermResult
from tenants.middleware import set_current_tenant
from users.models import Class, ClassSubject

from .factories import make_class, make_student
from .test_assessment_allocation import Base


class ExamOnlyTests(Base):

    def setUp(self):
        super().setUp()
        self.pry = make_class(self.school, 'NURSERY 1')
        set_current_tenant(self.school)
        ClassSubject.objects.create(tenant=self.school, school_class=self.pry, subject=self.maths)
        self.bola = make_student(self.school, 'STU009', full_name='BOLA ADE', school_class=self.pry)
        set_current_tenant(self.school)
        self.client.force_login(self.admin)

    def switch(self, *classes):
        return self._post('/results/assessment/', {'action': 'exam_only', 'exam_only': [c.pk for c in classes]},
                          follow=True)

    def enter(self, cls, student, data):
        url = f'/results/manual-scores/?class={cls.id}&subject={self.maths.id}&term={self.term.id}'
        page = self._get(url)
        tr = TermResult.objects.get(student=student, subject=self.maths)
        payload = {'class': cls.id, 'subject': self.maths.id, 'term': self.term.id}
        payload.update({f'{k}_{tr.id}': v for k, v in data.items()})
        self._post('/results/manual-scores/', payload)
        tr.refresh_from_db()
        return page, tr

    def test_the_settings_switch(self):
        page = self._get('/results/assessment/')
        self.assertContains(page, 'Classes with no CA (exam only)')
        page = self.switch(self.pry)
        self.assertContains(page, 'Exam only (out of 100) now: NURSERY 1')
        self.assertContains(page, 'Now exam only (out of 100): <b>NURSERY 1</b>')
        set_current_tenant(self.school)
        self.assertTrue(Class.objects.get(pk=self.pry.pk).exam_only)
        self.assertFalse(Class.objects.get(pk=self.jss1.pk).exam_only)
        scheme = AssessmentScheme.for_class(Class.objects.get(pk=self.pry.pk))
        self.assertEqual([(c['label'], c['max']) for c in scheme.columns], [('Exam', 100)])
        self.assertIsNone(scheme.pk)

    def test_an_exam_only_class_scores_out_of_100(self):
        self.switch(self.pry)
        page, tr = self.enter(self.pry, self.bola, {'exam': 85})
        self.assertContains(page, 'Exam<br><small>(100)</small>')
        self.assertNotContains(page, 'TRT<br>')                        # no CA columns
        self.assertEqual((tr.exam_score, tr.total_score), (85, 85))
        # Other classes keep the CA structure: an exam of 85 is too high there
        page, tr2 = self.enter(self.jss1, self.ada, {'ca1': 8, 'exam': 85})
        self.assertContains(page, 'TRT<br>')
        self.assertEqual(tr2.total_score, 0)

    def test_a_class_with_scores_that_would_not_fit_is_not_switched(self):
        self._result(ca1_score=8, exam_score=50)                      # JSS 1A already has CA marks
        page = self.switch(self.jss1)
        self.assertContains(page, 'JSS 1A was not switched')
        self.assertContains(page, '1 result this term already has CA marks')    # shown by the switches too
        self.assertContains(page, 'Not switched')
        set_current_tenant(self.school)
        self.assertFalse(Class.objects.get(pk=self.jss1.pk).exam_only)
        # And back: an exam-only class with an exam above 70 cannot go back to CA
        self.switch(self.pry)
        self.enter(self.pry, self.bola, {'exam': 90})
        page = self.switch()
        self.assertContains(page, 'NURSERY 1 was not switched')
