"""
Which fees apply to a learner: a fee for their class, a fee for their section (Darunnoor Islamiyya, Nursery,
Primary, Conventional College, Darunnoor College…) or a fee for the whole school.
"""
from django.db.models import Q


def _section_id(school_class):
    from results.sections import section_of
    s = section_of(school_class)
    return s.pk if s else None


def for_class_q(school_class):
    """A filter for the FeeStructure rows that apply to a class."""
    q = Q(school_class__isnull=True, campus__isnull=True)
    if school_class is None:
        return q
    q |= Q(school_class=school_class)
    sid = _section_id(school_class)
    if sid:
        q |= Q(school_class__isnull=True, campus_id=sid)
    return q


def applies(fee, school_class):
    """Does this fee apply to a class (worked out in Python, for lists already loaded)?"""
    cid = getattr(school_class, 'pk', school_class)
    if fee.school_class_id is not None:
        return fee.school_class_id == cid
    if fee.campus_id is None:
        return True
    return cid is not None and fee.campus_id == _section_id(school_class)
