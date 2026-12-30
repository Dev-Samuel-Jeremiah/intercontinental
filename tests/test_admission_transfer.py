"""
The application fee by bank transfer: the super administrator sets the school's account in Admission settings;
the parent sees it after applying, transfers the fee and taps "I have paid"; the office confirms it (or says it was
not received) on the application.
"""
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone

from admissions.models import Application
from admissions.services import get_settings
from notifications.models import Notification
from tenants.middleware import set_current_tenant

from .factories import TenantTestCase, make_admin, make_class, make_school, make_teacher

PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 64


@override_settings(RUN_TASKS_EAGERLY=True)
class BankTransferFeeTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        set_current_tenant(self.school)
        self.settings_obj = get_settings(self.school)
        self.settings_obj.applications_open = True
        self.settings_obj.application_fee = Decimal('5000')
        self.settings_obj.bank_name, self.settings_obj.account_name = 'Zenith Bank', 'INTERCONTINENTAL SCHOOLS'
        self.settings_obj.account_number = '1234567890'
        self.settings_obj.save()
        self.app = Application.objects.create(
            tenant=self.school, reference='APP-2026-BBBBB', full_name='AMARA NWOSU', applying_for=make_class(self.school),
            parent_name='NGOZI NWOSU', parent_phone='08031234567', parent_email='ngozi@example.com',
            fee_amount=Decimal('5000'))
        self.h = self.host(self.school)

    def claim(self, **extra):
        data = {'transfer_payer': 'NGOZI NWOSU', 'transfer_amount': '5000', 'transfer_reference': 'TRF123',
                'transfer_date': timezone.localdate().isoformat()}
        data.update(extra)
        return self.client.post(f'/apply/{self.app.reference}/fee/transfer/', data, HTTP_HOST=self.h)

    def test_the_parent_sees_the_account_and_says_they_paid(self):
        page = self.client.get(f'/apply/{self.app.reference}/', HTTP_HOST=self.h)
        self.assertContains(page, 'Zenith Bank')
        self.assertContains(page, '1234567890')
        self.assertContains(page, 'I have paid')
        r = self.claim(transfer_proof=SimpleUploadedFile('receipt.png', PNG, content_type='image/png'))
        self.assertRedirects(r, f'/apply/{self.app.reference}/', fetch_redirect_response=False)
        set_current_tenant(self.school)
        self.app.refresh_from_db()
        self.assertEqual(self.app.transfer_status, Application.TRANSFER_PENDING)
        self.assertFalse(self.app.fee_paid)
        self.assertTrue(self.app.transfer_proof)
        self.assertTrue(Notification.objects.filter(title__startswith='Application fee transfer to confirm').exists())
        page = self.client.get(f'/apply/{self.app.reference}/', HTTP_HOST=self.h)
        self.assertContains(page, 'awaiting confirmation')
        self.assertNotContains(page, 'I have paid</a>')
        status = self.client.get(f'/apply/status/?reference={self.app.reference}', HTTP_HOST=self.h)
        self.assertContains(status, 'transfer awaiting confirmation')

    def test_the_form_checks_what_the_parent_types(self):
        tomorrow = (timezone.localdate() + timezone.timedelta(days=1)).isoformat()
        self.assertContains(self.claim(transfer_date=tomorrow), 'cannot be in the future')
        fake = SimpleUploadedFile('receipt.png', b'not a picture', content_type='image/png')
        self.assertContains(self.claim(transfer_proof=fake), 'real PDF or image')
        set_current_tenant(self.school)
        self.app.refresh_from_db()
        self.assertEqual(self.app.transfer_status, '')

    def test_the_office_confirms_the_transfer(self):
        self.claim()
        self.client.force_login(self.admin)
        page = self.client.get(f'/admissions/{self.app.pk}/', HTTP_HOST=self.h)
        self.assertContains(page, 'Transfer to confirm')
        self.assertContains(page, 'TRF123')
        self.client.post(f'/admissions/{self.app.pk}/', {'action': 'confirm_transfer'}, HTTP_HOST=self.h)
        set_current_tenant(self.school)
        self.app.refresh_from_db()
        self.assertTrue(self.app.fee_paid)
        self.assertIsNotNone(self.app.fee_paid_at)
        self.assertEqual(self.app.fee_reference, 'TRF123')
        self.assertEqual(self.app.transfer_status, Application.TRANSFER_CONFIRMED)
        self.assertEqual(self.app.transfer_checked_by, self.admin)
        self.client.logout()
        self.assertContains(self.client.get(f'/apply/{self.app.reference}/', HTTP_HOST=self.h), 'Application fee paid')

    def test_not_received_lets_the_parent_send_it_again(self):
        self.claim()
        self.client.force_login(self.admin)
        self.client.post(f'/admissions/{self.app.pk}/', {'action': 'transfer_not_received',
                                                         'note': 'No transfer of N5,000 on that day'}, HTTP_HOST=self.h)
        set_current_tenant(self.school)
        self.app.refresh_from_db()
        self.assertEqual(self.app.transfer_status, Application.TRANSFER_NOT_RECEIVED)
        self.assertFalse(self.app.fee_paid)
        self.client.logout()
        page = self.client.get(f'/apply/{self.app.reference}/', HTTP_HOST=self.h)
        self.assertContains(page, 'could not find your transfer')
        self.assertContains(page, 'No transfer of N5,000 on that day')
        self.claim(transfer_reference='TRF999')
        set_current_tenant(self.school)
        self.app.refresh_from_db()
        self.assertEqual(self.app.transfer_status, Application.TRANSFER_PENDING)
        self.assertEqual(self.app.transfer_reference, 'TRF999')

    def test_without_an_account_there_is_no_transfer_option(self):
        set_current_tenant(self.school)
        self.settings_obj.bank_name = self.settings_obj.account_name = self.settings_obj.account_number = ''
        self.settings_obj.save()
        self.assertNotContains(self.client.get(f'/apply/{self.app.reference}/', HTTP_HOST=self.h), 'I have paid')
        self.assertEqual(self.client.get(f'/apply/{self.app.reference}/fee/transfer/', HTTP_HOST=self.h).status_code, 302)

    def _settings(self, user, **bank):
        data = {'applications_open': 'on', 'application_fee': '5000', 'number_format': '{prefix}/{seq:04d}',
                'number_prefix': '', 'next_number': '1', 'instructions': '', 'declaration_text': 'x',
                'rules_text': 'x', 'bank_name': 'Zenith Bank', 'account_name': 'INTERCONTINENTAL SCHOOLS',
                'account_number': '1234567890', 'transfer_note': ''}
        data.update(bank)
        self.client.force_login(user)
        return self.client.post('/admissions/settings/', data, HTTP_HOST=self.h, follow=True)

    def test_only_the_super_administrator_changes_the_account(self):
        r = self._settings(self.admin, account_number='12345')
        self.assertContains(r, '10 digits')
        self._settings(self.admin, bank_name='GTBank', account_number='0987654321')
        set_current_tenant(self.school)
        self.settings_obj.refresh_from_db()
        self.assertEqual(self.settings_obj.account_number, '0987654321')
        self.assertTrue(Notification.objects.filter(title='Admission fee bank account changed').exists())
        teacher = make_teacher(self.school, 'staff.one')
        self._settings(teacher, bank_name='My Bank', account_number='1111111111', account_name='ME')
        set_current_tenant(self.school)
        self.settings_obj.refresh_from_db()
        self.assertEqual(self.settings_obj.account_number, '0987654321')
        self.assertEqual(self.settings_obj.bank_name, 'GTBank')
