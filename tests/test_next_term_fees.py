"""
Next term's fees: a school publishes them before the term begins. Families see them (with what they cover and the
fee analysis PDF) and may pay early, but they are never counted as owed — on the wallet, the bill, the Fee Desk or a
fee reminder — until the term begins. A fee can be for new intakes only or returning learners only.
"""
from datetime import timedelta
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from academics.models import AcademicSession, Term
from finance import scope
from finance.models import FeePayment, FeeStructure
from results import sections
from tenants.middleware import set_current_tenant
from users.models import User

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student


class NextTermFeesTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.kg = make_class(self.school, 'UPPER KG A')
        self.ada = make_student(self.school, 'KG/1', full_name='ADA OBI', school_class=self.kg,
                                parent_email='obi@example.com')
        set_current_tenant(self.school)
        today = timezone.localdate()
        self.session = AcademicSession.objects.create(tenant=self.school, name='2026/2027', is_active=True)
        self.first = Term.objects.create(tenant=self.school, name='1st Term', session=self.session, is_active=True,
                                         start_date=today - timedelta(days=60), end_date=today + timedelta(days=10))
        self.second = Term.objects.create(tenant=self.school, name='2nd Term', session=self.session,
                                          start_date=today + timedelta(days=30), end_date=today + timedelta(days=120))
        sections.forget()
        self.now_fee = FeeStructure.objects.create(tenant=self.school, name='1st term tuition', amount=Decimal('400000'),
                                                   term=self.first, session=self.session, school_class=self.kg)
        self.h = self.host(self.school)

    def add_next_term_fees(self):
        self.client.force_login(self.admin)
        pdf = SimpleUploadedFile('fees.pdf', b'%PDF-1.4\n%fee analysis\n', content_type='application/pdf')
        r = self.client.post('/finance/admin/fees/', {
            'action': 'add', 'name': 'Upper KG fees (returning)', 'amount': '630000', 'category': 'FEE',
            'term_id': self.second.pk, 'school_class': self.kg.pk, 'applies_to': 'RETURNING',
            'inclusions': 'Tuition\nBooks (text & stationery)\nUniforms — 2 sets\nBreakfast / lunch inclusive',
            'attachment': pdf}, HTTP_HOST=self.h, follow=True)
        self.assertContains(r, 'Families see it under Next term')
        self.client.post('/finance/admin/fees/', {
            'action': 'add', 'name': 'Upper KG fees (new intakes)', 'amount': '855000', 'category': 'FEE',
            'term_id': self.second.pk, 'school_class': self.kg.pk, 'applies_to': 'NEW'}, HTTP_HOST=self.h)
        sections.forget()
        set_current_tenant(self.school)
        return (FeeStructure.objects.get(name='Upper KG fees (returning)'),
                FeeStructure.objects.get(name='Upper KG fees (new intakes)'))

    def parent(self):
        user = User.objects.create_user(username=f'parent_{self.ada.id}', password='x', tenant=self.school,
                                        is_parent=True)
        self.client.force_login(user)
        return user

    def test_next_terms_fees_are_shown_but_not_owed(self):
        returning, new = self.add_next_term_fees()
        self.assertEqual(returning.inclusion_list[2], 'Uniforms — 2 sets')
        self.assertTrue(returning.attachment)
        owed = set(FeeStructure.objects.filter(scope.student_q(self.ada)).values_list('pk', flat=True))
        self.assertEqual(owed, {self.now_fee.pk})                           # only this term's
        nt, fees = scope.upcoming(self.ada)
        self.assertEqual(nt, self.second)
        self.assertEqual(fees, [returning])                                 # Ada is returning next term
        self.parent()
        page = self.client.get('/finance/wallet/', HTTP_HOST=self.h)
        self.assertRegex(page.content.decode(), r"Next term(&#x27;|')s fees")
        self.assertContains(page, '₦630,000.00')
        self.assertNotContains(page, '855000')
        self.assertContains(page, 'Breakfast / lunch inclusive')
        self.assertContains(page, 'Fee analysis')
        self.assertEqual([f.pk for f in page.context['unpaid_fees']], [self.now_fee.pk])
        dash = self.client.get('/parent/dashboard/', HTTP_HOST=self.h)
        if dash.status_code == 200:
            self.assertRegex(dash.content.decode(), r"Next term(&#x27;|')s fees · ₦630")

    def test_once_the_term_begins_the_fee_is_owed(self):
        returning, new = self.add_next_term_fees()
        set_current_tenant(self.school)
        Term.objects.filter(pk=self.first.pk).update(is_active=False)
        Term.objects.filter(pk=self.second.pk).update(is_active=True)
        sections.forget()
        second = Term.objects.get(pk=self.second.pk)
        owed = set(FeeStructure.objects.filter(scope.student_q(self.ada, second)).values_list('pk', flat=True))
        self.assertIn(returning.pk, owed)
        self.assertNotIn(new.pk, owed)                                       # Ada is not a new intake
        from finance.services.payment_service import ensure_child_billing
        _, cb = ensure_child_billing(self.ada, second, self.session)
        self.assertEqual(cb.total_fee, Decimal('630000'))

    def test_a_new_intake_pays_the_new_intake_fee(self):
        returning, new = self.add_next_term_fees()
        set_current_tenant(self.school)
        newcomer = make_student(self.school, 'KG/2', full_name='BOLA ADE', school_class=self.kg)
        set_current_tenant(self.school)
        newcomer.created_at = timezone.now() + timedelta(days=20)          # admitted in the holiday
        newcomer.save(update_fields=['created_at'])
        sections.forget()
        self.assertEqual(scope.joining_term_id(newcomer), self.second.pk)
        second = Term.objects.get(pk=self.second.pk)
        owed = set(FeeStructure.objects.filter(scope.student_q(newcomer, second)).values_list('pk', flat=True))
        self.assertIn(new.pk, owed)
        self.assertNotIn(returning.pk, owed)
        self.assertTrue(scope.for_student(new, newcomer, second))
        self.assertFalse(scope.for_student(returning, newcomer, second))

    def test_a_family_can_pay_early_and_only_their_own_fees(self):
        returning, new = self.add_next_term_fees()
        self.parent()
        from finance.services.wallets import family_wallets
        set_current_tenant(self.school)
        wallet = family_wallets([self.ada])[self.ada.pk]
        wallet.credit(amount=Decimal('2000000'), description='Top up', ref='T1')
        r = self.client.post('/finance/wallet/pay-fee/', {'fee_id': new.pk, 'child_id': self.ada.pk}, HTTP_HOST=self.h)
        set_current_tenant(self.school)
        self.assertFalse(FeePayment.objects.filter(fee_structure=new).exists())        # not Ada's fee
        self.client.post('/finance/wallet/pay-fee/', {'fee_id': returning.pk, 'child_id': self.ada.pk}, HTTP_HOST=self.h)
        set_current_tenant(self.school)
        self.assertEqual(FeePayment.objects.get(fee_structure=returning).status, 'PAID')
        page = self.client.get('/finance/wallet/', HTTP_HOST=self.h)
        self.assertContains(page, 'Paid early')
        self.assertEqual(r.status_code, 302)

    def test_no_next_term_no_panel(self):
        set_current_tenant(self.school)
        Term.objects.filter(pk=self.second.pk).delete()
        sections.forget()
        self.assertEqual(scope.upcoming(self.ada), (None, []))
        self.parent()
        self.assertNotContains(self.client.get('/finance/wallet/', HTTP_HOST=self.h), 'id="next-term"')


class LevelAndIslamiyyaFeesTests(TenantTestCase):
    """Upper KG fees for every arm of the level; Darun Noor price for pupils also in Darunnoor Islamiyya."""

    def setUp(self):
        super().setUp()
        from saas_admin.models import Campus
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.kg_a = make_class(self.school, 'UPPER KG ANGELICA')
        self.kg_b = make_class(self.school, 'UPPER KG OASIS ACADEMY')
        self.tamhidi = make_class(self.school, 'TAMHIDI F')
        set_current_tenant(self.school)
        for c in (self.kg_a, self.kg_b):
            c.level = 'UPPER KG'
            c.save()
        isl = Campus.objects.create(tenant=self.school, name='Darunnoor Islamiyya')       # kind not set yet
        isl.classes.add(self.tamhidi)
        self.ada = make_student(self.school, 'KG/1', full_name='ADA OBI', school_class=self.kg_a)
        self.abbas = make_student(self.school, 'KG/2', full_name='ABBAS USMAN', school_class=self.kg_b)
        self.abbas_isl = make_student(self.school, 'IS/2', full_name='ABBAS USMAN', school_class=self.tamhidi)
        set_current_tenant(self.school)
        from users import enrolments
        enrolments.link(self.abbas, self.abbas_isl)
        today = timezone.localdate()
        self.session = AcademicSession.objects.create(tenant=self.school, name='2026/2027', is_active=True)
        Term.objects.create(tenant=self.school, name='1st Term', session=self.session, is_active=True,
                            start_date=today - timedelta(days=60), end_date=today + timedelta(days=10))
        self.second = Term.objects.create(tenant=self.school, name='2nd Term', session=self.session,
                                          start_date=today + timedelta(days=30))
        sections.forget()
        self.h = self.host(self.school)
        self.client.force_login(self.admin)
        for name, amount, isl_choice in (('Upper KG (Darun Noor) returning', '630000', 'WITH'),
                                         ('Upper KG (Conventional) returning', '490000', 'WITHOUT')):
            self.client.post('/finance/admin/fees/', {'action': 'add', 'name': name, 'amount': amount, 'category': 'FEE',
                                                      'term_id': self.second.pk, 'level': 'UPPER KG',
                                                      'applies_to': 'RETURNING', 'islamiyya': isl_choice},
                             HTTP_HOST=self.h)
        sections.forget()
        set_current_tenant(self.school)

    def test_each_pupil_sees_their_own_price_for_their_level(self):
        _, ada_fees = scope.upcoming(self.ada)
        _, abbas_fees = scope.upcoming(self.abbas)
        self.assertEqual([f.amount for f in ada_fees], [Decimal('490000')])            # conventional only
        self.assertEqual([f.amount for f in abbas_fees], [Decimal('630000')])          # also in Islamiyya
        self.assertEqual(FeeStructure.objects.get(amount=Decimal('630000')).level, 'UPPER KG')
        self.assertTrue(scope.in_islamiyya(self.abbas))
        self.assertFalse(scope.in_islamiyya(self.ada))
        # the Islamiyya record itself is not an Upper KG class: no Upper KG fee
        self.assertEqual(scope.upcoming(self.abbas_isl)[1], [])
        page = self.client.get('/finance/admin/fees/', HTTP_HOST=self.h)
        self.assertContains(page, 'UPPER KG (level)')
        self.assertContains(page, 'Also in Darunnoor Islamiyya')
