"""
Is this child already at the school? Used when registering or importing a learner, so a child who attends a second
section (Islamiyya alongside the school, say) gets an enrolment under their existing record — one admission
identity, one login, one family account — instead of a second, unrelated record.

A match is the child's main record (users/enrolments.py), with why it matched:
  • the same names in any order                      (strong)
  • the same date of birth and a shared name         (strong)
  • the same parent phone and the same first name    (strong)
"""
import re

from .models import ENROLLED_STATUSES, Student

_TITLES = {'mr', 'mrs', 'miss', 'ms', 'dr', 'alh', 'alhaji', 'hajiya', 'mal', 'malam'}


def tokens(name):
    return frozenset(t for t in re.findall(r'[a-z]+', (name or '').lower()) if t not in _TITLES and len(t) > 1)


def name_key(name):
    """The same names in any order, repeats counted (AHMAD USMAN AHMAD is not USMAN USMAN AHMAD)."""
    return tuple(sorted(t for t in re.findall(r'[a-z]+', (name or '').lower()) if t not in _TITLES and len(t) > 1))


def phone(raw):
    digits = re.sub(r'\D', '', raw or '')
    return digits[-10:] if len(digits) >= 10 else ''


def section_of_class(school_class):
    if school_class is None:
        return None
    from results.sections import section_of
    return section_of(school_class)


def find(tenant, full_name, parent_phone='', date_of_birth=None, pool=None):
    """[{'student': main record, 'reasons': [...], 'sections': [...]}] — children already on the roll who look like
    this one. `pool` (a list of students) avoids a query per row when checking a whole import."""
    want = tokens(full_name)
    if len(want) < 2:
        return []
    first = (full_name or '').split()[:1]
    first = first[0].lower() if first else ''
    ph = phone(parent_phone)
    if pool is None:
        pool = list(Student.objects.filter(tenant=tenant, status__in=ENROLLED_STATUSES, merged_into__isnull=True)
                    .select_related('class_assigned', 'main_record'))
    found = {}
    for s in pool:
        have = tokens(s.full_name)
        reasons = []
        if name_key(s.full_name) == name_key(full_name):
            reasons.append('same name')
        if date_of_birth and s.date_of_birth == date_of_birth and have & want:
            reasons.append('same date of birth')
        if ph and phone(s.parent_phone) == ph and (s.full_name or '').split()[:1] and \
                s.full_name.split()[0].lower() == first:
            reasons.append('same parent phone and first name')
        if not reasons:
            continue
        main = s.main_record if s.main_record_id else s
        entry = found.setdefault(main.pk, {'student': main, 'reasons': [], 'records': []})
        entry['records'].append(s)
        for r in reasons:
            if r not in entry['reasons']:
                entry['reasons'].append(r)
    out = list(found.values())
    for e in out:
        e['sections'] = sorted({(section_of_class(r.class_assigned).name if section_of_class(r.class_assigned)
                                 else (r.class_assigned.name if r.class_assigned_id else 'no class'))
                                for r in e['records']})
    return sorted(out, key=lambda e: (-len(e['reasons']), e['student'].full_name))


def same_section(match, school_class):
    """Is any of the matched child's records already in the section of this class?"""
    sec = section_of_class(school_class)
    if sec is None:
        return any(r.class_assigned_id == getattr(school_class, 'pk', None) for r in match['records'])
    return any(section_of_class(r.class_assigned) and section_of_class(r.class_assigned).pk == sec.pk
               for r in match['records'])


def enrol(main, school_class, admission_number, by=None, **fields):
    """Add a section enrolment for an existing child: a record in that class linked to the child's main record,
    signing in with the child's own login (no new login, no new parent password)."""
    main = main.main_record if main.main_record_id else main
    rec = Student(tenant_id=main.tenant_id, user=main.user, full_name=fields.get('full_name') or main.full_name,
                  gender=fields.get('gender') or main.gender, date_of_birth=fields.get('date_of_birth') or main.date_of_birth,
                  admission_number=admission_number, class_assigned=school_class, status=fields.get('status') or 'Active',
                  parent_name=main.parent_name or fields.get('parent_name'),
                  parent_phone=main.parent_phone or fields.get('parent_phone'),
                  parent_email=main.parent_email or fields.get('parent_email'),
                  parent_term_password=main.parent_term_password,
                  address=main.address or fields.get('address'), nin=main.nin or fields.get('nin') or '',
                  main_record=main)
    if fields.get('passport'):
        rec.passport = fields['passport']
    elif main.passport:
        rec.passport = main.passport
    rec.save()
    return rec
