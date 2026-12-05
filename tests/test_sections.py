"""
School sections run their results their own way: each section can have its own marking (CA & exam), grading
scale (with Arabic remarks), report-sheet settings, skills & behaviour and letterhead (name, Arabic name, motto,
the head's title). Whatever a section has not set comes from the school's own — and nothing one section sets
changes another.
"""
from datetime import timedelta

from django.utils import timezone

from academics.models import AcademicSession, Term
from results import analysis, sections
from results.models import AssessmentScheme, Grading, ResultSheetSettings, Skill, TermResult
from saas_admin.models import Campus
from tenants.middleware import set_current_tenant
from users.models import ClassSubject, Subject

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student


class SectionTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        sections.forget()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.g1 = make_class(self.school, 'GRADE 1')
        self.tamhidi = make_class(self.school, 'TAMHIDI A')
        self.jss1 = make_class(self.school, 'JSS 1')                       # in no section: the school's own
        self.ada = make_student(self.school, 'P/1', full_name='ADA OBI', school_class=self.g1)
        self.musa = make_student(self.school, 'I/1', full_name='MUSA BELLO', school_class=self.tamhidi)
        self.ben = make_student(self.school, 'J/1', full_name='BEN EZE', school_class=self.jss1)
        set_current_tenant(self.school)
        self.primary = Campus.objects.create(tenant=self.school, name='Primary School', kind='PRIMARY',
                                             head_title='Head Teacher')
        self.islamiyya = Campus.objects.create(tenant=self.school, name='Darunnoor Islamiyya', kind='ISLAMIYYA',
                                               name_ar='دار النور', head_title='Mudir', head_title_ar='المدير',
                                               bilingual=True)
        self.primary.classes.add(self.g1)
        self.islamiyya.classes.add(self.tamhidi)
        analysis.save_bands(self.school, analysis.PRESETS['waec'][1])                        # the school's scale
        today = timezone.localdate()
        self.session = AcademicSession.objects.create(tenant=self.school, name='2026/2027', is_active=True)
        self.term = Term.objects.create(tenant=self.school, name='1st Term', session=self.session, is_active=True,
                                        start_date=today - timedelta(days=30))
        self.subject = Subject.objects.create(tenant=self.school, name='Mathematics')
        for c in (self.g1, self.tamhidi, self.jss1):
            ClassSubject.objects.create(tenant=self.school, school_class=c, subject=self.subject)
        self.h = self.host(self.school)
        self.client.force_login(self.admin)

    def result(self, student, exam):
        set_current_tenant(self.school)
        return TermResult.objects.create(tenant=self.school, student=student, class_assigned=student.class_assigned,
                                         subject=self.subject, term=self.term, session=self.session, exam_score=exam)

    def section_post(self, campus, data):
        return self.client.post(f'/account/sections/{campus.pk}/', data, HTTP_HOST=self.h)

    def test_each_section_grades_with_its_own_scale(self):
        self.section_post(self.primary, {'action': 'grading_preset', 'preset': 'school_primary', 'tab': 'grading'})
        self.section_post(self.islamiyya, {'action': 'grading_preset', 'preset': 'islamiyya', 'tab': 'grading'})
        sections.forget()
        self.assertEqual(self.result(self.ada, 72).grade, 'B')           # primary: B is 70+
        r = self.result(self.musa, 92)
        self.assertEqual((r.grade, r.remark), ('A', 'Excellent'))
        set_current_tenant(self.school)
        self.assertEqual(Grading.objects.get(campus=self.islamiyya, grade='A').description_ar, 'ممتاز')
        self.assertEqual(self.result(self.ben, 72).grade, 'B2')          # no section: the school's WAEC scale
        # the school's scale is untouched, and School Settings still lists only the school's own
        self.assertEqual(len(analysis.bands(self.school)), 9)

    def test_changing_a_sections_scale_regrades_only_its_classes(self):
        primary_r, ben_r = self.result(self.ada, 72), self.result(self.ben, 72)
        self.assertEqual((primary_r.grade, ben_r.grade), ('B2', 'B2'))   # both on the school's scale at first
        self.section_post(self.primary, {'action': 'grading_preset', 'preset': 'school_primary', 'tab': 'grading'})
        set_current_tenant(self.school)
        primary_r.refresh_from_db()
        ben_r.refresh_from_db()
        self.assertEqual((primary_r.grade, ben_r.grade), ('B', 'B2'))
        self.section_post(self.primary, {'action': 'grading_school', 'tab': 'grading'})       # back to the school's
        set_current_tenant(self.school)
        primary_r.refresh_from_db()
        self.assertEqual(primary_r.grade, 'B2')

    def test_marking_is_per_section(self):
        self.section_post(self.islamiyya, {'action': 'marking_own', 'preset': 'two_tests', 'tab': 'marking'})
        sections.forget()
        set_current_tenant(self.school)
        own = AssessmentScheme.for_class(self.tamhidi, self.school)
        self.assertEqual((own.ca1_max, own.ca2_max, own.exam_max), (20, 20, 60))
        school = AssessmentScheme.for_class(self.jss1, self.school)
        self.assertEqual((school.ca1_max, school.exam_max), (10, 70))     # the school's default, unchanged
        self.assertEqual(AssessmentScheme.for_tenant(self.school).campus, None)

    def test_report_sheet_letterhead_skills_and_settings(self):
        self.section_post(self.islamiyya, {'action': 'sheet_own', 'tab': 'sheet'})
        self.section_post(self.islamiyya, {'action': 'sheet_save', 'tab': 'sheet', 'theme': 'emerald_prestige',
                                           'show_position': '1'})
        self.section_post(self.islamiyya, {'action': 'skills_own', 'tab': 'skills'})
        self.section_post(self.islamiyya, {'action': 'skill_add', 'tab': 'skills', 'name': 'Tajweed',
                                           'name_ar': 'التجويد', 'category': 'skill'})
        sections.forget()
        set_current_tenant(self.school)
        self.assertEqual(sections.result_settings(self.school, self.tamhidi).theme, 'emerald_prestige')
        self.assertNotEqual(sections.result_settings(self.school, self.g1).campus, self.islamiyya)
        self.assertEqual([s.name for s in sections.skills(self.school, self.tamhidi)], ['Tajweed'])
        self.assertFalse(Skill.objects.filter(campus__isnull=True, name='Tajweed').exists())
        self.result(self.musa, 80)
        page = self.client.get(f'/results/term/?class={self.tamhidi.pk}&student={self.musa.pk}&term={self.term.pk}',
                               HTTP_HOST=self.h)
        self.assertContains(page, 'دار النور')
        self.assertContains(page, "Mudir's")
        self.assertContains(page, 'Tajweed')
        self.assertEqual(page.context['result_settings'].theme, 'emerald_prestige')
        other = self.client.get(f'/results/term/?class={self.jss1.pk}&student={self.ben.pk}&term={self.term.pk}',
                                HTTP_HOST=self.h)
        self.assertNotContains(other, 'دار النور')

    def test_the_section_page(self):
        page = self.client.get(f'/account/sections/{self.islamiyya.pk}/', HTTP_HOST=self.h)
        self.assertContains(page, 'Darunnoor Islamiyya')
        self.section_post(self.islamiyya, {'action': 'profile', 'tab': 'profile', 'name': 'Darunnoor Islamiyya',
                                           'kind': 'ISLAMIYYA', 'report_name': 'DARUNNOOR ISLAMIYYA',
                                           'head_title': 'Mudir', 'bilingual': '1'})
        set_current_tenant(self.school)
        self.islamiyya.refresh_from_db()
        self.assertEqual((self.islamiyya.report_name, self.islamiyya.bilingual), ('DARUNNOOR ISLAMIYYA', True))
        for tab in ('marking', 'grading', 'sheet', 'skills'):
            self.assertEqual(self.client.get(f'/account/sections/{self.islamiyya.pk}/?tab={tab}',
                                             HTTP_HOST=self.h).status_code, 200)
        self.assertContains(self.client.get('/account/sections/', HTTP_HOST=self.h), 'Results &amp; settings')
        self.assertTrue(ResultSheetSettings.objects.filter(campus__isnull=True).count() <= 1)


class SectionOperationsTests(SectionTests):
    """Term dates, school hours, fees and who sees what — each section's own, none affecting another."""

    def test_term_dates_are_the_sections_own(self):
        from datetime import date
        from saas_admin.models import SectionTerm
        from results.sections import term_facts
        set_current_tenant(self.school)
        Term.objects.filter(pk=self.term.pk).update(number_of_school_days=60, resumption_date_next_term=date(2027, 1, 6))
        self.term.refresh_from_db()
        self.section_post(self.islamiyya, {'action': 'dates_save', 'tab': 'dates', 'term_id': self.term.pk,
                                           f'days_{self.term.pk}': '48', f'next_{self.term.pk}': '2027-01-13'})
        sections.forget()
        set_current_tenant(self.school)
        self.assertEqual(SectionTerm.objects.get(campus=self.islamiyya).school_days, 48)
        self.assertEqual(term_facts(self.term, self.tamhidi)['school_days'], 48)
        self.assertEqual(term_facts(self.term, self.g1)['school_days'], 60)              # Primary: the school's
        self.result(self.musa, 80)
        page = self.client.get(f'/results/term/?class={self.tamhidi.pk}&student={self.musa.pk}&term={self.term.pk}',
                               HTTP_HOST=self.h)
        self.assertEqual((page.context['school_days_open'], page.context['resumption_date_next_term']),
                         (48, date(2027, 1, 13)))

    def test_hours_apply_to_the_sections_classes_only(self):
        self.section_post(self.islamiyya, {'action': 'hours_save', 'tab': 'hours', 'new_name': 'Islamiyya',
                                           'new_starts': '14:00', 'new_ends': '17:30'})
        set_current_tenant(self.school)
        self.tamhidi.refresh_from_db()
        self.g1.refresh_from_db()
        self.assertEqual(self.tamhidi.attendance_session.name, 'Islamiyya')
        self.assertIsNone(self.g1.attendance_session)

    def test_fees_for_one_section(self):
        from decimal import Decimal as D
        from finance.models import FeeStructure
        from finance.scope import applies, for_class_q
        set_current_tenant(self.school)
        everyone = FeeStructure.objects.create(tenant=self.school, name='PTA levy', amount=D('2000'))
        islamic = FeeStructure.objects.create(tenant=self.school, name='Islamiyya fee', amount=D('15000'),
                                              campus=self.islamiyya)
        mine = set(FeeStructure.objects.filter(for_class_q(self.tamhidi)))
        theirs = set(FeeStructure.objects.filter(for_class_q(self.g1)))
        self.assertEqual((mine, theirs), ({everyone, islamic}, {everyone}))
        self.assertTrue(applies(islamic, self.tamhidi))
        self.assertFalse(applies(islamic, self.g1))
        self.client.post('/finance/admin/fees/', {'action': 'add', 'name': 'Primary uniform', 'amount': '5000',
                                                  'category': 'FEE', 'campus': self.primary.pk}, HTTP_HOST=self.h)
        set_current_tenant(self.school)
        self.assertEqual(FeeStructure.objects.get(name='Primary uniform').campus, self.primary)

    def test_a_section_head_sees_only_their_section(self):
        from users.models import Staff
        from .factories import make_teacher
        head_user = make_teacher(self.school, username='mudir', full_name='MALAM MUDIR')
        set_current_tenant(self.school)
        head = Staff.objects.get(user=head_user)
        Staff.objects.filter(pk=head.pk).update(role='HEAD_ISLAMIYYA', can_view_all_results=True)
        self.islamiyya.head = head
        self.islamiyya.save()
        sections.forget()
        self.client.force_login(head_user)
        page = self.client.get('/results/term/', HTTP_HOST=self.h)
        self.assertEqual([c.name for c in page.context['classes']], ['TAMHIDI A'])
        students = self.client.get('/students/all/', HTTP_HOST=self.h)
        names = {s.full_name for s in students.context['students']} if 'students' in students.context else set()
        self.assertIn('MUSA BELLO', names)
        self.assertNotIn('ADA OBI', names)
        broadsheet = self.client.get('/results/broadsheet/', HTTP_HOST=self.h)
        self.assertEqual([c.name for c in broadsheet.context['classes']], ['TAMHIDI A'])
        # the administrator still sees every class
        self.client.force_login(self.admin)
        page = self.client.get('/results/term/', HTTP_HOST=self.h)
        self.assertEqual({c.name for c in page.context['classes']}, {'GRADE 1', 'TAMHIDI A', 'JSS 1'})


class BilingualReportTests(SectionTests):
    """A bilingual section's report sheet shows each heading, grade word and the head's title in Arabic too."""

    def test_arabic_on_the_islamiyya_report_only(self):
        self.section_post(self.islamiyya, {'action': 'grading_preset', 'preset': 'islamiyya', 'tab': 'grading'})
        sections.forget()
        self.result(self.musa, 95)
        self.result(self.ada, 95)
        page = self.client.get(f'/results/term/?class={self.tamhidi.pk}&student={self.musa.pk}&term={self.term.pk}',
                               HTTP_HOST=self.h)
        for arabic in ('المادة', 'التقدير', 'ممتاز', 'ملاحظة المدير'):
            self.assertContains(page, arabic)
        self.assertNotContains(page, '1st Term Term')
        primary = self.client.get(f'/results/term/?class={self.g1.pk}&student={self.ada.pk}&term={self.term.pk}',
                                  HTTP_HOST=self.h)
        self.assertNotContains(primary, 'المادة')
