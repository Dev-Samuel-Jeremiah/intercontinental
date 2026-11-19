"""
Task desk: the proprietor (or an administrator) gives a task to members of staff; each of them reports on it;
the one who gave it reviews every report, gives feedback and a rating, and approves the work or returns it.
"""
import os
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

from tenants.managers import TenantManager, TenantModelMixin

USER = settings.AUTH_USER_MODEL


def _private():
    from users.models import PrivateStorage
    return PrivateStorage()


def _upload(instance, filename):
    ext = os.path.splitext(filename)[1].lower()[:8]
    return f'taskdesk/{instance.tenant_id}/{uuid.uuid4().hex}{ext}'


class Task(TenantModelMixin, models.Model):
    PRIORITIES = [('URGENT', 'Urgent'), ('HIGH', 'High'), ('NORMAL', 'Normal'), ('LOW', 'Low')]
    title = models.CharField(max_length=200)
    instructions = models.TextField()
    priority = models.CharField(max_length=6, choices=PRIORITIES, default='NORMAL')
    due_date = models.DateField(null=True, blank=True)
    attachment = models.FileField(upload_to=_upload, storage=_private, blank=True, null=True)
    attachment_name = models.CharField(max_length=160, blank=True)
    created_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    closed_at = models.DateTimeField(null=True, blank=True, help_text='Closed: no more reports expected')

    objects = TenantManager()

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.title

    @property
    def overdue(self):
        return bool(self.due_date and not self.closed_at and self.due_date < timezone.localdate())

    @property
    def progress(self):
        """Average progress of everyone on it (uses the assignments already loaded)."""
        people = list(self.assignments.all())
        return round(sum(a.progress for a in people) / len(people)) if people else 0


class TaskAssignment(TenantModelMixin, models.Model):
    """One member of staff's part in a task: where they are with it."""
    NEW, WORKING, SUBMITTED, RETURNED, DONE = 'NEW', 'WORKING', 'SUBMITTED', 'RETURNED', 'DONE'
    STATUSES = [(NEW, 'Not started'), (WORKING, 'In progress'), (SUBMITTED, 'Report sent'),
                (RETURNED, 'Needs more work'), (DONE, 'Approved')]
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name='assignments')
    staff = models.ForeignKey('users.Staff', on_delete=models.CASCADE, related_name='desk_tasks')
    status = models.CharField(max_length=9, choices=STATUSES, default=NEW)
    progress = models.PositiveSmallIntegerField(default=0)
    seen_at = models.DateTimeField(null=True, blank=True)
    last_report_at = models.DateTimeField(null=True, blank=True)
    done_at = models.DateTimeField(null=True, blank=True)
    rating = models.PositiveSmallIntegerField(null=True, blank=True, help_text='1 to 5, given when approved')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = TenantManager()

    class Meta:
        ordering = ['task', 'staff__full_name']
        constraints = [models.UniqueConstraint(fields=['task', 'staff'], name='one_assignment_per_staff_per_task')]

    def __str__(self):
        return f'{self.task} — {self.staff}'

    @property
    def overdue(self):
        return bool(self.task.due_date and self.status != self.DONE and self.task.due_date < timezone.localdate())

    @property
    def on_time(self):
        if self.status != self.DONE or not self.done_at:
            return None
        return not self.task.due_date or timezone.localtime(self.done_at).date() <= self.task.due_date


class TaskEntry(TenantModelMixin, models.Model):
    """The conversation on one assignment: the staff member's reports, the reviewer's feedback, and notes."""
    REPORT, FEEDBACK, NOTE = 'REPORT', 'FEEDBACK', 'NOTE'
    KINDS = [(REPORT, 'Report'), (FEEDBACK, 'Feedback'), (NOTE, 'Note')]
    DECISIONS = [('APPROVE', 'Approved'), ('RETURN', 'Returned for more work')]
    assignment = models.ForeignKey(TaskAssignment, on_delete=models.CASCADE, related_name='entries')
    author = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, related_name='+')
    kind = models.CharField(max_length=8, choices=KINDS)
    text = models.TextField()
    progress = models.PositiveSmallIntegerField(null=True, blank=True)
    final = models.BooleanField(default=False, help_text='A report saying the work is finished')
    decision = models.CharField(max_length=7, choices=DECISIONS, blank=True)
    rating = models.PositiveSmallIntegerField(null=True, blank=True)
    attachment = models.FileField(upload_to=_upload, storage=_private, blank=True, null=True)
    attachment_name = models.CharField(max_length=160, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = TenantManager()

    class Meta:
        ordering = ['created_at']
