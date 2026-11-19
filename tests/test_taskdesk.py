"""
Task desk: the proprietor gives tasks to staff; staff report; the proprietor reviews with feedback, a rating, and
approves or returns the work. Administrators can give tasks too (they see their own); the proprietor sees all.
"""
from datetime import timedelta

from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings
from django.utils import timezone

from notifications.models import Notification
from taskdesk.models import Task, TaskAssignment, TaskEntry
from tenants.middleware import set_current_tenant
from users.models import Staff

from .factories import TenantTestCase, make_admin, make_school, make_teacher


@override_settings(RUN_TASKS_EAGERLY=True)
class TaskDeskTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.owner = make_teacher(self.school, username='owner', full_name='ALHAJI OWNER')
        self.tolu = make_teacher(self.school, username='tolu', full_name='TOLU ADE')
        self.bisi = make_teacher(self.school, username='bisi', full_name='BISI OYE')
        set_current_tenant(self.school)
        for u, email in ((self.owner, 'owner@example.com'), (self.tolu, 'tolu@example.com')):
            u.email = email
            u.save()
        Staff.objects.filter(user=self.owner).update(role='PROPRIETOR')
        self.s_tolu = Staff.objects.get(user=self.tolu)
        self.s_bisi = Staff.objects.get(user=self.bisi)

    def as_user(self, user, method, path, data=None, **kw):
        c = Client()
        c.force_login(user)
        return getattr(c, method)(path, data or {}, HTTP_HOST=self.host(self.school), **kw)

    def again(self):
        set_current_tenant(self.school)

    def give(self, user=None, **extra):
        data = {'action': 'give', 'title': 'Prepare the 2nd-term budget', 'instructions': 'Draft it with the bursar.',
                'priority': 'HIGH', 'due_date': (timezone.localdate() + timedelta(days=7)).isoformat(),
                'staff': [self.s_tolu.pk, self.s_bisi.pk]}
        data.update(extra)
        return self.as_user(user or self.owner, 'post', '/tasks/', data, follow=True)

    def test_the_proprietor_dashboard_is_the_task_desk(self):
        page = self.as_user(self.owner, 'get', '/dashboard/', follow=True)
        self.assertContains(page, 'Task desk')
        self.assertContains(page, 'Give a task')
        self.assertContains(page, 'Waiting for your review')
        self.assertContains(page, 'TOLU ADE')                          # in the list of staff to choose
        self.assertEqual(self.as_user(self.owner, 'get', '/dashboard/proprietor/overview/').status_code, 200)
        # Only the proprietor and administrators use the desk
        self.assertRedirects(self.as_user(self.tolu, 'get', '/tasks/'), '/dashboard/', fetch_redirect_response=False)
        self.assertContains(self.as_user(self.owner, 'get', '/tasks/'), 'Task <em>desk</em>')

    def test_give_report_review_approve(self):
        page = self.give()
        self.assertContains(page, 'sent to 2 members of staff')
        self.again()
        task = Task.objects.get()
        self.assertEqual((task.priority, task.created_by), ('HIGH', self.owner))
        self.assertEqual(TaskAssignment.objects.filter(task=task).count(), 2)
        self.assertTrue(Notification.objects.filter(recipient=self.tolu, kind='task').exists())
        self.assertTrue(any('New task' in m.subject and 'tolu@example.com' in m.to for m in mail.outbox))
        a = TaskAssignment.objects.get(task=task, staff=self.s_tolu)
        # Tolu sees it on the dashboard and in My Tasks, opens it, starts, reports progress, then finishes
        self.assertContains(self.as_user(self.tolu, 'get', '/dashboard/teacher/'), 'Tasks for you')
        self.assertContains(self.as_user(self.tolu, 'get', '/tasks/mine/'), 'Prepare the 2nd-term budget')
        self.as_user(self.tolu, 'get', f'/tasks/mine/{a.pk}/')
        self.as_user(self.tolu, 'post', f'/tasks/mine/{a.pk}/', {'action': 'start'})
        self.again()
        a.refresh_from_db()
        self.assertEqual(a.status, 'WORKING')
        self.assertIsNotNone(a.seen_at)
        self.as_user(self.tolu, 'post', f'/tasks/mine/{a.pk}/', {'action': 'report', 'text': 'Half the lines done.', 'progress': '50'})
        self.again()
        a.refresh_from_db()
        self.assertEqual((a.status, a.progress), ('WORKING', 50))
        pdf = SimpleUploadedFile('budget.pdf', b'%PDF-1.4 test', content_type='application/pdf')
        self.as_user(self.tolu, 'post', f'/tasks/mine/{a.pk}/', {'action': 'report', 'text': 'Budget attached.',
                                                                 'final': '1', 'attachment': pdf})
        self.again()
        a.refresh_from_db()
        self.assertEqual((a.status, a.progress), ('SUBMITTED', 100))
        self.assertTrue(Notification.objects.filter(recipient=self.owner, kind='task', title__startswith='Report').exists())
        # The proprietor sees it waiting, returns it once, then approves with a rating
        desk = self.as_user(self.owner, 'get', '/dashboard/proprietor/')
        self.assertContains(desk, 'Review →')
        detail = self.as_user(self.owner, 'get', f'/tasks/{task.pk}/?a={a.pk}')
        self.assertContains(detail, 'Budget attached.')
        self.assertContains(detail, 'budget.pdf')
        report_entry = TaskEntry.objects.filter(assignment=a, attachment__gt='').get()
        self.assertEqual(self.as_user(self.owner, 'get', f'/tasks/file/entry/{report_entry.pk}/').status_code, 200)
        self.assertEqual(self.as_user(self.bisi, 'get', f'/tasks/file/entry/{report_entry.pk}/').status_code, 404)
        self.as_user(self.owner, 'post', f'/tasks/{task.pk}/', {'assignment': a.pk, 'action': 'return',
                                                               'feedback': 'Add the transport costs.'})
        self.again()
        a.refresh_from_db()
        self.assertEqual(a.status, 'RETURNED')
        self.assertContains(self.as_user(self.tolu, 'get', f'/tasks/mine/{a.pk}/'), 'Add the transport costs.')
        self.as_user(self.tolu, 'post', f'/tasks/mine/{a.pk}/', {'action': 'report', 'text': 'Transport added.', 'final': '1'})
        self.as_user(self.owner, 'post', f'/tasks/{task.pk}/', {'assignment': a.pk, 'action': 'approve',
                                                               'feedback': 'Excellent work.', 'rating': '5'})
        self.again()
        a.refresh_from_db()
        self.assertEqual((a.status, a.rating), ('DONE', 5))
        self.assertTrue(a.on_time)
        task.refresh_from_db()
        self.assertIsNone(task.closed_at)                               # Bisi has not finished
        b = TaskAssignment.objects.get(task=task, staff=self.s_bisi)
        self.as_user(self.bisi, 'post', f'/tasks/mine/{b.pk}/', {'action': 'report', 'text': 'Done my part.', 'final': '1'})
        self.as_user(self.owner, 'post', f'/tasks/{task.pk}/', {'assignment': b.pk, 'action': 'approve', 'rating': '4'})
        self.again()
        task.refresh_from_db()
        self.assertIsNotNone(task.closed_at)                            # everyone approved: the task closes
        team = self.as_user(self.owner, 'get', '/dashboard/proprietor/')
        self.assertContains(team, 'Your team')
        self.assertContains(team, '100% finished on time')

    def test_checks_and_privacy(self):
        self.assertContains(self.give(staff=[]), 'Choose at least one member of staff.')
        self.assertContains(self.give(title=''), 'Give the task a title')
        self.assertContains(self.give(due_date=(timezone.localdate() - timedelta(days=1)).isoformat()),
                            'already passed')
        self.again()
        self.assertFalse(Task.objects.exists())
        self.give(staff=[self.s_tolu.pk])
        self.again()
        a = TaskAssignment.objects.get()
        # Another member of staff cannot open Tolu's task
        self.assertEqual(self.as_user(self.bisi, 'get', f'/tasks/mine/{a.pk}/').status_code, 404)
        # An administrator gives their own task; they see theirs, the proprietor sees both
        self.give(user=self.admin, title='Fix the gate', staff=[self.s_bisi.pk])
        self.assertNotContains(self.as_user(self.admin, 'get', '/tasks/'), 'Prepare the 2nd-term budget')
        self.assertContains(self.as_user(self.admin, 'get', '/tasks/'), 'Fix the gate')
        owner_desk = self.as_user(self.owner, 'get', '/tasks/')
        self.assertContains(owner_desk, 'Fix the gate')
        self.assertContains(owner_desk, 'Prepare the 2nd-term budget')
        # The administrator cannot review the proprietor's task
        self.again()
        page = self.as_user(self.admin, 'get', f'/tasks/{a.task_id}/')
        self.assertEqual(page.status_code, 404)

    def test_menu_links_and_counts(self):
        self.give(staff=[self.s_tolu.pk])
        teacher_page = self.as_user(self.tolu, 'get', '/dashboard/teacher/')
        self.assertContains(teacher_page, 'href="/tasks/mine/"')
        self.assertContains(teacher_page, 'title="Tasks to do">1<')
        self.assertNotContains(teacher_page, 'href="/tasks/" class="nav-item"')
        self.assertContains(self.as_user(self.owner, 'get', '/tasks/'), 'href="/tasks/" class="nav-item"')
