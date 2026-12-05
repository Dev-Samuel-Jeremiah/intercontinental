"""
School sections (Darunnoor Islamiyya, Nursery, Primary, Conventional College, Darunnoor College…) run their
results their own way. Each section may have its own marking scheme, grading scale, report-sheet settings and
skills; whatever a section has not set falls back to the school's own. Every class belongs to one section
(School Sections), so a learner's section is the section of their class.
"""
import time

_CACHE = {}
_TTL = 10                      # seconds: a burst of saves (a whole score sheet) asks the database once


def _cached(key, make):
    hit = _CACHE.get(key)
    now = time.monotonic()
    if hit and now - hit[0] < _TTL:
        return hit[1]
    value = make()
    if len(_CACHE) > 2000:
        _CACHE.clear()
    _CACHE[key] = (now, value)
    return value


def forget():
    """After a section's settings change."""
    _CACHE.clear()


def section_of(school_class):
    """The section (Campus) a class belongs to, or None."""
    if school_class is None:
        return None
    if hasattr(school_class, '_section'):
        return school_class._section
    from saas_admin.models import Campus
    cid = getattr(school_class, 'pk', school_class)
    sec = _cached(('section', cid), lambda: Campus.objects.filter(classes=cid, active=True).order_by('pk').first())
    try:
        school_class._section = sec
    except AttributeError:
        pass
    return sec


def section_of_class_id(class_id):
    return section_of(class_id) if class_id else None


def grading_rows(tenant_id, class_id):
    """The grading scale (highest first) for a class: its section's own, or the school's."""
    from .models import Grading

    def make():
        section = section_of_class_id(class_id)
        if section is not None:
            own = list(Grading._default_manager.filter(tenant_id=tenant_id, campus=section).order_by('-min_score'))
            if own:
                return own
        return list(Grading._default_manager.filter(tenant_id=tenant_id, campus__isnull=True).order_by('-min_score'))
    return _cached(('grading', tenant_id, class_id), make)


def result_settings(tenant, school_class=None):
    """The report-sheet settings for a class: its section's own, or the school's (made on first use)."""
    from .models import ResultSheetSettings
    section = section_of(school_class)
    if section is not None:
        own = ResultSheetSettings._default_manager.filter(tenant=tenant, campus=section).first()
        if own:
            return own
    rs = ResultSheetSettings._default_manager.filter(tenant=tenant, campus__isnull=True).first()
    return rs or ResultSheetSettings._default_manager.create(tenant=tenant)


def skills(tenant, school_class=None):
    """Skills & behaviour for a class: its section's own list, or the school's."""
    from .models import Skill
    section = section_of(school_class)
    if section is not None:
        own = Skill._default_manager.filter(tenant=tenant, campus=section)
        if own.exists():
            return own.order_by('category', 'name')
    return Skill._default_manager.filter(tenant=tenant, campus__isnull=True).order_by('category', 'name')


def profile(tenant, school_class=None):
    """What the report sheet's letterhead shows for a class's section: name, Arabic name, motto, logo, the head's
    title and whether it is bilingual — the school's own wherever the section has not set them."""
    section = section_of(school_class)
    logo = (section.logo.url if section and section.logo else (tenant.logo.url if getattr(tenant, 'logo', None) else ''))
    return {
        'section': section,
        'name': (section.report_name if section and section.report_name else getattr(tenant, 'name', '')),
        'name_ar': section.name_ar if section else '',
        'motto': (section.motto if section and section.motto else getattr(tenant, 'motto', '')),
        'logo': logo,
        'head_title': (section.head_title if section and section.head_title else 'Head of School'),
        'head_title_ar': section.head_title_ar if section else '',
        'bilingual': bool(section and section.bilingual),
        'kind': section.kind if section else '',
        'grade_ar': ({g.grade: g.description_ar for g in grading_rows(tenant.pk, getattr(school_class, 'pk', school_class))
                      if g.description_ar} if section and section.bilingual and tenant is not None else {}),
    }


def term_facts(term, school_class=None):
    """A term as a class's section runs it: {'starts', 'ends', 'school_days', 'next_term_begins'} — the
    section's own dates where set, else the school's term."""
    if term is None:
        return {'starts': None, 'ends': None, 'school_days': 0, 'next_term_begins': None}
    facts = {'starts': term.start_date, 'ends': term.end_date, 'school_days': term.number_of_school_days or 0,
             'next_term_begins': term.resumption_date_next_term}
    section = section_of(school_class)
    if section is None:
        return facts
    from saas_admin.models import SectionTerm
    own = _cached(('term', section.pk, term.pk),
                  lambda: SectionTerm.objects.filter(campus=section, term=term).first())
    if own:
        facts.update({k: v for k, v in (('starts', own.starts_on), ('ends', own.ends_on),
                                        ('school_days', own.school_days), ('next_term_begins', own.next_term_begins))
                      if v is not None})
    return facts


def section_class_ids(user):
    """The classes of the sections this member of staff belongs to (as head or on its staff), or None when they
    are not limited to sections: the administrator, the proprietor, superusers and staff in no section."""
    if not getattr(user, 'is_authenticated', False) or user.is_superuser:
        return None
    staff = getattr(user, 'staff', None)
    if staff is None or staff.role in ('ADMIN', 'PROPRIETOR'):
        return None

    def make():
        from django.db.models import Q
        from saas_admin.models import Campus
        secs = Campus.objects.filter(Q(staff=staff) | Q(head=staff), active=True).distinct()
        ids = set(secs.values_list('classes', flat=True)) - {None}
        return ids if secs.exists() else None
    return _cached(('staff_sections', staff.pk), make)


def limit_classes(user, classes):
    """A Class queryset narrowed to the person's sections (unchanged when they are not limited)."""
    ids = section_class_ids(user)
    return classes if ids is None else classes.filter(pk__in=ids)
