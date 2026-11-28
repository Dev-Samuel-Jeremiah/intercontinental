"""
2-weekly learner progress.

The term is split into fortnights from the Monday of its first week. Every fortnight each teacher records, for every
class and subject they teach (and form teachers for their whole class), how each learner is doing: a rating
(excellent / good / fair / needs support), a line on their progress, their attitude, and the next step.

Quality assurance tracks who has submitted, and prepares each learner's report for parents on open day from all the
fortnights: every teacher's comments, the rating trend, and quality assurance's own summary.
"""
from collections import OrderedDict, defaultdict
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from users.models import ENROLLED_STATUSES, Class, Staff, StaffSubjectClass, Student, Subject

from .models import RATINGS, OpenDayReport, ProgressEntry, ProgressReport

POINTS = {'EXCELLENT': 4, 'GOOD': 3, 'FAIR': 2, 'SUPPORT': 1}
LABELS = dict(RATINGS)


class ProgressError(ValueError):
    pass


# ── Fortnights ──────────────────────────────────────────────────────────────

def fortnights(term):
    """[(n, starts (Monday), ends (Friday of the second week))] for the term."""
    if not term or not term.start_date:
        return []
    first = term.start_date - timedelta(days=term.start_date.weekday())
    last = term.end_date or term.start_date + timedelta(weeks=13)
    out, n, day = [], 1, first
    while day <= last:
        out.append((n, day, day + timedelta(days=11)))
        n, day = n + 1, day + timedelta(days=14)
    return out


def current_fortnight(term, today=None):
    today = today or timezone.localdate()
    spans = fortnights(term)
    for n, a, b in spans:
        if a <= today <= b + timedelta(days=2):
            return n
    if spans and today > spans[-1][2]:
        return spans[-1][0]
    return spans[0][0] if spans else 1


def span(term, n):
    return next(((a, b) for i, a, b in fortnights(term) if i == n), (None, None))


# ── Who writes what ─────────────────────────────────────────────────────────

def pairs_for(staff):
    """[(class, subject or None)] a teacher reports on: each class and subject they teach, and their form classes."""
    if staff is None:
        return []
    out = OrderedDict()
    for p in (StaffSubjectClass.objects.filter(staff=staff).select_related('school_class', 'subject')
              .order_by('school_class__name', 'subject__name')):
        out[(p.school_class_id, p.subject_id)] = (p.school_class, p.subject)
    for c in Class.objects.filter(form_teachers=staff).order_by('name'):
        out.setdefault((c.pk, None), (c, None))
    return list(out.values())


def may_write(staff, school_class, subject):
    return any(c.pk == school_class.pk and ((s is None and subject is None) or (s and subject and s.pk == subject.pk))
               for c, s in pairs_for(staff))


def learners(school_class):
    return list(Student.objects.filter(class_assigned=school_class, status__in=ENROLLED_STATUSES).order_by('full_name'))


def report_for(staff, school_class, subject, term, n, create=False):
    found = ProgressReport.objects.filter(teacher=staff, school_class=school_class, subject=subject, term=term,
                                          fortnight=n).first()
    if found or not create:
        return found
    a, b = span(term, n)
    if a is None:
        raise ProgressError('That fortnight is not in the term.')
    return ProgressReport.objects.create(tenant_id=staff.tenant_id, teacher=staff, school_class=school_class,
                                         subject=subject, term=term, fortnight=n, starts=a, ends=b)


def previous_entries(staff, school_class, subject, term, n):
    """The last fortnight's entries ({student id: entry}), to start from."""
    prev = (ProgressReport.objects.filter(teacher=staff, school_class=school_class, subject=subject, term=term,
                                          fortnight__lt=n).order_by('-fortnight').first())
    return {e.student_id: e for e in prev.entries.all()} if prev else {}


@transaction.atomic
def save(report, data, submit=False):
    """Save every learner's line from the posted form (rating_<id>, progress_<id>, conduct_<id>, target_<id>)."""
    students = learners(report.school_class)
    missing = []
    for s in students:
        rating = data.get(f'rating_{s.pk}') or ''
        rating = rating if rating in LABELS else ''
        fields = {'rating': rating, 'progress': (data.get(f'progress_{s.pk}') or '').strip()[:300],
                  'conduct': (data.get(f'conduct_{s.pk}') or '').strip()[:200],
                  'target': (data.get(f'target_{s.pk}') or '').strip()[:200]}
        if submit and not rating:
            missing.append(s.full_name)
        ProgressEntry.objects.update_or_create(tenant_id=report.tenant_id, report=report, student=s, defaults=fields)
    report.note = (data.get('note') or '').strip()
    if submit:
        if missing:
            raise ProgressError(f'Rate every learner before submitting — {len(missing)} not rated yet '
                                f'({", ".join(missing[:4])}{"…" if len(missing) > 4 else ""}). Your work is saved.')
        report.status, report.submitted_at = ProgressReport.SUBMITTED, timezone.now()
    report.save()
    return report


# ── Quality assurance: who has submitted ────────────────────────────────────

def tracker(tenant, term, n):
    """Every teacher's classes for the fortnight: submitted / started / not started."""
    reports = {(r.teacher_id, r.school_class_id, r.subject_id): r for r in
               ProgressReport.objects.filter(tenant=tenant, term=term, fortnight=n)}
    rows = []
    teachers = Staff.objects.filter(tenant=tenant, role__in=Staff.TEACHING_ROLES, user__is_active=True).order_by('full_name')
    for t in teachers:
        for c, s in pairs_for(t):
            r = reports.get((t.pk, c.pk, s.pk if s else None))
            rows.append({'teacher': t, 'cls': c, 'subject': s, 'report': r,
                         'state': 'done' if r and r.status == ProgressReport.SUBMITTED else 'started' if r else 'missing'})
    counts = {k: sum(1 for r in rows if r['state'] == k) for k in ('done', 'started', 'missing')}
    counts['total'] = len(rows)
    counts['rate'] = round(100 * counts['done'] / len(rows)) if rows else None
    return rows, counts


# ── Open day ────────────────────────────────────────────────────────────────

def trend(points):
    """'up', 'down' or 'steady' from the first half of the term to the second."""
    if len(points) < 2:
        return ''
    half = len(points) // 2
    a, b = sum(points[:half]) / half, sum(points[half:]) / (len(points) - half)
    return 'up' if b - a >= .5 else 'down' if a - b >= .5 else 'steady'


def learner_record(student, term):
    """Everything the teachers wrote about a learner this term, by subject, and the overall picture."""
    entries = (ProgressEntry.objects.filter(student=student, report__term=term, report__status=ProgressReport.SUBMITTED)
               .select_related('report__subject', 'report__teacher').order_by('report__fortnight'))
    by_subject = OrderedDict()
    points_by_fortnight = defaultdict(list)
    for e in entries:
        key = e.report.subject.name if e.report.subject_id else 'Form teacher'
        by_subject.setdefault(key, []).append(e)
        if e.rating:
            points_by_fortnight[e.report.fortnight].append(POINTS[e.rating])
    subjects = []
    for name, items in sorted(by_subject.items(), key=lambda kv: (kv[0] == 'Form teacher', kv[0])):
        pts = [POINTS[e.rating] for e in items if e.rating]
        latest = items[-1]
        subjects.append({'name': name, 'teacher': latest.report.teacher.full_name, 'entries': items, 'latest': latest,
                         'average': round(sum(pts) / len(pts), 1) if pts else None, 'trend': trend(pts)})
    series = [round(sum(v) / len(v), 2) for _k, v in sorted(points_by_fortnight.items())]
    overall = round(sum(series) / len(series), 1) if series else None
    return {'subjects': subjects, 'series': series, 'overall': overall, 'overall_label': band(overall),
            'trend': trend(series), 'count': len(entries)}


def band(avg):
    if avg is None:
        return ''
    return 'Excellent' if avg >= 3.5 else 'Good' if avg >= 2.75 else 'Fair' if avg >= 2 else 'Needs support'


def class_overview(school_class, term):
    """Each learner with their overall rating and whether quality assurance has written their open-day report."""
    students = learners(school_class)
    points = defaultdict(list)
    for sid, rating in (ProgressEntry.objects.filter(student__in=students, report__term=term,
                                                     report__status=ProgressReport.SUBMITTED)
                        .exclude(rating='').values_list('student_id', 'rating')):
        points[sid].append(POINTS[rating])
    reports = {r.student_id: r for r in OpenDayReport.objects.filter(student__in=students, term=term)}
    rows = []
    for s in students:
        pts = points.get(s.pk, [])
        avg = round(sum(pts) / len(pts), 1) if pts else None
        rows.append({'student': s, 'entries': len(pts), 'average': avg, 'label': band(avg), 'report': reports.get(s.pk)})
    return rows


def save_open_day(student, term, data, user):
    report, _ = OpenDayReport.objects.get_or_create(tenant_id=student.tenant_id, student=student, term=term)
    report.summary = (data.get('summary') or '').strip()
    report.strengths = (data.get('strengths') or '').strip()
    report.to_improve = (data.get('to_improve') or '').strip()
    report.prepared_by = user
    report.save()
    return report


def share(reports, user):
    """Share open-day reports with the parents (their notification bell, and the report on the portal)."""
    from django.urls import reverse
    from notifications import services as notes
    n = 0
    for r in reports:
        if not r.shared_at:
            r.shared_at = timezone.now()
            r.save(update_fields=['shared_at'])
        first = r.student.full_name.split(' ')[0].title()
        notes.to_family(r.student, 'report', f"{first}'s progress report for open day",
                        body='See how your child is doing in each subject this term.',
                        url=reverse('quality:open_day_family'), icon='graph-up', actor=user,
                        dedupe=f'open-day-{r.pk}')
        n += 1
    return n


def subjects_taught(school_class):
    return Subject.objects.filter(pk__in=StaffSubjectClass.objects.filter(school_class=school_class)
                                  .values('subject_id')).order_by('name')
