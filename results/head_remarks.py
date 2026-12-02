"""
The head of school's remark on a report sheet, written for the head when they have not written one:
a short line that fits the learner's average (the school's scale: Excellent 80+, Very Good 70+, Good 60+,
Fair 50+, Poor below 50) with the learner's first name, worded differently from learner to learner.

A remark the head has written is never changed. Once written, an automatic remark is saved, so the
same words appear on every copy of the report (and the head can still edit it on Term Results).
"""
import random

BANDS = [
    (80, [
        'An excellent result, keep it up {name}!',
        'Outstanding performance, {name}. Keep shining!',
        'Excellent work, {name}! We are very proud of you.',
        'A brilliant result, {name}. Keep up the good work!',
        'Superb performance, {name}. Keep aiming higher!',
        'An excellent result, {name}. Well done and keep it up!',
    ]),
    (70, [
        'A very good result, keep it up {name}.',
        'Very good performance, {name}. With a little more effort you will reach excellence.',
        'Well done, {name}! A very good result; aim even higher next term.',
        'A commendable result, {name}. Keep working hard.',
        'A very good result, {name}. Keep it up and reach for the top!',
    ]),
    (60, [
        'A good result, you can do better {name}.',
        'Good effort, {name}. With more hard work you will do even better.',
        'A good performance, {name}. Keep pushing yourself.',
        'Good work, {name}. Put in more effort to move up next term.',
    ]),
    (50, [
        'A fair result {name}, please try harder!',
        'A fair performance, {name}. More effort is needed next term.',
        '{name}, this is a fair result. Study harder and you will improve.',
        'A fair result, {name}. We believe you can do much better.',
    ]),
    (0, [
        '{name}, this result is below expectation. Please sit up and work harder.',
        'A weak result, {name}. You need to put in much more effort next term.',
        '{name}, you can do much better. Please take your studies more seriously.',
        'Below average, {name}. With extra effort and support you will improve.',
    ]),
]


def first_name(student):
    words = (student.full_name or '').split()
    return words[0].upper() if words else ''


def remark_for(name, average, rng=random):
    """A remark for this average (0–100) with the learner's first name."""
    for floor, lines in BANDS:
        if average >= floor:
            return rng.choice(lines).format(name=name).replace('  ', ' ').strip()
    return ''


def average_for(student, term, session):
    """The learner's average over the subjects scored so far (the class's subjects, not-offering left out):
    a subject still without a score does not pull the remark down. None when nothing is scored yet."""
    from users.models import ClassSubject
    from .models import TermResult
    if not student.class_assigned_id:
        return None
    subjects = ClassSubject.objects.filter(school_class_id=student.class_assigned_id).values_list('subject_id', flat=True)
    totals = list(TermResult.objects.filter(student=student, term=term, session=session, subject_id__in=subjects,
                                            is_not_offering=False).values_list('total_score', flat=True))
    scored = [t for t in totals if t]
    if not scored:
        return None
    return sum(scored) / len(scored)


def ensure(student, term, session, rng=random):
    """The head's remark for this report: the one written, or a new automatic one (saved). '' with no scores."""
    from .models import HosRemark
    if term is None or session is None:
        return ''
    obj = HosRemark.objects.filter(student=student, term=term, session=session).first()
    if obj and obj.remark.strip():
        return obj.remark
    average = average_for(student, term, session)
    if average is None:
        return ''
    text = remark_for(first_name(student), average, rng)
    if obj:
        obj.remark = text
        obj.save(update_fields=['remark', 'updated_at'])
    else:
        HosRemark.objects.create(tenant_id=student.tenant_id, student=student, term=term, session=session, remark=text)
    return text


def fill(term, session, students=None, rng=random):
    """Write the missing head's remarks for every learner with scores this term. Returns (written, kept, no_scores)."""
    from users.models import ENROLLED_STATUSES, Student
    from .models import HosRemark
    if students is None:
        students = Student.objects.filter(status__in=ENROLLED_STATUSES, class_assigned__isnull=False)
    written = kept = empty = 0
    had = set(HosRemark.objects.filter(term=term, session=session).exclude(remark='')
              .values_list('student_id', flat=True))
    for student in students.select_related('class_assigned'):
        if student.pk in had:
            kept += 1
        elif ensure(student, term, session, rng):
            written += 1
        else:
            empty += 1
    return written, kept, empty
