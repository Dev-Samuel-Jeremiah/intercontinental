"""
Lessons tracked by QR code: each class has a code on its door; the teacher scans it to start a lesson (choosing the
subject) and again to end it. Quality assurance is told as lessons start and end, and sees every lesson live.

Rules
- A teacher teaches one lesson at a time: starting a lesson closes their previous one.
- A class has one lesson at a time: starting a lesson there closes the lesson of a teacher still marked in it.
- A lesson left open is closed automatically after MAX_OPEN minutes (at its start + TYPICAL minutes).
"""
from datetime import timedelta

from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from .models import ClassScanCode, LessonCheckIn
from lms_project import dates as _d

MAX_OPEN = 120        # minutes before an open lesson is closed automatically
TYPICAL = 40          # the length given to a lesson that was never closed


class LessonError(ValueError):
    pass


def code_for(school_class):
    code, _ = ClassScanCode.objects.get_or_create(tenant_id=school_class.tenant_id, school_class=school_class)
    return code


def renew(school_class):
    """A new code (the old poster stops working), e.g. if the code was photographed and shared."""
    from .models import _scan_token
    code = code_for(school_class)
    code.token = _scan_token()
    code.save(update_fields=['token'])
    return code


def scan_url(tenant, code):
    from django.urls import reverse as _r
    return tenant.portal_url.rstrip('/') + _r('timetable:lesson_scan', args=[code.token],
                                              urlconf='lms_project.tenant_urls')


def close_stale(tenant, now=None):
    now = now or timezone.now()
    stale = LessonCheckIn.objects.filter(tenant=tenant, ended_at__isnull=True,
                                         started_at__lt=now - timedelta(minutes=MAX_OPEN))
    n = 0
    for s in stale:
        s.ended_at, s.ended_how = s.started_at + timedelta(minutes=TYPICAL), 'AUTO'
        s.save(update_fields=['ended_at', 'ended_how'])
        n += 1
    return n


def open_lesson(staff):
    return LessonCheckIn.objects.filter(tenant_id=staff.tenant_id, teacher=staff, ended_at__isnull=True) \
        .select_related('school_class', 'subject').first()


def open_in_class(school_class):
    return LessonCheckIn.objects.filter(tenant_id=school_class.tenant_id, school_class=school_class,
                                        ended_at__isnull=True).select_related('teacher', 'subject').first()


def subject_choices(staff, school_class):
    """([subjects this teacher teaches in the class], [the class's other subjects])."""
    from users.models import ClassSubject, StaffSubjectClass, Subject
    mine_ids = set(StaffSubjectClass.objects.filter(staff=staff, school_class=school_class)
                   .values_list('subject_id', flat=True))
    class_ids = set(ClassSubject.objects.filter(school_class=school_class).values_list('subject_id', flat=True))
    mine = list(Subject.objects.filter(pk__in=mine_ids).order_by('name'))
    others = list(Subject.objects.filter(pk__in=class_ids - mine_ids).order_by('name'))
    return mine, others


def suggested_topic(school_class, subject):
    """This week's topic in the scheme of work, if there is one."""
    try:
        from academics.utils import get_active_term
        from curriculum.models import SchemeTopic
        from curriculum.services import current_week
        term = get_active_term()
        week = current_week(term) if term else 0
        t = SchemeTopic.objects.filter(scheme__school_class=school_class, scheme__subject=subject, scheme__term=term,
                                       week=week, taught_on__isnull=True).order_by('order').first()
        return t.topic if t else ''
    except Exception:                                    # noqa: BLE001 — a suggestion is never essential
        return ''


@transaction.atomic
def start(staff, school_class, subject, topic='', device='', user=None):
    now = timezone.now()
    close_stale(staff.tenant, now)
    mine = open_lesson(staff)
    if mine:
        mine.ended_at, mine.ended_how = now, ('NEXT' if mine.school_class_id != school_class.pk else 'SCAN')
        mine.save(update_fields=['ended_at', 'ended_how'])
    other = open_in_class(school_class)
    if other and other.teacher_id != staff.pk:
        other.ended_at, other.ended_how = now, 'TAKEN'
        other.save(update_fields=['ended_at', 'ended_how'])
    lesson = LessonCheckIn.objects.create(tenant_id=staff.tenant_id, school_class=school_class, subject=subject,
                                          teacher=staff, started_at=now, topic=(topic or '').strip()[:200],
                                          device=(device or '')[:120])
    _tell_qa(lesson, 'start', user)
    return lesson


def end(lesson, covered='', user=None, video=None):
    """End a lesson: what was covered, and whether a video was shown to the learners (True / False / None)."""
    if lesson.ended_at:
        raise LessonError('That lesson has already ended.')
    lesson.ended_at, lesson.ended_how = timezone.now(), 'SCAN'
    lesson.covered = (covered or '').strip()[:255]
    lesson.video_shown = video
    lesson.save(update_fields=['ended_at', 'ended_how', 'covered', 'video_shown'])
    _tell_qa(lesson, 'end', user)
    return lesson


def _tell_qa(lesson, event, actor):
    """A notice to each quality assurance officer as a lesson starts or ends."""
    from notifications import services as notes
    from users.models import Staff
    when = timezone.localtime(lesson.ended_at if event == 'end' else lesson.started_at)
    if event == 'start':
        title = f'{lesson.teacher.full_name} started {lesson.subject.name} in {lesson.school_class.name}'
        body = f'At {when:%-I:%M %p}' + (f' · {lesson.topic}' if lesson.topic else '')
    else:
        title = f'{lesson.teacher.full_name} ended {lesson.subject.name} in {lesson.school_class.name}'
        body = f'At {when:%-I:%M %p} · {lesson.minutes} min' + (f' · covered: {lesson.covered}' if lesson.covered else '') \
            + {True: ' · a video was shown', False: ' · no video shown'}.get(lesson.video_shown, '')
    url = reverse('timetable:lesson_board')
    for qa in Staff.objects.filter(tenant_id=lesson.tenant_id, role='QA').select_related('user'):
        if qa.user_id and qa.user_id != getattr(actor, 'pk', None):
            notes.to_user(qa.user, 'lesson', title, body=body, url=url, icon='door-open', actor=actor,
                          admin_feed=False, dedupe=f'lesson:{lesson.pk}:{event}:{qa.pk}')


def day_log(tenant, day, school_class=None, teacher=None):
    qs = LessonCheckIn.objects.filter(tenant=tenant, **_d.on_days('started_at', day)) \
        .select_related('school_class', 'subject', 'teacher').order_by('started_at')
    if school_class:
        qs = qs.filter(school_class=school_class)
    if teacher:
        qs = qs.filter(teacher=teacher)
    return list(qs)
