"""
results/assessment.py
─────────────────────
The school's continuous-assessment template: checking a new structure before
it is saved, and checking scores against it when they are entered.
"""
from django.db.models import Q

from .models import AssessmentScheme, TermResult


class AssessmentError(ValueError):
    pass


PRESETS = {
    'default': ('TRT 10 + Homework 10 + Class participation 10 + Exam 70',
                {'ca1': ('TRT', 10), 'ca2': ('Homework', 10), 'ca3': ('Class Part.', 10),
                 'essay': ('Essay', 0), 'exam': ('Exam', 70)}),
    'two_tests': ('1st test 20 + 2nd test 20 + Exam 60',
                  {'ca1': ('1st Test', 20), 'ca2': ('2nd Test', 20), 'ca3': ('', 0),
                   'essay': ('Essay', 0), 'exam': ('Exam', 60)}),
    'tests_assignment': ('2 tests 10 each + Assignment 10 + Exam 70',
                         {'ca1': ('1st Test', 10), 'ca2': ('2nd Test', 10), 'ca3': ('Assignment', 10),
                          'essay': ('Essay', 0), 'exam': ('Exam', 70)}),
    'waec_style': ('CA 40 (3 parts) + Exam 60',
                   {'ca1': ('1st CA', 15), 'ca2': ('2nd CA', 15), 'ca3': ('Project', 10),
                    'essay': ('Essay', 0), 'exam': ('Exam', 60)}),
    'cbt_theory': ('CA 30 + Objective (CBT) 40 + Theory 30',
                   {'ca1': ('1st CA', 15), 'ca2': ('2nd CA', 15), 'ca3': ('', 0),
                    'essay': ('Theory', 30), 'exam': ('Objective', 40)}),
}


def parse_form(data, kept=None):
    """{column: (label, max)} from posted fields, with clear errors. A column switched Off (no `<key>_on`)
    counts as 0; when `kept` is a dict, the marks typed for Off columns are put in it, to be remembered.
    Without any `<key>_on` fields (older forms), a column is On when its marks are above 0."""
    toggles = any(f'{k}_on' in data for k in AssessmentScheme.COLUMNS) or data.get('toggles') == '1'
    out = {}
    for key in AssessmentScheme.COLUMNS:
        label = (data.get(f'{key}_label') or '').strip()[:24]
        try:
            top = int(data.get(f'{key}_max') or 0)
        except (TypeError, ValueError):
            raise AssessmentError('Maximum marks must be whole numbers.')
        if not 0 <= top <= 100:
            raise AssessmentError('Each column is out of 0 to 100.')
        on = key == 'exam' or (bool(data.get(f'{key}_on')) if toggles else top > 0)
        name = label or AssessmentScheme.DEFAULTS[key][0]
        if on and toggles and not top:
            raise AssessmentError(f'{name} is switched On but has 0 marks. Give it some marks, or switch it Off.')
        if on and top and not label:
            raise AssessmentError('Give every column you use a name.')
        if not on:
            if kept is not None:
                kept[key] = top
            top = 0
        out[key] = (name, top)
    return out


def check(structure):
    total = sum(top for _, top in structure.values())
    if total != 100:
        raise AssessmentError(f'The columns add up to {total}. They must add up to 100.')
    if not structure['exam'][1]:
        raise AssessmentError('The exam column must be used.')
    labels = [label.lower() for label, top in structure.values() if top]
    if len(labels) != len(set(labels)):
        raise AssessmentError('Two columns have the same name.')


def _classes_using(tenant, campus):
    """Class ids that use a scheme: a section's classes, or (campus None) every class whose section has none."""
    from saas_admin.models import Campus
    if campus is not None:
        return list(campus.classes.values_list('pk', flat=True)), False
    own = AssessmentScheme.objects.filter(tenant=tenant, campus__isnull=False).values_list('campus_id', flat=True)
    return list(Campus.objects.filter(pk__in=own).values_list('classes', flat=True)), True


def conflicts(tenant, term, structure, campus=None):
    """
    Results already entered this term that wouldn't fit the new structure:
    {column label: number of results}. A column can't be switched off or
    lowered below marks students already have.
    """
    if not term:
        return {}
    qs = TermResult.objects.filter(tenant=tenant, term=term, is_not_offering=False) \
        .exclude(class_assigned__exam_only=True)        # classes with no CA keep their own exam out of 100
    ids, leave_out = _classes_using(tenant, campus)
    qs = qs.exclude(class_assigned_id__in=ids) if leave_out else qs.filter(class_assigned_id__in=ids)
    out = {}
    for key, (label, top) in structure.items():
        n = qs.filter(**{f'{key}_score__gt': top}).count()
        if n:
            out[label] = (n, top)
    return out


def save(tenant, structure, term=None, kept=None, campus=None):
    """Save the structure (the school's, or a section's own). A column going Off remembers its marks (from
    `kept`, or its old maximum)."""
    check(structure)
    clash = conflicts(tenant, term, structure, campus)
    if clash:
        parts = []
        for label, (n, top) in clash.items():
            parts.append(f'{label} is switched Off but {n} result{"s" if n != 1 else ""} already '
                         f'{"have" if n != 1 else "has"} marks in it' if top == 0 else
                         f'{label} ({n} result{"s" if n != 1 else ""} above {top})')
        raise AssessmentError('Some scores entered this term do not fit: ' + '; '.join(parts) + '. Clear or correct '
                              'those scores in score entry first, or make this change at the start of next term.')
    scheme = (AssessmentScheme.objects.filter(tenant=tenant, campus=campus).first()
              or AssessmentScheme(tenant=tenant, campus=campus))
    for key, (label, top) in structure.items():
        old = getattr(scheme, f'{key}_max') if scheme.pk else 0
        setattr(scheme, f'{key}_label', label)
        setattr(scheme, f'{key}_max', top)
        if top:
            setattr(scheme, f'{key}_kept', 0)
        elif kept and kept.get(key):
            setattr(scheme, f'{key}_kept', kept[key])
        elif old:
            setattr(scheme, f'{key}_kept', old)             # switched Off: remember its marks
    scheme.save()
    return scheme


def clean_score(raw, top, label):
    """A posted score as a number within the column's maximum."""
    if raw in (None, ''):
        return 0.0
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise AssessmentError(f'{label}: "{raw}" is not a number.')
    if value < 0:
        raise AssessmentError(f'{label} cannot be negative.')
    if value > top:
        raise AssessmentError(f'{label} is out of {top}, so {value:g} is too high.')
    return value


def clearable(tenant, term, structure):
    """When the only reason a structure can't be saved is that columns switched Off still have marks this
    term: [(key, label, number of results)]. Otherwise (nothing to clear, or another kind of problem) []."""
    clash = conflicts(tenant, term, structure)
    if not clash or any(top for _, top in clash.values()):
        return []
    by_label = {label: key for key, (label, _) in structure.items()}
    return [(by_label[label], label, n) for label, (n, _) in clash.items() if label in by_label]


def clear_and_save(tenant, structure, term, kept=None, by=None, request=None):
    """Clear this term's marks in the columns being switched Off, recalculate those results, and save the
    structure — all or nothing. The cleared marks are kept in the audit trail. Returns (scheme, results changed)."""
    from django.db import transaction
    from .locks import ScoresLocked, check_open
    check(structure)
    clash = conflicts(tenant, term, structure)
    lowered = [label for label, (_, top) in clash.items() if top]
    if lowered:
        raise AssessmentError(f'{", ".join(lowered)} would be lower than marks students already have. Only the '
                              'marks of columns switched Off can be cleared here; correct the others in score entry.')
    try:
        check_open(term)
    except ScoresLocked as problem:
        raise AssessmentError(f'{problem} Marks cannot be cleared while score entry is closed.')
    off = [key for key, (_, top) in structure.items() if top == 0]
    before = {}
    with transaction.atomic():
        if term and off:
            has_marks = Q()
            for key in off:
                has_marks |= Q(**{f'{key}_score__gt': 0})
            for tr in (TermResult.objects.select_for_update()
                       .filter(tenant=tenant, term=term).filter(has_marks)):
                before[tr.pk] = {key: getattr(tr, f'{key}_score') for key in off if getattr(tr, f'{key}_score')}
                for key in off:
                    setattr(tr, f'{key}_score', 0)
                tr.save()                                   # total, grade and remark are worked out again
        scheme = save(tenant, structure, term, kept)
    if before:
        from security import services as svc
        labels = ', '.join(label for key, (label, top) in structure.items() if key in off)
        svc.log_event('RESULTS', f'Marks cleared in {labels} for {len(before)} result(s) of {term} '
                                 f'(columns switched off in the assessment structure)', request=request, user=by,
                      changes={'cleared_marks': {str(k): v for k, v in before.items()}}, category='RESULTS')
    return scheme, len(before)


def set_exam_only(tenant, wanted_ids, term):
    """Switch classes to "no CA, exam out of 100" (or back). A class only switches when this term's scores fit:
    to exam only, nobody may have CA marks yet; back to CA, no exam score may be above the school's exam maximum.
    Returns (switched on, switched off, [(class, reason)] refused)."""
    from users.models import Class
    scheme = AssessmentScheme.for_tenant(tenant)
    wanted = {int(i) for i in wanted_ids if str(i).isdigit()}
    on, off, refused = [], [], []
    for cls in Class.objects.filter(tenant=tenant).order_by('name'):
        want = cls.pk in wanted
        if want == cls.exam_only:
            continue
        results = TermResult.objects.filter(tenant=tenant, class_assigned=cls, is_not_offering=False)
        if term:
            results = results.filter(term=term)
        if want:
            n = results.filter(Q(ca1_score__gt=0) | Q(ca2_score__gt=0) | Q(ca3_score__gt=0) | Q(essay_score__gt=0)).count()
            if n:
                refused.append((cls, f'{n} result{"s" if n != 1 else ""} this term already '
                                     f'{"have" if n != 1 else "has"} CA marks'))
                continue
        else:
            n = results.filter(exam_score__gt=scheme.exam_max).count()
            if n:
                refused.append((cls, f'{n} exam score{"s" if n != 1 else ""} this term '
                                     f'{"are" if n != 1 else "is"} above {scheme.exam_max}'))
                continue
        cls.exam_only = want
        cls.save(update_fields=['exam_only'])
        (on if want else off).append(cls)
    return on, off, refused
