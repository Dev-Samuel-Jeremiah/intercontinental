"""
Conventional College keeps a detailed score sheet: teachers type ass_1 … ass_10, note, midTm, midCBT, exam and
exCBT (230 marks), and the report columns are worked out from them — Cont Ass 10, MidTm 20, Exam 70. Its report
sheet is the cumulative layout. Every other section keeps the school's own marking and report card.
"""
from datetime import timedelta

from django.utils import timezone

from academics.models import AcademicSession, Term
from results import analysis, parts, sections
from results.models import AssessmentScheme, ResultSheetSettings, TermResult
from saas_admin.models import Campus
from tenants.middleware import set_current_tenant
from users.models import ClassSubject, Subject

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student

FULL = {'ass_1': 10, 'ass_2': 10, 'ass_3': 10, 'ass_4': 10, 'ass_5': 10, 'note': 20, 'midTm': 19, 'midCBT': 19,
        'ass_6': 10, 'ass_7': 10, 'ass_8': 10, 'ass_9': 10, 'ass_10': 10}        # no exam typed


class ScorePartsTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        sections.forget()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.jss = make_class(self.school, 'JSS 2 JAVA')
        self.g1 = make_class(self.school, 'GRADE 1')
        self.amina = make_student(self.school, 'C/1', full_name='AMINA IBRAHIM', school_class=self.jss)
        self.ada = make_student(self.school, 'P/1', full_name='ADA OBI', school_class=self.g1)
        set_current_tenant(self.school)
        self.college = Campus.objects.create(tenant=self.school, name='Conventional College', kind='SECONDARY',
                                             report_header='https://example.edu.ng\nFirst Among Equals')
        self.primary = Campus.objects.create(tenant=self.school, name='Primary School', kind='PRIMARY')
        self.college.classes.add(self.jss)
        self.primary.classes.add(self.g1)
        analysis.save_bands(self.school, analysis.PRESETS['waec'][1])
        today = timezone.localdate()
        self.session = AcademicSession.objects.create(tenant=self.school, name='2026/2027', is_active=True)
        self.term = Term.objects.create(tenant=self.school, name='1st Term', session=self.session, is_active=True,
                                        start_date=today - timedelta(days=30))
        self.maths = Subject.objects.create(tenant=self.school, name='Mathematics')
        self.hausa = Subject.objects.create(tenant=self.school, name='Hausa Language')
        for c in (self.jss, self.g1):
            for s in (self.maths, self.hausa):
                ClassSubject.objects.create(tenant=self.school, school_class=c, subject=s)
        self.h = self.host(self.school)
        self.client.force_login(self.admin)
        r = self.client.post(f'/account/sections/{self.college.pk}/', {'action': 'conventional_setup', 'tab': 'marking'},
                             HTTP_HOST=self.h)
        self.assertEqual(r.status_code, 302)
        sections.forget()
        set_current_tenant(self.school)

    def sheet(self, subject, scores):
        """Type parts on the score entry page for Amina."""
        set_current_tenant(self.school)
        url = f'/results/manual-scores/?class={self.jss.pk}&subject={subject.pk}&term={self.term.pk}'
        self.client.get(url, HTTP_HOST=self.h)                       # makes the rows
        set_current_tenant(self.school)
        tr = TermResult.objects.get(student=self.amina, subject=subject, term=self.term)
        data = {'class': self.jss.pk, 'subject': subject.pk, 'term': self.term.pk}
        for p in parts.CONVENTIONAL['parts']:
            data[f"p_{p['key']}_{tr.pk}"] = scores.get(p['key'], '')
        r = self.client.post(url, data, HTTP_HOST=self.h)
        self.assertEqual(r.status_code, 302)
        set_current_tenant(self.school)
        tr.refresh_from_db()
        return tr

    def test_the_set_up_changes_only_conventional_college(self):
        college = AssessmentScheme.for_class(self.jss, self.school)
        self.assertEqual([(c['label'], c['max']) for c in college.columns],
                         [('Cont Ass', 10), ('MidTm', 20), ('Exam', 70)])
        self.assertEqual(parts.raw_max(college), 230)
        self.assertEqual(len(parts.of(college)), 15)
        primary = AssessmentScheme.for_class(self.g1, self.school)
        self.assertEqual(parts.of(primary), [])                     # the school's own marking, typed directly
        self.assertEqual(sections.result_settings(self.school, self.jss).layout, 'cumulative')
        self.assertEqual(sections.result_settings(self.school, self.g1).layout, 'standard')
        self.assertEqual(sections.grading_rows(self.school.pk, self.jss.pk)[0].min_score, 85)

    def test_parts_are_worked_out_into_the_report_columns(self):
        tr = self.sheet(self.maths, {**FULL, 'exam': 35, 'exCBT': 15})
        self.assertEqual(tr.parts['midTm'], 19)
        self.assertIsNone(TermResult.objects.get(pk=tr.pk).parts.get('ass_99'))
        self.assertAlmostEqual(tr.ca1_score, 10.0)                  # assignments 100 of 100 → 10
        self.assertAlmostEqual(tr.ca2_score, 19.33)                 # note + midTm + midCBT 58 of 60 → 19.33
        self.assertAlmostEqual(tr.exam_score, 50.0)                 # 35 + 15
        self.assertEqual(tr.total_score, 79)                        # a whole number, as the old software printed it
        self.assertEqual(tr.grade, 'B3')                            # the college's own scale (75+)
        self.assertEqual(parts.raw_total(tr, AssessmentScheme.for_class(self.jss, self.school)), 208)

    def test_the_old_report_sheets_figures_come_out_the_same(self):
        # Aisha Adamu Haruna, JSS1 COBOL, Business Studies: the old software printed Cont Ass 9, MidTm 16, Exam 16,
        # Total 40 (and Diction 10 / 15 / 42 / 67)
        tr = self.sheet(self.maths, {'ass_1': 10, 'ass_2': 10, 'ass_3': 10, 'ass_4': 10, 'ass_5': 10, 'note': 20,
                                     'midTm': 10, 'midCBT': 17, 'ass_6': 7, 'ass_7': 7, 'ass_8': 7, 'ass_9': 7,
                                     'ass_10': 7, 'exCBT': 16})
        whole = analysis.whole
        self.assertEqual((whole(tr.ca1_score), whole(tr.ca2_score), whole(tr.exam_score), whole(tr.total_score)),
                         (9, 16, 16, 40))
        tr = self.sheet(self.hausa, {'ass_1': 10, 'ass_2': 10, 'ass_3': 10, 'ass_4': 10, 'ass_5': 10, 'note': 16,
                                     'midTm': 15, 'midCBT': 15, 'ass_6': 10, 'ass_7': 10, 'ass_8': 10, 'ass_9': 10,
                                     'ass_10': 10, 'exam': 29, 'exCBT': 13})
        self.assertEqual((whole(tr.ca1_score), whole(tr.ca2_score), whole(tr.exam_score), whole(tr.total_score)),
                         (10, 15, 42, 67))

    def test_the_total_is_whole_and_the_grade_follows_it(self):
        # JSS1 COBOL lines from the old report sheets: Ahmad Dankakale, Business Studies, 69.97 printed 70, C4;
        # Fatima Aminu, Livestock Farming, 57.5 printed 57 (a half goes down), D7
        tr = self.sheet(self.maths, {'ass_1': 10, 'ass_2': 10, 'ass_3': 10, 'ass_4': 10, 'ass_5': 10, 'note': 20,
                                     'midTm': 18, 'midCBT': 18, 'ass_6': 10, 'ass_7': 10, 'ass_8': 10, 'ass_9': 7,
                                     'ass_10': 6, 'exam': 22, 'exCBT': 20})
        self.assertAlmostEqual(tr.ca1_score + tr.ca2_score + tr.exam_score, 69.97, places=2)
        self.assertEqual((tr.total_score, tr.grade), (70, 'C4'))
        tr = self.sheet(self.hausa, {'ass_1': 10, 'ass_2': 10, 'ass_3': 10, 'ass_4': 5, 'ass_5': 10, 'note': 15,
                                     'midTm': 15, 'midCBT': 15, 'ass_6': 10, 'ass_7': 10, 'ass_8': 5, 'ass_9': 10,
                                     'ass_10': 5, 'exam': 14, 'exCBT': 20})
        self.assertAlmostEqual(tr.ca1_score + tr.ca2_score + tr.exam_score, 57.5, places=2)
        self.assertEqual((tr.total_score, tr.grade), (57, 'D7'))

    def test_positions_use_the_card_s_subjects_only(self):
        # a stray zero result in a subject the class does not take (JSS1 FORTRAN's empty CCA) must not pull the
        # learner's average below the one printed on the card
        self.sheet(self.maths, {**FULL, 'exam': 35, 'exCBT': 15})
        set_current_tenant(self.school)
        stray = Subject.objects.create(tenant=self.school, name='CCA')
        TermResult.objects.create(tenant=self.school, student=self.amina, class_assigned=self.jss, subject=stray,
                                  term=self.term, session=self.session)
        _, averages = analysis.class_positions(self.jss, self.term, self.session)
        self.assertEqual(averages[self.amina.pk], 79)

    def test_a_blank_part_stays_blank_and_an_untouched_exam_is_absent(self):
        tr = self.sheet(self.maths, FULL)
        scheme = AssessmentScheme.for_class(self.jss, self.school)
        self.assertIsNone(tr.parts['exam'])
        self.assertTrue(parts.column_absent(tr, scheme, 'exam'))
        self.assertFalse(parts.column_absent(tr, scheme, 'ca1'))

    def test_a_part_over_its_marks_saves_nothing(self):
        tr = self.sheet(self.maths, {**FULL, 'exCBT': 31})
        self.assertIsNone(tr.parts)
        self.assertEqual(tr.total_score, 0)

    def test_the_three_printouts_and_the_parents_report(self):
        self.sheet(self.maths, {**FULL, 'exam': 35, 'exCBT': 15})
        self.sheet(self.hausa, {**FULL, 'note': 10})
        q = f'class={self.jss.pk}&term={self.term.pk}'
        blank = self.client.get(f'/results/scores/print/?{q}&subject={self.maths.pk}&blank=1', HTTP_HOST=self.h)
        self.assertContains(blank, 'midCBT')
        self.assertContains(blank, 'Total<br>(230)')
        self.assertContains(blank, 'AMINA IBRAHIM')
        sheets = self.client.get(f'/results/score-sheets/?{q}', HTTP_HOST=self.h)
        self.assertContains(sheets, 'AVERAGE SCORES: ')
        self.assertContains(sheets, 'TOTAL SCORES: 356')            # 208 + 148
        report = self.client.get(f'/results/report-sheets/?{q}', HTTP_HOST=self.h)
        self.assertContains(report, 'Cumulative report sheet for 1st Term, 2026/2027')
        self.assertContains(report, 'MidTm<br>(20%)')
        self.assertContains(report, 'ABS')                          # Hausa: no exam typed
        self.assertContains(report, 'A1 = 85-100, B2 = 80-84')
        self.assertContains(report, 'First Among Equals')
        # the staff pages point to them
        self.assertContains(self.client.get(f'/results/batch-results/?{q}&session={self.session.pk}&layout=standard',
                                            HTTP_HOST=self.h), '/results/report-sheets/')
        # the learner opens the same layout once results are published
        set_current_tenant(self.school)
        TermResult.objects.filter(student=self.amina).update(published=True)
        self.client.force_login(self.amina.user)
        mine = self.client.get(f'/results/results/{self.session.pk}/{self.term.pk}/', HTTP_HOST=self.h)
        self.assertContains(mine, 'Cumulative report sheet')
        self.assertContains(mine, 'Download PDF')

    def test_the_report_sheet_tab_previews_both_layouts(self):
        page = self.client.get(f'/account/sections/{self.college.pk}/?tab=sheet', HTTP_HOST=self.h)
        self.assertContains(page, 'nothing to preview on')
        self.sheet(self.maths, {**FULL, 'exam': 35})
        page = self.client.get(f'/account/sections/{self.college.pk}/?tab=sheet', HTTP_HOST=self.h)
        self.assertContains(page, f'/results/report-sheets/?class={self.jss.pk}&term={self.term.pk}'
                                  f'&student={self.amina.pk}')
        self.assertContains(page, 'Standard report card')
        self.assertContains(page, '<option value="cumulative" selected>', html=False)

    def test_classes_and_staff_can_be_removed_or_moved(self):
        from .factories import make_teacher
        set_current_tenant(self.school)
        darun = Campus.objects.create(tenant=self.school, name='Darunnoor College', kind='ISLAMIC_COLLEGE')
        dn = make_class(self.school, 'JSS 1 AMETHYST DARUN NOOR')
        teacher = make_teacher(self.school, username='bello', full_name='MALAM BELLO').staff
        self.college.classes.add(dn)
        self.college.staff.add(teacher)
        page = self.client.get(f'/account/sections/{self.college.pk}/', HTTP_HOST=self.h)
        self.assertContains(page, 'Remove or move classes and staff')
        url = f'/account/sections/{self.college.pk}/'
        self.client.post(url, {'action': 'members', 'do': 'move', 'to': darun.pk, 'class_ids': [dn.pk],
                               'staff_ids': [teacher.pk]}, HTTP_HOST=self.h)
        set_current_tenant(self.school)
        self.assertEqual(list(darun.classes.all()), [dn])
        self.assertEqual(list(darun.staff.all()), [teacher])
        self.assertFalse(self.college.classes.filter(pk=dn.pk).exists())
        self.assertTrue(self.college.classes.filter(pk=self.jss.pk).exists())       # the others stay
        sections.forget()
        self.assertEqual(sections.section_of(dn), darun)
        self.client.post(f'/account/sections/{darun.pk}/', {'action': 'members', 'do': 'remove',
                                                             'class_ids': [dn.pk]}, HTTP_HOST=self.h)
        set_current_tenant(self.school)
        self.assertFalse(darun.classes.exists())
        sections.forget()
        self.assertIsNone(sections.section_of(dn.pk))       # looked up afresh
        # several classes and staff put in a section at once from the Sections page (ticked boxes)
        r = self.client.post('/account/sections/', {'action': 'assign', 'campus': darun.pk,
                                                     'classes': [dn.pk, self.jss.pk], 'staff': [teacher.pk]},
                             HTTP_HOST=self.h, follow=True)
        self.assertContains(r, 'Darunnoor College: 2 classes and 1 staff added')
        set_current_tenant(self.school)
        self.assertEqual(set(darun.classes.values_list('pk', flat=True)), {dn.pk, self.jss.pk})
        self.assertFalse(self.college.classes.filter(pk=self.jss.pk).exists())        # left its old section
        self.college.classes.add(self.jss)
        darun.classes.remove(self.jss)
        self.assertContains(self.client.get('/account/sections/', HTTP_HOST=self.h), 'type="checkbox" name="classes"')
        # another section's class can never be touched from here
        self.client.post(url, {'action': 'members', 'do': 'remove', 'class_ids': [self.g1.pk]}, HTTP_HOST=self.h)
        set_current_tenant(self.school)
        self.assertTrue(self.primary.classes.filter(pk=self.g1.pk).exists())

    def test_batch_results_shows_the_sections_report_sheet(self):
        self.sheet(self.maths, {**FULL, 'exam': 35, 'exCBT': 15})
        q = f'class={self.jss.pk}&term={self.term.pk}&session={self.session.pk}'
        page = self.client.get(f'/results/batch-results/?{q}', HTTP_HOST=self.h)
        self.assertContains(page, 'Cumulative report sheet for 1st Term')
        self.assertContains(page, 'Standard report cards')
        standard = self.client.get(f'/results/batch-results/?{q}&layout=standard', HTTP_HOST=self.h)
        self.assertNotContains(standard, 'Cumulative report sheet for')
        set_current_tenant(self.school)
        TermResult.objects.create(tenant=self.school, student=self.ada, class_assigned=self.g1, subject=self.maths,
                                  term=self.term, session=self.session, exam_score=60)
        primary = self.client.get(f'/results/batch-results/?class={self.g1.pk}&term={self.term.pk}'
                                  f'&session={self.session.pk}', HTTP_HOST=self.h)
        self.assertNotContains(primary, 'Cumulative report sheet for')          # no layout set: standard cards

    def test_other_sections_keep_their_report_card(self):
        set_current_tenant(self.school)
        TermResult.objects.create(tenant=self.school, student=self.ada, class_assigned=self.g1, subject=self.maths,
                                  term=self.term, session=self.session, exam_score=60, published=True)
        self.client.force_login(self.ada.user)
        page = self.client.get(f'/results/results/{self.session.pk}/{self.term.pk}/', HTTP_HOST=self.h)
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, 'Cumulative report sheet')

    def test_the_excel_sheet_carries_the_parts(self):
        import io
        from openpyxl import load_workbook
        self.sheet(self.maths, {**FULL, 'exam': 35})
        q = f'class={self.jss.pk}&subject={self.maths.pk}&term={self.term.pk}'
        wb = load_workbook(io.BytesIO(self.client.get(f'/results/scores/sheet/?{q}', HTTP_HOST=self.h).content))
        ws = wb.active
        self.assertEqual(ws['C3'].value, 'ass_1 (10)')
        self.assertEqual(ws.cell(row=3, column=17).value, 'exCBT (30)')
        ws.cell(row=4, column=17).value = 12                         # exCBT
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        buf.name = 'scores.xlsx'
        self.client.post('/results/scores/upload/', {'class': self.jss.pk, 'subject': self.maths.pk,
                                                     'term': self.term.pk, 'sheet': buf}, HTTP_HOST=self.h)
        set_current_tenant(self.school)
        tr = TermResult.objects.get(student=self.amina, subject=self.maths)
        self.assertEqual((tr.parts['exam'], tr.parts['exCBT']), (35, 12))
        self.assertAlmostEqual(tr.exam_score, 47.0)

    def test_editing_the_parts_works_scores_out_again(self):
        tr = self.sheet(self.maths, {**FULL, 'exam': 35, 'exCBT': 15})
        set_current_tenant(self.school)
        own = AssessmentScheme.objects.get(campus=self.college)
        data = {'action': 'parts_save', 'tab': 'marking', 'prows': len(own.parts)}
        for i, p in enumerate(own.parts):
            data.update({f'plabel_{i}': p['label'], f'pmax_{i}': p['max'],
                         f'pcol_{i}': p['column'], f'pcbt_{i}': p['cbt']})
        data['pmax_5'] = 40                                          # note now out of 40: MidTm out of 80
        self.client.post(f'/account/sections/{self.college.pk}/', data, HTTP_HOST=self.h)
        set_current_tenant(self.school)
        tr.refresh_from_db()
        self.assertAlmostEqual(tr.ca2_score, round(58 / 80 * 20, 2))
        # a part that counts towards no column in use is refused
        data['pcol_0'] = 'ca3'
        r = self.client.post(f'/account/sections/{self.college.pk}/', data, HTTP_HOST=self.h, follow=True)
        self.assertContains(r, 'choose the report column')

    def test_a_cbt_exam_fills_its_part(self):
        from types import SimpleNamespace
        from unittest import mock
        from results import services
        set_current_tenant(self.school)
        exam = SimpleNamespace(session_id=self.session.pk, term_id=self.term.pk, exam_type='EXAM',
                               tenant_id=self.school.pk, subject=self.maths, session=self.session, term=self.term,
                               tenant=self.school)
        attempt = SimpleNamespace(exam_part=SimpleNamespace(exam=exam), student=self.amina, score=22)
        with mock.patch('results.release.may_edit_scores', return_value=(True, '')):
            tr = services.update_term_result(attempt)
        self.assertEqual(tr.parts['exCBT'], 22)
        self.assertAlmostEqual(tr.exam_score, 22.0)
        self.assertEqual(ResultSheetSettings.objects.filter(campus=self.college).count(), 1)
