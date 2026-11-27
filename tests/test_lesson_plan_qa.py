"""
Lesson plans to the school's QA standard: the teacher drafts a plan with AI in the school's template (from the scheme
week); quality assurance scores it on the 5-criterion rubric (out of 15, 12+ approved) and can send an improved
version the teacher takes with one click. The AI is simulated here.
"""
from datetime import timedelta
from unittest import mock

from django.test import Client
from django.utils import timezone

from academics.models import AcademicSession, Term
from assistant.providers import AIResult
from curriculum.models import LessonNote, SchemeOfWork, SchemeTopic
from notifications.models import Notification
from tenants.middleware import set_current_tenant
from users.models import Staff, StaffSubjectClass, Subject

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student, make_teacher

PLAN = '1. LESSON INFORMATION\nClass / Grade: JSS 1A\n' + 'Detail. ' * 60


def fake(text='', data=None):
    return mock.patch('curriculum.qa_plans.complete', return_value=AIResult(text=text, provider='test', model='t',
                                                                            data=data))


class LessonPlanQATests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.u_qa = make_teacher(self.school, username='qa', full_name='QUALITY OFFICER')
        self.u_tolu = make_teacher(self.school, username='tolu', full_name='TOLU ADE')
        self.u_bisi = make_teacher(self.school, username='bisi', full_name='BISI OKE')
        set_current_tenant(self.school)
        Staff.objects.filter(user=self.u_qa).update(role='QA')
        self.tolu = Staff.objects.get(user=self.u_tolu)
        self.maths = Subject.objects.create(tenant=self.school, name='Mathematics')
        self.jss1 = make_class(self.school, 'JSS 1A')
        for i in range(3):
            make_student(self.school, f'A/00{i}', full_name=f'STUDENT {i}', school_class=self.jss1)
        set_current_tenant(self.school)
        StaffSubjectClass.objects.create(tenant=self.school, staff=self.tolu, subject=self.maths, school_class=self.jss1)
        today = timezone.localdate()
        session = AcademicSession.objects.create(tenant=self.school, name='2026/2027', is_active=True,
                                                 start_date=today - timedelta(days=60))
        self.term = Term.objects.create(tenant=self.school, session=session, name='1st Term', is_active=True,
                                        start_date=today - timedelta(days=14), end_date=today + timedelta(days=70))
        scheme = SchemeOfWork.objects.create(tenant=self.school, subject=self.maths, school_class=self.jss1, term=self.term)
        self.topic = SchemeTopic.objects.create(tenant=self.school, scheme=scheme, week=3, order=1, topic='Fractions',
                                                objectives='Add fractions with like denominators')

    def as_user(self, user):
        c = Client()
        c.force_login(user)
        return c

    def plan(self):
        return LessonNote.objects.create(tenant=self.school, kind=LessonNote.PLAN, teacher=self.tolu, subject=self.maths,
                                         school_class=self.jss1, term=self.term, week=3, title='Fractions',
                                         content=PLAN, status=LessonNote.SUBMITTED)

    def test_the_teacher_drafts_a_plan_in_the_schools_template(self):
        data = {'title': 'Adding fractions', 'objectives': 'Define a fraction\nAdd like fractions', 'plan': PLAN}
        with fake(data=data) as ai:
            page = self.as_user(self.u_tolu).post('/curriculum/notes/new/', {
                'ai': '1', 'kind': 'PLAN', 'subject': self.maths.pk, 'school_class': self.jss1.pk, 'week': 3,
                'topic': self.topic.pk, 'minutes': 35}, HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'Adding fractions')
        self.assertContains(page, 'AI lesson plan below')
        prompt = ai.call_args[0][3]
        for part in ('TEMPLATE (USE EXACT STRUCTURE)', '4. REACHING EVERY LEARNER', 'Class Size: 3', 'Teacher\'s Name: TOLU ADE',
                     'Week 3: Fractions', 'planned around 35 minutes', 'Include at least one video'):
            self.assertIn(part, prompt)
        set_current_tenant(self.school)
        self.assertFalse(LessonNote.objects.exists())                 # a draft is never saved by itself

    def test_qa_scores_with_ai_then_saves(self):
        n = self.plan()
        qa = self.as_user(self.u_qa)
        with fake(data={'objectives': 3, 'steps': 2, 'assessment': 2, 'differentiation': 1, 'materials': 2,
                        'corrections': 'Add a scaffolded task for Needs Support.'}):
            page = qa.post(f'/curriculum/notes/{n.pk}/', {'action': 'qa_ai_score'}, HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'Add a scaffolded task for Needs Support.')
        set_current_tenant(self.school)
        n.refresh_from_db()
        self.assertIsNone(n.qa_total)                                  # not saved until QA confirms
        qa.post(f'/curriculum/notes/{n.pk}/', {'action': 'qa_save_score', 'score_objectives': 3, 'score_steps': 2,
                                               'score_assessment': 2, 'score_differentiation': 1,
                                               'score_materials': 2, 'corrections': 'Add a scaffolded task.'},
                HTTP_HOST=self.host(self.school))
        n.refresh_from_db()
        self.assertEqual((n.qa_total, n.qa_verdict), (10, 'REVISE'))
        self.assertTrue(Notification.objects.filter(recipient=self.u_tolu, title__contains='10/15').exists())
        page = self.as_user(self.u_tolu).get(f'/curriculum/notes/{n.pk}/', HTTP_HOST=self.host(self.school))
        self.assertContains(page, '10/15 · REVISE')
        self.assertNotContains(page, 'QA rubric')                      # the teacher cannot score their own plan

    def test_twelve_or_more_is_approved(self):
        n = self.plan()
        self.as_user(self.u_qa).post(f'/curriculum/notes/{n.pk}/', {
            'action': 'qa_save_score', 'score_objectives': 3, 'score_steps': 3, 'score_assessment': 2,
            'score_differentiation': 2, 'score_materials': 2}, HTTP_HOST=self.host(self.school))
        set_current_tenant(self.school)
        n.refresh_from_db()
        self.assertEqual((n.qa_total, n.qa_verdict), (12, 'APPROVED'))

    def test_qa_sends_an_improved_version_the_teacher_takes(self):
        n = self.plan()
        qa = self.as_user(self.u_qa)
        improved = '1. LESSON INFORMATION\nImproved plan. ' + 'Better detail. ' * 40
        with fake(text=improved):
            page = qa.post(f'/curriculum/notes/{n.pk}/', {'action': 'qa_ai_improve'}, HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'Improved plan.')
        qa.post(f'/curriculum/notes/{n.pk}/', {'action': 'qa_suggest', 'suggested': improved},
                HTTP_HOST=self.host(self.school))
        set_current_tenant(self.school)
        LessonNote.objects.filter(pk=n.pk).update(status=LessonNote.RETURNED)
        tolu = self.as_user(self.u_tolu)
        self.assertContains(tolu.get(f'/curriculum/notes/{n.pk}/', HTTP_HOST=self.host(self.school)), 'Use this version')
        tolu.post(f'/curriculum/notes/{n.pk}/', {'action': 'use_suggestion'}, HTTP_HOST=self.host(self.school))
        n.refresh_from_db()
        self.assertTrue(n.content.startswith('1. LESSON INFORMATION\nImproved plan.'))
        self.assertEqual(n.suggested_content, '')

    def test_other_teachers_cannot_see_or_score(self):
        n = self.plan()
        r = self.as_user(self.u_bisi).post(f'/curriculum/notes/{n.pk}/', {
            'action': 'qa_save_score', 'score_objectives': 3, 'score_steps': 3, 'score_assessment': 3,
            'score_differentiation': 3, 'score_materials': 3}, HTTP_HOST=self.host(self.school))
        self.assertEqual(r.status_code, 302)
        set_current_tenant(self.school)
        n.refresh_from_db()
        self.assertIsNone(n.qa_total)
