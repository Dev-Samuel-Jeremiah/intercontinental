"""Task desk pages: the desk (give and follow tasks), one task with its reviews, and a member of staff's tasks."""
import os

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from . import services as svc
from .models import TaskAssignment, TaskEntry, Task


def _manager_only(view):
    @login_required
    def wrapper(request, *args, **kwargs):
        if not svc.can_direct(request.user):
            messages.error(request, 'The task desk is for the proprietor and school administrators.')
            return redirect('dashboard:router')
        return view(request, *args, **kwargs)
    wrapper.__name__ = view.__name__
    return wrapper


ROLE_GROUPS = [('TEACHER', 'teachers'), ('HOD', 'heads of department'), ('QA', 'quality assurance'),
               ('ADMIN', 'administrators'), ('ACCOUNT', 'account officers'),
               ('LIB', 'librarians'), ('HEAD_SCHOOL', 'heads of school'), ('PRINCIPAL', 'principals'),
               ('HEAD_TEACHER', 'head teachers'), ('HEAD_ISLAMIYYA', 'heads of Islamiyya'),
               ('HEAD_DARUNNOR', 'heads of Darunnor')]


def composer_context(request):
    """The 'Give a task' form: everyone but the giver, and 'All teachers'-style shortcuts for roles that exist."""
    people = list(svc.assignable_staff().exclude(user=request.user))
    present = {p.role for p in people}
    return {'people': people, 'priorities': Task.PRIORITIES,
            'roles': [(c, label) for c, label in ROLE_GROUPS if c in present], 'today': timezone.localdate()}


def give(request):
    """Handle the 'Give a task' form (from the desk or the proprietor's dashboard)."""
    try:
        task = svc.give_task(request.tenant, request.user, request.POST, request.POST.getlist('staff'),
                             request.FILES.get('attachment'))
        n = task.assignments.count()
        messages.success(request, f'Task "{task.title}" sent to {n} member{"s" if n != 1 else ""} of staff.')
        return task
    except svc.DeskError as problem:
        messages.error(request, str(problem))
        return None


@_manager_only
def desk(request):
    if request.method == 'POST' and request.POST.get('action') == 'give':
        give(request)
        return redirect(request.POST.get('next') or 'taskdesk:desk')
    show = request.GET.get('show', 'open')
    q = (request.GET.get('q') or '').strip()[:80]
    tasks = svc.tasks_for(request.user).select_related('created_by').prefetch_related('assignments__staff')
    today = timezone.localdate()
    if show == 'open':
        tasks = tasks.filter(closed_at__isnull=True)
    elif show == 'review':
        tasks = tasks.filter(assignments__status=TaskAssignment.SUBMITTED).distinct()
    elif show == 'overdue':
        tasks = tasks.filter(closed_at__isnull=True, due_date__lt=today)
    elif show == 'done':
        tasks = tasks.filter(closed_at__isnull=False)
    if q:
        tasks = tasks.filter(title__icontains=q) | tasks.filter(assignments__staff__full_name__icontains=q)
        tasks = tasks.distinct()
    return render(request, 'taskdesk/desk.html', {
        'tasks': tasks.order_by('closed_at', 'due_date', '-created_at') if show != 'done' else tasks.order_by('-closed_at'),
        'show': show, 'q': q, 'n': svc.desk_numbers(request.user), 'sees_all': svc.sees_all(request.user),
        **composer_context(request)})


@_manager_only
def task(request, pk):
    t = get_object_or_404(svc.tasks_for(request.user).select_related('created_by'), pk=pk)
    assignments = list(t.assignments.select_related('staff__user').prefetch_related('entries__author'))
    if request.method == 'POST':
        action = request.POST.get('action')
        a = next((x for x in assignments if str(x.pk) == request.POST.get('assignment')), None)
        try:
            if action in ('review', 'approve', 'return') and a:
                decision = {'approve': 'APPROVE', 'return': 'RETURN'}.get(action, request.POST.get('decision', ''))
                svc.review(a, request.user, request.POST.get('feedback'), decision, request.POST.get('rating'))
                messages.success(request, {'APPROVE': f'Approved — {a.staff.full_name} has been told.',
                                           'RETURN': f'Returned to {a.staff.full_name} for more work.'}
                                 .get(decision, 'Feedback sent.'))
            elif action == 'note' and a:
                svc.note(a, request.user, request.POST.get('text'))
                messages.success(request, 'Message sent.')
            elif action == 'add':
                n = svc.add_people(t, request.user, request.POST.getlist('staff'))
                messages.success(request, f'Added {n} member{"s" if n != 1 else ""} of staff.' if n else 'Nobody new was added.')
            elif action == 'due':
                due = svc._date(request.POST.get('due_date'))
                t.due_date = due
                t.save(update_fields=['due_date', 'updated_at'])
                messages.success(request, 'Due date changed.' if due else 'Due date removed.')
            elif action == 'close':
                t.closed_at = timezone.now()
                t.save(update_fields=['closed_at'])
                messages.success(request, 'Task closed.')
            elif action == 'reopen':
                t.closed_at = None
                t.save(update_fields=['closed_at'])
                messages.success(request, 'Task reopened.')
            elif action == 'delete':
                title = t.title
                t.delete()
                messages.success(request, f'Task "{title}" deleted.')
                return redirect('taskdesk:desk')
        except svc.DeskError as problem:
            messages.error(request, str(problem))
        anchor = f'?a={a.pk}#review' if a else ''
        return redirect(f'{request.path}{anchor}')
    chosen = next((x for x in assignments if str(x.pk) == request.GET.get('a')), None)
    if chosen is None:
        chosen = next((x for x in assignments if x.status == TaskAssignment.SUBMITTED), assignments[0] if assignments else None)
    have = {a.staff_id for a in assignments}
    return render(request, 'taskdesk/task.html', {
        't': t, 'assignments': assignments, 'chosen': chosen, 'can_review': chosen and svc.can_review(request.user, chosen),
        'others': [p for p in svc.assignable_staff() if p.pk not in have], 'stars': range(1, 6),
        'done': sum(1 for a in assignments if a.status == TaskAssignment.DONE)})


@login_required
def mine(request):
    staff = svc.staff_of(request.user)
    if staff is None:
        messages.error(request, 'Tasks are for members of staff.')
        return redirect('dashboard:router')
    show = request.GET.get('show', 'open')
    qs = TaskAssignment.objects.filter(staff=staff).select_related('task', 'task__created_by')
    if show == 'open':
        qs = qs.exclude(status=TaskAssignment.DONE).order_by('task__due_date', '-created_at')
    else:
        qs = qs.filter(status=TaskAssignment.DONE).order_by('-done_at')
    counts = {'open': TaskAssignment.objects.filter(staff=staff).exclude(status=TaskAssignment.DONE).count(),
              'done': TaskAssignment.objects.filter(staff=staff, status=TaskAssignment.DONE).count()}
    return render(request, 'taskdesk/mine.html', {'items': qs, 'show': show, 'counts': counts,
                                                  'today': timezone.localdate()})


@login_required
def my_task(request, pk):
    staff = svc.staff_of(request.user)
    a = get_object_or_404(TaskAssignment.objects.select_related('task', 'task__created_by'), pk=pk, staff=staff) \
        if staff is not None else None
    if a is None:
        raise Http404
    if request.method == 'POST':
        action = request.POST.get('action')
        try:
            if action == 'start':
                svc.start(a)
                messages.success(request, 'Marked as in progress.')
            elif action == 'report':
                final = request.POST.get('final') == '1'
                svc.report(a, request.user, request.POST.get('text'), request.POST.get('progress'), final,
                           request.FILES.get('attachment'))
                messages.success(request, 'Report sent for review.' if final else 'Progress report sent.')
            elif action == 'note':
                svc.note(a, request.user, request.POST.get('text'))
                messages.success(request, 'Message sent.')
        except svc.DeskError as problem:
            messages.error(request, str(problem))
        return redirect('taskdesk:my_task', pk=a.pk)
    svc.seen(a)
    return render(request, 'taskdesk/my_task.html', {'a': a, 't': a.task,
                                                     'entries': a.entries.select_related('author'),
                                                     'giver': svc._giver_name(a.task.created_by)})


@login_required
def file(request, kind, pk):
    """A task's or a report's attachment, for the people on that task and its reviewers."""
    if kind == 'task':
        obj = get_object_or_404(Task, pk=pk)
        allowed = svc.tasks_for(request.user).filter(pk=pk).exists() or \
            obj.assignments.filter(staff=svc.staff_of(request.user)).exists()
    else:
        obj = get_object_or_404(TaskEntry.objects.select_related('assignment__task'), pk=pk)
        allowed = svc.can_review(request.user, obj.assignment) or obj.assignment.staff == svc.staff_of(request.user)
    if not allowed or not obj.attachment:
        raise Http404
    try:
        handle = obj.attachment.open('rb')
    except (FileNotFoundError, OSError):
        raise Http404
    from users.records import CONTENT_TYPES
    ext = os.path.splitext(obj.attachment.name)[1].lower()
    return FileResponse(handle, content_type=CONTENT_TYPES.get(ext, 'application/octet-stream'),
                        filename=obj.attachment_name or f'attachment{ext}')
