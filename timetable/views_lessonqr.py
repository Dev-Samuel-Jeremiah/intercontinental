"""
Class QR codes for lessons: print the codes, the teacher's scan page (start / end a lesson), quality assurance's live
lesson tracker, and learning an editable timetable from a month of scanned lessons.
"""
from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from users.models import Class, Staff, Subject
from users.views_profile import can_manage

from . import lesson_tracking as lt
from .models import ClassScanCode, LessonCheckIn
from lms_project import dates as _d


def _is_qa(user):
    from quality.services import is_qa
    return is_qa(user)


def _deny(request, who):
    messages.error(request, f'Only {who}.')
    return redirect('dashboard:router')


@login_required
def qr_codes(request):
    """Every class's lesson QR code, to print and stick by the door (administrators and quality assurance)."""
    if not (can_manage(request.user) or _is_qa(request.user)):
        return _deny(request, 'administrators and quality assurance can print class QR codes')
    if request.method == 'POST' and request.POST.get('action') == 'renew':
        cls = get_object_or_404(Class, pk=request.POST.get('class'))
        lt.renew(cls)
        messages.success(request, f'{cls.name} has a new code. Print its poster again — the old one no longer works.')
        return redirect(reverse('timetable:lesson_qr') + f'#c{cls.pk}')
    classes = list(Class.objects.order_by('name'))
    rows = [{'cls': c, 'code': lt.code_for(c)} for c in classes]
    for r in rows:
        r['url'] = lt.scan_url(request.tenant, r['code'])
    if request.GET.get('print'):
        only = request.GET.get('class')
        if only:
            rows = [r for r in rows if str(r['cls'].pk) == only]
        return render(request, 'timetable/lesson_qr_print.html', {'rows': rows, 'school': request.tenant})
    return render(request, 'timetable/lesson_qr.html', {'rows': rows})


@login_required
def qr_image(request, token):
    if not getattr(request.user, 'is_staff_user', False) and not request.user.is_superuser:
        raise Http404
    code = get_object_or_404(ClassScanCode, token=token)
    from idcards.utils import qr_png_bytes
    png = qr_png_bytes(lt.scan_url(request.tenant, code), box_size=10, border=2)
    return HttpResponse(png, content_type='image/png')


@login_required
def scan(request, token):
    """The page a teacher's phone opens from the class QR code: start a lesson, or end the one in progress."""
    code = get_object_or_404(ClassScanCode.objects.select_related('school_class'), token=token)
    cls = code.school_class
    staff = Staff.objects.filter(user=request.user).first()
    if staff is None:
        return _deny(request, 'staff can start a lesson here')
    lt.close_stale(request.tenant)
    mine = lt.open_lesson(staff)
    if request.method == 'POST':
        action = request.POST.get('action')
        try:
            if action == 'end' and mine:
                lt.end(mine, request.POST.get('covered'), user=request.user,
                       video={'yes': True, 'no': False}.get(request.POST.get('video')))
                messages.success(request, f'{mine.subject.name} in {mine.school_class.name} ended at '
                                          f'{timezone.localtime(mine.ended_at):%-I:%M %p} ({mine.minutes} min). '
                                          'Quality assurance has been told.')
                return redirect('timetable:lesson_scan', token=token)
            if action == 'start':
                subject = Subject.objects.filter(pk=request.POST.get('subject') or 0).first()
                if subject is None:
                    raise lt.LessonError('Choose the subject you are teaching.')
                lesson = lt.start(staff, cls, subject, request.POST.get('topic'),
                                  device=request.META.get('HTTP_USER_AGENT', '')[:120], user=request.user)
                messages.success(request, f'{lesson.subject.name} in {cls.name} started at '
                                          f'{timezone.localtime(lesson.started_at):%-I:%M %p}. Scan the code again '
                                          'when the lesson ends.')
                return redirect('timetable:lesson_scan', token=token)
        except lt.LessonError as problem:
            messages.error(request, str(problem))
    mine_subjects, other_subjects = lt.subject_choices(staff, cls)
    first = mine_subjects[0] if len(mine_subjects) == 1 else None
    other = lt.open_in_class(cls)
    return render(request, 'timetable/lesson_scan.html', {
        'cls': cls, 'token': token, 'mine': mine, 'here': mine and mine.school_class_id == cls.pk,
        'other': other if other and other.teacher_id != staff.pk else None,
        'mine_subjects': mine_subjects, 'other_subjects': other_subjects, 'first': first,
        'topic': lt.suggested_topic(cls, first) if first else '',
        'today': LessonCheckIn.objects.filter(school_class=cls, **_d.on_days('started_at', timezone.localdate()))
        .select_related('subject', 'teacher').order_by('started_at')})


@login_required
def board(request):
    """Quality assurance's lesson tracker: who is teaching where now, and every lesson of a day."""
    if not (can_manage(request.user) or _is_qa(request.user)):
        return _deny(request, 'quality assurance and administrators can track lessons')
    lt.close_stale(request.tenant)
    try:
        day = date.fromisoformat(request.GET.get('date') or '')
    except ValueError:
        day = timezone.localdate()
    cls = Class.objects.filter(pk=request.GET.get('class') or 0).first()
    teacher = Staff.objects.filter(pk=request.GET.get('teacher') or 0).first()
    rows = lt.day_log(request.tenant, day, cls, teacher)
    fmt = request.GET.get('format')
    if fmt in ('csv', 'xlsx'):
        from analytics.export import respond
        head = ['Date', 'Class', 'Subject', 'Teacher', 'Started', 'Ended', 'Minutes', 'Topic', 'Covered', 'Video shown',
                'How it ended']
        data = [[timezone.localtime(r.started_at).date().isoformat(), r.school_class.name, r.subject.name,
                 r.teacher.full_name, f'{timezone.localtime(r.started_at):%H:%M}',
                 f'{timezone.localtime(r.ended_at):%H:%M}' if r.ended_at else 'in progress', r.minutes or '',
                 r.topic, r.covered, {True: 'Yes', False: 'No'}.get(r.video_shown, ''),
                 r.get_ended_how_display() if r.ended_how else ''] for r in rows]
        return respond(fmt, f'Lessons {day}', head, data, request.tenant.name)
    now = (LessonCheckIn.objects.filter(tenant=request.tenant, ended_at__isnull=True)
           .select_related('school_class', 'subject', 'teacher').order_by('school_class__name'))
    classes = Class.objects.order_by('name')
    taught_today = {r.school_class_id for r in rows} if not (cls or teacher) else set()
    return render(request, 'timetable/lesson_board.html', {
        'day': day, 'rows': rows, 'now': now, 'classes': classes, 'cls': cls, 'teacher': teacher,
        'teachers': Staff.objects.filter(role__in=Staff.TEACHING_ROLES).order_by('full_name'),
        'is_today': day == timezone.localdate(),
        'taught': '{}h {:02d}m'.format(*divmod(sum(r.minutes or 0 for r in rows), 60)),
        'no_lessons': [c for c in classes if c.pk not in taught_today] if not (cls or teacher) else [],
        'query': request.GET.urlencode()})


@login_required
def learn(request):
    """Build an editable timetable from the lessons scanned over the last weeks."""
    from . import learn as learner
    if not (can_manage(request.user) or _is_qa(request.user)):
        return _deny(request, 'administrators and quality assurance can see this')
    try:
        weeks = max(2, min(12, int(request.GET.get('weeks') or request.POST.get('weeks') or 6)))
    except ValueError:
        weeks = 6
    if request.method == 'POST':
        if not can_manage(request.user):
            return _deny(request, 'administrators can build the timetable')
        try:
            tt, report = learner.build(request.tenant, request.user, weeks)
        except learner.LearnError as problem:
            messages.error(request, str(problem))
            return redirect('timetable:lesson_learn')
        text = (f'Timetable drafted from {report["lessons"]} lessons: {report["placed"]} lessons placed in '
                f'{report["periods"]} periods.')
        if report['made_periods']:
            text += ' The periods were worked out from when lessons started — check their times.'
        if report['clashes']:
            text += f' {report["clashes"]} lesson{"s" if report["clashes"] != 1 else ""} left out so no teacher is in two classes at once.'
        if report['low_confidence']:
            text += f' {report["low_confidence"]} lesson{"s" if report["low_confidence"] != 1 else ""} happened in fewer than half of the weeks — check those.'
        messages.success(request, text + ' It is not published yet: change what you need, then publish.')
        return redirect('timetable:edit', pk=tt.pk)
    return render(request, 'timetable/lesson_learn.html', {
        'r': learner.readiness(request.tenant, weeks), 'weeks': weeks, 'ready_days': learner.READY_DAYS,
        'week_options': [2, 3, 4, 5, 6, 8, 12],
        'can_build': can_manage(request.user)})
