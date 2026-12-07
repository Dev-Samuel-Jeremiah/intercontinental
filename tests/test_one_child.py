"""
One child, one identity: registering or importing a child already at the school (in another section) adds a section
enrolment to their record — no second login or family account; any of the child's logins opens one account; the
school's headcount counts each child once; and linking, merging or enrolling never removes a score.
"""
from datetime import timedelta

from django.contrib.auth import authenticate
from django.test import RequestFactory
from django.utils import timezone

from academics.models import AcademicSession, Term
from results import sections
from results.models import TermResult
from saas_admin.models import Campus
from tenants.middleware import set_current_tenant
from users import enrolments, identity, merge
from users import bulk_import as bi
from users.models import ClassSubject, Student, Subject, User

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student


class OneChildTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        sections.forget()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.g1 = make_class(self.school, 'GRADE ONE SPARKLES')
        self.tam = make_class(self.school, 'TAMHIDI F')
        set_current_tenant(self.school)
        self.primary = Campus.objects.create(tenant=self.school, name='Darunnoor Primary', kind='PRIMARY')
        self.isl = Campus.objects.create(tenant=self.school, name='Darunnoor Islamiyya', kind='ISLAMIYYA')
        self.primary.classes.add(self.g1)
        self.isl.classes.add(self.tam)
        self.abbas = make_student(self.school, 'INT/1703', full_name='ABBAS ABBA USMAN', school_class=self.g1)
        set_current_tenant(self.school)
        Student.objects.filter(pk=self.abbas.pk).update(parent_phone='08033193747')
        self.abbas.refresh_from_db()
        self.h = self.host(self.school)
        self.client.force_login(self.admin)

    def register(self, **extra):
        data = {'full_name': 'USMAN ABBAS ABBA', 'gender': 'Male', 'class_assigned': self.tam.pk, 'status': 'Active',
                'parent_name': 'MR USMAN', 'parent_phone': '08033193747', **extra}
        return self.client.post('/students/register/', data, HTTP_HOST=self.h, follow=True)

    def test_registering_the_same_child_offers_a_section_enrolment(self):
        users_before = User.objects.count()
        page = self.register()
        self.assertContains(page, 'This child may already be at the school')
        self.assertContains(page, 'Same child — add TAMHIDI F')
        set_current_tenant(self.school)
        self.assertEqual(Student.objects.filter(full_name__icontains='ABBAS').count(), 1)   # nothing saved yet
        page = self.register(enrol_into=self.abbas.pk)
        self.assertContains(page, 'now also attends TAMHIDI F')
        set_current_tenant(self.school)
        rec = Student.objects.get(class_assigned=self.tam)
        self.assertEqual((rec.main_record_id, rec.user_id), (self.abbas.pk, self.abbas.user_id))  # same login
        self.assertEqual(User.objects.count(), users_before)                                     # no new account
        self.assertEqual(rec.parent_term_password, self.abbas.parent_term_password)              # one family
        # the child's login opens the main record, and switches to Islamiyya
        self.assertEqual(User.objects.get(pk=self.abbas.user_id).student.pk, self.abbas.pk)
        self.assertEqual([r.pk for r in enrolments.group(rec)], [self.abbas.pk, rec.pk])

    def test_same_section_is_flagged_and_a_different_child_can_still_be_registered(self):
        page = self.register(class_assigned=self.g1.pk)
        self.assertContains(page, 'probably the same child entered again')
        page = self.register(class_assigned=self.g1.pk, confirm_new='1')
        set_current_tenant(self.school)
        self.assertEqual(Student.objects.filter(class_assigned=self.g1).count(), 2)

    def test_import_adds_enrolments_and_leaves_out_repeats(self):
        rows = [(2, {'full_name': 'ABBA USMAN ABBAS', 'class_name': 'TAMHIDI F', 'parent_phone': '08033193747'}),
                (3, {'full_name': 'ABBAS ABBA USMAN', 'class_name': 'GRADE ONE SPARKLES'}),
                (4, {'full_name': 'NEW CHILD TOTALLY', 'class_name': 'TAMHIDI F', 'parent_phone': '08011111111'})]
        set_current_tenant(self.school)
        checks, new = bi.validate_students(self.school, rows)
        self.assertEqual([bi.default_choice(c) for c in checks], ['enrol', 'skip', 'new'])
        created = bi.import_students(self.school, checks, new)
        self.assertEqual(len(created), 2)
        enrolled = Student.objects.get(class_assigned=self.tam, full_name='ABBA USMAN ABBAS')
        self.assertEqual((enrolled.main_record_id, enrolled.user_id), (self.abbas.pk, self.abbas.user_id))
        self.assertEqual(Student.objects.filter(class_assigned=self.g1).count(), 1)     # the repeat was left out

    def test_old_logins_open_the_one_account(self):
        # two separate records made before (e.g. by two imports), then linked
        extra = make_student(self.school, 'INT/1865', full_name='ABBAS ABBA USMAN', school_class=self.tam,
                             student_password='isl-pass-1', parent_password='isl-parent-1')
        set_current_tenant(self.school)
        enrolments.link(self.abbas, extra)
        req = RequestFactory().post('/')
        req.tenant = self.school
        user = authenticate(req, username='INT/1865', password='isl-pass-1')
        self.assertEqual(user.pk, self.abbas.user_id)                            # the main record's account
        parent = authenticate(req, admission_number='INT/1865', password='isl-parent-1')
        self.assertEqual(parent.username, f'parent_{self.abbas.pk}')            # one family account
        main_login = authenticate(req, username='INT/1703', password='stud-pass-1')
        self.assertEqual(main_login.pk, self.abbas.user_id)

    def test_headcount_counts_each_child_once(self):
        extra = make_student(self.school, 'INT/1865', full_name='ABBAS ABBA USMAN', school_class=self.tam)
        set_current_tenant(self.school)
        from analytics import metrics
        self.assertEqual(metrics.children(self.school).count(), 2)
        enrolments.link(self.abbas, extra)
        self.assertEqual(metrics.children(self.school).count(), 1)
        self.assertEqual(metrics.on_roll(self.school).count(), 2)                # each section still counts its own

    def test_no_score_is_ever_removed(self):
        set_current_tenant(self.school)
        session = AcademicSession.objects.create(tenant=self.school, name='2026/2027', is_active=True)
        term = Term.objects.create(tenant=self.school, name='1st Term', session=session, is_active=True,
                                   start_date=timezone.localdate() - timedelta(days=30))
        maths = Subject.objects.create(tenant=self.school, name='MATHEMATICS')
        quran = Subject.objects.create(tenant=self.school, name="AL-QUR'AN")
        ClassSubject.objects.create(tenant=self.school, school_class=self.g1, subject=maths)
        ClassSubject.objects.create(tenant=self.school, school_class=self.tam, subject=quran)
        extra = make_student(self.school, 'INT/1865', full_name='ABBAS ABBA USMAN', school_class=self.tam)
        twice = make_student(self.school, 'INT/9999', full_name='ABBAS ABBA USMAN', school_class=self.g1)
        set_current_tenant(self.school)
        for st, sub, score in ((self.abbas, maths, 61), (extra, quran, 88), (twice, maths, 55)):
            TermResult.objects.create(tenant=self.school, student=st, class_assigned=st.class_assigned, subject=sub,
                                      term=term, session=session, exam_score=score)
        before = sorted(TermResult.objects.values_list('exam_score', flat=True))
        enrolments.link(self.abbas, extra)                       # two sections: linked
        merge.merge(self.abbas, twice)                           # same section twice: merged (scores clash)
        self.assertEqual(sorted(TermResult.objects.values_list('exam_score', flat=True)), before)
        self.assertEqual(TermResult.objects.get(student=extra).exam_score, 88)   # Islamiyya score stays put
        self.assertEqual(TermResult.objects.get(student=self.abbas).exam_score, 61)
        self.assertEqual(TermResult.objects.get(student=twice).exam_score, 55)   # the other score is kept too

    def test_repeated_names_are_not_mixed_up(self):
        self.assertNotEqual(identity.name_key('AHMAD USMAN AHMAD'), identity.name_key('USMAN USMAN AHMAD'))
        self.assertEqual(identity.name_key('ABBAS ABBA USMAN'), identity.name_key('USMAN ABBAS ABBA'))
        set_current_tenant(self.school)
        self.assertEqual(identity.find(self.school, 'USMAN USMAN ABBAS'), [])

    def test_deleting_never_erases_scores(self):
        set_current_tenant(self.school)
        session = AcademicSession.objects.create(tenant=self.school, name='2026/2027', is_active=True)
        term = Term.objects.create(tenant=self.school, name='1st Term', session=session, is_active=True,
                                   start_date=timezone.localdate() - timedelta(days=30))
        french = Subject.objects.create(tenant=self.school, name='FRENCH LANGUAGE')
        TermResult.objects.create(tenant=self.school, student=self.abbas, class_assigned=self.g1, subject=french,
                                  term=term, session=session, exam_score=50)
        r = self.client.post('/settings/', {'action': 'delete_subject', 'subject_id': french.pk}, HTTP_HOST=self.h,
                             follow=True)
        self.assertContains(r, 'cannot be deleted')
        r = self.client.post(f'/students/delete/{self.abbas.pk}/', HTTP_HOST=self.h, follow=True)
        self.assertContains(r, 'cannot be deleted')
        set_current_tenant(self.school)
        self.assertTrue(Subject.objects.filter(pk=french.pk).exists())
        self.assertEqual(TermResult.objects.get(student=self.abbas).exam_score, 50)
        empty = Subject.objects.create(tenant=self.school, name='UNUSED')
        self.client.post('/settings/', {'action': 'delete_subject', 'subject_id': empty.pk}, HTTP_HOST=self.h)
        set_current_tenant(self.school)
        self.assertFalse(Subject.objects.filter(pk=empty.pk).exists())          # a subject with no scores still goes
