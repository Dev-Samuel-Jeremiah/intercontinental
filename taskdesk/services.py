"""
Task desk rules: who may give tasks, giving them, reporting, reviewing, and the numbers on the proprietor's desk.
"""
import os

from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape

from users.models import Staff

from .models import TaskAssignment, TaskEntry, Task
from lms_project import dates as _d

ALLOWED_EXT = ('.pdf', '.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx', '.jpg', '.jpeg', '.png', '.webp', '.txt')
MAX_FILE_MB = 10
MAX_TEXT = 8000


class DeskError(Exception):
    pass


# ── Who ─────────────────────────────────────────────────────────────────────

def staff_of(user):
    return getattr(user, 'staff', None) if getattr(user, 'is_authenticated', False) else None


def can_direct(user):
    """The proprietor, the school's administrators, the heads of the school and its sections, and the super admin
    give tasks."""
    staff = staff_of(user)
    return bool(getattr(user, 'is_superuser', False)
                or (staff is not None and (staff.role in ('PROPRIETOR', 'ADMIN') or staff.is_leader)))


def sees_all(user):
    """The proprietor and the super admin oversee every task; an administrator sees the ones they gave."""
    staff = staff_of(user)
    return bool((getattr(user, 'is_superuser', False) and getattr(user, 'is_staff', False))
                or (staff is not None and staff.role == 'PROPRIETOR'))


def tasks_for(user):
    qs = Task.objects.all()
    return qs if sees_all(user) else qs.filter(created_by=user)


def assignments_for(user):
    return TaskAssignment.objects.filter(task__in=tasks_for(user))


def can_review(user, assignment):
    return can_direct(user) and (sees_all(user) or assignment.task.created_by_id == user.pk)


def assignable_staff():
    return Staff.objects.filter(user__is_active=True).select_related('user').order_by('full_name')


# ── Files ───────────────────────────────────────────────────────────────────

def check_file(upload):
    if not upload:
        return None
    ext = os.path.splitext(upload.name or '')[1].lower()
    if ext not in ALLOWED_EXT:
        raise DeskError('Attach a PDF, Word, Excel, PowerPoint, image or text file.')
    if upload.size > MAX_FILE_MB * 1024 * 1024:
        raise DeskError(f'The file is larger than {MAX_FILE_MB} MB.')
    return upload


# ── Telling people ──────────────────────────────────────────────────────────

def _tell(user, title, body, url, actor=None, email_subject=None):
    if user is None:
        return
    try:
        from notifications import services as notes
        notes.to_user(user, 'task', title, body=body[:300], url=url, icon='clipboard2-check', actor=actor)
    except Exception:                                       # noqa: BLE001 — a notice never stops the work
        pass
    if email_subject and user.email:
        try:
            from communications.services import send_email
            send_email(user.email, email_subject,
                       f'<p>{escape(body)}</p><p>Open the school portal to see it: {escape(url)}</p>')
        except Exception:                                   # noqa: BLE001
            pass


def _giver_name(user):
    if user is None:
        return 'The school'
    staff = staff_of(user)
    return (staff.full_name if staff else '') or user.get_full_name() or user.username


# ── Giving tasks ────────────────────────────────────────────────────────────

def _date(raw):
    from datetime import datetime
    try:
        return datetime.strptime(raw or '', '%Y-%m-%d').date()
    except ValueError:
        return None


@transaction.atomic
def give_task(tenant, user, data, staff_ids, upload=None):
    if not can_direct(user):
        raise DeskError('Only the proprietor or an administrator can give tasks.')
    title = (data.get('title') or '').strip()[:200]
    instructions = (data.get('instructions') or '').strip()[:MAX_TEXT]
    if not title or not instructions:
        raise DeskError('Give the task a title and say what needs to be done.')
    priority = data.get('priority') or 'NORMAL'
    if priority not in dict(Task.PRIORITIES):
        priority = 'NORMAL'
    due = _date(data.get('due_date'))
    if data.get('due_date') and not due:
        raise DeskError('The due date is not a valid date.')
    if due and due < timezone.localdate():
        raise DeskError('The due date has already passed.')
    people = list(assignable_staff().filter(pk__in=[i for i in staff_ids if str(i).isdigit()]))
    if not people:
        raise DeskError('Choose at least one member of staff.')
    check_file(upload)
    task = Task.objects.create(tenant=tenant, title=title, instructions=instructions, priority=priority,
                               due_date=due, created_by=user)
    if upload:
        task.attachment = upload
        task.attachment_name = (upload.name or '')[:160]
        task.save(update_fields=['attachment', 'attachment_name'])
    for s in people:
        a = TaskAssignment.objects.create(tenant=tenant, task=task, staff=s)
        due_text = f' Due {due:%a %d %b %Y}.' if due else ''
        _tell(s.user, f'New task: {title}', f'{_giver_name(user)} gave you a task: {title}.{due_text}',
              reverse('taskdesk:my_task', args=[a.pk]), actor=user,
              email_subject=f'New task from {_giver_name(user)}: {title}')
    return task


def add_people(task, user, staff_ids):
    have = set(task.assignments.values_list('staff_id', flat=True))
    added = 0
    for s in assignable_staff().filter(pk__in=[i for i in staff_ids if str(i).isdigit()]).exclude(pk__in=have):
        a = TaskAssignment.objects.create(tenant_id=task.tenant_id, task=task, staff=s)
        _tell(s.user, f'New task: {task.title}', f'{_giver_name(user)} gave you a task: {task.title}.',
              reverse('taskdesk:my_task', args=[a.pk]), actor=user,
              email_subject=f'New task from {_giver_name(user)}: {task.title}')
        added += 1
    if added and task.closed_at:
        task.closed_at = None
        task.save(update_fields=['closed_at'])
    return added


def _close_if_finished(task):
    if not task.assignments.exclude(status=TaskAssignment.DONE).exists():
        task.closed_at = task.closed_at or timezone.now()
        task.save(update_fields=['closed_at'])


# ── The staff member's side ─────────────────────────────────────────────────

def seen(assignment):
    if not assignment.seen_at:
        assignment.seen_at = timezone.now()
        assignment.save(update_fields=['seen_at'])


def start(assignment):
    if assignment.status == TaskAssignment.NEW:
        assignment.status = TaskAssignment.WORKING
        assignment.save(update_fields=['status', 'updated_at'])


def report(assignment, user, text, progress=None, final=False, upload=None):
    if assignment.status == TaskAssignment.DONE:
        raise DeskError('This task has already been approved.')
    text = (text or '').strip()[:MAX_TEXT]
    if len(text) < 5:
        raise DeskError('Write your report: what you have done.')
    try:
        progress = max(0, min(100, int(progress))) if progress not in (None, '') else None
    except (TypeError, ValueError):
        progress = None
    if final:
        progress = 100
    check_file(upload)
    entry = TaskEntry.objects.create(tenant_id=assignment.tenant_id, assignment=assignment, author=user,
                                 kind=TaskEntry.REPORT, text=text, progress=progress, final=bool(final))
    if upload:
        entry.attachment = upload
        entry.attachment_name = (upload.name or '')[:160]
        entry.save(update_fields=['attachment', 'attachment_name'])
    if progress is not None:
        assignment.progress = progress
    assignment.seen_at = assignment.seen_at or timezone.now()
    assignment.status = TaskAssignment.SUBMITTED if final else TaskAssignment.WORKING
    assignment.last_report_at = timezone.now()
    assignment.save()
    task = assignment.task
    what = 'finished' if final else f'{assignment.progress}% done'
    _tell(task.created_by, f'Report: {task.title}',
          f'{assignment.staff.full_name} sent a report on "{task.title}" ({what}).',
          reverse('taskdesk:task', args=[task.pk]) + f'?a={assignment.pk}#review', actor=user,
          email_subject=f'Report from {assignment.staff.full_name}: {task.title}' if final else None)
    return entry


# ── The reviewer's side ─────────────────────────────────────────────────────

def review(assignment, user, feedback, decision='', rating=None):
    if not can_review(user, assignment):
        raise DeskError('Only the person who gave this task (or the proprietor) can review it.')
    feedback = (feedback or '').strip()[:MAX_TEXT]
    if decision not in ('', 'APPROVE', 'RETURN'):
        decision = ''
    if not feedback and decision != 'APPROVE':
        raise DeskError('Write your feedback.')
    try:
        rating = int(rating) if rating not in (None, '') else None
    except (TypeError, ValueError):
        rating = None
    if rating is not None and not 1 <= rating <= 5:
        rating = None
    TaskEntry.objects.create(tenant_id=assignment.tenant_id, assignment=assignment, author=user, kind=TaskEntry.FEEDBACK,
                         text=feedback or 'Approved. Thank you.', decision=decision, rating=rating)
    if decision == 'APPROVE':
        assignment.status, assignment.progress = TaskAssignment.DONE, 100
        assignment.done_at = timezone.now()
        assignment.rating = rating or assignment.rating
    elif decision == 'RETURN':
        assignment.status = TaskAssignment.RETURNED
    assignment.save()
    if decision == 'APPROVE':
        _close_if_finished(assignment.task)
    title = assignment.task.title
    head = {'APPROVE': f'Approved: {title}', 'RETURN': f'More work needed: {title}'}.get(decision, f'Feedback: {title}')
    stars = f' ({rating}/5)' if rating else ''
    _tell(assignment.staff.user, head, f'{_giver_name(user)}: {feedback or "Approved. Thank you."}{stars}',
          reverse('taskdesk:my_task', args=[assignment.pk]), actor=user, email_subject=head)


def note(assignment, user, text):
    text = (text or '').strip()[:MAX_TEXT]
    if not text:
        raise DeskError('Write your message.')
    TaskEntry.objects.create(tenant_id=assignment.tenant_id, assignment=assignment, author=user, kind=TaskEntry.NOTE, text=text)
    mine = staff_of(user) is not None and staff_of(user).pk == assignment.staff_id
    if mine:
        _tell(assignment.task.created_by, f'Message on "{assignment.task.title}"',
              f'{assignment.staff.full_name}: {text}', reverse('taskdesk:task', args=[assignment.task_id]) +
              f'?a={assignment.pk}#review', actor=user)
    else:
        _tell(assignment.staff.user, f'Message on "{assignment.task.title}"', f'{_giver_name(user)}: {text}',
              reverse('taskdesk:my_task', args=[assignment.pk]), actor=user)


# ── Numbers ─────────────────────────────────────────────────────────────────

def desk_numbers(user):
    today = timezone.localdate()
    month_start = today.replace(day=1)
    mine = assignments_for(user)
    open_ = mine.exclude(status=TaskAssignment.DONE)
    done_month = mine.filter(status=TaskAssignment.DONE, **_d.since('done_at', month_start))
    finished = list(mine.filter(status=TaskAssignment.DONE).select_related('task').only('done_at', 'task__due_date'))
    on_time = sum(1 for a in finished if a.on_time)
    return {
        'review': mine.filter(status=TaskAssignment.SUBMITTED).count(),
        'open_tasks': tasks_for(user).filter(closed_at__isnull=True).count(),
        'open': open_.count(),
        'overdue': open_.filter(task__due_date__lt=today).count(),
        'done_month': done_month.count(),
        'on_time_rate': round(on_time * 100 / len(finished)) if finished else None,
        'not_started': open_.filter(status=TaskAssignment.NEW).count(),
    }


def waiting_review(user, limit=None):
    qs = (assignments_for(user).filter(status=TaskAssignment.SUBMITTED)
          .select_related('task', 'staff').order_by('last_report_at'))
    return qs[:limit] if limit else qs


def performance(user):
    """Per member of staff: tasks given, approved, on time, average rating, open and overdue now."""
    today = timezone.localdate()
    rows = {}
    for a in assignments_for(user).select_related('staff', 'task').only(
            'status', 'done_at', 'rating', 'staff__full_name', 'staff__role', 'task__due_date'):
        r = rows.setdefault(a.staff_id, {'staff': a.staff, 'given': 0, 'done': 0, 'on_time': 0, 'ratings': [],
                                         'open': 0, 'overdue': 0})
        r['given'] += 1
        if a.status == TaskAssignment.DONE:
            r['done'] += 1
            r['on_time'] += 1 if a.on_time else 0
            if a.rating:
                r['ratings'].append(a.rating)
        else:
            r['open'] += 1
            if a.task.due_date and a.task.due_date < today:
                r['overdue'] += 1
    out = []
    for r in rows.values():
        r['rating'] = round(sum(r['ratings']) / len(r['ratings']), 1) if r['ratings'] else None
        r['on_time_rate'] = round(r['on_time'] * 100 / r['done']) if r['done'] else None
        out.append(r)
    return sorted(out, key=lambda r: (-r['overdue'], -(r['rating'] or 0), r['staff'].full_name))


def my_counts(user):
    staff = staff_of(user)
    out = {'mine': 0, 'review': 0}
    if staff is not None:
        out['mine'] = TaskAssignment.objects.filter(staff=staff).exclude(
            status__in=(TaskAssignment.DONE, TaskAssignment.SUBMITTED)).count()
    if can_direct(user):
        out['review'] = assignments_for(user).filter(status=TaskAssignment.SUBMITTED).count()
    return out
