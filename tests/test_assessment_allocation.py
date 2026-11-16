"""
The school's continuous-assessment structure (enforced at score entry and
shown on report cards) and the who-teaches-what grid.
"""
from datetime import timedelta

from django.utils import timezone

from academics.models import AcademicSession, Term
from curriculum import allocation
from results import assessment
from results.models import AssessmentScheme, TermResult
from tenants.middleware import set_current_tenant
from users.models import ClassSubject, Staff, StaffSubjectClass, Subject

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student, make_teacher


class Base(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.teacher_user = make_teacher(self.school)
        self.jss1 = make_class(self.school, 'JSS 1A')
        set_current_tenant(self.school)
        self.teacher = Staff.objects.get(user=self.teacher_user)
        today = timezone.localdate()
        self.session = AcademicSession.objects.create(tenant=self.school, name='2026/2027',
                                                      start_date=today - timedelta(days=60), is_active=True)
        self.term = Term.objects.create(tenant=self.school, name='1st Term', session=self.session,
                                        start_date=today - timedelta(days=30), end_date=today + timedelta(days=60),
                                        is_active=True)
        self.maths = Subject.objects.create(tenant=self.school, name='Mathematics')
        self.english = Subject.objects.create(tenant=self.school, name='English')
        ClassSubject.objects.create(tenant=self.school, school_class=self.jss1, subject=self.maths)
        ClassSubject.objects.create(tenant=self.school, school_class=self.jss1, subject=self.english)
        self.ada = make_student(self.school, 'STU001', full_name='ADA BELLO', school_class=self.jss1)

    def _get(self, path, **kw):
        return self.client.get(path, HTTP_HOST=self.host(self.school), **kw)

    def _post(self, path, data=None, **kw):
        return self.client.post(path, data or {}, HTTP_HOST=self.host(self.school), **kw)

    def _result(self, **scores):
        return TermResult.objects.create(tenant=self.school, student=self.ada, class_assigned=self.jss1,
                                         subject=self.maths, session=self.session, term=self.term, **scores)


class SchemeRuleTests(Base):

    def test_default_matches_the_old_fixed_columns(self):
        scheme = AssessmentScheme.for_tenant(self.school)
        self.assertIsNone(scheme.pk)
        self.assertEqual([(c['label'], c['max']) for c in scheme.columns],
                         [('TRT', 10), ('Homework', 10), ('Class Part.', 10), ('Exam', 70)])
        self.assertEqual((scheme.total, scheme.ca_max), (100, 30))

    def test_columns_must_add_up_to_100_and_have_an_exam(self):
        two_tests = dict(assessment.PRESETS['two_tests'][1])
        assessment.check(two_tests)
        with self.assertRaises(assessment.AssessmentError):
            assessment.check({**two_tests, 'exam': ('Exam', 50)})
        with self.assertRaises(assessment.AssessmentError):
            assessment.check({**two_tests, 'ca1': ('1st Test', 80), 'exam': ('Exam', 0)})
        with self.assertRaises(assessment.AssessmentError):
            assessment.check({**two_tests, 'ca2': ('1st Test', 20)})

    def test_every_preset_is_valid(self):
        for name, (_, structure) in assessment.PRESETS.items():
            assessment.check(structure)

    def test_cannot_lower_a_column_below_marks_already_entered(self):
        self._result(ca1_score=10, exam_score=60)
        with self.assertRaises(assessment.AssessmentError) as raised:
            assessment.save(self.school, assessment.PRESETS['cbt_theory'][1], self.term)  # exam 70 → 40
        self.assertIn('Objective', str(raised.exception))
        scheme = assessment.save(self.school, assessment.PRESETS['two_tests'][1], self.term)
        self.assertEqual(scheme.summary, '1st Test 20 + 2nd Test 20 + Exam 60')

    def test_clean_score(self):
        self.assertEqual(assessment.clean_score('7.5', 10, 'TRT'), 7.5)
        self.assertEqual(assessment.clean_score('', 10, 'TRT'), 0)
        for bad in ('11', '-1', 'abc'):
            with self.assertRaises(assessment.AssessmentError):
                assessment.clean_score(bad, 10, 'TRT')


class ScoreEntryTests(Base):

    def _entry(self, data):
        url = f'/results/manual-scores/?class={self.jss1.id}&subject={self.maths.id}&term={self.term.id}'
        self._get(url)  # creates the result rows
        tr = TermResult.objects.get(student=self.ada, subject=self.maths)
        payload = {'class': self.jss1.id, 'subject': self.maths.id, 'term': self.term.id}
        payload.update({f'{k}_{tr.id}': v for k, v in data.items()})
        return tr, self._post('/results/manual-scores/', payload)

    def test_over_the_maximum_saves_nothing(self):
        self.client.force_login(self.admin)
        tr, _ = self._entry({'ca1': 8, 'ca2': 9, 'ca3': 10, 'exam': 77})
        tr.refresh_from_db()
        self.assertEqual(tr.total_score, 0)

    def test_scores_follow_the_schools_structure(self):
        assessment.save(self.school, assessment.PRESETS['two_tests'][1], self.term)
        self.client.force_login(self.admin)
        r = self._get(f'/results/manual-scores/?class={self.jss1.id}&subject={self.maths.id}&term={self.term.id}')
        self.assertContains(r, '1st Test')
        self.assertNotContains(r, 'Class Part.')
        tr, _ = self._entry({'ca1': 18.5, 'ca2': 15, 'ca3': 9, 'exam': 55})
        tr.refresh_from_db()
        # The switched-off third column is ignored; half marks are kept.
        self.assertEqual((tr.ca1_score, tr.ca3_score, tr.total_score), (18.5, 0, 88.5))

    def test_essay_column_counts_when_used(self):
        assessment.save(self.school, assessment.PRESETS['cbt_theory'][1], self.term)
        self.client.force_login(self.admin)
        tr, _ = self._entry({'ca1': 10, 'ca2': 12, 'essay': 25, 'exam': 35})
        tr.refresh_from_db()
        self.assertEqual(tr.total_score, 82)

    def test_settings_page(self):
        self.client.force_login(self.teacher_user)
        self.assertEqual(self._get('/results/assessment/').status_code, 302)
        self.client.force_login(self.admin)
        self.assertEqual(self._get('/results/assessment/').status_code, 200)
        self._post('/results/assessment/', {'ca1_label': 'Test', 'ca1_max': 30, 'ca2_label': '', 'ca2_max': 0,
                                            'ca3_label': '', 'ca3_max': 0, 'essay_label': '', 'essay_max': 0,
                                            'exam_label': 'Exam', 'exam_max': 60})  # adds up to 90
        self.assertFalse(AssessmentScheme.objects.exists())
        self._post('/results/assessment/', {'preset': 'waec_style'})
        self.assertEqual(AssessmentScheme.objects.get().exam_max, 60)


class AllocationTests(Base):

    def test_matrix_shows_gaps(self):
        StaffSubjectClass.objects.create(tenant=self.school, staff=self.teacher, subject=self.maths,
                                         school_class=self.jss1)
        grid = allocation.matrix(self.school)
        self.assertEqual(grid['gaps'], 1)
        states = {r['subject'].name: r['cells'][0]['state'] for r in grid['rows']}
        self.assertEqual(states, {'English': 'gap', 'Mathematics': 'ok'})

    def test_set_teacher_replaces_and_adds_the_subject_to_the_class(self):
        other = Staff.objects.get(user=make_teacher(self.school, username='alpha2', full_name='SECOND'))
        set_current_tenant(self.school)
        jss2 = make_class(self.school, 'JSS 2A')
        set_current_tenant(self.school)
        allocation.set_teacher(self.school, self.maths, self.jss1, self.teacher)
        allocation.set_teacher(self.school, self.maths, self.jss1, other)
        self.assertEqual(list(StaffSubjectClass.objects.filter(subject=self.maths).values_list('staff', flat=True)),
                         [other.id])
        allocation.set_teacher(self.school, self.maths, jss2, other)
        self.assertTrue(ClassSubject.objects.filter(school_class=jss2, subject=self.maths).exists())
        allocation.set_teacher(self.school, self.maths, jss2, None)
        self.assertFalse(StaffSubjectClass.objects.filter(school_class=jss2).exists())

    def test_loads_flag_idle_and_heavy_teachers(self):
        rows = {r['staff'].full_name: r for r in allocation.loads(self.school)['rows']}
        self.assertEqual(rows['TEACHER ONE']['state'], 'idle')
        for i in range(allocation.HEAVY_ALLOCATIONS + 1):
            cls = make_class(self.school, f'C{i}')
            set_current_tenant(self.school)
            StaffSubjectClass.objects.create(tenant=self.school, staff=self.teacher, subject=self.maths, school_class=cls)
        rows = {r['staff'].full_name: r for r in allocation.loads(self.school)['rows']}
        self.assertEqual(rows['TEACHER ONE']['state'], 'heavy')

    def test_page_and_permissions(self):
        self.client.force_login(self.teacher_user)
        self.assertEqual(self._get('/curriculum/allocation/').status_code, 200)
        self._post('/curriculum/allocation/', {f'cell_{self.maths.id}_{self.jss1.id}': self.teacher.id})
        self.assertFalse(StaffSubjectClass.objects.exists())
        self.client.force_login(self.admin)
        self._post('/curriculum/allocation/', {f'cell_{self.maths.id}_{self.jss1.id}': self.teacher.id,
                                               f'cell_{self.english.id}_{self.jss1.id}': ''})
        self.assertEqual(list(StaffSubjectClass.objects.values_list('subject__name', flat=True)), ['Mathematics'])
        self.assertContains(self._get('/curriculum/allocation/'), 'TEACHER ONE')


class OnOffColumnTests(Base):
    """Each column has an On/Off switch: only On columns are used in score entry and on report cards; an Off
    column keeps its name and marks for when it is switched On again."""

    def form(self, **on):
        data = {'toggles': '1', 'ca1_label': 'TRT', 'ca1_max': 10, 'ca2_label': 'Homework', 'ca2_max': 10,
                'ca3_label': 'Class Part.', 'ca3_max': 10, 'essay_label': 'Essay', 'essay_max': 10,
                'exam_label': 'Exam', 'exam_max': 70}
        for key, value in on.items():
            if value:
                data[f'{key}_on'] = '1'
        return data

    def test_switch_off_and_on_again(self):
        self.client.force_login(self.admin)
        page = self._get('/results/assessment/')
        self.assertContains(page, 'name="ca1_on" value="1" checked')
        self.assertContains(page, 'name="essay_on" value="1" aria-label')            # essay is Off by default
        # Homework Off, Essay On: still 100
        r = self._post('/results/assessment/', self.form(ca1=True, ca3=True, essay=True), follow=True)
        self.assertContains(r, 'Assessment structure saved')
        scheme = AssessmentScheme.objects.get()
        self.assertEqual([c['label'] for c in scheme.columns], ['TRT', 'Class Part.', 'Essay', 'Exam'])
        self.assertEqual((scheme.ca2_max, scheme.ca2_kept, scheme.total), (0, 10, 100))
        page = self._get('/results/assessment/')
        self.assertContains(page, 'name="ca2_max" value="10"')                         # remembered while Off
        self.assertNotContains(page, 'name="ca2_on" value="1" checked')
        # Homework back On, Essay Off
        self._post('/results/assessment/', self.form(ca1=True, ca2=True, ca3=True))
        scheme.refresh_from_db()
        self.assertEqual([c['label'] for c in scheme.columns], ['TRT', 'Homework', 'Class Part.', 'Exam'])
        self.assertEqual((scheme.essay_max, scheme.essay_kept), (0, 10))

    def test_only_on_columns_show_on_the_score_sheet(self):
        self.client.force_login(self.admin)
        self._post('/results/assessment/', self.form(ca1=True, ca3=True, essay=True))
        page = self._get(f'/results/manual-scores/?class={self.jss1.id}&subject={self.maths.id}&term={self.term.id}')
        self.assertContains(page, '<th>Essay<br><small>(10)</small></th>')
        self.assertNotContains(page, '<th>Homework<br>')

    def test_problems(self):
        self.client.force_login(self.admin)
        data = self.form(ca1=True, ca2=True, ca3=True)
        data['ca2_max'] = 0
        r = self._post('/results/assessment/', data, follow=True)
        self.assertContains(r, 'Homework is switched On but has 0 marks')
        r = self._post('/results/assessment/', self.form(ca1=True, ca2=True), follow=True)   # 90
        self.assertContains(r, 'add up to 90')
        self.assertFalse(AssessmentScheme.objects.exists())
        data = self.form(ca1=True, ca2=True, ca3=True)
        data['ca3_on'] = ''
        data['ca1_max'] = 20                                                       # TRT 20 + HW 10 + Exam 70
        self._result(ca3_score=5, exam_score=50)
        r = self._post('/results/assessment/', data, follow=True)
        self.assertContains(r, 'Class Part. is switched Off but 1 result already has marks in it')


class ClearMarksTests(OnOffColumnTests):
    """When a column being switched Off still has marks this term, the page offers to clear them and save."""

    def test_clear_the_marks_and_save(self):
        from security.models import AuditEvent
        tr = self._result(ca1_score=8, ca2_score=9, exam_score=60)
        self.assertEqual(tr.total_score, 77)
        self.client.force_login(self.admin)
        data = self.form(ca1=True, ca3=True)                         # Homework Off; TRT 20 + Class Part. 10 + Exam 70
        data['ca1_max'] = 20
        page = self._post('/results/assessment/', data, follow=True)
        self.assertContains(page, 'Homework is switched Off but 1 result already has marks in it')
        self.assertContains(page, 'Clear these marks and save')
        self.assertContains(page, 'Homework in 1 result')
        self.assertFalse(AssessmentScheme.objects.exists())
        page = self._post('/results/assessment/', dict(data, clear_marks='1'), follow=True)
        self.assertContains(page, 'Marks cleared in 1 result and the assessment structure saved')
        tr.refresh_from_db()
        self.assertEqual((tr.ca2_score, tr.ca1_score, tr.exam_score, tr.total_score), (0, 8, 60, 68))
        scheme = AssessmentScheme.objects.get()
        self.assertEqual([c['label'] for c in scheme.columns], ['TRT', 'Class Part.', 'Exam'])
        event = AuditEvent.objects.get(summary__contains='Marks cleared in Homework')
        self.assertEqual(event.changes['cleared_marks'][str(tr.pk)], {'ca2': 9.0})

    def test_not_offered_when_a_kept_column_is_lowered(self):
        self._result(ca1_score=10, ca2_score=9, exam_score=60)
        self.client.force_login(self.admin)
        data = self.form(ca1=True, ca3=True, essay=True)            # Homework Off, but TRT lowered to 5
        data.update(ca1_max=5, essay_max=15)
        page = self._post('/results/assessment/', data, follow=True)
        self.assertNotContains(page, 'Clear these marks and save')
        page = self._post('/results/assessment/', dict(data, clear_marks='1'), follow=True)
        self.assertContains(page, 'would be lower than marks students already have')
        self.assertFalse(AssessmentScheme.objects.exists())

    def test_not_when_score_entry_is_closed(self):
        from datetime import timedelta
        from django.utils import timezone
        from results.locks import set_deadline
        self._result(ca2_score=9, exam_score=60)
        set_deadline(self.term, timezone.localdate() - timedelta(days=1))
        self.client.force_login(self.admin)
        page = self._post('/results/assessment/', dict(self.form(ca1=True, ca3=True), ca1_max=20, clear_marks='1'),
                          follow=True)
        self.assertContains(page, 'Marks cannot be cleared while score entry is closed')
