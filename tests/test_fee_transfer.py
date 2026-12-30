"""
School fees by bank transfer: the school's account (kept in Admission settings) shows on the parent dashboard and
the wallet; the parent transfers and taps "I have paid"; the finance office confirms the money arrived, which pays
the child's unpaid fees from the family wallet (so they show Paid), or says it was not received and why.
"""
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone

from admissions.services import get_settings
from finance.models import FeePayment, FeeStructure, TopUpRequest, Wallet
from notifications.models import Notification
from tenants.middleware import set_current_tenant
from users.models import User

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student, make_teacher

PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 64


@override_settings(RUN_TASKS_EAGERLY=True)
class FeeTransferTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        set_current_tenant(self.school)
        acct = get_settings(self.school)
        acct.bank_name, acct.account_name, acct.account_number = 'Zenith Bank', 'INTERCONTINENTAL SCHOOLS', '1234567890'
        acct.save()
        cls = make_class(self.school, 'JSS 1')
        self.ada = make_student(self.school, 'STU001', full_name='ADA BELLO', school_class=cls,
                                parent_email='bello@example.com')
        self.tobi = make_student(self.school, 'STU002', full_name='TOBI BELLO', school_class=cls,
                                 parent_email='bello@example.com')
        set_current_tenant(self.school)
        self.tuition = FeeStructure.objects.create(tenant=self.school, name='Tuition', amount=Decimal('5000'),
                                                   school_class=cls)
        self.books = FeeStructure.objects.create(tenant=self.school, name='Books', amount=Decimal('1500'),
                                                 school_class=cls)
        self.parent = User.objects.create_user(username=f'parent_{self.ada.id}', password='x', tenant=self.school,
                                               is_parent=True)
        self.h = self.host(self.school)

    def claim(self, child=None, **extra):
        self.client.force_login(self.parent)
        data = {'child': (child or self.ada).id, 'amount': '7000', 'paid_on': timezone.localdate().isoformat(),
                'payer_name': 'NGOZI BELLO', 'reference': 'TRF123'}
        data.update(extra)
        return self.client.post('/finance/wallet/fees-paid/', data, HTTP_HOST=self.h)

    def review(self, topup, action, user=None, note=''):
        self.client.force_login(user or self.admin)
        return self.client.post(f'/finance/admin/topup/{topup.id}/review/', {'action': action, 'note': note},
                                HTTP_HOST=self.h)

    def test_the_account_shows_on_the_parent_dashboard_and_wallet(self):
        self.client.force_login(self.parent)
        for url in ('/parent/dashboard/', '/finance/wallet/', '/finance/wallet/fees-paid/'):
            page = self.client.get(url, HTTP_HOST=self.h, follow=True)
            self.assertContains(page, 'Zenith Bank', msg_prefix=url)
            self.assertContains(page, '1234567890', msg_prefix=url)
            if url != '/finance/wallet/fees-paid/':
                self.assertContains(page, '/finance/wallet/fees-paid/', msg_prefix=url)

    def test_no_account_no_card(self):
        set_current_tenant(self.school)
        acct = get_settings(self.school)
        acct.account_number = ''
        acct.save()
        self.client.force_login(self.parent)
        self.assertNotContains(self.client.get('/parent/dashboard/', HTTP_HOST=self.h, follow=True),
                               'Pay school fees by bank transfer')
        self.assertContains(self.client.get('/finance/wallet/fees-paid/', HTTP_HOST=self.h),
                            'has not put its bank account here yet')

    def test_the_parent_reports_a_transfer_and_the_office_is_told(self):
        r = self.claim(proof=SimpleUploadedFile('receipt.png', PNG, content_type='image/png'))
        self.assertEqual(r.status_code, 302)
        set_current_tenant(self.school)
        t = TopUpRequest.objects.get()
        self.assertTrue(t.for_fees)
        self.assertEqual((t.student, t.amount, t.status, t.payer_name, t.reference),
                         (self.ada, Decimal('7000'), 'PENDING', 'NGOZI BELLO', 'TRF123'))
        self.assertTrue(t.payment_proof)
        self.assertEqual(Wallet.objects.get(student=self.ada).balance, 0)       # nothing moves until confirmed
        self.assertTrue(Notification.objects.filter(title__startswith='School fees transfer to confirm').exists())
        self.client.force_login(self.admin)
        page = self.client.get('/finance/admin/', HTTP_HOST=self.h)
        self.assertContains(page, 'School fees · bank transfer')
        self.assertContains(page, 'NGOZI BELLO')
        self.assertContains(page, 'Money received: pay the fees')

    def test_confirming_pays_the_fees_and_keeps_the_rest_in_the_wallet(self):
        self.claim()
        set_current_tenant(self.school)
        t = TopUpRequest.objects.get()
        self.review(t, 'approve')
        set_current_tenant(self.school)
        t.refresh_from_db()
        self.assertEqual(t.status, 'APPROVED')
        paid = FeePayment.objects.filter(student=self.ada, status='PAID')
        self.assertEqual({p.fee_structure for p in paid}, {self.tuition, self.books})
        self.assertEqual(Wallet.objects.get(student=self.ada).balance, Decimal('500'))
        self.assertIn('kept in the family wallet', t.note)
        self.assertFalse(FeePayment.objects.filter(student=self.tobi).exists())   # only the child it was for
        self.assertTrue(Notification.objects.filter(title__startswith='School fees received for ADA').exists())
        self.client.force_login(self.parent)
        page = self.client.get('/finance/wallet/fees-paid/', HTTP_HOST=self.h)
        self.assertContains(page, 'Received')
        self.assertContains(page, 'Paid: Tuition')

    def test_a_short_transfer_pays_what_it_covers(self):
        self.claim(amount='5200')
        set_current_tenant(self.school)
        self.review(TopUpRequest.objects.get(), 'approve')
        set_current_tenant(self.school)
        self.assertEqual(list(FeePayment.objects.filter(student=self.ada, status='PAID')
                              .values_list('fee_structure__name', flat=True)), ['Tuition'])
        self.assertEqual(Wallet.objects.get(student=self.ada).balance, Decimal('200'))

    def test_not_received_needs_a_reason_and_changes_nothing(self):
        self.claim()
        set_current_tenant(self.school)
        t = TopUpRequest.objects.get()
        self.review(t, 'reject')
        set_current_tenant(self.school)
        t.refresh_from_db()
        self.assertEqual(t.status, 'PENDING')
        self.review(t, 'reject', note='No transfer from NGOZI BELLO on that date.')
        set_current_tenant(self.school)
        t.refresh_from_db()
        self.assertEqual(t.status, 'REJECTED')
        self.assertFalse(FeePayment.objects.filter(student=self.ada).exists())
        self.assertEqual(Wallet.objects.get(student=self.ada).balance, 0)
        self.client.force_login(self.parent)
        self.assertContains(self.client.get('/finance/wallet/fees-paid/', HTTP_HOST=self.h),
                            'No transfer from NGOZI BELLO on that date.')

    def test_confirmed_once_only_and_only_by_finance_staff(self):
        self.claim()
        set_current_tenant(self.school)
        t = TopUpRequest.objects.get()
        self.assertEqual(self.review(t, 'approve', user=make_teacher(self.school)).status_code, 403)
        self.review(t, 'approve')
        self.review(t, 'approve')
        set_current_tenant(self.school)
        self.assertEqual(Wallet.objects.get(student=self.ada).balance, Decimal('500'))

    def test_not_for_another_familys_child_or_a_future_date(self):
        other = make_student(self.school, 'STU050', parent_email='other@example.com')
        r = self.claim(child=other)
        self.assertEqual(r.status_code, 200)
        r = self.claim(paid_on=(timezone.localdate() + timezone.timedelta(days=2)).isoformat())
        self.assertContains(r, 'cannot be in the future')
        set_current_tenant(self.school)
        self.assertFalse(TopUpRequest.objects.exists())
