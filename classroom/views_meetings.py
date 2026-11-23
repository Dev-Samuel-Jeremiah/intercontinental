"""
Online classes: a teacher posts a meeting link (Google Meet, Zoom, Teams) for their classes; students and/or their
parents see it on their dashboard and Online Classes page and join with one tap; the teacher sees who joined.
"""
from datetime import datetime, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from users.models import Class, Student, Subject

from .models import MeetingJoin, OnlineMeeting


def _staff(user):
    return getattr(user, 'staff', None)


def _is_admin(user):
    staff = _staff(user)
    return bool(user.is_superuser or (staff is not None and staff.role in ('ADMIN', 'PROPRIETOR')))


def host_classes(user):
    """The classes a teacher may set online classes for: theirs (taught or form class); every class for admins."""
    if _is_admin(user):
        return Class.objects.order_by('name')
    staff = _staff(user)
    if staff is None:
        return Class.objects.none()
    ids = set(staff.form_classes.values_list('pk', flat=True)) | \
        set(staff.subject_classes.values_list('school_class_id', flat=True))
    return Class.objects.filter(pk__in=ids).order_by('name')


def _children(user):
    if not getattr(user, 'is_parent', False):
        return []
    from types import SimpleNamespace
    from users.views_achievements import _parent_children
    return list(_parent_children(SimpleNamespace(user=user, tenant=user.tenant)).select_related('class_assigned'))


def meetings_for(user, include_past=False):
    """(meetings a student or parent can see, {meeting id: [their children in it]})."""
    now = timezone.now()
    qs = OnlineMeeting.objects.filter(cancelled=False).prefetch_related('classes').select_related('subject')
    qs = qs.filter(starts_at__gte=now - (timedelta(days=60) if include_past else timedelta(hours=6)))
    kids = {}
    if getattr(user, 'is_student', False):
        me = Student.objects.filter(user=user).first()
        if me is None or not me.class_assigned_id:
            return [], {}
        qs = qs.filter(classes=me.class_assigned_id, audience__in=(OnlineMeeting.STUDENTS, OnlineMeeting.BOTH))
    elif getattr(user, 'is_parent', False):
        children = _children(user)
        by_class = {}
        for c in children:
            if c.class_assigned_id:
                by_class.setdefault(c.class_assigned_id, []).append(c)
        qs = qs.filter(classes__in=list(by_class), audience__in=(OnlineMeeting.PARENTS, OnlineMeeting.BOTH))
        rows = list(qs.distinct())
        for m in rows:
            kids[m.pk] = [k for cls in m.classes.all() for k in by_class.get(cls.pk, [])]
        return [m for m in rows if m.ends_at >= now - timedelta(hours=6) or include_past], kids
    else:
        return [], {}
    return [m for m in qs.distinct()], kids


def _tell(meeting, title, body):
    from notifications import services as notes
    from notifications.models import Notification
    url = reverse('classroom:my_meetings')
    for cls in meeting.classes.all():
        if meeting.audience in (OnlineMeeting.STUDENTS, OnlineMeeting.BOTH):
            notes.notify(meeting.tenant, 'meeting', title, Notification.CLASS_STUDENTS, school_class=cls, body=body,
                         url=url, icon='camera-video', admin_feed=False)
        if meeting.audience in (OnlineMeeting.PARENTS, OnlineMeeting.BOTH):
            notes.notify(meeting.tenant, 'meeting', title, Notification.CLASS_PARENTS, school_class=cls, body=body,
                         url=url, icon='camera-video', admin_feed=False)


def _when(m):
    return timezone.localtime(m.starts_at).strftime('%a %d %b, %-I:%M %p')


@login_required
def meetings(request):
    """The teacher's page: add, change and cancel online classes, and see who joined."""
    classes = host_classes(request.user)
    if _staff(request.user) is None and not request.user.is_superuser:
        return redirect('classroom:my_meetings')
    mine = OnlineMeeting.objects.prefetch_related('classes').select_related('subject', 'created_by')
    if not _is_admin(request.user):
        mine = mine.filter(created_by=request.user)
    if request.method == 'POST':
        action = request.POST.get('action')
        m = mine.filter(pk=request.POST.get('id') or 0).first()
        if action == 'cancel' and m:
            m.cancelled = True
            m.save(update_fields=['cancelled'])
            _tell(m, f'Cancelled: {m.title}', f'The online class on {_when(m)} has been cancelled.')
            messages.success(request, f'"{m.title}" cancelled; students and parents were told.')
            return redirect('classroom:meetings')
        if action == 'delete' and m:
            m.delete()
            messages.success(request, 'Online class deleted.')
            return redirect('classroom:meetings')
        if action in ('add', 'edit'):
            error, data = _read(request, classes)
            if error:
                messages.error(request, error)
            else:
                ids = data.pop('class_ids')
                if action == 'edit' and m:
                    for k, v in data.items():
                        setattr(m, k, v)
                    m.cancelled = False
                    m.save()
                    m.classes.set(ids)
                    _tell(m, f'Changed: {m.title}', f'Now {_when(m)}. Open Online Classes to join.')
                    messages.success(request, f'"{m.title}" updated; students and parents were told.')
                else:
                    m = OnlineMeeting.objects.create(tenant=request.tenant, created_by=request.user, **data)
                    m.classes.set(ids)
                    _tell(m, f'Online class: {m.title}', f'{_when(m)} · {m.platform}. Open Online Classes to join.')
                    messages.success(request, f'"{m.title}" posted for {len(ids)} class{"es" if len(ids) != 1 else ""}.')
                return redirect('classroom:meetings')
    now = timezone.now()
    upcoming = [m for m in mine.filter(starts_at__gte=now - timedelta(hours=6)) if m.ends_at >= now - timedelta(minutes=1)]
    past = mine.filter(starts_at__lt=now).order_by('-starts_at')
    editing = mine.filter(pk=request.GET.get('edit') or 0).first()
    return render(request, 'classroom/meetings.html', {
        'classes': classes, 'subjects': Subject.objects.order_by('name'), 'upcoming': upcoming, 'past': past,
        'audiences': OnlineMeeting.AUDIENCES, 'editing': editing,
        'default_start': (timezone.localtime() + timedelta(hours=1)).replace(minute=0).strftime('%Y-%m-%dT%H:%M')})


def _read(request, allowed_classes):
    p = request.POST
    title = (p.get('title') or '').strip()[:160]
    url = (p.get('url') or '').strip()
    if url and not url.lower().startswith(('http://', 'https://')):
        url = 'https://' + url
    ids = [int(i) for i in p.getlist('classes') if str(i).isdigit()]
    ids = list(allowed_classes.filter(pk__in=ids).values_list('pk', flat=True))
    try:
        starts = timezone.make_aware(datetime.strptime(p.get('starts_at') or '', '%Y-%m-%dT%H:%M'))
    except ValueError:
        starts = None
    try:
        minutes = max(5, min(300, int(p.get('minutes') or 40)))
    except ValueError:
        minutes = 40
    if not title:
        return 'Give the online class a title.', None
    if not url or '.' not in url or ' ' in url:
        return 'Paste the meeting link (for example https://meet.google.com/abc-defg-hij).', None
    if not ids:
        return 'Choose at least one of your classes.', None
    if starts is None:
        return 'Choose the date and time.', None
    if starts + timedelta(minutes=minutes) < timezone.now():
        return 'That time has already passed.', None
    audience = p.get('audience') if p.get('audience') in dict(OnlineMeeting.AUDIENCES) else OnlineMeeting.STUDENTS
    return None, {'title': title, 'url': url[:500], 'starts_at': starts, 'minutes': minutes, 'audience': audience,
                  'notes': (p.get('notes') or '').strip()[:300], 'class_ids': ids,
                  'subject': Subject.objects.filter(pk=p.get('subject') or 0).first()}


@login_required
def attendance(request, pk):
    m = get_object_or_404(OnlineMeeting.objects.prefetch_related('classes'), pk=pk)
    if not (_is_admin(request.user) or m.created_by_id == request.user.pk):
        raise Http404
    joined = {j.user_id: j for j in m.joins.all()}
    rows = []
    for st in Student.objects.filter(class_assigned__in=m.classes.all()).select_related('class_assigned', 'user').order_by('class_assigned__name', 'full_name'):
        rows.append({'student': st, 'join': joined.get(st.user_id)})
    parents = [j for j in m.joins.select_related('student', 'user') if j.as_parent]
    return render(request, 'classroom/meeting_attendance.html', {
        'm': m, 'rows': rows, 'parents': parents, 'joined': sum(1 for r in rows if r['join'])})


@login_required
def my_meetings(request):
    if _staff(request.user) is not None and not (getattr(request.user, 'is_student', False) or getattr(request.user, 'is_parent', False)):
        return redirect('classroom:meetings')
    upcoming, kids = meetings_for(request.user)
    now = timezone.now()
    upcoming = [m for m in upcoming if m.ends_at >= now]
    past = [m for m in meetings_for(request.user, include_past=True)[0] if m.ends_at < now][-10:][::-1]
    for m in upcoming + past:
        m.kids = kids.get(m.pk, [])
    return render(request, 'classroom/meetings_mine.html', {'upcoming': upcoming, 'past': past,
                                                            'parent': getattr(request.user, 'is_parent', False)})


@login_required
def join(request, pk):
    """Record who joined, then open the meeting."""
    m = get_object_or_404(OnlineMeeting, pk=pk, cancelled=False)
    user = request.user
    student, as_parent = None, False
    if _is_admin(user) or m.created_by_id == user.pk:
        return redirect(m.url)
    if getattr(user, 'is_student', False):
        student = Student.objects.filter(user=user).first()
        if not (student and m.audience in (OnlineMeeting.STUDENTS, OnlineMeeting.BOTH)
                and m.classes.filter(pk=student.class_assigned_id).exists()):
            raise Http404
    elif getattr(user, 'is_parent', False):
        mine = [c for c in _children(user) if m.classes.filter(pk=c.class_assigned_id).exists()]
        if not mine or m.audience not in (OnlineMeeting.PARENTS, OnlineMeeting.BOTH):
            raise Http404
        student, as_parent = mine[0], True
    elif _staff(user) is None:
        raise Http404
    if student is not None or as_parent:
        j, created = MeetingJoin.objects.get_or_create(tenant_id=m.tenant_id, meeting=m, user=user,
                                                       defaults={'student': student, 'as_parent': as_parent})
        if not created:
            MeetingJoin.objects.filter(pk=j.pk).update(times=j.times + 1, last_joined=timezone.now())
    return redirect(m.url)
