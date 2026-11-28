"""
Class QR codes for lessons: the teacher scans the class's code to start a lesson (choosing the subject) and again to
end it; quality assurance is told and tracks lessons live; after a month the timetable is learned from the scans
as an unpublished, editable timetable.
"""
from datetime import datetime, time, timedelta

from django.utils import timezone

from notifications.models import Notification
from tenants.middleware import set_current_tenant
from timetable import learn, lesson_tracking as lt
from timetable.models import GeneratedTimetable, LessonCheckIn, TimetableSlot
from users.models import ClassSubject, Staff, StaffSubjectClass, Subject

from .factories import TenantTestCase, make_admin, make_class, make_school, make_teacher


class LessonQRTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.u_qa = make_teacher(self.school, username='qa', full_name='QUALITY OFFICER')
        self.u_tolu = make_teacher(self.school, username='tolu', full_name='TOLU ADE')
        self.u_bisi = make_teacher(self.school, username='bisi', full_name='BISI OKE')
        set_current_tenant(self.school)
        Staff.objects.filter(user=self.u_qa).update(role='QA')
        self.tolu, self.bisi = Staff.objects.get(user=self.u_tolu), Staff.objects.get(user=self.u_bisi)
        self.jss1, self.jss2 = make_class(self.school, 'JSS 1A'), make_class(self.school, 'JSS 2A')
        set_current_tenant(self.school)
        self.maths = Subject.objects.create(tenant=self.school, name='Mathematics')
        self.english = Subject.objects.create(tenant=self.school, name='English')
        for cls in (self.jss1, self.jss2):
            ClassSubject.objects.create(tenant=self.school, school_class=cls, subject=self.maths)
            ClassSubject.objects.create(tenant=self.school, school_class=cls, subject=self.english)
        StaffSubjectClass.objects.create(tenant=self.school, staff=self.tolu, subject=self.maths, school_class=self.jss1)
        self.code = lt.code_for(self.jss1)

    def scan(self, user, data=None):
        self.client.force_login(user)
        url = f'/timetable/lesson/{self.code.token}/'
        if data is None:
            return self.client.get(url, HTTP_HOST=self.host(self.school))
        return self.client.post(url, data, HTTP_HOST=self.host(self.school), follow=True)

    def test_start_and_end_a_lesson_and_qa_is_told(self):
        page = self.scan(self.u_tolu)
        self.assertContains(page, 'Your subjects in JSS 1A')
        self.assertContains(page, 'Start lesson')
        page = self.scan(self.u_tolu, {'action': 'start', 'subject': self.maths.pk, 'topic': 'Fractions'})
        self.assertContains(page, 'Mathematics in progress')
        set_current_tenant(self.school)
        lesson = LessonCheckIn.objects.get()
        self.assertEqual((lesson.teacher, lesson.school_class, lesson.subject), (self.tolu, self.jss1, self.maths))
        self.assertTrue(Notification.objects.filter(recipient=self.u_qa,
                                                    title='TOLU ADE started Mathematics in JSS 1A').exists())
        self.scan(self.u_tolu, {'action': 'end', 'covered': 'Adding fractions'})
        set_current_tenant(self.school)
        lesson.refresh_from_db()
        self.assertEqual((lesson.ended_how, lesson.covered), ('SCAN', 'Adding fractions'))
        self.assertTrue(Notification.objects.filter(recipient=self.u_qa, title__startswith='TOLU ADE ended').exists())

    def test_one_lesson_per_teacher_and_per_class(self):
        lt.start(self.tolu, self.jss1, self.maths)
        lt.start(self.tolu, self.jss2, self.maths)                    # moving on closes the first lesson
        set_current_tenant(self.school)
        self.assertEqual(LessonCheckIn.objects.filter(ended_at__isnull=True).count(), 1)
        self.assertEqual(LessonCheckIn.objects.get(school_class=self.jss1).ended_how, 'NEXT')
        lt.start(self.bisi, self.jss2, self.english)                  # another teacher arrives in JSS 2A
        self.assertEqual(LessonCheckIn.objects.get(school_class=self.jss2, teacher=self.tolu).ended_how, 'TAKEN')

    def test_forgotten_lessons_close_themselves(self):
        old = LessonCheckIn.objects.create(tenant=self.school, school_class=self.jss1, subject=self.maths,
                                           teacher=self.tolu, started_at=timezone.now() - timedelta(hours=3))
        lt.close_stale(self.school)
        old.refresh_from_db()
        self.assertEqual((old.ended_how, old.minutes), ('AUTO', lt.TYPICAL))

    def test_tracker_and_codes_pages(self):
        lt.start(self.tolu, self.jss1, self.maths, topic='Fractions')
        self.client.force_login(self.u_qa)
        page = self.client.get('/timetable/lesson-tracker/', HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'Teaching now')
        self.assertContains(page, 'JSS 1A · Mathematics')
        self.assertContains(page, 'No lesson scanned in:')
        page = self.client.get('/timetable/class-qr/', HTTP_HOST=self.host(self.school))
        self.assertContains(page, self.code.token)
        img = self.client.get(f'/timetable/class-qr/{self.code.token}.png', HTTP_HOST=self.host(self.school))
        self.assertEqual(img['Content-Type'], 'image/png')
        self.client.force_login(self.u_bisi)                           # ordinary teachers cannot track
        self.assertEqual(self.client.get('/timetable/lesson-tracker/', HTTP_HOST=self.host(self.school)).status_code, 302)

    def test_a_month_of_lessons_becomes_an_editable_timetable(self):
        today = timezone.localdate()
        for back in range(1, 36):
            day = today - timedelta(days=back)
            if day.weekday() > 4:
                continue
            for start_at, cls, subject, teacher in ((time(8, 0), self.jss1, self.maths, self.tolu),
                                                    (time(8, 45), self.jss1, self.english, self.bisi),
                                                    (time(8, 45), self.jss2, self.maths, self.tolu)):
                st = timezone.make_aware(datetime.combine(day, start_at))
                LessonCheckIn.objects.create(tenant=self.school, school_class=cls, subject=subject, teacher=teacher,
                                             started_at=st, ended_at=st + timedelta(minutes=40), ended_how='SCAN')
        r = learn.readiness(self.school, weeks=6)
        self.assertTrue(r['ready'])
        tt, report = learn.build(self.school, weeks=6)
        self.assertFalse(tt.is_published)
        self.assertTrue(report['made_periods'])
        self.assertEqual(report['periods'], 2)
        mon = TimetableSlot.objects.filter(timetable=tt, day='MON').select_related('subject', 'school_class', 'time_slot')
        cells = {(s.school_class.name, s.time_slot.start_time, s.subject.name) for s in mon}
        self.assertEqual(cells, {('JSS 1A', time(8, 0), 'Mathematics'), ('JSS 1A', time(8, 45), 'English'),
                                 ('JSS 2A', time(8, 45), 'Mathematics')})
        # The administrator opens it in the timetable editor
        self.client.force_login(self.admin)
        r = self.client.post('/timetable/learn-from-lessons/', {'weeks': 6}, HTTP_HOST=self.host(self.school))
        self.assertEqual(r.status_code, 302)
        self.assertIn('/timetable/admin/generated/', r['Location'])
        self.assertEqual(GeneratedTimetable.objects.filter(is_published=False).count(), 2)
