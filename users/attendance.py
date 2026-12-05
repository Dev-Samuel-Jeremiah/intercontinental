"""
users/attendance.py
───────────────────
Daily attendance beyond present/absent: lateness from the gate, telling
parents within minutes when a child is absent, parents' reasons and whether
the school accepts them, follow-up flags for children missing too much
school, calendar heatmaps, and the counts printed on report cards.

A "daily mark" is the register entry with no subject. Where a school marks
attendance per subject, each date is counted once.
"""
from collections import defaultdict
from datetime import date, datetime, timedelta

from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone

from users.models import (ABSENCE_REASONS, ENROLLED_STATUSES, Attendance, AttendanceSettings,
                          Student)


class AttendanceError(ValueError):
    pass


def settings_for(tenant):
    obj, _ = AttendanceSettings.objects.get_or_create(tenant=tenant)
    return obj


# ─────────────────────────────────────────────────────────────────────────────
# Counting
# ─────────────────────────────────────────────────────────────────────────────

PRESENT, HALF, ABSENT = 'P', 'H', 'A'
CAME = (PRESENT, HALF)          # in school at some point that day


def share(status):
    """How much of a school day a mark counts as present: a half day is half."""
    return 1.0 if status == PRESENT else 0.5 if status == HALF else 0.0


def num(x):
    """45.0 -> 45, 45.5 -> 45.5 (for counts that may include half days)."""
    x = float(x or 0)
    return int(x) if x.is_integer() else round(x, 1)


def tally(marks):
    """(present, absent) days for an iterable of marks; a half day counts half to each."""
    marks = [m for m in marks if m.status in (PRESENT, HALF, ABSENT)]
    present = sum(share(m.status) for m in marks)
    return num(present), num(len(marks) - present)


def present_days(qs):
    """Days present in a queryset of marks (a half day counts as half)."""
    agg = qs.aggregate(p=Count('id', filter=Q(status=PRESENT)), h=Count('id', filter=Q(status=HALF)))
    return num(agg['p'] + agg['h'] / 2)


def present_by_student(qs):
    """{student_id: days present} for a queryset of marks (a half day counts as half)."""
    rows = qs.values('student_id').annotate(p=Count('id', filter=Q(status=PRESENT)),
                                            h=Count('id', filter=Q(status=HALF)))
    return {r['student_id']: r['p'] + r['h'] / 2 for r in rows}


def set_status(mark, status, post=None, key=None):
    """Put a register entry into Present, Absent or Half day from a register form (`post`, with the
    student's id as `key`). A half day keeps when the child went home and why; changing it back
    clears those."""
    status = status if status in (PRESENT, HALF, ABSENT) else ABSENT
    was_half = mark.status == HALF
    mark.status = status
    if status == HALF and post is not None:
        try:
            mark.left_at = datetime.strptime(post.get(f'left_{key}') or '', '%H:%M').time()
        except ValueError:
            mark.left_at = None
        why = post.get(f'why_{key}')
        mark.absence_reason = why if why in dict(ABSENCE_REASONS) else 'SICK'
        mark.reason_note = (post.get(f'note_{key}') or '').strip()[:255]
        mark.reason_from = 'STAFF'
        mark.excused = ''
    elif was_half:
        mark.left_at = None
        mark.absence_reason, mark.reason_note, mark.reason_from, mark.excused = '', '', '', ''
    return mark


def _term_range(term):
    if not term or not term.start_date:
        return None, None
    return term.start_date, min(term.end_date or timezone.localdate(), timezone.localdate())


def daily_marks(student, start=None, end=None):
    """{date: Attendance} — one mark per day, preferring the daily register entry."""
    qs = Attendance.objects.filter(tenant_id=student.tenant_id, student=student)
    if start:
        qs = qs.filter(date__gte=start)
    if end:
        qs = qs.filter(date__lte=end)
    marks = {}
    for a in qs.order_by('date', 'subject_id'):     # NULL subject (daily) sorts first
        if a.date not in marks or (a.subject_id is None and marks[a.date].subject_id is not None):
            marks[a.date] = a
    return marks


def daily_marks_for(students, start=None, end=None):
    """{student id: daily_marks(...)} for many students in one query."""
    students = list(students)
    if not students:
        return {}
    qs = Attendance.objects.filter(tenant_id=students[0].tenant_id, student__in=students)
    if start:
        qs = qs.filter(date__gte=start)
    if end:
        qs = qs.filter(date__lte=end)
    out = {s.pk: {} for s in students}
    for a in qs.order_by('student_id', 'date', 'subject_id'):
        marks = out[a.student_id]
        if a.date not in marks or (a.subject_id is None and marks[a.date].subject_id is not None):
            marks[a.date] = a
    return out


def term_counts(student, term):
    """Present, absent and late days in the term so far."""
    start, end = _term_range(term)
    from results.sections import term_facts
    own = term_facts(term, getattr(student, 'class_assigned', None))       # the section's own term dates
    if own['starts'] and own['starts'] != getattr(term, 'start_date', None):
        start = own['starts']
    if own['ends'] and own['ends'] != getattr(term, 'end_date', None) and end:
        end = min(end, own['ends'])
    if not start:
        return {'present': 0, 'absent': 0, 'late': 0, 'days': 0, 'excused': 0, 'half': 0}
    marks = list(daily_marks(student, start, end).values())
    present, absent = tally(marks)
    return {'present': present, 'absent': absent, 'days': num(present + absent),
            'half': sum(1 for m in marks if m.status == HALF),
            'late': sum(1 for m in marks if m.status in CAME and m.minutes_late),
            'excused': sum(1 for m in marks if m.status == 'A' and m.excused == 'EXCUSED')}


def report_card_days(student, term, session):
    """
    (present, absent) for a report card: the school's manual figure when one
    was entered, otherwise counted from this term's register — never from
    the student's whole history.
    """
    from results.models import StudentTermAttendance
    counts = term_counts(student, term)
    manual = StudentTermAttendance.objects.filter(student=student, term=term, session=session).first()
    if manual is not None:
        from results.sections import term_facts
        opened = term_facts(term, student.class_assigned)['school_days']
        absent = max(0, opened - manual.days_present) if opened else counts['absent']
        return manual.days_present, absent
    return counts['present'], counts['absent']


# ─────────────────────────────────────────────────────────────────────────────
# Gate arrivals and lateness
# ─────────────────────────────────────────────────────────────────────────────

def session_of(student):
    """The attendance session (morning, afternoon, Islamiyya…) a student follows, through their class."""
    cls = getattr(student, 'class_assigned', None)
    return cls.attendance_session if cls is not None and cls.attendance_session_id else None


def minutes_late(tenant, moment, student=None):
    """Minutes after the start of the student's session (or the school's start time), less the grace."""
    cfg = settings_for(tenant)
    local = timezone.localtime(moment)
    session = session_of(student) if student is not None else None
    start = datetime.combine(local.date(), session.starts_at if session else cfg.school_starts_at)
    if timezone.is_naive(start):
        start = timezone.make_aware(start, timezone.get_current_timezone())
    late = int((local - start).total_seconds() // 60) - cfg.late_grace_minutes
    return max(0, late)


@transaction.atomic
def record_arrival(student, moment=None):
    """
    A student arrived (gate scan). The first arrival of the day marks them
    present with any lateness; a teacher's earlier "absent" becomes "present,
    late" because the child is in school.
    """
    cfg = settings_for(student.tenant)
    moment = moment or timezone.now()
    if not cfg.gate_marks_present or not student.class_assigned_id:
        return None
    today = timezone.localtime(moment).date()
    late = minutes_late(student.tenant, moment, student)
    mark, created = Attendance.objects.get_or_create(
        tenant_id=student.tenant_id, student=student, school_class_id=student.class_assigned_id,
        subject=None, date=today,
        defaults={'status': 'P', 'minutes_late': late, 'arrived_at': timezone.localtime(moment).time()})
    if not created and mark.arrived_at is None:
        if mark.status != HALF:                     # a half day already says they came
            mark.status = 'P'
        mark.minutes_late = late
        mark.arrived_at = timezone.localtime(moment).time()
        mark.save(update_fields=['status', 'minutes_late', 'arrived_at'])
    return mark


def lateness_report(tenant, start, end, school_class=None):
    """Per student: late days and total minutes in the period, worst first."""
    qs = (Attendance.objects.filter(tenant=tenant, date__gte=start, date__lte=end, status__in=CAME,
                                    minutes_late__gt=0, subject__isnull=True)
          .select_related('student', 'student__class_assigned'))
    if school_class:
        qs = qs.filter(student__class_assigned=school_class)
    rows = defaultdict(lambda: {'days': 0, 'minutes': 0, 'dates': []})
    for a in qs:
        r = rows[a.student]
        r['days'] += 1
        r['minutes'] += a.minutes_late
        r['dates'].append(a.date)
    out = [{'student': s, **r, 'average': round(r['minutes'] / r['days'])} for s, r in rows.items()]
    return sorted(out, key=lambda r: (-r['days'], -r['minutes']))


# ─────────────────────────────────────────────────────────────────────────────
# Telling parents
# ─────────────────────────────────────────────────────────────────────────────

def alert_message(student, day, school):
    return (f"{school}: {student.full_name} was marked absent today "
            f"({day:%a %d %b}). If this is unexpected please call the school. "
            f"You can give the reason in the parent portal.")


def absences_to_alert(school_class, day):
    """Absences on `day` the parent has not been told about and has not explained."""
    return (Attendance.objects.filter(school_class=school_class, date=day, status='A',
                                      subject__isnull=True, alerted_at__isnull=True,
                                      absence_reason='')
            .select_related('student'))


def send_absence_alerts(tenant, school_class, day, user=None):
    """
    Queue a message to each absent child's family. Only for today's register
    — nobody wants a "your child is absent" text about last Tuesday. Returns
    how many families will be told.
    """
    cfg = settings_for(tenant)
    if not cfg.absence_alerts or day != timezone.localdate():
        return 0
    marks = list(absences_to_alert(school_class, day))
    if not marks:
        return 0
    Attendance.objects.filter(pk__in=[m.pk for m in marks]).update(alerted_at=timezone.now())
    from lms_project.tasks import run_in_background
    run_in_background(_deliver_alerts, [m.pk for m in marks], cfg.alert_channel, tenant=tenant)
    return len(marks)


def _deliver_alerts(mark_ids, channel):
    from communications.services import _is_opted_out, send_email, send_sms
    from users.records import contacts
    for mark in Attendance.objects.filter(pk__in=mark_ids).select_related('student', 'student__tenant'):
        student = mark.student
        if mark.status != 'A' or mark.absence_reason:
            continue          # marked present or explained since the alert was queued
        text = alert_message(student, mark.date, student.tenant.name)
        if channel in ('SMS', 'BOTH') and not _is_opted_out(student, 'SMS'):
            for _name, phone in contacts(student, 'SMS'):
                send_sms(phone, text)
        if channel in ('EMAIL', 'BOTH') and not _is_opted_out(student, 'EMAIL'):
            for _name, email in contacts(student, 'EMAIL'):
                send_email(email, f'Absence today — {student.full_name}',
                           f'<p>{text}</p>', student)


# ─────────────────────────────────────────────────────────────────────────────
# Reasons for absence
# ─────────────────────────────────────────────────────────────────────────────

def give_reason(student, day, reason, note='', by='PARENT', user=None):
    """
    Record why a child was (or will be) absent. A parent's reason waits for
    the school to accept it; a reason entered by staff is accepted at once.
    A reason given in advance creates the absence mark, so the morning alert
    is not sent.
    """
    if reason not in dict(ABSENCE_REASONS):
        raise AttendanceError('Choose a reason.')
    today = timezone.localdate()
    if day > today + timedelta(days=30):
        raise AttendanceError('You can tell the school up to 30 days ahead.')
    if day < today - timedelta(days=60):
        raise AttendanceError('That is too long ago to explain here — please contact the school.')
    if not student.class_assigned_id:
        raise AttendanceError('The student has no class yet.')
    mark = Attendance.objects.filter(tenant_id=student.tenant_id, student=student, date=day,
                                     subject__isnull=True).first()
    if mark and mark.status in CAME and day <= today:
        raise AttendanceError(f'The register shows {student.full_name} was present that day.')
    if mark is None:
        mark = Attendance(tenant_id=student.tenant_id, student=student,
                          school_class_id=student.class_assigned_id, date=day, status='A')
    mark.absence_reason = reason
    mark.reason_note = (note or '').strip()[:255]
    mark.reason_from = by
    mark.excused = 'EXCUSED' if by == 'STAFF' else 'PENDING'
    mark.save()
    return mark


def review_reason(mark, accept):
    if not mark.absence_reason:
        raise AttendanceError('No reason has been given for that absence.')
    mark.excused = 'EXCUSED' if accept else 'UNEXCUSED'
    mark.save(update_fields=['excused'])
    return mark


def unexplained_absences(student, days=60):
    since = timezone.localdate() - timedelta(days=days)
    return list(Attendance.objects.filter(tenant_id=student.tenant_id, student=student,
                                          status='A', subject__isnull=True, date__gte=since,
                                          absence_reason='').order_by('-date'))


# ─────────────────────────────────────────────────────────────────────────────
# Children missing too much school
# ─────────────────────────────────────────────────────────────────────────────

def _streak(marks):
    """Longest run of consecutive recorded school days absent, ending most recently."""
    current = 0
    for day in sorted(marks, reverse=True):
        if marks[day].status == 'A' and marks[day].excused != 'EXCUSED':
            current += 1
        else:
            break
    return current


def needing_follow_up(tenant, term):
    """
    Students on the roll whose attendance this term is below the school's
    threshold, or who are absent several school days running right now.
    Excused absences still count towards the rate (the child still missed
    school) but not towards the current streak.
    """
    cfg = settings_for(tenant)
    start, end = _term_range(term)
    if not start:
        return []
    out = []
    roll = list(Student.objects.filter(tenant=tenant, status__in=ENROLLED_STATUSES).select_related('class_assigned'))
    all_marks = daily_marks_for(roll, start, end)
    for s in roll:
        marks = all_marks.get(s.pk) or {}
        if not marks:
            continue
        present, _absent = tally(marks.values())
        rate = round(100 * present / len(marks))
        streak = _streak(marks)
        reasons = []
        if rate < cfg.chronic_rate:
            reasons.append(f'{rate}% attendance this term')
        if streak >= cfg.chronic_streak:
            reasons.append(f'absent {streak} school days running')
        if reasons:
            out.append({'student': s, 'rate': rate, 'streak': streak, 'days': len(marks),
                        'absent': num(len(marks) - present), 'reasons': reasons})
    return sorted(out, key=lambda r: (r['rate'], -r['streak']))


# ─────────────────────────────────────────────────────────────────────────────
# Heatmaps
# ─────────────────────────────────────────────────────────────────────────────

def _weeks(start, end):
    """Monday-aligned weeks of school days (Mon–Fri) between two dates."""
    day = start - timedelta(days=start.weekday())
    weeks = []
    while day <= end:
        weeks.append([day + timedelta(days=i) for i in range(5)])
        day += timedelta(days=7)
    return weeks


def student_heatmap(student, start, end):
    marks = daily_marks(student, start, end)
    weeks = []
    for week in _weeks(start, end):
        row = []
        for d in week:
            m = marks.get(d)
            if d < start or d > end:
                state = 'out'
            elif m is None:
                state = 'none'
            elif m.status == 'A':
                state = 'excused' if m.excused == 'EXCUSED' else 'absent'
            elif m.status == HALF:
                state = 'half'
            else:
                state = 'late' if m.minutes_late else 'present'
            row.append({'date': d, 'state': state,
                        'title': f"{d:%a %d %b}: " + {'present': 'present', 'late': f'late ({m.minutes_late} min)' if m else '',
                                                      'absent': 'absent', 'excused': 'absent (excused)',
                                                      'half': 'half day' + (f' (went home {m.left_at:%-I:%M %p})' if m and m.left_at else ''),
                                                      'none': 'not marked', 'out': ''}[state]})
        weeks.append(row)
    return weeks


def class_heatmap(school_class, start, end):
    """Each school day's presence rate for the class, as a calendar."""
    rows = (Attendance.objects.filter(school_class=school_class, date__gte=start, date__lte=end,
                                      subject__isnull=True)
            .values('date').annotate(p=Count('id', filter=Q(status='P')), h=Count('id', filter=Q(status=HALF)),
                                     n=Count('id')))
    rate = {r['date']: round(100 * (r['p'] + r['h'] / 2) / r['n']) for r in rows if r['n']}
    weeks = []
    for week in _weeks(start, end):
        row = []
        for d in week:
            r = rate.get(d)
            if d < start or d > end:
                level = 'out'
            elif r is None:
                level = 'none'
            else:
                level = 'l4' if r >= 95 else 'l3' if r >= 85 else 'l2' if r >= 70 else 'l1'
            row.append({'date': d, 'level': level, 'rate': r,
                        'title': f"{d:%a %d %b}: " + (f'{r}% present' if r is not None else 'not marked')})
        weeks.append(row)
    return weeks, (round(sum(rate.values()) / len(rate)) if rate else None)


# ─────────────────────────────────────────────────────────────────────────────
# Attendance certificates
# ─────────────────────────────────────────────────────────────────────────────

CERT_SALT = 'attendance-certificate'


def certificate(student, start, end, purpose=''):
    """Figures and a tamper-proof reference for a printable attendance certificate."""
    from django.core import signing
    if end < start:
        raise AttendanceError('The period cannot end before it starts.')
    end = min(end, timezone.localdate())
    marks = daily_marks(student, start, end)
    present, absent = tally(marks.values())
    excused = sum(1 for m in marks.values() if m.status == 'A' and m.excused == 'EXCUSED')
    days = num(present + absent)
    if not days:
        raise AttendanceError('No attendance was recorded for this student in that period.')
    ref = signing.dumps({'s': student.id, 't': str(student.tenant_id), 'a': start.isoformat(),
                         'b': end.isoformat(), 'i': timezone.localdate().isoformat()},
                        salt=CERT_SALT, compress=True)
    return {'student': student, 'start': start, 'end': end, 'present': present, 'absent': absent,
            'excused': excused, 'days': days, 'rate': round(100 * present / days),
            'purpose': (purpose or '').strip()[:120], 'reference': ref,
            'issued_on': timezone.localdate()}


def verify_certificate(reference, tenant):
    """Recompute a certificate from its reference; None if forged or from another school."""
    from django.core import signing
    try:
        data = signing.loads(reference, salt=CERT_SALT)
    except signing.BadSignature:
        return None
    if data.get('t') != str(tenant.id):
        return None
    student = Student.objects.filter(tenant=tenant, pk=data.get('s')).first()
    if not student:
        return None
    result = certificate(student, date.fromisoformat(data['a']), date.fromisoformat(data['b']))
    result['issued_on'] = date.fromisoformat(data['i'])
    return result


# ─────────────────────────────────────────────────────────────────────────────
# Attendance sessions (morning, afternoon, Islamiyya…)
# ─────────────────────────────────────────────────────────────────────────────

class SessionError(ValueError):
    pass


def _clock(value, label):
    from datetime import time as _time
    try:
        hh, mm = (int(x) for x in (value or '').split(':')[:2])
        return _time(hh, mm)
    except (TypeError, ValueError):
        raise SessionError(f'Enter the {label} time like 07:40.')


def save_session(tenant, data, session=None):
    """Add a session, or change one. Returns it."""
    from .models import AttendanceSession
    name = ' '.join((data.get('name') or '').split())[:60]
    if not name:
        raise SessionError('Give the session a name, e.g. "Morning session".')
    starts, ends = _clock(data.get('starts_at'), 'resumption'), _clock(data.get('ends_at'), 'closing')
    if ends <= starts:
        raise SessionError(f'{name}: the closing time must be after the resumption time.')
    clash = AttendanceSession.objects.filter(tenant=tenant, name__iexact=name)
    if session is not None:
        clash = clash.exclude(pk=session.pk)
    if clash.exists():
        raise SessionError(f'There is already a session called "{name}".')
    session = session or AttendanceSession(tenant=tenant,
                                           order=AttendanceSession.objects.filter(tenant=tenant).count())
    session.name, session.starts_at, session.ends_at = name, starts, ends
    session.save()
    return session


def assign_sessions(tenant, data):
    """Which session each class and each member of staff follows (from the settings form). Returns the count changed."""
    from .models import AttendanceSession, Class, Staff
    sessions = {str(s.pk): s for s in AttendanceSession.objects.filter(tenant=tenant)}
    changed = 0
    for model, prefix in ((Class, 'class_'), (Staff, 'staff_')):
        for obj in model.objects.filter(tenant=tenant):
            key = f'{prefix}{obj.pk}'
            if key not in data:
                continue
            chosen = sessions.get(data.get(key) or '')
            if obj.attendance_session_id != (chosen.pk if chosen else None):
                model.objects.filter(pk=obj.pk).update(attendance_session=chosen)
                changed += 1
    return changed
