"""
One child in two sections (e.g. SUPER LEGEND in the conventional school and TAMHIDI F in Darunnoor Islamiyya): the
two records are linked as the same child. Each keeps its own class and results; the child signs in once and switches
between the sections; parents see the child once with the sections to switch between.
"""
from datetime import timedelta

from django.utils import timezone

from academics.models import AcademicSession, Term
from results import sections
from results.models import TermResult
from saas_admin.models import Campus
from tenants.middleware import set_current_tenant
from users import enrolments
from users.models import ClassSubject, Student, Subject, User

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student


class LinkedEnrolmentTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        sections.forget()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.legend = make_class(self.school, 'SUPER LEGEND LEGENDARY LIGHT CIRCLE')
        self.tamhidi = make_class(self.school, 'TAMHIDI F')
        set_current_tenant(self.school)
        self.conv = Campus.objects.create(tenant=self.school, name='Conventional College', kind='SECONDARY')
        self.isl = Campus.objects.create(tenant=self.school, name='Darunnoor Islamiyya', kind='ISLAMIYYA')
        self.conv.classes.add(self.legend)
        self.isl.classes.add(self.tamhidi)
        # entered twice: the Islamiyya record first, with no parent email
        self.abbas_isl = make_student(self.school, 'INT/1865', full_name='ABBAS ABBA USMAN', school_class=self.tamhidi)
        self.abbas = make_student(self.school, 'INT/1703', full_name='ABBAS ABBA USMAN', school_class=self.legend,
                                  parent_email='usman@example.com')
        set_current_tenant(self.school)
        today = timezone.localdate()
        self.session = AcademicSession.objects.create(tenant=self.school, name='2026/2027', is_active=True)
        self.term = Term.objects.create(tenant=self.school, name='1st Term', session=self.session, is_active=True,
                                        start_date=today - timedelta(days=30))
        self.maths = Subject.objects.create(tenant=self.school, name='Mathematics')
        self.quran = Subject.objects.create(tenant=self.school, name='Quran')
        ClassSubject.objects.create(tenant=self.school, school_class=self.legend, subject=self.maths)
        ClassSubject.objects.create(tenant=self.school, school_class=self.tamhidi, subject=self.quran)
        for st, subj, score in ((self.abbas, self.maths, 71), (self.abbas_isl, self.quran, 88)):
            TermResult.objects.create(tenant=self.school, student=st, class_assigned=st.class_assigned, subject=subj,
                                      term=self.term, session=self.session, exam_score=score, published=True)
        self.h = self.host(self.school)

    def link_from_duplicates_page(self):
        self.client.force_login(self.admin)
        page = self.client.get('/students/duplicates/', HTTP_HOST=self.h)
        self.assertContains(page, 'Same child — link sections')
        self.assertContains(page, 'Darunnoor Islamiyya')
        a, b = sorted([self.abbas.pk, self.abbas_isl.pk])
        r = self.client.post('/students/duplicates/', {'do': 'link_many', 'pair': [f'{a}-{b}']}, HTTP_HOST=self.h,
                             follow=True)
        self.assertContains(r, '1 child linked')
        set_current_tenant(self.school)
        self.abbas.refresh_from_db()
        self.abbas_isl.refresh_from_db()

    def test_linking_keeps_the_conventional_record_as_the_main_one(self):
        self.link_from_duplicates_page()
        self.assertIsNone(self.abbas.main_record_id)
        self.assertEqual(self.abbas_isl.main_record_id, self.abbas.pk)
        self.assertEqual(self.abbas_isl.parent_email, 'usman@example.com')       # one family
        self.assertEqual([r.pk for r in enrolments.group(self.abbas_isl)], [self.abbas.pk, self.abbas_isl.pk])
        # the pair is no longer listed as a possible duplicate
        self.assertNotContains(self.client.get('/students/duplicates/', HTTP_HOST=self.h), 'INT/1865')
        profile = self.client.get(f'/students/{self.abbas.pk}/', HTTP_HOST=self.h)
        self.assertContains(profile, 'Same child, also in')

    def test_the_child_signs_in_once_and_switches_section(self):
        self.link_from_duplicates_page()
        self.client.force_login(self.abbas.user)
        page = self.client.get('/dashboard/student/', HTTP_HOST=self.h, follow=True)
        self.assertContains(page, 'Your sections')
        self.assertContains(page, 'Darunnoor Islamiyya')
        r = self.client.post('/section/switch/', {'student': self.abbas_isl.pk, 'next': '/dashboard/student/'},
                             HTTP_HOST=self.h, follow=True)
        self.assertContains(r, 'Now showing Darunnoor Islamiyya · TAMHIDI F')
        self.assertEqual(self.client.session[enrolments.SESSION_KEY], self.abbas_isl.pk)
        # the next page really shows the Islamiyya record (through the real middleware and request.user)
        on = '<span class="enr-o on" aria-current="true"><b>{}</b>'
        page = self.client.get('/dashboard/student/', HTTP_HOST=self.h)
        self.assertContains(page, on.format('Darunnoor Islamiyya'), html=False)     # the highlight moved
        self.assertEqual(page.context['student'].pk, self.abbas_isl.pk)               # and the page shows it
        # and back to the school's record
        self.client.post('/section/switch/', {'student': self.abbas.pk, 'next': '/dashboard/student/'}, HTTP_HOST=self.h)
        page = self.client.get('/dashboard/student/', HTTP_HOST=self.h)
        self.assertContains(page, on.format('Conventional College'), html=False)
        self.assertEqual(page.context['student'].pk, self.abbas.pk)
        # another child's record can never be switched to
        other = make_student(self.school, 'INT/9999', full_name='SOMEONE ELSE', school_class=self.tamhidi)
        self.client.post('/section/switch/', {'student': other.pk}, HTTP_HOST=self.h)
        self.assertEqual(self.client.session[enrolments.SESSION_KEY], self.abbas.pk)     # unchanged

    def test_request_user_student_follows_the_switch(self):
        self.link_from_duplicates_page()
        from django.test import RequestFactory
        from django.contrib.sessions.backends.db import SessionStore
        req = RequestFactory().get('/')
        req.session = SessionStore()
        req.session[enrolments.SESSION_KEY] = self.abbas_isl.pk
        set_current_tenant(self.school)
        req.user = User.objects.get(pk=self.abbas.user_id)
        enrolments.EnrolmentMiddleware(lambda r: None)(req)
        self.assertEqual(req.user.student.pk, self.abbas_isl.pk)
        req.user = User.objects.get(pk=self.abbas.user_id)
        req.session[enrolments.SESSION_KEY] = 999999                    # not theirs: back to their own
        enrolments.EnrolmentMiddleware(lambda r: None)(req)
        self.assertEqual(req.user.student.pk, self.abbas.pk)

    def test_the_parent_sees_the_child_once_with_both_sections(self):
        self.link_from_duplicates_page()
        parent = User.objects.create_user(username=f'parent_{self.abbas.id}', password='x', tenant=self.school,
                                          is_parent=True)
        self.client.force_login(parent)
        dash = self.client.get('/parent/dashboard/', HTTP_HOST=self.h)
        self.assertEqual(dash.status_code, 200)
        self.assertContains(dash, 'is in 2 sections')
        self.assertEqual(dash.context['linked_hidden'], {self.abbas_isl.pk})
        dash = self.client.get(f'/parent/dashboard/?student={self.abbas_isl.pk}', HTTP_HOST=self.h)
        self.assertEqual(dash.context['student'].pk, self.abbas_isl.pk)
        self.assertEqual(dash.context['shown_child_id'], self.abbas.pk)
        results = self.client.get('/results/dashboard/', HTTP_HOST=self.h)
        self.assertContains(results, 'Conventional College · SUPER LEGEND')
        self.assertContains(results, 'Darunnoor Islamiyya · TAMHIDI F')
        # and the Islamiyya report card opens for the parent
        card = self.client.get(f'/results/results/{self.abbas_isl.pk}/{self.session.pk}/{self.term.pk}/',
                               HTTP_HOST=self.h)
        self.assertEqual(card.status_code, 200)

    def test_unlinking(self):
        self.link_from_duplicates_page()
        self.client.post(f'/students/{self.abbas_isl.pk}/unlink-section/', HTTP_HOST=self.h)
        set_current_tenant(self.school)
        self.assertIsNone(Student.objects.get(pk=self.abbas_isl.pk).main_record_id)
        self.assertEqual(enrolments.group(Student.objects.get(pk=self.abbas.pk)), [self.abbas])

    def test_duplicates_page_searches_suggests_and_pages(self):
        for i in range(30):                    # 30 more look-alike pairs (letters: names are compared without digits)
            word = 'TWIN' + ''.join(chr(65 + int(d)) for d in f'{i:02d}')
            make_student(self.school, f'X/{i}a', full_name=f'{word} SAMPLE', school_class=self.legend)
            make_student(self.school, f'X/{i}b', full_name=f'SAMPLE {word}', school_class=self.legend)
        self.client.force_login(self.admin)
        page = self.client.get('/students/duplicates/', HTTP_HOST=self.h)
        self.assertContains(page, 'Showing 1–25 of 31')
        self.assertContains(page, 'One record in Islamiyya <b>1</b>')
        isl = self.client.get('/students/duplicates/?show=isl', HTTP_HOST=self.h)
        self.assertContains(isl, 'INT/1865')
        self.assertNotContains(isl, 'TWINAA SAMPLE')
        found = self.client.get('/students/duplicates/?q=abbas', HTTP_HOST=self.h)
        self.assertContains(found, 'ABBAS ABBA USMAN')
        self.assertNotContains(found, 'TWINAA SAMPLE')
        sug = self.client.get('/students/duplicates/?suggest=abb', HTTP_HOST=self.h).json()
        self.assertEqual(sug['items'][0]['value'], 'ABBAS ABBA USMAN')
        self.assertEqual(self.client.get('/students/duplicates/?suggest=a', HTTP_HOST=self.h).json(), {'items': []})

    def test_linked_children_page_lists_searches_and_filters(self):
        self.link_from_duplicates_page()
        page = self.client.get('/students/linked/', HTTP_HOST=self.h)
        self.assertContains(page, 'ABBAS ABBA USMAN')
        self.assertContains(page, 'SUPER LEGEND LEGENDARY LIGHT CIRCLE')
        self.assertContains(page, 'TAMHIDI F')
        self.assertContains(page, 'main record')
        self.assertContains(self.client.get('/students/duplicates/', HTTP_HOST=self.h), 'Linked children (1)')
        self.assertContains(self.client.get(f'/students/linked/?section={self.isl.pk}', HTTP_HOST=self.h),
                            'ABBAS ABBA USMAN')
        self.assertNotContains(self.client.get('/students/linked/?q=nobody', HTTP_HOST=self.h), 'ABBAS ABBA USMAN')
        sug = self.client.get('/students/linked/?suggest=tamh', HTTP_HOST=self.h).json()
        self.assertEqual(sug['items'][0], {'value': 'TAMHIDI F', 'kind': 'class', 'hint': ''})
