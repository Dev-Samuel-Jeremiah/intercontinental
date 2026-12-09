"""
Class timetables as PDFs (Quality Assurance uploads; the class's teachers, learners and parents open them) and the
student ID card (the session always shows, and every section the child attends).
"""
from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from academics.models import AcademicSession, Term
from results import sections
from saas_admin.models import Campus
from tenants.middleware import set_current_tenant
from timetable.models import ClassTimetablePDF
from users import enrolments
from users.models import Staff, StaffSubjectClass, Subject, User

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student, make_teacher

PDF = b'%PDF-1.4\n% class timetable\n'


class ClassTimetablePDFTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        sections.forget()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.a = make_class(self.school, 'JSS ONE COBOL')
        self.b = make_class(self.school, 'JSS ONE FORTRAN')
        self.c = make_class(self.school, 'TAMHIDI F')
        self.kid = make_student(self.school, 'C/1', full_name='ADA OBI', school_class=self.a)
        self.other = make_student(self.school, 'C/2', full_name='BEN EZE', school_class=self.c)
        self.qa_user = make_teacher(self.school, username='qa.officer', full_name='QA OFFICER')
        self.teacher = make_teacher(self.school, username='t.ade', full_name='MR ADE')
        set_current_tenant(self.school)
        Staff.objects.filter(user=self.qa_user).update(role='QA')
        maths = Subject.objects.create(tenant=self.school, name='MATHEMATICS')
        StaffSubjectClass.objects.create(tenant=self.school, staff=self.teacher.staff, subject=maths, school_class=self.a)
        self.h = self.host(self.school)

    def upload(self, classes):
        self.client.force_login(User.objects.get(pk=self.qa_user.pk))
        f = SimpleUploadedFile('timetable.pdf', PDF, content_type='application/pdf')
        return self.client.post('/timetable/class/manage/', {'title': '2nd Term timetable', 'pdf': f,
                                                            'classes': [c.pk for c in classes]},
                                HTTP_HOST=self.h, follow=True)

    def test_quality_assurance_uploads_for_several_classes(self):
        r = self.upload([self.a, self.b])
        self.assertContains(r, 'Timetable uploaded for 2 classes')
        set_current_tenant(self.school)
        self.assertEqual(ClassTimetablePDF.objects.count(), 2)
        # a teacher cannot upload
        self.client.force_login(self.teacher)
        r = self.client.get('/timetable/class/manage/', HTTP_HOST=self.h, follow=True)
        self.assertContains(r, 'Only Quality Assurance')

    def test_teachers_learners_and_parents_of_the_class_open_it(self):
        self.upload([self.a])
        set_current_tenant(self.school)
        pdf = ClassTimetablePDF.objects.get(school_class=self.a)
        url = f'/timetable/class/{pdf.pk}/file/'
        for who in (self.teacher, self.kid.user,
                    User.objects.create_user(username=f'parent_{self.kid.pk}', password='x', tenant=self.school,
                                             is_parent=True)):
            self.client.force_login(who)
            page = self.client.get('/timetable/class/', HTTP_HOST=self.h)
            self.assertContains(page, 'JSS ONE COBOL')
            self.assertContains(page, '2nd Term timetable')
            r = self.client.get(url, HTTP_HOST=self.h)
            self.assertEqual(r.status_code, 200)
            self.assertEqual(b''.join(r.streaming_content), PDF)
        self.client.force_login(self.other.user)                     # another class's learner
        self.assertEqual(self.client.get(url, HTTP_HOST=self.h).status_code, 404)

    def test_any_teacher_downloads_every_class_timetable_own_classes_first(self):
        self.upload([self.a, self.c])
        set_current_tenant(self.school)
        other_teacher = make_teacher(self.school, username='t.bello', full_name='MRS BELLO')   # teaches no class yet
        tam = ClassTimetablePDF.objects.get(school_class=self.c)
        for who in (self.teacher, other_teacher):
            self.client.force_login(who)
            page = self.client.get('/timetable/class/', HTTP_HOST=self.h).content.decode()
            self.assertIn('JSS ONE COBOL', page)
            self.assertIn('TAMHIDI F', page)
            r = self.client.get(f'/timetable/class/{tam.pk}/file/?download=1', HTTP_HOST=self.h)
            self.assertEqual(r.status_code, 200)
            self.assertIn('attachment', r['Content-Disposition'])
        self.client.force_login(self.teacher)
        page = self.client.get('/timetable/class/', HTTP_HOST=self.h).content.decode()
        self.assertLess(page.index('JSS ONE COBOL'), page.index('TAMHIDI F'))   # their own class first
        self.assertIn('Your class', page)
        # a learner still sees only their own class
        self.client.force_login(self.kid.user)
        page = self.client.get('/timetable/class/', HTTP_HOST=self.h).content.decode()
        self.assertNotIn('TAMHIDI F', page)
        self.assertEqual(self.client.get(f'/timetable/class/{tam.pk}/file/', HTTP_HOST=self.h).status_code, 404)

    def test_quality_assurance_finds_the_upload_page_in_its_menus(self):
        self.client.force_login(User.objects.get(pk=self.qa_user.pk))
        page = self.client.get('/timetable/class/manage/', HTTP_HOST=self.h).content.decode()
        self.assertIn('href="/timetable/class/manage/"', page)          # in the Quality Assurance menu
        self.assertIn('Upload Class Timetables', page)

    def test_id_card_shows_session_and_every_section(self):
        set_current_tenant(self.school)
        session = AcademicSession.objects.create(tenant=self.school, name='2026/2027', is_active=True)
        Term.objects.create(tenant=self.school, name='1st Term', session=session, is_active=True,
                            start_date=timezone.localdate() - timedelta(days=30))
        conv = Campus.objects.create(tenant=self.school, name='Conventional College')
        isl = Campus.objects.create(tenant=self.school, name='Darunnoor Islamiyya', kind='ISLAMIYYA')
        conv.classes.add(self.a)
        isl.classes.add(self.c)
        twin = make_student(self.school, 'I/1', full_name='ADA OBI', school_class=self.c)
        set_current_tenant(self.school)
        enrolments.link(self.kid, twin)
        sections.forget()
        self.client.force_login(self.kid.user)
        card = self.client.get('/idcards/my-card/', HTTP_HOST=self.h, follow=True)
        self.assertContains(card, '2026/2027')
        self.assertContains(card, 'Conventional College · JSS ONE COBOL')
        self.assertContains(card, 'Darunnoor Islamiyya · TAMHIDI F')
