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
COUNTED = (ProgressReport.APPROVED,)          # open day uses the reports the heads of department approved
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
def save(report, data, submit=False, user=None):
    """Save every learner's line from the posted form (rating_<id>, progress_<id>, conduct_<id>, target_<id>).
    Submitting sends it to the head of department (or, with none, straight to quality assurance)."""
    if report.status == ProgressReport.APPROVED:
        raise ProgressError('Your head of department has approved this report; it can no longer be changed.')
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
        report.submitted_at = timezone.now()
        report.hod = hod_for(report)
        report.hod_comment = ''
        if report.hod is None:                     # no head of department for this subject: straight to QA
            report.status, report.forwarded_at = ProgressReport.APPROVED, timezone.now()
        else:
            report.status = ProgressReport.SUBMITTED
    report.save()
    if submit:
        _tell_submitted(report, user)
    return report


# ── Heads of department ─────────────────────────────────────────────────────

def hod_for(report):
    """The head of department of the report's subject (not the teacher themselves), or None."""
    if report.subject_id is None:
        return None
    from curriculum.models import Department
    d = (Department.objects.filter(subjects=report.subject_id, hod__isnull=False)
         .exclude(hod_id=report.teacher_id).select_related('hod').first())
    return d.hod if d else None


def hod_subject_ids(staff):
    from curriculum.models import Department
    return set(Department.objects.filter(hod=staff).values_list('subjects', flat=True)) - {None}


def may_review(user, report):
    from users.views_profile import can_manage
    from . import services as svc
    me = svc.staff_of(user)
    if me is not None and report.teacher_id == me.pk:
        return False
    if me is not None and (report.hod_id == me.pk or (report.subject_id and report.subject_id in hod_subject_ids(me))):
        return True
    return can_manage(user)


def hod_queue(staff):
    from django.db.models import Q
    subjects = hod_subject_ids(staff)
    qs = (ProgressReport.objects.filter(Q(hod=staff) | Q(subject_id__in=subjects))
          .exclude(teacher=staff).select_related('teacher', 'school_class', 'subject', 'term'))
    return (list(qs.filter(status=ProgressReport.SUBMITTED).order_by('submitted_at')),
            list(qs.filter(status__in=(ProgressReport.APPROVED, ProgressReport.RETURNED), reviewed_at__isnull=False)
                 .order_by('-reviewed_at')[:20]))


def sectional_heads(tenant):
    """Who a head of department can send an approved report to: the heads of the school's sections."""
    order = {r: i for i, r in enumerate(Staff.LEADERSHIP_ROLES)}
    return sorted(Staff.objects.filter(tenant=tenant, role__in=Staff.LEADERSHIP_ROLES, user__is_active=True),
                  key=lambda s: (order.get(s.role, 9), s.full_name))


@transaction.atomic
def review(report, user, approve, comment='', recipients=()):
    """Approve (and send to the chosen sectional heads and quality assurance) or send back to the teacher."""
    from . import services as svc
    if report.status != ProgressReport.SUBMITTED:
        raise ProgressError('This report is not waiting for review.')
    if not may_review(user, report):
        raise ProgressError("Only the subject's head of department can review this report.")
    comment = (comment or '').strip()
    report.reviewed_at = timezone.now()
    report.hod = report.hod or svc.staff_of(user)
    report.hod_comment = comment[:2000]
    if approve:
        report.status, report.forwarded_at = ProgressReport.APPROVED, timezone.now()
        report.save()
        heads = [s for s in sectional_heads(report.tenant) if s.pk in set(recipients)]
        report.forwarded_to.set(heads)
        _tell_forwarded(report, user)
    else:
        if not comment:
            raise ProgressError('Say what the teacher should correct.')
        report.status = ProgressReport.RETURNED
        report.save()
        _tell(report.teacher, f'{report.label}: progress report sent back',
              comment[:200], report, user)
    return report


def inbox(user):
    """Approved reports for this person: quality assurance and administrators see all; a sectional head sees
    those sent to them."""
    from . import services as svc
    qs = (ProgressReport.objects.filter(status=ProgressReport.APPROVED)
          .select_related('teacher', 'school_class', 'subject', 'term', 'hod').order_by('-forwarded_at'))
    if svc.is_qa(user) and (getattr(user, 'is_superuser', False) or getattr(svc.staff_of(user), 'role', '') in ('QA', 'ADMIN')):
        return qs
    me = svc.staff_of(user)
    return qs.filter(forwarded_to=me) if me is not None else qs.none()


def _tell(staff, title, body, report, actor):
    from django.urls import reverse
    from . import services as svc
    if staff is not None and staff.user_id:
        svc.tell(staff.user, title, body, reverse('quality:progress_view', args=[report.pk]), actor)


def _tell_submitted(report, actor):
    from .reports import qa_officers
    if report.status == ProgressReport.SUBMITTED:
        _tell(report.hod, f'Progress report to review: {report.label}',
              f'{report.teacher.full_name} · fortnight {report.fortnight}', report, actor)
    else:
        for qa in qa_officers(report.tenant):
            _tell(qa, f'Progress report received: {report.label}',
                  f'{report.teacher.full_name} · fortnight {report.fortnight}', report, actor)


def _tell_forwarded(report, actor):
    from .reports import qa_officers
    _tell(report.teacher, f'{report.label}: progress report approved', report.hod_comment[:200] or
          'Your head of department approved it.', report, actor)
    people = {s.pk: s for s in list(report.forwarded_to.all()) + list(qa_officers(report.tenant))}
    for person in people.values():
        _tell(person, f'Progress report approved: {report.label}',
              f'{report.teacher.full_name} · fortnight {report.fortnight} · approved by '
              f'{report.hod.full_name if report.hod else "the HOD"}', report, actor)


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
            state = ('done' if r.status == ProgressReport.APPROVED else 'hod' if r.status == ProgressReport.SUBMITTED
                     else 'started') if r else 'missing'
            rows.append({'teacher': t, 'cls': c, 'subject': s, 'report': r, 'state': state})
    counts = {k: sum(1 for r in rows if r['state'] == k) for k in ('done', 'hod', 'started', 'missing')}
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
    entries = (ProgressEntry.objects.filter(student=student, report__term=term, report__status__in=COUNTED)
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
                                                     report__status__in=COUNTED)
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
