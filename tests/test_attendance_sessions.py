"""
Attendance sessions: a school runs a morning session (7:40 am – 3:30 pm), an afternoon session
(11:40 am – 5:30 pm) and Islamiyya (7:10 am – 1:00 pm). Each class and member of staff follows one;
lateness and leaving early are measured against its own times.
"""
from datetime import datetime, time

from django.utils import timezone

from safety import services as safety
from safety import staff_attendance as sa
from tenants.middleware import set_current_tenant
from users import attendance as att
from users.models import AttendanceSession, Staff

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student, make_teacher


def at(hh, mm):
    return timezone.make_aware(datetime.combine(timezone.localdate(), time(hh, mm)))


class AttendanceSessionTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        set_current_tenant(self.school)
        self.jss1, self.jss2, self.isl = (make_class(self.school, n) for n in ('JSS 1A', 'JSS 2A', 'ISLAMIYYA 1'))
        self.teacher = Staff.objects.get(user=make_teacher(self.school))

    def post(self, data):
        self.client.force_login(self.admin)
        return self.client.post('/attendance/settings/', data, HTTP_HOST=self.host(self.school), follow=True)

    def add_three(self):
        for name, starts, ends in (('Morning session', '07:40', '15:30'), ('Afternoon session', '11:40', '17:30'),
                                   ('Islamiyya session', '07:10', '13:00')):
            page = self.post({'action': 'add_session', 'name': name, 'starts_at': starts, 'ends_at': ends})
            self.assertContains(page, f'{name} added')
        return {s.name.split()[0]: s for s in AttendanceSession.objects.all()}

    def test_add_sessions_and_choose_them_for_classes_and_staff(self):
        s = self.add_three()
        page = self.post({'action': 'assign_sessions', f'class_{self.jss1.pk}': s['Morning'].pk,
                          f'class_{self.jss2.pk}': s['Afternoon'].pk, f'class_{self.isl.pk}': s['Islamiyya'].pk,
                          f'staff_{self.teacher.pk}': s['Afternoon'].pk})
        self.assertContains(page, 'Sessions saved (4 changes)')
        self.assertContains(page, 'Morning session: 7:40 AM – 3:30 PM')
        self.jss2.refresh_from_db()
        self.teacher.refresh_from_db()
        self.assertEqual((self.jss2.attendance_session, self.teacher.attendance_session), (s['Afternoon'], s['Afternoon']))

    def test_lateness_follows_the_students_session(self):
        s = self.add_three()
        self.jss1.attendance_session = s['Morning']
        self.jss1.save()
        self.jss2.attendance_session = s['Afternoon']
        self.jss2.save()
        morning = make_student(self.school, 'M1', 'MORNING CHILD', school_class=self.jss1)
        afternoon = make_student(self.school, 'A1', 'AFTERNOON CHILD', school_class=self.jss2)
        self.assertEqual(att.minutes_late(self.school, at(8, 0), morning), 20)
        self.assertEqual(att.minutes_late(self.school, at(11, 45), afternoon), 5)
        self.assertEqual(att.minutes_late(self.school, at(11, 30), afternoon), 0)
        mark = att.record_arrival(afternoon, at(11, 50))
        self.assertEqual(mark.minutes_late, 10)
        # Leaving early is against the session's own closing time
        self.assertTrue(safety.is_early(self.school, at(15, 0), afternoon))   # closes 5:30 pm
        self.assertFalse(safety.is_early(self.school, at(15, 45), morning))   # closed at 3:30 pm

    def test_staff_lateness_follows_their_session(self):
        s = self.add_three()
        Staff.objects.filter(pk=self.teacher.pk).update(attendance_session=s['Afternoon'])
        self.teacher.refresh_from_db()
        cfg = sa.hours(self.school)
        self.assertEqual(sa.late_after(cfg, timezone.localdate(), self.teacher), time(11, 40))
        self.assertEqual(sa.closing_time(cfg, self.teacher), time(17, 30))
        self.assertEqual(sa.closing_time(cfg, None), cfg.staff_ends_at)

    def test_problems_edit_and_remove(self):
        self.assertContains(self.post({'action': 'add_session', 'name': 'Bad', 'starts_at': '13:00', 'ends_at': '07:00'}),
                            'the closing time must be after the resumption time')
        s = self.add_three()
        self.assertContains(self.post({'action': 'add_session', 'name': 'morning SESSION', 'starts_at': '07:00',
                                       'ends_at': '12:00'}), 'already a session called')
        self.post({'action': 'edit_session', 'session': s['Morning'].pk, 'name': 'Morning session',
                   'starts_at': '07:45', 'ends_at': '15:30'})
        s['Morning'].refresh_from_db()
        self.assertEqual(s['Morning'].starts_at, time(7, 45))
        self.jss1.attendance_session = s['Islamiyya']
        self.jss1.save()
        page = self.post({'action': 'delete_session', 'session': s['Islamiyya'].pk})
        self.assertContains(page, 'Islamiyya session removed')
        self.jss1.refresh_from_db()
        self.assertIsNone(self.jss1.attendance_session)

    def test_only_administrators(self):
        self.client.force_login(self.teacher.user)
        self.client.post('/attendance/settings/', {'action': 'add_session', 'name': 'X', 'starts_at': '07:00',
                                                   'ends_at': '09:00'}, HTTP_HOST=self.host(self.school))
        self.assertFalse(AttendanceSession.objects.exists())


class StaffTimesSessionTests(AttendanceSessionTests):
    """The sessions are on the staff Times & working days page too, where each teacher's session is chosen."""

    def test_sessions_on_the_staff_times_page(self):
        s = self.add_three()
        self.client.force_login(self.admin)
        page = self.client.get('/safety/staff/attendance/times/', HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'Afternoon session: 11:40 AM – 5:30 PM')
        self.assertContains(page, f'name="staff_{self.teacher.pk}"')
        self.assertNotContains(page, f'name="class_{self.jss1.pk}"')            # classes are chosen elsewhere
        done = self.client.post('/attendance/settings/', {'action': 'assign_sessions',
                                                          f'staff_{self.teacher.pk}': s['Islamiyya'].pk,
                                                          'next': '/safety/staff/attendance/times/'},
                                HTTP_HOST=self.host(self.school))
        self.assertEqual(done['Location'], '/safety/staff/attendance/times/#sessions')
        self.teacher.refresh_from_db()
        self.assertEqual(self.teacher.attendance_session, s['Islamiyya'])
        self.jss1.refresh_from_db()
        self.assertIsNone(self.jss1.attendance_session)                          # untouched
