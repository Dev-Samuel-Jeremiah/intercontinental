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

from .factories import TenantTestCase, make_class, make_school, make_student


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

    def test_remove(self):
        call_command('app_review_demo', school=self.school.subdomain, remove=True, stdout=StringIO())
        set_current_tenant(self.school)
        self.assertFalse(Class.objects.filter(name='APP REVIEW CLASS').exists())
        self.assertFalse(User.objects.filter(username='appreview.teacher').exists())
        self.demo_kid.refresh_from_db()
        self.assertIsNone(self.demo_kid.class_assigned_id)
        self.assertFalse(TermResult.objects.filter(student=self.demo_kid).exists())
        self.assertTrue(User.objects.filter(pk=self.real_kid.user_id).exists())
