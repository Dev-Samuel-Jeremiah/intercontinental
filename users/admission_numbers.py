"""
users/admission_numbers.py
──────────────────────────
Admission numbers in the school's own format (Admissions → Admission settings, e.g.
ISK/2026/0042). They are made automatically when a student is registered without one,
can still be typed by hand, and students registered earlier can be given numbers in the
format from the Admission Numbers page.

A student signs in with their admission number, and so do their parents, so a new number
means a new sign-in name; passwords stay the same.
"""
import re

from django.db import transaction

from .models import Student


class NumberError(ValueError):
    pass


def _settings(tenant):
    from admissions.services import get_settings
    return get_settings(tenant)


def _values(tenant, settings_obj, school_class=None):
    from datetime import date
    from admissions.services import _initials
    today = date.today()
    return {'prefix': settings_obj.number_prefix or _initials(getattr(tenant, 'name', '')),
            'year': today.year, 'short_year': str(today.year)[-2:],
            'class': (getattr(school_class, 'name', '') or '').replace(' ', '').upper()}


def _render(settings_obj, values, seq):
    try:
        return settings_obj.number_format.format(seq=seq, **values)
    except (KeyError, ValueError, IndexError):
        return f"{values['prefix']}/{values['year']}/{seq:04d}"


def peek(tenant, school_class=None):
    """The next free number in the school's format, without using it up (for the Generate button)."""
    settings_obj = _settings(tenant)
    values = _values(tenant, settings_obj, school_class)
    taken = {n.lower() for n in Student.objects.filter(tenant=tenant).values_list('admission_number', flat=True)}
    seq = settings_obj.next_number
    for _ in range(5000):
        number = _render(settings_obj, values, seq)
        if number.lower() not in taken:
            return number
        seq += 1
    raise NumberError('Could not find a free admission number.')  # pragma: no cover


def reserve(tenant, school_class=None):
    """The next free number in the school's format, used up so nobody else gets it."""
    from admissions.services import build_admission_number
    return build_admission_number(tenant, school_class)


def claim(tenant, number, school_class=None):
    """A number typed or generated on the form: if it is the next one in the format, use it up too,
    so the following registration does not offer it again."""
    if number and number.lower() == peek(tenant, school_class).lower():
        return reserve(tenant, school_class)
    return number


def format_pattern(tenant):
    """A pattern that numbers in the school's format match (any year, class or sequence)."""
    settings_obj = _settings(tenant)
    prefix = re.escape(_values(tenant, settings_obj)['prefix'])
    fmt = settings_obj.number_format
    parts, pos = [], 0
    for m in re.finditer(r'\{(\w+)(?::[^}]*)?\}', fmt):
        parts.append(re.escape(fmt[pos:m.start()]))
        parts.append({'prefix': prefix, 'year': r'\d{4}', 'short_year': r'\d{2}', 'class': r'[A-Z0-9]*',
                      'seq': r'\d+'}.get(m.group(1), r'.+?'))
        pos = m.end()
    parts.append(re.escape(fmt[pos:]))
    return re.compile('^' + ''.join(parts) + '$', re.I)


def in_format(tenant, number, pattern=None):
    return bool((pattern or format_pattern(tenant)).match(number or ''))


def check_free(tenant, number, student=None):
    number = (number or '').strip()
    if not number:
        return ''
    if len(number) > 30:
        raise NumberError('An admission number can have at most 30 characters.')
    clash = Student.objects.filter(tenant=tenant, admission_number__iexact=number)
    if student is not None:
        clash = clash.exclude(pk=student.pk)
    other = clash.first()
    if other:
        raise NumberError(f'{other.admission_number} already belongs to {other.full_name}.')
    return number


def set_number(student, number, by=None, request=None):
    """Give one student a new admission number, keep their sign-in name in step, and note it in the
    audit trail."""
    from security import services as svc
    from .models import User
    old = student.admission_number
    if number == old:
        return old
    student.admission_number = number
    student.save(update_fields=['admission_number'])
    user = student.user
    if user and user.username == old and not User.objects.filter(username=number).exclude(pk=user.pk).exists():
        user.username = number
        user.save(update_fields=['username'])
    svc.log_event('STUDENT', f'Admission number of {student.full_name} changed: {old} → {number}',
                  request=request, user=by, obj=student, changes={'admission_number': [old, number]})
    return old


def renumber(tenant, students, by=None, request=None):
    """New numbers in the school's format for these students, in class and name order.
    Returns [(student, old, new)]."""
    done = []
    with transaction.atomic():
        for s in sorted(students, key=lambda s: (getattr(s.class_assigned, 'name', '') or '~', s.full_name.lower())):
            new = reserve(tenant, s.class_assigned)
            old = set_number(s, new, by=by, request=request)
            done.append((s, old, new))
    return done


def renumber_all(tenant, by=None, request=None):
    """Every student gets a new number in the school's format, from 1 upwards in the order they were
    registered (INT/0001, INT/0002, …). Applicants admitted later carry on from the next number.
    Returns [(student, old, new)]."""
    from security import services as svc
    from .models import User
    settings_obj = _settings(tenant)
    students = list(Student.objects.filter(tenant=tenant).select_related('class_assigned', 'user')
                    .order_by('created_at', 'pk'))
    if not students:
        raise NumberError('There are no students yet.')
    plan = []
    for seq, s in enumerate(students, start=1):
        plan.append((s, s.admission_number, _render(settings_obj, _values(tenant, settings_obj, s.class_assigned), seq)))
    if len({new.lower() for _, _, new in plan}) != len(plan):
        raise NumberError('The admission number format gives two students the same number. '
                          'Add {seq} to the format under Admission settings.')
    with transaction.atomic():
        # First move everyone out of the way, so two students can swap numbers without a clash
        for s, old, _ in plan:
            Student.objects.filter(pk=s.pk).update(admission_number=f'~{s.pk}')
            if s.user_id and s.user.username == old:
                User.objects.filter(pk=s.user_id).update(username=f'~student-{s.pk}')
        for s, old, new in plan:
            Student.objects.filter(pk=s.pk).update(admission_number=new)
            if s.user_id and s.user.username == old:
                username = new if not User.objects.filter(username=new).exclude(pk=s.user_id).exists() else old
                User.objects.filter(pk=s.user_id).update(username=username)
            s.admission_number = new
            if old != new:
                svc.log_event('STUDENT', f'Admission number of {s.full_name} changed: {old} → {new}',
                              request=request, user=by, obj=s, changes={'admission_number': [old, new]})
        settings_obj.next_number = len(plan) + 1
        settings_obj.save(update_fields=['next_number'])
    return plan
