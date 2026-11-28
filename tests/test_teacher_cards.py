"""Teacher dashboard: this week's lesson plans (with Write / Continue / View) and the day-to-day tools."""
from datetime import timedelta

from django.utils import timezone

from academics.models import AcademicSession, Term
from curriculum.models import LessonNote
from tenants.middleware import set_current_tenant
from users.models import Staff, StaffSubjectClass, Subject

from .factories import TenantTestCase, make_class, make_school, make_teacher


class TeacherCardsTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.u = make_teacher(self.school, username='tolu', full_name='TOLU ADE')
        set_current_tenant(self.school)
        self.tolu = Staff.objects.get(user=self.u)
        self.jss1, self.jss2 = make_class(self.school, 'JSS 1A'), make_class(self.school, 'JSS 2A')
        set_current_tenant(self.school)
        self.maths = Subject.objects.create(tenant=self.school, name='Mathematics')
        for c in (self.jss1, self.jss2):
            StaffSubjectClass.objects.create(tenant=self.school, staff=self.tolu, subject=self.maths, school_class=c)
        today = timezone.localdate()
        s = AcademicSession.objects.create(tenant=self.school, name='2026/2027', is_active=True,
                                           start_date=today - timedelta(days=60))
        self.term = Term.objects.create(tenant=self.school, session=s, name='1st Term', is_active=True,
                                        start_date=today - timedelta(days=today.weekday()) - timedelta(weeks=2),
                                        end_date=today + timedelta(days=60))
        self.jss1.form_teachers.add(self.tolu)
        self.client.force_login(self.u)

    def test_the_cards(self):
        LessonNote.objects.create(tenant=self.school, kind='PLAN', teacher=self.tolu, subject=self.maths,
                                  school_class=self.jss1, term=self.term, week=3, title='Fractions', content='x',
                                  status=LessonNote.SUBMITTED)
        page = self.client.get('/dashboard/teacher/', HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'Lesson plans — week 3')
        self.assertContains(page, '1 of 2 sent')
        self.assertContains(page, 'Waiting for your HOD')
        self.assertContains(page, f'kind=PLAN&amp;subject={self.maths.pk}&amp;class={self.jss2.pk}&amp;week=3')
        self.assertContains(page, 'Day-to-day tools')
        self.assertContains(page, "Today&#x27;s register")              # a form teacher
        self.assertContains(page, 'Message parents')

    def test_write_opens_the_editor_filled_in(self):
        page = self.client.get(f'/curriculum/notes/new/?kind=PLAN&subject={self.maths.pk}&class={self.jss2.pk}&week=3',
                               HTTP_HOST=self.host(self.school))
        self.assertContains(page, f'value="{self.maths.pk}:{self.jss2.pk}" selected')
        self.assertContains(page, 'name="week" id="week" value="3"')
        self.assertContains(page, 'value="35"')
