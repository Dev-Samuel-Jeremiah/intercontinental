"""
Learning the timetable from the lessons teachers actually scanned in (timetable.lesson_tracking).

After about a month of scans, each class's week has a clear pattern: on Mondays at 8:00 JSS 1A has Mathematics with
Mr Ade, and so on. For every class, day and period this works out the subject and teacher that happened most often,
how sure it is (the share of those weeks it happened), and builds an unpublished timetable the administrator opens
in the timetable editor, changes as needed and publishes. A teacher is never placed in two classes at once.

Periods come from the active timetable set-up when it has them; otherwise they are worked out from when lessons
actually started.
"""
from collections import Counter, defaultdict
from datetime import time, timedelta

from django.db import transaction
from django.utils import timezone

from .models import (GeneratedTimetable, LessonCheckIn, TimeSlot, TimetableConfiguration, TimetableSlot)

DAYS = ['MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT']
READY_DAYS = 20          # about a month of school days
SNAP_MINUTES = 15        # a lesson starting up to this early/late still belongs to the period


class LearnError(ValueError):
    pass


def lessons(tenant, weeks=6):
    since = timezone.now() - timedelta(weeks=weeks)
    return list(LessonCheckIn.objects.filter(tenant=tenant, started_at__gte=since)
                .select_related('school_class', 'subject', 'teacher'))


def readiness(tenant, weeks=6):
    rows = lessons(tenant, weeks)
    days = {timezone.localtime(r.started_at).date() for r in rows}
    return {'lessons': len(rows), 'days': len(days), 'classes': len({r.school_class_id for r in rows}),
            'teachers': len({r.teacher_id for r in rows}), 'ready': len(days) >= READY_DAYS,
            'percent': min(100, round(100 * len(days) / READY_DAYS)),
            'first': min(days) if days else None, 'last': max(days) if days else None}


def _minutes(t):
    return t.hour * 60 + t.minute


def infer_periods(rows):
    """[(start, end)] periods worked out from when lessons started (peaks at least 25 minutes apart)."""
    starts = Counter()
    durations = []
    for r in rows:
        local = timezone.localtime(r.started_at)
        starts[5 * round(_minutes(local.time()) / 5)] += 1
        if r.minutes:
            durations.append(r.minutes)
    length = sorted(durations)[len(durations) // 2] if durations else 40
    length = max(25, min(90, length))
    peaks = []
    for minute, n in sorted(starts.items(), key=lambda kv: -kv[1]):
        if n < 2:
            break
        if all(abs(minute - p) >= 25 for p in peaks):
            peaks.append(minute)
    peaks.sort()
    out = []
    for i, p in enumerate(peaks):
        end = min(p + length, peaks[i + 1]) if i + 1 < len(peaks) else p + length
        out.append((time(p // 60, p % 60), time(min(end, 23 * 60 + 59) // 60, min(end, 23 * 60 + 59) % 60)))
    return out


def _slot_for(periods, t):
    """The period a lesson starting at `t` belongs to (or None)."""
    m = _minutes(t)
    for p in periods:
        if _minutes(p.start_time) - SNAP_MINUTES <= m < _minutes(p.end_time):
            return p
    return None


@transaction.atomic
def build(tenant, user=None, weeks=6, config=None):
    """Create an unpublished timetable learned from the scanned lessons. Returns (timetable, report)."""
    rows = lessons(tenant, weeks)
    if not rows:
        raise LearnError('No lessons have been scanned yet. Teachers scan the class QR code as each lesson starts.')
    config = config or TimetableConfiguration.objects.filter(tenant=tenant, is_active=True).first()
    periods = list(config.time_slots.filter(is_break=False).order_by('order', 'start_time')) if config else []
    made_periods = False
    if not periods:
        found = infer_periods(rows)
        if not found:
            raise LearnError('There are not enough lessons yet to work out the periods of the school day.')
        name = f'Learned from lessons {timezone.localtime():%-d %b %Y %H:%M}'
        taken = set(TimetableConfiguration.objects.filter(tenant=tenant, name__startswith=name)
                    .values_list('name', flat=True))
        n = 2
        while name in taken:                          # built twice in the same minute
            name = f'{name.split(" (")[0]} ({n})'
            n += 1
        config = TimetableConfiguration.objects.create(
            tenant=tenant, name=name, is_active=False,
            active_days=sorted({DAYS[timezone.localtime(r.started_at).weekday()] for r in rows
                                if timezone.localtime(r.started_at).weekday() < 6}, key=DAYS.index))
        for i, (a, b) in enumerate(found, 1):
            slot = TimeSlot.objects.create(tenant=tenant, name=f'Period {i}', start_time=a, end_time=b, order=i)
            config.time_slots.add(slot)
            periods.append(slot)
        made_periods = True

    # Count what happened in each class / day / period, and how many of each weekday were seen
    counts = defaultdict(Counter)
    dates_by_day = defaultdict(set)
    unplaced = 0
    for r in rows:
        local = timezone.localtime(r.started_at)
        if local.weekday() > 5:
            continue
        day = DAYS[local.weekday()]
        dates_by_day[day].add(local.date())
        slot = _slot_for(periods, local.time())
        if slot is None:
            unplaced += 1
            continue
        counts[(r.school_class_id, day, slot.pk)][(r.subject_id, r.teacher_id)] += 1

    # Best first: the most regular lessons win when two cells want the same teacher at the same time
    cells = []
    for key, c in counts.items():
        for (subject_id, teacher_id), n in c.most_common():
            cells.append((n, key, subject_id, teacher_id))
    cells.sort(key=lambda x: -x[0])
    taken_cell, busy, chosen, clashes = set(), set(), [], []
    for n, (class_id, day, slot_id), subject_id, teacher_id in cells:
        if (class_id, day, slot_id) in taken_cell:
            continue
        if (teacher_id, day, slot_id) in busy:
            clashes.append((class_id, day, slot_id, subject_id, teacher_id, n))
            continue
        taken_cell.add((class_id, day, slot_id))
        busy.add((teacher_id, day, slot_id))
        weeks_seen = max(1, len(dates_by_day[day]))
        chosen.append((class_id, day, slot_id, subject_id, teacher_id, n, round(100 * n / weeks_seen)))

    tt = GeneratedTimetable.objects.create(
        tenant=tenant, config=config, is_published=False,
        notes=f'Learned from {len(rows)} scanned lessons over the last {weeks} weeks. Check it, change what is '
              f'needed, then publish.')
    TimetableSlot.objects.bulk_create([
        TimetableSlot(tenant=tenant, timetable=tt, school_class_id=c, day=d, time_slot_id=s, subject_id=sub,
                      teacher_id=t) for c, d, s, sub, t, _n, _conf in chosen])
    low = [x for x in chosen if x[6] < 50]
    report = {'lessons': len(rows), 'placed': len(chosen), 'unplaced': unplaced, 'clashes': len(clashes),
              'low_confidence': len(low), 'made_periods': made_periods, 'periods': len(periods),
              'config': config}
    return tt, report
