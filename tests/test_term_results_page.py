"""Results › Term Results: no report sheet (and no results loaded) until a student is chosen with the filters."""
from datetime import timedelta

from django.utils import timezone

from academics.models import AcademicSession, Term
from tenants.middleware import set_current_tenant

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student


class TermResultsPageTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.ada = make_student(self.school, 'A/001', full_name='ADA OBI', school_class=make_class(self.school, 'JSS 1'))
        set_current_tenant(self.school)
        today = timezone.localdate()
        self.session = AcademicSession.objects.create(tenant=self.school, name='2026/2027', is_active=True,
                                                      start_date=today - timedelta(days=60))
        self.term = Term.objects.create(tenant=self.school, name='1st Term', session=self.session, is_active=True,
                                        start_date=today - timedelta(days=30), end_date=today + timedelta(days=30))
        self.client.force_login(self.admin)

    def get(self, query=''):
        return self.client.get('/results/term/' + query, HTTP_HOST=self.host(self.school))

    def test_nothing_until_a_student_is_chosen(self):
        page = self.get()
        self.assertContains(page, 'Choose a student to see their report sheet')
        self.assertNotContains(page, 'Official Report Sheet')
        self.assertNotContains(page, 'class="report-paper"')

    def test_the_sheet_shows_for_the_chosen_student(self):
        page = self.get(f'?student={self.ada.pk}&term={self.term.pk}&session={self.session.pk}')
        self.assertContains(page, 'Official Report Sheet')
        self.assertContains(page, 'ADA OBI')
        self.assertNotContains(page, 'Choose a student to see their report sheet')
