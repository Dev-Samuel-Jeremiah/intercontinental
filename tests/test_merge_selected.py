"""
"Merge as one child" on the student list: the ticked records of one child become one child — merged within a
section (entered twice), linked across sections (Islamiyya and the day school) — and no score is removed.
"""
from datetime import timedelta

from django.utils import timezone

from academics.models import AcademicSession, Term
from results import sections
from results.models import TermResult
from saas_admin.models import Campus
from tenants.middleware import set_current_tenant
from users import enrolments
from users.models import ClassSubject, Student, Subject

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student


class MergeSelectedTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        sections.forget()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.g1 = make_class(self.school, 'GRADE ONE SIRICREST')
        self.isl = make_class(self.school, 'ASSAFUS AUWAL D')
        set_current_tenant(self.school)
        Campus.objects.create(tenant=self.school, name='Conventional Primary', kind='PRIMARY').classes.add(self.g1)
        Campus.objects.create(tenant=self.school, name='Darunnoor Islamiyya', kind='ISLAMIYYA').classes.add(self.isl)
        self.day = make_student(self.school, 'INT/0150', full_name='ABDULKARIM MUHAMMAD ABOKI', school_class=self.g1)
        self.day2 = make_student(self.school, 'INT/0999', full_name='ABDULKARIM MUHAMMAD ABOKI', school_class=self.g1)
        self.isl_rec = make_student(self.school, 'INT/1408', full_name='ABDULKARIM ABOKI', school_class=self.isl)
        set_current_tenant(self.school)
        session = AcademicSession.objects.create(tenant=self.school, name='2026/2027', is_active=True)
        term = Term.objects.create(tenant=self.school, name='1st Term', session=session, is_active=True,
                                   start_date=timezone.localdate() - timedelta(days=30))
        maths, quran = Subject.objects.create(tenant=self.school, name='MATHS'), Subject.objects.create(
            tenant=self.school, name="AL-QUR'AN")
        ClassSubject.objects.create(tenant=self.school, school_class=self.g1, subject=maths)
        ClassSubject.objects.create(tenant=self.school, school_class=self.isl, subject=quran)
        for st, sub, cls, score in ((self.day, maths, self.g1, 61), (self.day2, maths, self.g1, 55),
                                    (self.isl_rec, quran, self.isl, 88)):
            TermResult.objects.create(tenant=self.school, student=st, class_assigned=cls, subject=sub, term=term,
                                      session=session, exam_score=score)
        self.h = self.host(self.school)
        self.client.force_login(self.admin)

    def test_the_dropdown_opens_the_check_page(self):
        r = self.client.post('/students/bulk/', {'bulk_action': 'merge', 'student_ids': [self.day.pk, self.isl_rec.pk]},
                             HTTP_HOST=self.h)
        self.assertEqual(r.status_code, 302)
        self.assertIn(f'/students/merge/selected/?ids={self.day.pk},{self.isl_rec.pk}', r['Location'])
        page = self.client.get(r['Location'], HTTP_HOST=self.h)
        self.assertContains(page, 'Conventional Primary · GRADE ONE SIRICREST')
        self.assertContains(page, 'Darunnoor Islamiyya · ASSAFUS AUWAL D')
        self.assertContains(page, 'The names are not the same on every record')
        set_current_tenant(self.school)
        self.assertFalse(Student.objects.filter(main_record__isnull=False).exists())          # nothing changed yet

    def test_merged_in_a_section_and_linked_across_sections_without_losing_a_score(self):
        before = sorted(TermResult.objects.values_list('exam_score', flat=True))
        ids = f'{self.day.pk},{self.day2.pk},{self.isl_rec.pk}'
        r = self.client.post('/students/merge/selected/', {'ids': ids, 'do': 'apply',
                                                            f'keep_section-{sections.section_of(self.g1).pk}': self.day.pk},
                             HTTP_HOST=self.h, follow=True)
        self.assertContains(r, 'is now one child')
        set_current_tenant(self.school)
        self.day2.refresh_from_db()
        self.assertEqual((self.day2.status, self.day2.merged_into_id), ('Duplicate', self.day.pk))   # entered twice
        self.isl_rec.refresh_from_db()
        group = [s.pk for s in enrolments.group(self.isl_rec)]
        self.assertEqual(group, [self.day.pk, self.isl_rec.pk])                                     # one child
        self.assertEqual(sorted(TermResult.objects.values_list('exam_score', flat=True)), before)    # nothing lost
        self.assertEqual(TermResult.objects.get(student=self.isl_rec).exam_score, 88)               # Islamiyya stays
        self.assertEqual(TermResult.objects.get(student=self.day).exam_score, 61)                   # kept score

    def test_one_record_is_refused(self):
        r = self.client.get(f'/students/merge/selected/?ids={self.day.pk}', HTTP_HOST=self.h, follow=True)
        self.assertContains(r, 'Tick at least two records')
