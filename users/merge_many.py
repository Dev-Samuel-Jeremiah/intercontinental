"""
"Merge as one child" from the student list: several records the office has ticked as the same child become one
child. Within one section the records are merged (the child was entered twice there); records in different sections
are linked, so the child keeps each section (Islamiyya and the day school, say) on one account and one family login.
No score is ever removed: a subject scored on both merged records keeps the kept record's score, and the other score
stays on the record marked Duplicate.
"""
from django.db import transaction

from . import enrolments, identity
from . import merge as M
from .models import Student


class PlanError(ValueError):
    pass


def _section_key(student):
    from results.sections import section_of
    sec = section_of(student.class_assigned) if student.class_assigned_id else None
    return ('section', sec.pk) if sec else ('class', student.class_assigned_id)


def _section_name(student):
    return enrolments.label(student)


def _usual(student):
    """How much the family uses a record: signed in, then what it holds, then the older record."""
    return (bool(student.user_id and student.user.last_login), sum(M.holdings(student).values()), -student.pk)


def records(tenant, ids):
    ids = [int(i) for i in ids if str(i).isdigit()]
    rows = list(Student.objects.filter(tenant=tenant, pk__in=ids, merged_into__isnull=True)
                .exclude(status='Duplicate').select_related('class_assigned', 'user').order_by('pk'))
    if len(rows) < 2:
        raise PlanError('Tick at least two records of the same child (records already merged are left out).')
    return rows


def plan(rows, keep=None):
    """[{'label', 'keep', 'merge': [records], 'conflicts': {pk: n}}] — one group per section. `keep` is
    {section key: chosen record pk}; otherwise the record the family uses most is kept."""
    keep = keep or {}
    groups = {}
    for s in rows:
        groups.setdefault(_section_key(s), []).append(s)
    out = []
    for key, members in groups.items():
        chosen = next((s for s in members if keep.get(key) == s.pk), None) or max(members, key=_usual)
        others = [s for s in members if s.pk != chosen.pk]
        out.append({'key': key, 'key_str': f'{key[0]}-{key[1]}', 'label': _section_name(chosen), 'keep': chosen,
                    'members': members, 'merge': others,
                    'conflicts': {o.pk: len(M.result_conflicts(chosen, o)) for o in others}})
    out.sort(key=lambda g: g['keep'].pk)
    return out


def names_differ(rows):
    return len({identity.name_key(s.full_name) for s in rows}) > 1


@transaction.atomic
def apply(rows, groups, by=None):
    """Merge within each section, then link the sections. Returns (merged, linked)."""
    merged = linked = 0
    keepers = []
    for g in groups:
        for other in g['merge']:
            M.merge(g['keep'], other, by)
            merged += 1
        keepers.append(g['keep'])
    for s in keepers[1:]:
        same_child = enrolments.group(s, on_roll=False)[0].pk == enrolments.group(keepers[0], on_roll=False)[0].pk
        enrolments.link(keepers[0], s, by)
        linked += not same_child
    return merged, linked
