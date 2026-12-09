"""
The head of school's remark on a report sheet, written for the head when they have not written one: the school's
own comment for the learner's average (the Head Teacher's Comments guide):

    A  Excellent  80 - 100   An excellent result. Keep it up.
    B  Very Good  70 - 79    A very good result. Keep it up.
    C  Good       60 - 69    A good result. You can do better.
    D  Fair       50 - 59    A fair result. Try harder.
    E  Poor        0 - 49    Below average. Please sit up.

A remark the head has written is never changed. Once written, an automatic remark is saved, so the
same words appear on every copy of the report (and the head can still edit it on Term Results).
"""
import re

BANDS = [
    (80, 'A', 'Excellent', 'An excellent result. Keep it up.'),
    (70, 'B', 'Very Good', 'A very good result. Keep it up.'),
    (60, 'C', 'Good', 'A good result. You can do better.'),
    (50, 'D', 'Fair', 'A fair result. Try harder.'),
    (0, 'E', 'Poor', 'Below average. Please sit up.'),
]

# The automatic wording used before the school's guide (with the learner's first name): recognised so it can be
# brought up to date, while anything the head typed stays as it is.
EARLIER = [
    'An excellent result, keep it up {name}!', 'Outstanding performance, {name}. Keep shining!',
    'Excellent work, {name}! We are very proud of you.', 'A brilliant result, {name}. Keep up the good work!',
    'Superb performance, {name}. Keep aiming higher!', 'An excellent result, {name}. Well done and keep it up!',
    'A very good result, keep it up {name}.',
    'Very good performance, {name}. With a little more effort you will reach excellence.',
    'Well done, {name}! A very good result; aim even higher next term.',
    'A commendable result, {name}. Keep working hard.', 'A very good result, {name}. Keep it up and reach for the top!',
    'A good result, you can do better {name}.', 'Good effort, {name}. With more hard work you will do even better.',
    'A good performance, {name}. Keep pushing yourself.', 'Good work, {name}. Put in more effort to move up next term.',
    'A fair result {name}, please try harder!', 'A fair performance, {name}. More effort is needed next term.',
    '{name}, this is a fair result. Study harder and you will improve.',
    'A fair result, {name}. We believe you can do much better.',
    '{name}, this result is below expectation. Please sit up and work harder.',
    'A weak result, {name}. You need to put in much more effort next term.',
    '{name}, you can do much better. Please take your studies more seriously.',
    'Below average, {name}. With extra effort and support you will improve.',
]
_EARLIER = [re.compile('^' + re.escape(line).replace(re.escape('{name}'), r"[^\s,.!]*") + '$') for line in EARLIER]


def first_name(student):
    words = (student.full_name or '').split()
    return words[0].upper() if words else ''


def remark_for(name, average, rng=None):
    """The school's comment for this average (0–100). (`name` and `rng` are kept for older callers.)"""
    for floor, _grade, _word, comment in BANDS:
        if average >= floor:
            return comment
    return ''


def is_automatic(text):
    """Was this remark written by the portal (today's comments or the earlier wording), not typed by the head?"""
    text = ' '.join((text or '').split())
    return text in {b[3] for b in BANDS} or any(rx.match(text) for rx in _EARLIER)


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


def ensure(student, term, session, rng=None):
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
    text = remark_for(first_name(student), average)
    if obj:
        obj.remark = text
        obj.save(update_fields=['remark', 'updated_at'])
    else:
        HosRemark.objects.create(tenant_id=student.tenant_id, student=student, term=term, session=session, remark=text)
    return text


def fill(term, session, students=None, rng=None):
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


def refresh(term, session, students=None):
    """Bring the portal's own remarks for a term up to the school's comments (an average may also have changed).
    Remarks the head typed are never touched. Returns (changed, already right, typed by the head)."""
    from .models import HosRemark
    rows = HosRemark.objects.filter(term=term, session=session).exclude(remark='').select_related('student')
    if students is not None:
        rows = rows.filter(student__in=students)
    changed = same = typed = 0
    for obj in rows:
        if not is_automatic(obj.remark):
            typed += 1
            continue
        average = average_for(obj.student, term, session)
        text = remark_for('', average) if average is not None else ''
        if text and text != obj.remark:
            obj.remark = text
            obj.save(update_fields=['remark', 'updated_at'])
            changed += 1
        else:
            same += 1
    return changed, same, typed
