"""
Which fees apply to a learner: a fee for their class, a fee for their section (Darunnoor Islamiyya, Nursery,
Primary, Conventional College, Darunnoor College…) or a fee for the whole school.
"""
from django.db.models import Q


def _section_id(school_class):
    from results.sections import section_of
    s = section_of(school_class)
    return s.pk if s else None


def _level_of(school_class):
    """A class's level ("UPPER KG"), upper-cased and trimmed; '' when it has none."""
    if school_class is None:
        return ''
    level = getattr(school_class, 'level', None)
    if level is None:
        from results.sections import _cached
        from users.models import Class
        cid = getattr(school_class, 'pk', school_class)
        level = _cached(('class_level', cid), lambda: Class.objects.filter(pk=cid).values_list('level', flat=True)
                        .first() or '')
    return ' '.join((level or '').upper().split())


def for_class_q(school_class):
    """A filter for the FeeStructure rows that apply to a class: the whole school's, its section's, its level's
    (every arm of e.g. UPPER KG) and its own."""
    q = Q(school_class__isnull=True, campus__isnull=True, level='')
    if school_class is None:
        return q
    q |= Q(school_class=school_class)
    sid = _section_id(school_class)
    if sid:
        q |= Q(school_class__isnull=True, campus_id=sid, level='')
    level = _level_of(school_class)
    if level:
        q |= Q(school_class__isnull=True, level__iexact=level)
    return q


def applies(fee, school_class):
    """Does this fee apply to a class (worked out in Python, for lists already loaded)?"""
    cid = getattr(school_class, 'pk', school_class)
    if fee.school_class_id is not None:
        return fee.school_class_id == cid
    if getattr(fee, 'level', ''):
        return cid is not None and ' '.join(fee.level.upper().split()) == _level_of(school_class)
    if fee.campus_id is None:
        return True
    return cid is not None and fee.campus_id == _section_id(school_class)


def in_islamiyya(student):
    """Is this learner (or another record of the same child) in Darunnoor Islamiyya?"""
    from results.sections import section_of
    from users.enrolments import group

    def islamiyya(s):
        sec = section_of(s.class_assigned) if s.class_assigned_id else None
        return bool(sec and (sec.kind == 'ISLAMIYYA' or 'ISLAMIYYA' in sec.name.upper()))
    return any(islamiyya(r) for r in group(student))


def islamiyya_q(student):
    """Darun Noor fees (also in Islamiyya) for learners who are, Conventional fees (not in Islamiyya) for the rest."""
    return ~Q(islamiyya='WITHOUT') if in_islamiyya(student) else ~Q(islamiyya='WITH')


# ─────────────────────────────────────────────────────────────────────────────
# Terms: a fee for a term that has not started is never owed yet (parents see it as "next term's fees"), and a
# fee can be for new intakes only or returning learners only.
# ─────────────────────────────────────────────────────────────────────────────

def _terms():
    """[(pk, start, end)] of the school's dated terms in order (read once every few seconds)."""
    from academics.models import Term
    from results.sections import _cached
    from tenants.middleware import get_current_tenant
    t = get_current_tenant()
    return _cached(('fee_terms', getattr(t, 'pk', None)), lambda: list(
        Term.objects.exclude(start_date__isnull=True).order_by('start_date', 'pk')
        .values_list('pk', 'start_date', 'end_date')))


def _active(term):
    if term is not None:
        return term
    from academics.utils import get_active_term
    return get_active_term()


def future_term_ids(term=None):
    """Terms that start after this one (the current term when none is given)."""
    term = _active(term)
    if term is None or term.start_date is None:
        return []
    return [pk for pk, start, _ in _terms() if start > term.start_date]


def next_term(term=None):
    """The term after this one (the current term's next), or None until the school adds it."""
    from academics.models import Term
    term = _active(term)
    if term is None or term.start_date is None:
        return None
    return Term.objects.filter(start_date__gt=term.start_date).select_related('session').order_by('start_date').first()


def joining_term_id(student):
    """The term a learner joined in: the first term not yet over when they were admitted (a learner admitted in the
    holiday joins the next term). None when the school's terms have no dates."""
    made = getattr(student, 'created_at', None)
    if made is None:
        return None
    made = made.date() if hasattr(made, 'date') else made
    terms = _terms()
    for i, (pk, start, end) in enumerate(terms):
        last_day = end or (terms[i + 1][1] if i + 1 < len(terms) else None)
        if last_day is None or last_day >= made:
            return pk
    return None


def _after(pk):
    """Terms that start after the given one."""
    terms = _terms()
    start = next((s for p, s, _ in terms if p == pk), None)
    return [p for p, s, _ in terms if start is not None and s > start]


def audience_q(student, term=None):
    """New-intake fees for a learner's first term, returning-learner fees for the terms after it, and fees for
    everyone. A fee with no term follows the term being billed (the current term when none is given)."""
    term = _active(term)
    j = joining_term_id(student)
    new_now = j is not None and term is not None and j == term.pk
    nothing = Q(pk__in=[])
    new_terms = (Q(term_id=j) if j else nothing) | (Q(term__isnull=True) if new_now else nothing)
    returning_terms = (Q(term_id__in=_after(j)) if j else Q(term__isnull=False)) | \
        (Q(term__isnull=True) if not new_now else nothing)
    who = Q(applies_to='ALL') | (Q(applies_to='NEW') & new_terms) | (Q(applies_to='RETURNING') & returning_terms)
    return who & islamiyya_q(student)


def student_q(student, term=None):
    """The fees a learner owes as of a term (the current one by default): their class's, their section's and the
    school's, not a later term's, and only the new-intake or returning-learner fees that are theirs."""
    q = for_class_q(student.class_assigned) & audience_q(student, term)
    later = future_term_ids(term)
    return q & ~Q(term_id__in=later) if later else q


def for_student(fee, student, term=None):
    """The same rule for one fee already loaded (lists worked out in Python)."""
    if not applies(fee, student.class_assigned):
        return False
    if getattr(fee, 'islamiyya', '') and (fee.islamiyya == 'WITH') != in_islamiyya(student):
        return False
    term = _active(term)
    if fee.term_id and fee.term_id in future_term_ids(term):
        return False
    who = getattr(fee, 'applies_to', 'ALL') or 'ALL'
    if who == 'ALL':
        return True
    j = joining_term_id(student)
    if who == 'NEW':
        return (fee.term_id == j) if fee.term_id else (j is not None and term is not None and j == term.pk)
    if fee.term_id:
        return fee.term_id in _after(j) if j else True
    return not (j is not None and term is not None and j == term.pk)


def upcoming(student, term=None):
    """(next term, [fees]) — what the learner will pay next term, for families to see before it starts."""
    nt = next_term(term)
    if nt is None:
        return None, []
    from .models import FeeStructure
    fees = list(FeeStructure.objects.filter(is_active=True, term=nt).filter(
        for_class_q(student.class_assigned) & audience_q(student, nt)).order_by('-is_compulsory', 'category', 'name'))
    return nt, fees
