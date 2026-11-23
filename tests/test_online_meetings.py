"""
Online classes: a teacher posts a Google Meet link for their classes; students and/or parents are notified, see it
on their dashboard and Online Classes page and join with one tap; the teacher sees who joined.
"""
from datetime import timedelta

from django.test import Client
from django.utils import timezone

from classroom.models import MeetingJoin, OnlineMeeting
from notifications.models import Notification
from tenants.middleware import set_current_tenant
from users.models import Staff, Subject, User
from users.models import StaffSubjectClass

from .factories import TenantTestCase, make_class, make_school, make_student, make_teacher

MEET = 'https://meet.google.com/abc-defg-hij'


class OnlineMeetingTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.teacher = make_teacher(self.school, username='tolu', full_name='TOLU ADE')
        self.other = make_teacher(self.school, username='bisi', full_name='BISI OKE')
        self.jss1 = make_class(self.school, 'JSS 1')
        self.jss2 = make_class(self.school, 'JSS 2')
        set_current_tenant(self.school)
        self.maths = Subject.objects.create(tenant=self.school, name='Mathematics')
        StaffSubjectClass.objects.create(tenant=self.school, staff=Staff.objects.get(user=self.teacher),
                                         subject=self.maths, school_class=self.jss1)
        self.ada = make_student(self.school, 'A/001', full_name='ADA OBI', school_class=self.jss1,
                                parent_email='obi@example.com')
        self.ben = make_student(self.school, 'A/002', full_name='BEN EZE', school_class=self.jss2,
                                parent_email='eze@example.com')
        set_current_tenant(self.school)
        self.parent = User.objects.create_user(username='obi', password='x', tenant=self.school, is_parent=True,
                                               email='obi@example.com')
        self.parent2 = User.objects.create_user(username='eze', password='x', tenant=self.school, is_parent=True,
                                                email='eze@example.com')

    def client_for(self, user):
        c = Client()
        c.force_login(user)
        return c

    def get(self, user, path):
        return self.client_for(user).get(path, HTTP_HOST=self.host(self.school))

    def post(self, user, path, data):
        return self.client_for(user).post(path, data, HTTP_HOST=self.host(self.school))

    def add(self, **kw):
        start = timezone.localtime() + kw.pop('in_', timedelta(minutes=5))
        data = {'action': 'add', 'title': 'Maths revision', 'url': MEET, 'classes': [self.jss1.pk],
                'starts_at': start.strftime('%Y-%m-%dT%H:%M'), 'minutes': 40, 'audience': 'BOTH',
                'subject': self.maths.pk, 'notes': 'Bring your workbook'}
        data.update(kw)
        return self.post(self.teacher, '/classroom/online-classes/', data)

    def test_teacher_posts_a_link_and_the_class_is_notified(self):
        r = self.add()
        self.assertRedirects(r, '/classroom/online-classes/', fetch_redirect_response=False)
        set_current_tenant(self.school)
        m = OnlineMeeting.objects.get()
        self.assertEqual(m.platform, 'Google Meet')
        self.assertEqual(list(m.classes.all()), [self.jss1])
        self.assertTrue(Notification.objects.filter(audience=Notification.CLASS_STUDENTS, school_class=self.jss1,
                                                    kind='meeting').exists())
        self.assertTrue(Notification.objects.filter(audience=Notification.CLASS_PARENTS, school_class=self.jss1).exists())
        page = self.get(self.teacher, '/classroom/online-classes/')
        self.assertContains(page, 'Maths revision')
        self.assertContains(page, 'Live now')

    def test_a_teacher_can_only_post_for_their_own_classes(self):
        self.add(classes=[self.jss2.pk])
        set_current_tenant(self.school)
        self.assertFalse(OnlineMeeting.objects.exists())
        self.add(url='not a link')
        self.assertFalse(OnlineMeeting.objects.exists())
        self.add(url='meet.google.com/xyz-abcd-efg')                     # https:// is added
        self.assertEqual(OnlineMeeting.objects.get().url, 'https://meet.google.com/xyz-abcd-efg')

    def test_students_and_parents_see_and_join_it(self):
        self.add()
        set_current_tenant(self.school)
        m = OnlineMeeting.objects.get()
        for user, path in ((self.ada.user, '/dashboard/student/'), (self.ada.user, '/classroom/online-classes/mine/'),
                           (self.parent, '/classroom/online-classes/family/')):
            page = self.get(user, path)
            self.assertContains(page, 'Maths revision', msg_prefix=path)
            self.assertContains(page, 'Join now', msg_prefix=path)
        r = self.get(self.ada.user, f'/classroom/online-classes/{m.pk}/join/')
        self.assertRedirects(r, MEET, fetch_redirect_response=False)
        self.get(self.ada.user, f'/classroom/online-classes/{m.pk}/join/')
        self.get(self.parent, f'/classroom/online-classes/{m.pk}/join/')
        set_current_tenant(self.school)
        self.assertEqual(MeetingJoin.objects.get(user=self.ada.user).times, 2)
        self.assertTrue(MeetingJoin.objects.get(user=self.parent).as_parent)
        # The teacher sees who joined
        page = self.get(self.teacher, f'/classroom/online-classes/{m.pk}/attendance/')
        self.assertContains(page, '1 of 1 students joined')
        self.assertContains(page, 'ADA OBI')
        # Another teacher cannot see it
        self.assertEqual(self.get(self.other, f'/classroom/online-classes/{m.pk}/attendance/').status_code, 404)

    def test_other_classes_and_audiences_cannot_join(self):
        self.add(audience='STUDENTS')
        set_current_tenant(self.school)
        m = OnlineMeeting.objects.get()
        self.assertEqual(self.get(self.ben.user, f'/classroom/online-classes/{m.pk}/join/').status_code, 404)
        self.assertEqual(self.get(self.parent2, f'/classroom/online-classes/{m.pk}/join/').status_code, 404)
        self.assertEqual(self.get(self.parent, f'/classroom/online-classes/{m.pk}/join/').status_code, 404)  # students only
        self.assertNotContains(self.get(self.ben.user, '/classroom/online-classes/mine/'), 'Maths revision')
        self.assertNotContains(self.get(self.parent, '/classroom/online-classes/family/'), 'Maths revision')

    def test_cancelling_tells_everyone_and_hides_it(self):
        self.add(in_=timedelta(days=1))
        set_current_tenant(self.school)
        m = OnlineMeeting.objects.get()
        self.post(self.teacher, '/classroom/online-classes/', {'action': 'cancel', 'id': m.pk})
        set_current_tenant(self.school)
        m.refresh_from_db()
        self.assertTrue(m.cancelled)
        self.assertTrue(Notification.objects.filter(title__startswith='Cancelled:').exists())
        self.assertNotContains(self.get(self.ada.user, '/classroom/online-classes/mine/'), 'Maths revision')
        self.assertEqual(self.get(self.ada.user, f'/classroom/online-classes/{m.pk}/join/').status_code, 404)
        # Another teacher cannot cancel or change it
        self.post(self.other, '/classroom/online-classes/', {'action': 'delete', 'id': m.pk})
        self.assertTrue(OnlineMeeting.objects.filter(pk=m.pk).exists())

    def test_menu_links(self):
        self.assertContains(self.get(self.teacher, '/dashboard/teacher/'), 'Online Classes')
        self.assertContains(self.get(self.ada.user, '/dashboard/student/'), 'Join Online Class')
