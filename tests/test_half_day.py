"""
Half day: a child who came to school and then went home (e.g. fell sick) is neither present nor absent. The
register records when they left and why, it counts as half a day, no "absent" alert is sent, and the family is
told the child went home.
"""
from datetime import time, timedelta
from unittest import mock

from django.test import override_settings
from django.utils import timezone

from academics.models import AcademicSession, Term
from notifications.models import Notification
from tenants.middleware import set_current_tenant
from users import attendance as att
from users.models import Attendance, AttendanceSettings

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student


@override_settings(RUN_TASKS_EAGERLY=True)
class HalfDayTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.jss1 = make_class(self.school, 'JSS 1A')
        set_current_tenant(self.school)
        self.today = timezone.localdate()
        session = AcademicSession.objects.create(tenant=self.school, name='2026/2027',
                                                 start_date=self.today - timedelta(days=60), is_active=True)
        self.term = Term.objects.create(tenant=self.school, name='1st Term', session=session,
                                        start_date=self.today - timedelta(days=30),
                                        end_date=self.today + timedelta(days=60), is_active=True)
        self.ada = make_student(self.school, 'STU001', full_name='ADA BELLO', school_class=self.jss1)
        self.ben = make_student(self.school, 'STU002', full_name='BEN EZE', school_class=self.jss1)
        set_current_tenant(self.school)
        AttendanceSettings.objects.create(tenant=self.school, absence_alerts=True)
        self.client.force_login(self.admin)

    def post(self, path, data):
        return self.client.post(path, data, HTTP_HOST=self.host(self.school))

    def test_marking_a_half_day(self):
        with mock.patch('communications.services.send_sms') as sms:
            self.post(f'/mark/{self.jss1.id}/', {
                'date': self.today.isoformat(), f'status_{self.ada.id}': 'H', f'left_{self.ada.id}': '10:30',
                f'why_{self.ada.id}': 'SICK', f'note_{self.ada.id}': 'Fever, picked up by mother',
                f'status_{self.ben.id}': 'A'})
        set_current_tenant(self.school)
        mark = Attendance.objects.get(student=self.ada)
        self.assertEqual((mark.status, mark.left_at, mark.absence_reason, mark.reason_note),
                         ('H', time(10, 30), 'SICK', 'Fever, picked up by mother'))
        # Only Ben's family gets the "absent" alert; Ada's family is told she went home
        self.assertIsNone(mark.alerted_at)
        self.assertIsNotNone(Attendance.objects.get(student=self.ben).alerted_at)
        self.assertFalse(Notification.objects.filter(student=self.ada, title__contains='absent').exists())
        half = Notification.objects.get(student=self.ada, title='ADA BELLO: half day')
        self.assertIn('went home at 10:30 AM', half.body)
        self.assertIn('Fever', half.body)
        page = self.client.get(f'/view/{self.jss1.id}/', HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'Half day')
        self.assertContains(page, 'left 10:30 AM')

    def test_it_counts_as_half_a_day(self):
        set_current_tenant(self.school)
        for i, status in enumerate(['P', 'P', 'H', 'A']):
            Attendance.objects.create(tenant=self.school, student=self.ada, school_class=self.jss1,
                                      date=self.today - timedelta(days=i + 1), status=status)
        counts = att.term_counts(self.ada, self.term)
        self.assertEqual((counts['present'], counts['absent'], counts['half']), (2.5, 1.5, 1))
        self.assertEqual(att.report_card_days(self.ada, self.term, self.term.session), (2.5, 1.5))
        self.assertEqual(att.present_days(Attendance.objects.filter(student=self.ada)), 2.5)
        cert = att.certificate(self.ada, self.today - timedelta(days=10), self.today)
        self.assertEqual((cert['present'], cert['absent']), (2.5, 1.5))

    def test_changing_it_back_clears_the_reason(self):
        set_current_tenant(self.school)
        day = self.today.isoformat()
        self.post(f'/mark/{self.jss1.id}/', {'date': day, f'status_{self.ada.id}': 'H', f'left_{self.ada.id}': '11:00',
                                             f'status_{self.ben.id}': 'P'})
        page = self.client.get(f'/edit/{self.jss1.id}/{day}/', HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'value="11:00"')
        self.post(f'/edit/{self.jss1.id}/{day}/', {f'status_{self.ada.id}': 'P', f'status_{self.ben.id}': 'P'})
        set_current_tenant(self.school)
        mark = Attendance.objects.get(student=self.ada, date=self.today)
        self.assertEqual((mark.status, mark.left_at, mark.absence_reason), ('P', None, ''))

    def test_a_gate_scan_keeps_the_half_day(self):
        set_current_tenant(self.school)
        Attendance.objects.create(tenant=self.school, student=self.ada, school_class=self.jss1, date=self.today,
                                  status='H', left_at=time(11, 0))
        att.record_arrival(self.ada)
        self.assertEqual(Attendance.objects.get(student=self.ada).status, 'H')
