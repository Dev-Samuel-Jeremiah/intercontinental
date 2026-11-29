"""
The Fee Desk: the accountant picks a class and sees who is defaulting, part-paid or cleared with the next step;
opens a student to take money into the family wallet and pay fees with it (part payments allowed), remind the parents
or note a call. Moving money needs the "approve payments" switch.
"""
from datetime import timedelta
from decimal import Decimal as D

from django.utils import timezone

from finance import fee_desk as desk
from finance.models import DebtorContact, FeePayment, FeeStructure, Wallet
from notifications.models import Notification
from tenants.middleware import set_current_tenant
from users.models import Staff, Student

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student, make_teacher


class FeeDeskTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.bursar = make_teacher(self.school, username='bursar', full_name='MRS BURSAR')
        self.teacher = make_teacher(self.school, username='tolu', full_name='TOLU ADE')
        set_current_tenant(self.school)
        Staff.objects.filter(user=self.bursar).update(role='ACCOUNT')
        self.jss1 = make_class(self.school, 'JSS 1')
        self.ada = make_student(self.school, 'A/001', full_name='ADA OBI', school_class=self.jss1,
                                parent_email='obi@example.com')
        self.ben = make_student(self.school, 'A/002', full_name='BEN EZE', school_class=self.jss1,
                                parent_email='eze@example.com')
        self.cyn = make_student(self.school, 'A/003', full_name='CYNTHIA OKON', school_class=self.jss1,
                                parent_email='okon@example.com')
        set_current_tenant(self.school)
        Student.objects.filter(pk=self.ada.pk).update(parent_phone='08030000000')
        self.tuition = FeeStructure.objects.create(tenant=self.school, name='Tuition', amount=D('100000'),
                                                   school_class=self.jss1,
                                                   due_date=timezone.localdate() - timedelta(days=5))
        self.levy = FeeStructure.objects.create(tenant=self.school, name='PTA levy', amount=D('5000'))
        # Ben has paid part, Cynthia has paid everything, Ada nothing but her family wallet has money
        FeePayment.objects.create(tenant=self.school, student=self.ben, fee_structure=self.tuition,
                                  amount_paid=D('40000'), balance_due=D('60000'), status='PARTIAL')
        for fee in (self.tuition, self.levy):
            FeePayment.objects.create(tenant=self.school, student=self.cyn, fee_structure=fee,
                                      amount_paid=fee.amount, status='PAID')
        Wallet.get_or_create_for_student(self.ada).credit(D('30000'), 'Transfer')
        self.h = self.host(self.school)

    def rows(self):
        set_current_tenant(self.school)
        return {r.student.full_name: r for r in desk.standings(
            Student.objects.filter(class_assigned=self.jss1), None, None)}

    def test_who_owes_what_and_the_next_step(self):
        r = self.rows()
        self.assertEqual((r['ADA OBI'].state, r['ADA OBI'].balance), ('none', D('105000')))
        self.assertEqual((r['BEN EZE'].state, r['BEN EZE'].balance), ('part', D('65000')))
        self.assertEqual(r['CYNTHIA OKON'].state, 'cleared')
        self.assertIn('Pay ₦30,000 from the wallet, then collect ₦75,000', r['ADA OBI'].next_step[0])
        self.assertEqual(r['BEN EZE'].next_step[2], 'remind')                 # the tuition is past its due date
        t = desk.summary(r.values())
        self.assertEqual((t['expected'], t['paid'], t['balance']), (D('315000'), D('145000'), D('170000')))
        self.assertEqual((t['to_apply'], t['to_chase'], t['cleared']), (1, 1, 1))

    def test_the_class_tiles_and_the_list(self):
        self.client.force_login(self.bursar)
        page = self.client.get('/finance/admin/fee-desk/', HTTP_HOST=self.h)
        self.assertContains(page, 'Choose a class')
        self.assertContains(page, '₦170,000')
        page = self.client.get(f'/finance/admin/fee-desk/?class={self.jss1.pk}', HTTP_HOST=self.h)
        self.assertContains(page, 'ADA OBI')
        self.assertContains(page, 'Nothing paid (1)')
        self.assertContains(page, 'Wallet can pay (1)')
        pop = self.client.get(f'/finance/admin/fee-desk/student/{self.ada.pk}/', HTTP_HOST=self.h)
        self.assertContains(pop, 'Receive money')
        self.assertContains(pop, 'Pay fees from wallet')
        xlsx = self.client.get(f'/finance/admin/fee-desk/?class={self.jss1.pk}&format=xlsx', HTTP_HOST=self.h)
        self.assertIn('spreadsheetml', xlsx['Content-Type'])

    def test_pay_from_the_wallet_oldest_fee_first_with_part_payment(self):
        self.client.force_login(self.bursar)
        r = self.client.post('/finance/admin/fee-desk/act/', {'action': 'pay', 'student': self.ada.pk,
                                                              'class': self.jss1.pk}, HTTP_HOST=self.h)
        self.assertIn(f'open={self.ada.pk}', r['Location'])
        set_current_tenant(self.school)
        fp = FeePayment.objects.get(student=self.ada, fee_structure=self.tuition)
        self.assertEqual((fp.amount_paid, fp.status), (D('30000'), 'PARTIAL'))
        self.assertEqual(Wallet.get_or_create_for_student(self.ada).balance, D('0'))

    def test_receive_cash_and_clear_the_fees(self):
        self.client.force_login(self.bursar)
        self.client.post('/finance/admin/fee-desk/act/', {'action': 'fund', 'student': self.ben.pk, 'amount': '70,000',
                                                          'method': 'CASH', 'reference': 'R-11', 'apply': '1'},
                         HTTP_HOST=self.h)
        set_current_tenant(self.school)
        r = self.rows()['BEN EZE']
        self.assertEqual((r.state, r.balance, r.wallet_balance), ('cleared', D('0'), D('5000')))   # ₦5,000 left over
        from finance.models import Payment                  # counted as collected, like any approved payment
        p = Payment.objects.get(status=Payment.APPROVED, amount=D('70000'))
        self.assertEqual((p.method, p.approved_by), ('CASH', self.bursar))

    def test_remind_and_follow_up(self):
        self.client.force_login(self.bursar)
        self.client.post('/finance/admin/fee-desk/act/', {'action': 'remind', 'student': self.ben.pk}, HTTP_HOST=self.h)
        set_current_tenant(self.school)
        self.assertTrue(Notification.objects.filter(title__startswith='School fees: ₦65,000 outstanding').exists())
        self.assertTrue(DebtorContact.objects.filter(student=self.ben, note__startswith='Reminder sent').exists())
        self.client.post('/finance/admin/fee-desk/act/', {'action': 'follow', 'student': self.ben.pk, 'method': 'CALL',
                                                          'outcome': 'PROMISED', 'promise_date': '2020-01-01'},
                         HTTP_HOST=self.h)
        set_current_tenant(self.school)
        self.assertIn('Promised to pay by 1 Jan', self.rows()['BEN EZE'].next_step[0])

    def test_bulk_pay_from_wallets(self):
        self.client.force_login(self.bursar)
        self.client.post('/finance/admin/fee-desk/bulk/', {'action': 'pay', 'class': self.jss1.pk,
                                                           'students': [self.ada.pk, self.ben.pk]}, HTTP_HOST=self.h)
        set_current_tenant(self.school)
        self.assertEqual(self.rows()['ADA OBI'].paid, D('30000'))

    def test_only_payment_approvers_move_money(self):
        staff = Staff.objects.get(user=self.teacher)
        staff.can_access_finance = True
        staff.save()
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get('/finance/admin/fee-desk/', HTTP_HOST=self.h).status_code, 200)
        self.client.post('/finance/admin/fee-desk/act/', {'action': 'pay', 'student': self.ada.pk}, HTTP_HOST=self.h)
        set_current_tenant(self.school)
        self.assertFalse(FeePayment.objects.filter(student=self.ada).exists())
        self.client.force_login(make_teacher(self.school, username='plain', full_name='PLAIN TEACHER'))
        self.assertEqual(self.client.get('/finance/admin/fee-desk/', HTTP_HOST=self.h).status_code, 403)


class FeeStructureTermTests(FeeDeskTests):
    """Fee Structures: the term chosen on the form is saved with the fee (and its session)."""

    def test_the_chosen_term_is_saved(self):
        from academics.models import AcademicSession, Term
        set_current_tenant(self.school)
        session = AcademicSession.objects.create(tenant=self.school, name='2026/2027', is_active=True)
        term = Term.objects.create(tenant=self.school, session=session, name='1st Term', is_active=True,
                                   start_date=timezone.localdate() - timedelta(days=30))
        self.client.force_login(self.admin)
        page = self.client.get('/finance/admin/fees/', HTTP_HOST=self.h)
        self.assertContains(page, f'<option value="{term.pk}" selected>')
        self.client.post('/finance/admin/fees/', {'action': 'add', 'name': 'Sports levy', 'amount': '3000',
                                                  'category': 'FEE', 'term_id': term.pk}, HTTP_HOST=self.h)
        set_current_tenant(self.school)
        fee = FeeStructure.objects.get(name='Sports levy')
        self.assertEqual((fee.term, fee.session), (term, session))
