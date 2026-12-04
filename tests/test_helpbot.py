"""
Ask Me: the floating help chat. It answers "how do I…?" step by step, but only with what the person's account can
do — otherwise it says they do not have access and who to ask. The school sees what people ask and can add its own
answers.
"""
import json
import re
from unittest import mock

from django.test import RequestFactory

from assistant.providers import AIResult
from dashboard import menu
from helpbot import catalogue, engine
from helpbot.guides import GUIDES, STARTERS, BY_ID
from helpbot.models import HelpAnswer, HelpQuestion
from tenants.middleware import set_current_tenant
from users.models import Staff, StaffSubjectClass, Subject, User

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student, make_teacher

NO_AI = mock.patch('helpbot.engine._ai_ready', return_value=False)


class AskMeTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.u_tolu = make_teacher(self.school, username='tolu', full_name='TOLU ADE')
        self.jss1 = make_class(self.school, 'JSS 1A')
        self.student = make_student(self.school, 'INT/001', full_name='AMINA BELLO', school_class=self.jss1).user
        set_current_tenant(self.school)
        self.parent = User.objects.create_user(username='parent_1', password='x', tenant=self.school, is_parent=True)
        self.tolu = Staff.objects.get(user=self.u_tolu)
        self.jss1.form_teachers.add(self.tolu)
        maths = Subject.objects.create(tenant=self.school, name='Mathematics')
        StaffSubjectClass.objects.create(tenant=self.school, staff=self.tolu, subject=maths, school_class=self.jss1)

    def request(self, user):
        from django.contrib.sessions.backends.db import SessionStore
        set_current_tenant(self.school)
        r = RequestFactory().get('/')
        r.user, r.tenant, r.session = user, self.school, SessionStore()
        return r

    def ask(self, user, question, **kw):
        with NO_AI:
            return engine.answer(self.request(user), question, **kw)

    # ── The library ─────────────────────────────────────────────────────────
    def test_every_guide_points_at_real_pages(self):
        pages = catalogue.pages()
        for g in GUIDES:
            for name in g.pages + re.findall(r'\[\[([\w:]+)\]\]', ' '.join(g.steps + g.tips)):
                self.assertIn(name, pages, f'{g.id} uses {name}, which is not a page in the sidebar')
            for other in g.then:
                self.assertIn(other, BY_ID, g.id)
        for ids in STARTERS.values():
            for gid in ids:
                self.assertIn(gid, BY_ID)
        self.assertEqual(len({g.id for g in GUIDES}), len(GUIDES))

    def test_the_catalogue_knows_the_sidebar(self):
        p = catalogue.pages()
        self.assertEqual(p['results:manual_score_entry']['path'], 'Academics › Results › Enter Scores')
        self.assertEqual(p['teaching:mc_register']['module'], 'My Class')
        self.assertEqual(len(p['curriculum:family']['places']), 2)          # in the student's and the parent's menus

    # ── Answers follow the account ──────────────────────────────────────────
    def test_teacher_gets_the_steps_for_scores(self):
        a = self.ask(self.u_tolu, 'how do i enter exam score')
        self.assertEqual((a['status'], a['guide']), ('answer', 'enter_scores'))
        self.assertIn('**Academics › Results › Enter Scores**', a['text'])
        self.assertIn('Load Sheet', a['text'])
        self.assertIn('/results/manual-scores/', [x['url'] for x in a['links']])

    def test_teacher_cannot_publish_results_and_is_told_who_to_ask(self):
        a = self.ask(self.u_tolu, 'how do I publish results')
        self.assertEqual(a['status'], 'no_access')
        self.assertIn('your account (Teacher) is not one of them', a['text'])
        self.assertIn('Please ask the school administrator to give you access', a['text'])
        self.assertEqual(a['links'], [])
        self.assertEqual(self.ask(self.admin, 'how do I publish results')['status'], 'answer')

    def test_form_teacher_register_with_half_day(self):
        a = self.ask(self.u_tolu, 'a child fell sick and went home, how do I record it')
        self.assertEqual(a['guide'], 'take_register')
        self.assertIn('**My Class › Take Today\'s Register**', a['text'])
        self.assertIn('Half day', a['text'])

    def test_teacher_reaches_lesson_plans_from_the_dashboard(self):
        a = self.ask(self.u_tolu, 'how do i write a lesson plan')
        self.assertEqual((a['status'], a['guide']), ('answer', 'write_lesson_plan'))
        self.assertIn('Dashboard › Day-to-day tools › Lesson plans & notes', a['text'])

    def test_students_and_parents_get_their_own_answers(self):
        s = self.ask(self.student, 'how do i see my result')
        self.assertEqual((s['status'], s['guide']), ('answer', 'student_results'))
        self.assertIn('My Learning › My Term Results', s['text'])
        p = self.ask(self.parent, 'how do i see my child result')
        self.assertEqual(p['guide'], 'parent_results')
        self.assertIn('My Child › View Results', p['text'])
        self.assertEqual(self.ask(self.parent, 'how do I pay school fees')['guide'], 'pay_fees')
        no = self.ask(self.student, 'how do I register a new student')
        self.assertEqual(no['status'], 'no_access')
        self.assertIn('your class teacher or the school office', no['text'])

    def test_staff_asking_about_joining_a_class_gets_the_staff_guide(self):
        self.assertEqual(self.ask(self.u_tolu, 'how do i join google meet class')['guide'], 'online_class')

    def test_what_the_school_hides_is_refused(self):
        self.assertEqual(self.ask(self.u_tolu, 'how do i keep a gradebook')['status'], 'answer')
        set_current_tenant(self.school)
        menu.save(self.school, 'TEACHER', ['teaching:gradebooks'])
        a = self.ask(self.u_tolu, 'how do i keep a gradebook')
        self.assertEqual(a['status'], 'no_access')

    def test_unknown_and_greetings(self):
        a = self.ask(self.u_tolu, 'what is the capital of france')
        self.assertEqual(a['status'], 'unknown')
        self.assertTrue(a['follow'])
        self.assertIn('Hello', self.ask(self.u_tolu, 'hello')['text'])

    def test_follow_up_uses_the_last_question(self):
        a = self.ask(self.admin, 'and print them?', history=[{'q': 'report cards for a class', 'a': ''}])
        self.assertEqual(a['guide'], 'print_report_cards')

    def test_the_schools_own_answers(self):
        HelpAnswer.objects.create(tenant=self.school, question='Which bank account do we pay fees into?',
                                  other_ways='bank details for fees', answer='Zenith Bank 1234567890',
                                  audience=HelpAnswer.PARENTS)
        a = self.ask(self.parent, 'what are the bank details for fees')
        self.assertEqual((a['status'], a['source']), ('answer', 'school'))
        self.assertIn('Zenith Bank', a['text'])
        self.assertNotIn('Zenith', self.ask(self.student, 'what are the bank details for fees')['text'])

    # ── AI ──────────────────────────────────────────────────────────────────
    def test_ai_writes_the_unclear_ones_but_never_links_a_closed_page(self):
        seen = {}

        def fake(tenant, feature, system, prompt, **kw):
            seen.update(feature=feature, system=system, prompt=prompt)
            return AIResult(text='{}', provider='groq', model='x', data={
                'status': 'answer', 'answer': '1. Open **Academics › Results › Enter Scores**.',
                'pages': ['results:manual_score_entry', 'results:publish_results_page'], 'guide': 'enter_scores'})
        with mock.patch('helpbot.engine._ai_ready', return_value=True), \
                mock.patch('assistant.providers.complete', side_effect=fake):
            a = engine.answer(self.request(self.u_tolu), 'my students did a test what do i do with the numbers')
        self.assertEqual((a['source'], a['status']), ('ai', 'answer'))
        self.assertEqual(seen['feature'], 'helpbot')
        self.assertIn('Answer ONLY from the GUIDES and PAGES', seen['system'])
        self.assertEqual([x['url'] for x in a['links']], ['/results/manual-scores/'])    # publishing is not theirs

    def test_a_clear_question_does_not_use_ai(self):
        with mock.patch('helpbot.engine._ai_ready', return_value=True), \
                mock.patch('assistant.providers.complete') as ai:
            a = engine.answer(self.request(self.u_tolu), 'how do i enter exam scores')
        ai.assert_not_called()
        self.assertEqual(a['source'], 'guide')

    # ── The chat and the admin page ─────────────────────────────────────────
    def test_the_chat_endpoints(self):
        h = self.host(self.school)
        self.client.force_login(self.u_tolu)
        page = self.client.get('/dashboard/teacher/', HTTP_HOST=h)
        self.assertContains(page, 'id="askmeFab"')
        start = self.client.get('/ask-me/start/', HTTP_HOST=h).json()
        self.assertEqual(start['role'], 'Teacher')
        self.assertIn('Enter CA and exam scores', start['suggestions'])
        self.assertFalse(start['insights'])
        with NO_AI:
            r = self.client.post('/ask-me/ask/', json.dumps({'question': 'how do I enter scores', 'page': '/'}),
                                 content_type='application/json', HTTP_HOST=h).json()
            pg = self.client.post('/ask-me/ask/', json.dumps({'page_help': True, 'page': '/results/manual-scores/'}),
                                  content_type='application/json', HTTP_HOST=h).json()
        self.assertEqual(r['guide'], 'enter_scores')
        self.assertEqual(pg['guide'], 'enter_scores')
        set_current_tenant(self.school)
        q = HelpQuestion.objects.get(pk=r['id'])
        self.assertEqual((q.user, q.role, q.outcome), (self.u_tolu, 'Teacher', HelpQuestion.ANSWERED))
        self.client.post(f'/ask-me/feedback/{q.pk}/', json.dumps({'helpful': False}),
                         content_type='application/json', HTTP_HOST=h)
        q.refresh_from_db()
        self.assertIs(q.helpful, False)
        self.assertEqual(self.client.get('/ask-me/questions/', HTTP_HOST=h).status_code, 302)

    def test_admin_insights_and_writing_an_answer(self):
        HelpQuestion.objects.create(tenant=self.school, user=self.u_tolu, role='Teacher', question='where is the PTA',
                                    outcome=HelpQuestion.UNKNOWN)
        HelpQuestion.objects.create(tenant=self.school, user=self.u_tolu, role='Teacher', question='publish results',
                                    outcome=HelpQuestion.NO_ACCESS, guide='publish_results')
        self.client.force_login(self.admin)
        h = self.host(self.school)
        page = self.client.get('/ask-me/questions/', HTTP_HOST=h)
        self.assertContains(page, 'where is the PTA')
        self.assertContains(page, 'Publish results to students and parents')
        self.client.post('/ask-me/questions/', {'action': 'save', 'question': 'Where does the PTA meet?',
                                                'answer': 'In the school hall', 'audience': 'all'}, HTTP_HOST=h)
        set_current_tenant(self.school)
        self.assertTrue(HelpAnswer.objects.filter(question='Where does the PTA meet?').exists())


class NewGuidesTests(AskMeTests):
    """The guides for the newer features answer the way people ask."""

    def test_new_features_are_answered(self):
        cases = [
            (self.u_tolu, 'How can i upload report PDF', 'report_pdfs'),
            (self.u_tolu, 'how do i tick skills and behaviour', 'skills_behaviour'),
            (self.admin, 'how do I see staff attendance for the month', 'staff_attendance_month'),
            (self.admin, 'head teacher remark on results', 'head_remarks'),
            (self.parent, 'download progress report', 'parent_report_pdf'),
            (self.parent, 'view my child result', 'parent_results'),
            (self.admin, 'record a sick bay visit', 'sick_bay'),
            (self.admin, 'send emergency message school closure', 'emergency_broadcast'),
            (self.admin, 'teach ask me an answer', 'ask_me_answers'),
            (self.student, 'practice quiz', 'quiz_centre'),
        ]
        for user, question, guide in cases:
            a = self.ask(user, question)
            self.assertEqual((a['status'], a['guide']), ('answer', guide), question)

    def test_report_pdfs_answer_names_the_buttons(self):
        a = self.ask(self.u_tolu, 'How can i upload report PDF')
        self.assertIn('**Academics › Results › Report PDFs**', a['text'])
        self.assertIn('Send all unsent', a['text'])
