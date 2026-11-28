"""
curriculum/allocation.py
────────────────────────
Who teaches what: the subject × class grid of teacher assignments, the gaps in
it, and each teacher's load.
"""
from collections import Counter, defaultdict

from django.db import transaction

from users.models import Class, ClassSubject, Staff, StaffSubjectClass, Subject

HEAVY_PERIODS = 30       # timetabled periods a week before a teacher is flagged
HEAVY_ALLOCATIONS = 12   # subject-class pairs before a teacher is flagged (no timetable)


def matrix(tenant):
    classes = list(Class.objects.filter(tenant=tenant).order_by('name'))
    offered = set(ClassSubject.objects.filter(tenant=tenant).values_list('subject_id', 'school_class_id'))
    assigned = defaultdict(list)
    for a in StaffSubjectClass.objects.filter(tenant=tenant).select_related('staff'):
        assigned[(a.subject_id, a.school_class_id)].append(a.staff)
    subject_ids = {s for s, _ in offered} | {s for s, _ in assigned}
    subjects = list(Subject.objects.filter(tenant=tenant, id__in=subject_ids).order_by('name'))
    rows, gaps = [], 0
    for subject in subjects:
        cells = []
        for cls in classes:
            key = (subject.id, cls.id)
            teachers = assigned.get(key, [])
            is_offered = key in offered
            if is_offered and not teachers:
                gaps += 1
            cells.append({'school_class': cls, 'offered': is_offered, 'teachers': teachers,
                          'state': ('gap' if is_offered and not teachers else
                                    'extra' if teachers and not is_offered else
                                    'ok' if teachers else 'none')})
        rows.append({'subject': subject, 'cells': cells})
    return {'classes': classes, 'rows': rows, 'gaps': gaps}


def loads(tenant):
    """Each teacher's allocations, classes and timetabled periods a week, heaviest first."""
    from timetable.lessons import published_timetable
    from timetable.models import TimetableSlot
    tt = published_timetable(tenant)
    periods = Counter(TimetableSlot.objects.filter(tenant=tenant, timetable=tt)
                      .values_list('teacher_id', flat=True)) if tt else Counter()
    pairs = defaultdict(list)
    for a in StaffSubjectClass.objects.filter(tenant=tenant).select_related('subject', 'school_class'):
        pairs[a.staff_id].append(a)
    out = []
    for staff in Staff.objects.filter(tenant=tenant, role__in=Staff.TEACHING_ROLES).order_by('full_name'):
        mine = pairs.get(staff.id, [])
        n_periods = periods.get(staff.id, 0)
        heavy = n_periods > HEAVY_PERIODS if tt else len(mine) > HEAVY_ALLOCATIONS
        if not mine and staff.role == 'ADMIN':
            continue  # administrators who don't teach
        out.append({'staff': staff, 'allocations': len(mine), 'periods': n_periods if tt else None,
                    'classes': len({a.school_class_id for a in mine}),
                    'subjects': sorted({a.subject.name for a in mine}),
                    'state': 'heavy' if heavy else 'idle' if not mine else 'ok'})
    out.sort(key=lambda r: (-(r['periods'] or 0), -r['allocations'], r['staff'].full_name))
    return {'rows': out, 'has_timetable': bool(tt)}


@transaction.atomic
def set_teacher(tenant, subject, school_class, staff):
    """Make `staff` the (only) teacher of the subject in that class; None clears it."""
    StaffSubjectClass.objects.filter(tenant=tenant, subject=subject, school_class=school_class) \
        .exclude(staff=staff).delete()
    if staff:
        StaffSubjectClass.objects.get_or_create(tenant=tenant, staff=staff, subject=subject,
                                                school_class=school_class)
        ClassSubject.objects.get_or_create(tenant=tenant, subject=subject, school_class=school_class)


def by_teacher(tenant):
    """Each teacher: their form classes, and the classes they teach with the subjects in each (from Who Teaches
    What), plus timetabled periods a week when there is a published timetable."""
    from timetable.lessons import published_timetable
    from timetable.models import TimetableSlot
    tt = published_timetable(tenant)
    periods = Counter(TimetableSlot.objects.filter(tenant=tenant, timetable=tt)
                      .values_list('teacher_id', flat=True)) if tt else Counter()
    teaching = defaultdict(lambda: defaultdict(list))
    for a in (StaffSubjectClass.objects.filter(tenant=tenant).select_related('subject', 'school_class')
              .order_by('school_class__name', 'subject__name')):
        teaching[a.staff_id][a.school_class].append(a.subject)
    forms = defaultdict(list)
    for cls in Class.objects.filter(tenant=tenant).prefetch_related('form_teachers').order_by('name'):
        for s in cls.form_teachers.all():
            forms[s.pk].append(cls)
    out = []
    for staff in (Staff.objects.filter(tenant=tenant).select_related('user', 'attendance_session')
                  .order_by('full_name')):
        classes = teaching.get(staff.pk, {})
        if not classes and not forms.get(staff.pk) and staff.role not in Staff.TEACHERS:
            continue                                     # office staff who neither teach nor have a form class
        out.append({'staff': staff, 'form_classes': forms.get(staff.pk, []),
                    'classes': [{'school_class': c, 'subjects': subs} for c, subs in classes.items()],
                    'n_classes': len(classes), 'n_subjects': len({s.pk for subs in classes.values() for s in subs}),
                    'periods': periods.get(staff.pk, 0) if tt else None})
    return {'rows': out, 'has_timetable': bool(tt)}


def by_class(tenant):
    """Each class: its form teachers, and every subject it offers with the teacher (or a gap)."""
    offered = defaultdict(set)
    for subject_id, class_id in ClassSubject.objects.filter(tenant=tenant).values_list('subject_id', 'school_class_id'):
        offered[class_id].add(subject_id)
    teachers = defaultdict(list)
    for a in StaffSubjectClass.objects.filter(tenant=tenant).select_related('staff'):
        teachers[(a.school_class_id, a.subject_id)].append(a.staff)
    subjects = {s.pk: s for s in Subject.objects.filter(tenant=tenant)}
    out = []
    for cls in Class.objects.filter(tenant=tenant).prefetch_related('form_teachers').order_by('name'):
        ids = offered.get(cls.pk, set()) | {sid for (cid, sid) in teachers if cid == cls.pk}
        rows = sorted(({'subject': subjects[sid], 'teachers': teachers.get((cls.pk, sid), [])}
                       for sid in ids if sid in subjects), key=lambda r: r['subject'].name)
        out.append({'school_class': cls, 'form_teachers': list(cls.form_teachers.all()), 'subjects': rows,
                    'gaps': sum(1 for r in rows if not r['teachers'])})
    return out
