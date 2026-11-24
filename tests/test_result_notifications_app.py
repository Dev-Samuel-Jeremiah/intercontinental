"""
Communications › Result Notifications can also tell families and students in the app: the notification bell
(and a push to phones with the school's app), alone or together with email and SMS.
"""
from datetime import timedelta

from django.core import mail
from django.test import override_settings
from django.utils import timezone

from academics.models import AcademicSession, Term
from notifications.models import Notification
from tenants.middleware import set_current_tenant

from .factories import TenantTestCase, make_admin, make_school, make_student


@override_settings(RUN_TASKS_EAGERLY=True, EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class ResultNotificationAppTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.ada = make_student(self.school, 'STU001', full_name='ADA OBI', parent_email='p1@example.com')
        self.ben = make_student(self.school, 'STU002', full_name='BEN EZE', parent_email='p2@example.com')
        set_current_tenant(self.school)
        today = timezone.localdate()
        session = AcademicSession.objects.create(tenant=self.school, name='2026/2027', is_active=True,
                                                 start_date=today - timedelta(days=60))
        Term.objects.create(tenant=self.school, name='1st Term', session=session, is_active=True,
                            start_date=today - timedelta(days=30), end_date=today + timedelta(days=30))
        self.client.force_login(self.admin)

    def send(self, channel):
        return self.client.post('/communications/result-notifications/', {'channel': channel},
                                HTTP_HOST=self.host(self.school), follow=True)

    def test_the_channel_list_offers_the_app(self):
        page = self.client.get('/communications/result-notifications/', HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'App notification only')
        self.assertContains(page, 'App notification + Email + SMS')

    def test_app_only_rings_the_bell_for_parents_and_students(self):
        page = self.send('APP')
        self.assertContains(page, '2 families and their children notified in the app')
        set_current_tenant(self.school)
        self.assertEqual(Notification.objects.filter(audience=Notification.FAMILY, kind='result').count(), 2)
        self.assertTrue(Notification.objects.filter(audience=Notification.USER, recipient=self.ada.user,
                                                    title='Your 1st Term result is ready').exists())
        self.assertEqual(len(mail.outbox), 0)                   # no email for "app only"
        # Sending again the same day does not ring twice
        self.send('APP')
        self.assertEqual(Notification.objects.filter(audience=Notification.FAMILY, kind='result').count(), 2)

    def test_all_channels(self):
        self.send('ALL')
        set_current_tenant(self.school)
        self.assertEqual(Notification.objects.filter(audience=Notification.FAMILY, kind='result').count(), 2)
        self.assertEqual(len(mail.outbox), 2)
