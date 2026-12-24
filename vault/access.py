"""
vault/access.py
───────────────
Who may do what in the Learning Vault.

  * The office (administrators, the proprietor and Quality Assurance) adds,
    edits and removes materials, and opens every class.
  * Heads of department and the school's heads open every class.
  * Teachers open the classes they teach (Subject Allocation) and their form
    classes: every subject of those classes, their own subjects first.
"""
from users.models import Class, Staff, StaffSubjectClass

MANAGERS = ('ADMIN', 'PROPRIETOR', 'QA')
SEE_ALL = MANAGERS + ('HOD',) + Staff.LEADERSHIP_ROLES


def staff_of(user):
    return getattr(user, 'staff', None) if getattr(user, 'is_authenticated', False) else None


def may_enter(user):
    return bool(getattr(user, 'is_superuser', False) or staff_of(user) is not None)


def may_manage(user):
    if getattr(user, 'is_superuser', False):
        return True
    staff = staff_of(user)
    return staff is not None and staff.role in MANAGERS


def sees_all(user):
    if getattr(user, 'is_superuser', False):
        return True
    staff = staff_of(user)
    return staff is not None and staff.role in SEE_ALL


def class_ids(user):
    """The ids of the classes this person may open, or None for every class."""
    if sees_all(user):
        return None
    staff = staff_of(user)
    if staff is None:
        return set()
    ids = set(StaffSubjectClass.objects.filter(staff=staff).values_list('school_class_id', flat=True))
    ids |= set(Class.objects.filter(form_teachers=staff).values_list('pk', flat=True))
    return ids


def my_classes(user):
    """{class id: 'You teach' / 'Form class'} for the person's own classes (also for those who see every class)."""
    staff = staff_of(user)
    if staff is None:
        return {}
    out = {cid: 'You teach' for cid in
           StaffSubjectClass.objects.filter(staff=staff).values_list('school_class_id', flat=True)}
    for cid in Class.objects.filter(form_teachers=staff).values_list('pk', flat=True):
        out[cid] = 'Form class'
    return out


def taught_subjects(user, school_class):
    staff = staff_of(user)
    if staff is None:
        return set()
    return set(StaffSubjectClass.objects.filter(staff=staff, school_class=school_class)
               .values_list('subject_id', flat=True))


def may_open_class(user, school_class):
    ids = class_ids(user)
    return ids is None or school_class.pk in ids


def may_open_material(user, material):
    ids = class_ids(user)
    if ids is None:
        return True
    return material.classes.filter(pk__in=ids).exists()
