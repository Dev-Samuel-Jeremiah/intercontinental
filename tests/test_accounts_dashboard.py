"""
The accountant's dashboard: account officers land on it; it shows money collected, payments waiting for approval,
the cash position and quick actions; the finance menu is theirs; a student's account can be found by name.
"""
from decimal import Decimal

from django.test import Client
from django.utils import timezone

from finance.models import Expense, ExpenseCategory, Payment, Wallet
from tenants.middleware import set_current_tenant
from users.models import Staff

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student, make_teacher


class AccountsDashboardTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.bursar = make_teacher(self.school, username='bursar', full_name='MRS BURSAR')
        self.teacher = make_teacher(self.school, username='tolu', full_name='TOLU ADE')
        set_current_tenant(self.school)
        Staff.objects.filter(user=self.bursar).update(role='ACCOUNT')
        self.ada = make_student(self.school, 'A/001', full_name='ADA OBI', school_class=make_class(self.school, 'JSS 1'))
        set_current_tenant(self.school)
        wallet = Wallet.get_or_create_for_student(self.ada)
        Payment.objects.create(tenant=self.school, wallet=wallet, amount=Decimal('25000'), reference='PAY-1',
                               method='CASH', status=Payment.APPROVED, created_at=timezone.now())
        Payment.objects.create(tenant=self.school, wallet=wallet, amount=Decimal('10000'), reference='PAY-2',
                               method='BANK_TRANSFER', status=Payment.PENDING, created_at=timezone.now())
        cat = ExpenseCategory.objects.create(tenant=self.school, name='Diesel')
        Expense.objects.create(tenant=self.school, category=cat, description='Generator diesel', amount=Decimal('5000'),
                               status=Expense.PAID, spent_on=timezone.localdate())

    def as_user(self, user, path, **kw):
        c = Client()
        c.force_login(user)
        return c.get(path, HTTP_HOST=self.host(self.school), **kw)

    def test_account_officers_land_on_it(self):
        self.assertRedirects(self.as_user(self.bursar, '/dashboard/'), '/dashboard/accounts/', fetch_redirect_response=False)
        page = self.as_user(self.bursar, '/dashboard/accounts/')
        self.assertContains(page, 'Accounts office')
        self.assertContains(page, '₦25,000 collected today')
        self.assertContains(page, 'Payments waiting for approval')
        self.assertContains(page, 'ADA OBI')                                  # the pending transfer
        self.assertContains(page, '₦5,000')                                   # money out this term
        self.assertContains(page, 'Record a payment')
        # Administrators can open it too; teachers cannot
        self.assertEqual(self.as_user(self.admin, '/dashboard/accounts/').status_code, 200)
        self.assertRedirects(self.as_user(self.teacher, '/dashboard/accounts/'), '/dashboard/', fetch_redirect_response=False)

    def test_the_finance_menu_is_theirs(self):
        page = self.as_user(self.bursar, '/dashboard/accounts/')
        for label in ('Fees &amp; Billing', 'Accounts Dashboard', 'Debtors &amp; Follow-up', 'Expenses', 'Bank Reconciliation'):
            self.assertContains(page, label)
        self.assertNotContains(self.as_user(self.teacher, '/dashboard/teacher/'), 'Accounts Dashboard')

    def test_find_a_students_account(self):
        r = self.as_user(self.bursar, '/finance/admin/wallet/?q=ada')
        self.assertRedirects(r, f'/finance/admin/wallet/{self.ada.pk}/', fetch_redirect_response=False)
        self.assertEqual(self.as_user(self.bursar, '/finance/admin/wallet/?q=nobody', follow=True).status_code, 200)
