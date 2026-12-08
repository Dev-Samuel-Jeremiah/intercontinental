"""
One child, two sections. Many learners attend the conventional school and Darunnoor Islamiyya at once. Each section
keeps its own record of the child (class, results, attendance, fees), and the two records are linked as the same
child: `Student.main_record` points every other record at the main one.

The child signs in once (either record's login works) and switches between the sections; the choice is kept in the
session and `request.user.student` follows it everywhere (EnrolmentMiddleware). Parents see the child once, with the
sections to switch between.
"""
from django.db import transaction

from .models import ENROLLED_STATUSES, Student

SESSION_KEY = 'enrolment'


class LinkError(ValueError):
    pass


def main_of(student):
    return student.main_record if student.main_record_id else student


def group(student, on_roll=True):
    """The child's records, main first: [student] when the child is in one section only."""
    if student is None:
        return []
    main = main_of(student)
    others = Student.objects.filter(main_record=main).select_related('class_assigned').order_by('pk')
    if on_roll:
        others = others.filter(status__in=ENROLLED_STATUSES)
    return [main] + [s for s in others if s.pk != main.pk]


def label(student):
    """'Conventional College · JSS 1 COBOL' — the section and class of one record."""
    from results.sections import section_of
    sec = section_of(student.class_assigned) if student.class_assigned_id else None
    cls = student.class_assigned.name if student.class_assigned_id else 'No class'
    return f'{sec.name} · {cls}' if sec else cls


def options(student):
    """[{'student', 'label', 'section', 'current'}] for a child in more than one section, else []."""
    from results.sections import section_of
    records = group(student)
    if len(records) < 2:
        return []
    return [{'student': r, 'label': label(r), 'current': r.pk == student.pk,
             'section': (section_of(r.class_assigned).name if r.class_assigned_id and section_of(r.class_assigned)
                         else (r.class_assigned.name if r.class_assigned_id else 'No class'))}
            for r in records]


def main_record_for(a, b):
    """Which of two records stays the main one: a conventional-school record before an Islamiyya one, else the
    older record."""
    from results.sections import section_of

    def islamiyya(s):
        sec = section_of(s.class_assigned) if s.class_assigned_id else None
        return bool(sec and sec.kind == 'ISLAMIYYA')
    return sorted([a, b], key=lambda s: (islamiyya(s), s.pk))[0]


@transaction.atomic
def link(a, b, by=None):
    """Link two records as the same child. Returns the main record."""
    if a.pk == b.pk:
        raise LinkError('Choose two different records.')
    if a.tenant_id != b.tenant_id:
        raise LinkError('Those records belong to different schools.')
    ga, gb = group(a, on_roll=False), group(b, on_roll=False)
    if ga[0].pk == gb[0].pk:
        return ga[0]                                              # already linked
    main = main_record_for(ga[0], gb[0])
    for s in ga + gb:
        if s.pk == main.pk:
            continue
        s.main_record = main
        # the family is one: the other record takes the main record's parent details where it has none
        changed = ['main_record']
        for f in ('parent_email', 'parent_name', 'parent_phone'):
            if getattr(main, f) and getattr(s, f) != getattr(main, f):
                setattr(s, f, getattr(main, f))
                changed.append(f)
        s.save(update_fields=changed)
    if main.main_record_id:
        main.main_record = None
        main.save(update_fields=['main_record'])
    return main


@transaction.atomic
def unlink(student):
    """Take one record out of its child's group (the main record hands over to the next one)."""
    records = group(student, on_roll=False)
    if len(records) < 2:
        return
    if student.pk == records[0].pk:
        rest = records[1:]
        new_main = rest[0]
        Student.objects.filter(pk__in=[r.pk for r in rest[1:]]).update(main_record=new_main)
        Student.objects.filter(pk=new_main.pk).update(main_record=None)
    else:
        Student.objects.filter(pk=student.pk).update(main_record=None)


def pick(own, wanted_id):
    """The record a signed-in child chose, if it is one of their own; else None."""
    try:
        wanted_id = int(wanted_id)
    except (TypeError, ValueError):
        return None
    return next((r for r in group(own) if r.pk == wanted_id), None)


class EnrolmentMiddleware:
    """A child in two sections sees the one they switched to: `request.user.student` is that record."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, 'user', None)
        session = getattr(request, 'session', None)
        if session is not None and session.get(SESSION_KEY) and getattr(user, 'is_authenticated', False) \
                and getattr(user, 'is_student', False):
            own = user.student
            chosen = pick(own, session.get(SESSION_KEY)) if own is not None else None
            if chosen is None:
                session.pop(SESSION_KEY, None)
            elif chosen.pk != own.pk:
                from tenants.middleware import get_current_tenant
                tenant = get_current_tenant()
                # request.user is a lazy wrapper: the chosen record goes on the real account behind it (setting it
                # on the wrapper would leave `user.student` unchanged and the switch would do nothing)
                real = getattr(user, '_wrapped', user)
                real.__dict__.setdefault('_profiles', {})[('student', getattr(tenant, 'pk', None))] = chosen
        return self.get_response(request)


def context(request):
    """The section switch at the top of a child's pages."""
    user = getattr(request, 'user', None)
    if not (getattr(user, 'is_authenticated', False) and getattr(user, 'is_student', False)):
        return {}
    student = user.student
    if student is None or (not student.main_record_id and not student.linked_records.exists()):
        return {}
    return {'enrolment_switch': options(student)}


def with_linked(students):
    """A family's children with every section record of each child (a queryset)."""
    from django.db.models import Q
    ids = list(students.values_list('pk', flat=True))
    mains = set(students.exclude(main_record__isnull=True).values_list('main_record_id', flat=True))
    return Student.objects.filter(Q(pk__in=ids) | Q(pk__in=mains) | Q(main_record_id__in=set(ids) | mains)) \
        .filter(merged_into__isnull=True)                    # a merged duplicate is never shown as a child


def family_view(children, selected):
    """For a parent's pages: the records to list once per child (`hidden`: the other sections' records of a child
    already listed), and the section switch for the selected child."""
    ids = {c.pk for c in children}
    hidden = {c.pk for c in children if c.main_record_id and c.main_record_id in ids}
    return {'linked_hidden': hidden, 'child_sections': options(selected) if selected else [],
            'shown_child_id': (selected.main_record_id if selected and selected.main_record_id in ids
                               else getattr(selected, 'pk', None))}
