"""
The app store reviewers' demonstration: manage.py app_review_demo makes a demo class, teacher and data; the demo
accounts (APP_REVIEW_ACCOUNTS) are kept inside it by security/review.py.
"""
from io import StringIO

from django.core.management import call_command
from django.test import override_settings
from django.urls import reverse

from academics.models import AcademicSession, Term
from results.models import TermResult
from security.review import REFUSED, TEACHER_MENU
from tenants.middleware import set_current_tenant
from users.models import Class, Staff, Subject, User
from vault.models import Material

from .factories import TenantTestCase, make_class, make_school, make_student, make_teacher


@override_settings(APP_REVIEW_ACCOUNTS='appreview.teacher,PLAY/REVIEW')
class AppReviewDemoTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        set_current_tenant(self.school)
        session = AcademicSession.objects.create(tenant=self.school, name='2026/2027', is_active=True)
        Term.objects.create(tenant=self.school, session=session, name='1st Term', is_active=True)
        for name in ('MATHEMATICS', 'ENGLISH LANGUAGE', 'BASIC SCIENCE'):
            Subject.objects.create(tenant=self.school, name=name)
        self.real_class = make_class(self.school, 'JSS 1A')
        self.real_kid = make_student(self.school, 'A/1', full_name='REAL PUPIL', school_class=self.real_class)
        self.demo_kid = make_student(self.school, 'PLAY/REVIEW', full_name='GOOGLE REVIEW')
        self.h = self.host(self.school)
        out = StringIO()
        call_command('app_review_demo', school=self.school.subdomain, stdout=out)
        self.output = out.getvalue()
        set_current_tenant(self.school)
        self.cls = Class.objects.get(name='APP REVIEW CLASS')
        self.teacher = User.objects.get(username='appreview.teacher')

    def as_teacher(self):
        self.client.force_login(User.objects.get(pk=self.teacher.pk))

    def refused(self, r):
        shown = [str(m) for m in r.context['messages']] if r.context else []
        return any(REFUSED in m or 'not given your role access' in m for m in shown)

    def test_demo_data_is_made_once(self):
        self.assertIn('Demo teacher password:', self.output)
        self.demo_kid.refresh_from_db()
        self.assertEqual(self.demo_kid.class_assigned_id, self.cls.pk)
        self.assertEqual(TermResult.objects.filter(student=self.demo_kid, published=True).count(), 3)
        self.assertEqual(Material.objects.filter(classes=self.cls).count(), 1)
        staff = Staff.objects.get(user=self.teacher)
        self.assertFalse(staff.can_manage_students)
        self.assertIn(staff, self.cls.form_teachers.all())
        call_command('app_review_demo', school=self.school.subdomain, stdout=StringIO())      # again: no copies
        set_current_tenant(self.school)
        self.assertEqual(TermResult.objects.filter(student=self.demo_kid).count(), 3)
        self.assertEqual(Material.objects.filter(classes=self.cls).count(), 1)
        self.assertEqual(Class.objects.filter(name='APP REVIEW CLASS').count(), 1)

    def test_demo_teacher_opens_its_own_pages(self):
        self.as_teacher()
        for name in sorted(TEACHER_MENU):
            url = reverse(name)
            r = self.client.get(url, HTTP_HOST=self.h, follow=True)
            self.assertFalse(self.refused(r), f'{name} ({url}) was refused')
            self.assertEqual(r.status_code, 200, name)
            self.assertNotIn('Access denied', r.content.decode(), name)
        page = self.client.get('/vault/', HTTP_HOST=self.h).content.decode()
        self.assertIn('APP REVIEW CLASS', page)
        self.assertNotIn('JSS 1A', page)

    def test_demo_teacher_is_kept_out_of_everything_else(self):
        self.as_teacher()
        for url in ('/students/all/', f'/students/{self.real_kid.pk}/', '/moments/', '/staff-chat/',
                    '/hr/directory/', f'/vault/class/{self.real_class.pk}/'):
            r = self.client.get(url, HTTP_HOST=self.h, follow=True)
            self.assertTrue(self.refused(r) or r.status_code == 404 or 'not one of yours' in r.content.decode(),
                            url)
        r = self.client.get(reverse('users:mark_attendance', args=[self.real_class.pk]), HTTP_HOST=self.h, follow=True)
        self.assertTrue(self.refused(r))
        r = self.client.get(reverse('results:manual_score_entry') + f'?class={self.real_class.pk}', HTTP_HOST=self.h,
                            follow=True)
        self.assertTrue(self.refused(r))
        r = self.client.get(reverse('users:mark_attendance', args=[self.cls.pk]), HTTP_HOST=self.h, follow=True)
        self.assertFalse(self.refused(r))

    def test_demo_learner_sees_results_but_not_the_school_feed(self):
        self.client.force_login(User.objects.get(pk=self.demo_kid.user_id))
        r = self.client.get('/moments/', HTTP_HOST=self.h, follow=True)
        self.assertTrue(self.refused(r))
        r = self.client.get(reverse('results:my_results'), HTTP_HOST=self.h, follow=True)
        self.assertContains(r, 'MATHEMATICS')

    def test_ordinary_accounts_are_not_fenced(self):
        self.client.force_login(User.objects.get(pk=self.real_kid.user_id))
        r = self.client.get('/moments/', HTTP_HOST=self.h, follow=True)
        self.assertFalse(self.refused(r))

    def test_every_described_feature_has_something_to_show(self):
        from security.management.commands.app_review_demo import FEE_NAME, TEST_TITLE
        self.client.force_login(User.objects.get(pk=self.demo_kid.user_id))
        for name, text in (('cbt:available_exams', TEST_TITLE), ('cbt:practice', 'MATHEMATICS'),
                           ('curriculum:family', 'Place value practice'), ('timetable:class_pdfs', 'Class timetable'),
                           ('announcements:announcement_list', 'Welcome back to school')):
            r = self.client.get(reverse(name), HTTP_HOST=self.h, follow=True)
            self.assertContains(r, text, msg_prefix=name)
        self.client.logout()
        r = self.client.post('/parent/login/', {'admission_number': 'PLAY/REVIEW', 'password': 'par-pass-1'},
                             HTTP_HOST=self.h, follow=True)
        r = self.client.get(reverse('finance:parent_wallet'), HTTP_HOST=self.h, follow=True)
        self.assertContains(r, FEE_NAME)
        self.assertContains(r, 'Welcome back', count=0)                 # (the notice is on its own page)
        self.as_teacher()
        for name, text in (('announcements:announcement_list', 'Welcome back to school'),
                           ('curriculum:notes', 'Place value of whole numbers'), ('curriculum:schemes', 'MATHEMATICS')):
            r = self.client.get(reverse(name), HTTP_HOST=self.h, follow=True)
            self.assertFalse(self.refused(r), name)
            self.assertContains(r, text, msg_prefix=name)

    def test_demo_content_stays_in_the_demo_class(self):
        from announcement.services import visible
        from finance.models import FeeStructure
        from finance.scope import student_q
        self.assertFalse(FeeStructure.objects.filter(student_q(self.real_kid)).exists())
        real_teacher = make_teacher(self.school, 'real.teacher')
        for user in (User.objects.get(pk=self.real_kid.user_id), real_teacher):
            self.assertFalse(visible(user, self.school).filter(title='Welcome back to school').exists(), user)
        self.client.force_login(User.objects.get(pk=self.real_kid.user_id))
        r = self.client.get(reverse('cbt:available_exams'), HTTP_HOST=self.h, follow=True)
        self.assertNotContains(r, 'Place value')

    def test_demo_teacher_clocks_in_from_far_away(self):
        from idcards.models import StaffClockLog
        self.as_teacher()
        r = self.client.get(reverse('safety:phone_clock'), HTTP_HOST=self.h, follow=True)
        self.assertFalse(self.refused(r))
        self.assertContains(r, 'App Review demonstration account')
        r = self.client.post(reverse('safety:phone_clock'), {'lat': '37.33', 'lng': '-122.01', 'accuracy': '900'},
                             HTTP_HOST=self.h)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()['ok'])
        self.assertTrue(StaffClockLog.objects.filter(staff__user=self.teacher).exists())

    def test_demo_dashboards_have_no_link_that_goes_nowhere(self):
        import re
        def links(page):
            return sorted({h for h in re.findall(r'href="(/[^"#]*)', page) if 'logout' not in h and
                           not h.startswith(('/static', '/media'))})
        self.client.force_login(User.objects.get(pk=self.demo_kid.user_id))
        accounts = [('student', '/dashboard/student/'), ('teacher', '/dashboard/teacher/')]
        for who, start in accounts:
            if who == 'teacher':
                self.as_teacher()
            page = self.client.get(start, HTTP_HOST=self.h, follow=True).content.decode()
            self.assertNotIn('href="/moments/', page, who)
            self.assertNotIn('href="/staff-chat/"', page, who)
            for href in links(page):
                r = self.client.get(href.replace('&amp;', '&'), HTTP_HOST=self.h, follow=True)
                self.assertFalse(self.refused(r), f'{who}: {href} is shown but refused')
        real = make_teacher(self.school, 'real.teacher')
        self.client.force_login(real)
        self.assertContains(self.client.get('/dashboard/teacher/', HTTP_HOST=self.h, follow=True), '/moments/new/')

    def test_remove(self):
        from announcement.models import Announcement
        from cbt.models import BankQuestion, Exam
        from finance.models import FeeStructure
        from idcards.models import StaffClockLog
        self.as_teacher()
        self.client.post(reverse('safety:phone_clock'), {'lat': '37.33', 'lng': '-122.01'}, HTTP_HOST=self.h)
        call_command('app_review_demo', school=self.school.subdomain, remove=True, stdout=StringIO())
        set_current_tenant(self.school)
        self.assertFalse(Announcement.objects.exists())
        self.assertFalse(FeeStructure.objects.exists())
        self.assertFalse(Exam.objects.exists())
        self.assertFalse(BankQuestion.objects.exists())
        self.assertFalse(StaffClockLog.objects.exists())
        self.assertFalse(Class.objects.filter(name='APP REVIEW CLASS').exists())
        self.assertFalse(User.objects.filter(username='appreview.teacher').exists())
        self.demo_kid.refresh_from_db()
        self.assertIsNone(self.demo_kid.class_assigned_id)
        self.assertFalse(TermResult.objects.filter(student=self.demo_kid).exists())
        self.assertTrue(User.objects.filter(pk=self.real_kid.user_id).exists())
