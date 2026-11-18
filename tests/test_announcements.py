"""
Announcements: the quick composer, who sees what (parents by their children's classes, students, staff, everyone),
unread counts and the urgent banner, sending (bell always; SMS and email once per family), drafts, send-later,
editing without re-sending, pin/hide/delete, attachments and the parent dashboard.
"""
from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone

from announcement import services as svc
from announcement.models import Announcement, AnnouncementRead
from notifications.models import Notification
from tenants.middleware import set_current_tenant
from users.models import Staff, User

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student, make_teacher


@override_settings(RUN_TASKS_EAGERLY=True)
class Base(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.teacher = make_teacher(self.school, username='tolu', full_name='TOLU ADE')
        self.jss1 = make_class(self.school, 'JSS 1A')
        self.jss2 = make_class(self.school, 'JSS 2A')
        # Two siblings in JSS 1A (one family), one child in JSS 2A
        self.ada = make_student(self.school, 'A/001', full_name='ADA OBI', school_class=self.jss1, parent_email='obi@example.com')
        self.ben = make_student(self.school, 'A/002', full_name='BEN OBI', school_class=self.jss1, parent_email='obi@example.com')
        self.chi = make_student(self.school, 'A/003', full_name='CHI EZE', school_class=self.jss2, parent_email='eze@example.com')
        set_current_tenant(self.school)
        for s, phone in ((self.ada, '08031111111'), (self.ben, '08031111111'), (self.chi, '08032222222')):
            s.parent_phone = phone
            s.save(update_fields=['parent_phone'])
        self.obi = User.objects.create_user(username=f'parent_{self.ada.id}', password='x', tenant=self.school,
                                            is_parent=True, email='obi@example.com')
        self.eze = User.objects.create_user(username=f'parent_{self.chi.id}', password='x', tenant=self.school,
                                            is_parent=True, email='eze@example.com')

    def as_user(self, user, method, path, data=None, **kw):
        from django.test import Client
        self.client = Client()                      # each person in their own browser (no left-over messages)
        self.client.force_login(user)
        r = getattr(self.client, method)(path, data or {}, HTTP_HOST=self.host(self.school), **kw)
        if method == 'get' and not kw.get('follow') and r.status_code == 302 and path.startswith('/announcement/') \
                and not path.endswith('create/'):
            self.fail(f'{user} was sent from {path} to {r["Location"]}')
        return r

    def compose(self, user=None, follow=False, **fields):
        data = {'title': 'Mid-term break', 'message': 'School closes on Friday.', 'audience': 'parents',
                'priority': 'normal', 'action': 'send'}
        data.update(fields)
        return self.as_user(user or self.admin, 'post', '/announcement/', data, follow=follow)

    def again(self):
        set_current_tenant(self.school)


class ComposeAndSeeTests(Base):

    def test_class_announcement_reaches_only_that_class_and_once_per_family(self):
        with mock.patch('communications.services.send_sms', return_value=(True, 'ok')) as sms, \
                mock.patch('communications.services.send_email', return_value=(True, 'ok')) as email:
            page = self.compose(classes=[self.jss1.pk], sms='1', email='1', follow=True)
        self.assertContains(page, 'is out')
        self.again()
        ann = Announcement.objects.get()
        self.assertTrue(ann.published)
        self.assertEqual(svc.class_ids(ann), {self.jss1.pk})
        self.assertEqual(sms.call_count, 1)                               # Ada and Ben share one phone
        self.assertEqual(email.call_count, 1)
        self.assertEqual(ann.delivery, {'sms': 1, 'email': 1, 'families': 1})
        n = Notification.objects.get(kind='announcement')
        self.assertEqual((n.audience, n.school_class_id), (Notification.CLASS_PARENTS, self.jss1.pk))
        # The Obi parents see it; the Eze parent (JSS 2A) does not
        self.assertContains(self.as_user(self.obi, 'get', '/announcement/'), 'Mid-term break')
        self.assertNotContains(self.as_user(self.eze, 'get', '/announcement/'), 'Mid-term break')

    def test_unread_badge_and_reading(self):
        self.compose()
        self.again()
        ann = Announcement.objects.get()
        self.assertEqual(svc.badge(self.eze, self.school)[0], 1)
        page = self.as_user(self.eze, 'get', '/parent/dashboard/')
        self.assertContains(page, 'Announcements')
        self.again()
        self.assertFalse(AnnouncementRead.objects.filter(user=self.eze).exists())   # listing ≠ reading
        self.as_user(self.eze, 'get', f'/announcement/{ann.pk}/')
        self.again()
        self.assertTrue(AnnouncementRead.objects.filter(user=self.eze, announcement=ann).exists())
        self.assertEqual(svc.badge(self.eze, self.school)[0], 0)

    def test_urgent_banner_until_read(self):
        self.compose(priority='urgent', title='Flooding: school closed today')
        self.again()
        page = self.as_user(self.obi, 'get', '/parent/dashboard/')
        self.assertContains(page, 'Urgent announcement')
        self.assertContains(page, 'Flooding: school closed today')
        self.again()
        self.as_user(self.obi, 'get', '/announcement/')                   # opening the list reads it
        cache.clear()
        self.assertNotContains(self.as_user(self.obi, 'get', '/parent/dashboard/'), 'Urgent announcement')
        # The writer never gets a banner about their own announcement
        self.assertEqual(svc.badge(self.admin, self.school), (0, None))

    def test_audiences_staff_students_everyone(self):
        self.compose(audience='staff', title='Staff meeting')
        self.compose(audience='students', title='Sports day kit')
        self.compose(audience='everyone', title='Founders day')
        self.again()
        teacher_page = self.as_user(self.teacher, 'get', '/announcement/')
        self.assertContains(teacher_page, 'Staff meeting')
        self.assertContains(teacher_page, 'Founders day')
        self.assertNotContains(teacher_page, 'Sports day kit')
        student_page = self.as_user(self.ada.user, 'get', '/announcement/')
        self.assertContains(student_page, 'Sports day kit')
        self.assertNotContains(student_page, 'Staff meeting')
        parent_page = self.as_user(self.obi, 'get', '/announcement/')
        self.assertContains(parent_page, 'Founders day')
        self.assertNotContains(parent_page, 'Sports day kit')

    def test_only_posters_get_the_composer(self):
        page = self.as_user(self.teacher, 'get', '/announcement/')
        self.assertNotContains(page, 'id="compose"')
        self.compose(user=self.teacher)
        self.again()
        self.assertFalse(Announcement.objects.exists())
        Staff.objects.filter(user=self.teacher).update(can_send_messages=True)
        self.assertContains(self.as_user(self.teacher, 'get', '/announcement/'), 'id="compose"')
        self.compose(user=self.teacher)
        self.again()
        self.assertTrue(Announcement.objects.exists())
        self.assertEqual(self.as_user(self.admin, 'get', '/announcement/create/').status_code, 302)  # old page → composer


class LifecycleTests(Base):

    def test_draft_then_publish(self):
        self.compose(action='draft')
        self.again()
        ann = Announcement.objects.get()
        self.assertFalse(ann.published)
        self.assertNotContains(self.as_user(self.obi, 'get', '/announcement/'), 'Mid-term break')
        self.assertContains(self.as_user(self.admin, 'get', '/announcement/?tab=drafts'), 'Mid-term break')
        self.as_user(self.admin, 'post', '/announcement/', {'id': ann.pk, 'action': 'publish'})
        self.again()
        ann.refresh_from_db()
        self.assertTrue(ann.published and ann.delivered_at)

    def test_send_later(self):
        later = (timezone.localtime() + timedelta(hours=2)).strftime('%Y-%m-%dT%H:%M')
        self.compose(scheduled_for=later)
        self.again()
        ann = Announcement.objects.get()
        self.assertFalse(ann.published)
        self.assertEqual(svc.release_due(self.school, force=True), 0)
        Announcement.objects.filter(pk=ann.pk).update(scheduled_for=timezone.now() - timedelta(minutes=1))
        self.assertEqual(svc.release_due(self.school, force=True), 1)
        ann.refresh_from_db()
        self.assertTrue(ann.published and ann.delivered_at)
        self.assertEqual(svc.release_due(self.school, force=True), 0)          # never twice

    def test_edit_does_not_send_again_and_pin_hide_delete(self):
        with mock.patch('communications.services.send_sms', return_value=(True, 'ok')) as sms:
            self.compose(sms='1')
            self.again()
            ann = Announcement.objects.get()
            self.compose(id=ann.pk, title='Mid-term break (corrected)', sms='1')
        self.assertEqual(sms.call_count, 2)                                    # two families, sent once
        self.again()
        ann.refresh_from_db()
        self.assertEqual(ann.title, 'Mid-term break (corrected)')
        self.as_user(self.admin, 'post', '/announcement/', {'id': ann.pk, 'action': 'pin'})
        self.again()
        self.assertTrue(Announcement.objects.get().pinned)
        self.as_user(self.admin, 'post', '/announcement/', {'id': ann.pk, 'action': 'unpublish'})
        self.again()
        self.assertNotContains(self.as_user(self.obi, 'get', '/announcement/'), 'corrected')
        self.as_user(self.admin, 'post', '/announcement/', {'id': ann.pk, 'action': 'delete'})
        self.again()
        self.assertFalse(Announcement.objects.exists())

    def test_attachment_and_validation(self):
        pdf = SimpleUploadedFile('timetable.pdf', b'%PDF-1.4 test', content_type='application/pdf')
        self.as_user(self.admin, 'post', '/announcement/', {'title': 'Exam timetable', 'message': 'Attached.',
                                                            'audience': 'parents', 'action': 'send', 'attachment': pdf})
        self.again()
        ann = Announcement.objects.get()
        self.assertTrue(ann.attachment.name.endswith('.pdf'))
        self.assertContains(self.as_user(self.obi, 'get', f'/announcement/{ann.pk}/'), 'timetable')
        page = self.compose(title='', follow=True)
        self.assertContains(page, 'Give the announcement a title and a message.')
        self.again()
        self.assertEqual(Announcement.objects.count(), 1)

    def test_parent_cannot_open_another_class_announcement(self):
        self.compose(classes=[self.jss1.pk])
        self.again()
        ann = Announcement.objects.get()
        page = self.as_user(self.eze, 'get', f'/announcement/{ann.pk}/', follow=True)
        self.assertContains(page, 'not available')
        self.again()
        self.assertFalse(AnnouncementRead.objects.filter(user=self.eze).exists())
