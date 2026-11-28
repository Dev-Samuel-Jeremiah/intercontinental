"""
users/staff_admin.py
────────────────────
Editing and removing staff (school administrators only).

Removing a member of staff closes their account at once and takes them off teaching and form classes; they
disappear from staff lists, menus and payroll. Their history — payslips, contracts, scores they entered,
clock-ins, lesson notes — is kept, and an administrator can bring them back. Deleting permanently erases the
account and everything linked to it, so it is only for accounts that should never have existed.
"""
from django.db import transaction
from django.utils import timezone

from .models import Class, Staff, StaffSubjectClass, User


class StaffAdminError(ValueError):
    pass


def can_manage(user):
    return bool(getattr(user, 'is_authenticated', False) and user.is_superuser)


def _check_target(staff, by):
    if staff.user_id == getattr(by, 'pk', None):
        raise StaffAdminError('You cannot remove or delete your own account.')
    if staff.user.is_superuser:
        raise StaffAdminError(f'{staff.full_name} is a school administrator account. Remove their administrator '
                              'rights first.')


def save_details(staff, data, by=None, request=None):
    """Change a staff member's name, role, sign-in name, email and phone."""
    from security import services as svc
    full_name = ' '.join((data.get('full_name') or '').split())
    if not full_name:
        raise StaffAdminError('Type the staff member\'s full name.')
    role = data.get('role') or staff.role
    if role not in dict(Staff.ROLE_CHOICES):
        raise StaffAdminError('Choose a role from the list.')
    username = (data.get('username') or '').strip()
    if not username:
        raise StaffAdminError('Type a username: the staff member signs in with it.')
    if len(username) > 150 or any(c.isspace() for c in username):
        raise StaffAdminError('A username has no spaces and at most 150 characters.')
    user = staff.user
    if User.objects.filter(username__iexact=username).exclude(pk=user.pk).exists():
        raise StaffAdminError(f'The username "{username}" is already taken. Choose another.')
    email = (data.get('email') or '').strip()
    if email:
        from django.core.exceptions import ValidationError
        from django.core.validators import validate_email
        try:
            validate_email(email)
        except ValidationError:
            raise StaffAdminError('That email address does not look right.')
    phone = ' '.join((data.get('phone') or '').split())[:20]
    before = {'full_name': staff.full_name, 'role': staff.role, 'username': user.username, 'email': user.email}
    with transaction.atomic():
        staff.full_name, staff.role = full_name, role
        staff.save(update_fields=['full_name', 'role'])
        first, _, last = staff.full_name.title().partition(' ')
        user.username, user.email, user.first_name, user.last_name = username, email, first, last
        user.save(update_fields=['username', 'email', 'first_name', 'last_name'])
        try:
            from hr.models import StaffRecord
            rec, _ = StaffRecord.objects.get_or_create(tenant=staff.tenant, staff=staff)
            if rec.phone != phone:
                rec.phone = phone
                rec.save(update_fields=['phone'])
        except Exception:                                   # noqa: BLE001 — HR records are optional
            pass
    after = {'full_name': staff.full_name, 'role': staff.role, 'username': user.username, 'email': user.email}
    changes = {k: [before[k], after[k]] for k in before if before[k] != after[k]}
    if changes:
        svc.log_event('STAFF', f'Staff details changed for {staff.full_name}', request=request, user=by, obj=staff,
                      changes=changes, category='ACCESS')
    return staff


def history(staff):
    """What is on record for this person — kept when they are removed, erased if deleted permanently."""
    counts = []
    rels = [r for r in staff._meta.related_objects if r.get_accessor_name() and not r.one_to_one]
    repeated = {r.related_model for r in rels if sum(1 for x in rels if x.related_model is r.related_model) > 1}
    for rel in rels:
        try:
            n = getattr(staff, rel.get_accessor_name()).count()
        except Exception:                                   # noqa: BLE001
            continue
        if n:
            meta = rel.related_model._meta
            single, plural = str(meta.verbose_name).lower(), str(meta.verbose_name_plural).lower()
            if plural == single + 's' and single.endswith(('s', 'x', 'ch', 'sh')):
                plural = single + 'es'                      # "staff subject classs" → "…classes"
            label = single if n == 1 else plural
            if rel.related_model in repeated:               # e.g. lesson notes written / lesson notes reviewed
                label += f' ({str(rel.field.verbose_name).lower()})'
            counts.append((label, n))
    try:
        from classroom.models import Course
        n = Course._default_manager.filter(teacher=staff.user).count()
        if n:
            counts.append(('online courses', n))
    except Exception:                                       # noqa: BLE001
        pass
    return sorted(counts, key=lambda c: -c[1])


def remove(staff, by=None, request=None):
    """Close the account and take them off the staff list. Records are kept; they can be brought back."""
    from security import services as svc
    _check_target(staff, by)
    if staff.left_on:
        raise StaffAdminError(f'{staff.full_name} has already been removed.')
    with transaction.atomic():
        user = staff.user
        user.is_active = False
        user.save(update_fields=['is_active'])
        taught = StaffSubjectClass.objects.filter(staff=staff).count()
        StaffSubjectClass.objects.filter(staff=staff).delete()
        for cls in Class.objects.filter(form_teachers=staff):
            cls.form_teachers.remove(staff)
        staff.left_on = timezone.localdate()
        staff.save(update_fields=['left_on'])
    svc.log_event('STAFF', f'{staff.full_name} ({user.username}) removed from staff; account closed',
                  request=request, user=by, obj=staff, category='ACCESS')
    return taught


def restore(staff, by=None, request=None):
    """Bring a removed member of staff back: their account opens again. Teaching assignments are set again
    under Who Teaches What."""
    from security import services as svc
    with transaction.atomic():
        staff.left_on = None
        staff.save(update_fields=['left_on'])
        staff.user.is_active = True
        staff.user.save(update_fields=['is_active'])
    svc.log_event('STAFF', f'{staff.full_name} brought back to the staff list', request=request, user=by,
                  obj=staff, category='ACCESS')


def delete_forever(staff, typed_username, by=None, request=None):
    """Erase the account and everything linked to it. The administrator must type the username to confirm."""
    from security import services as svc
    _check_target(staff, by)
    if (typed_username or '').strip() != staff.user.username:
        raise StaffAdminError(f'To delete permanently, type the username exactly: {staff.user.username}')
    name, username = staff.full_name, staff.user.username
    with transaction.atomic():
        user = staff.user
        staff.delete()
        if not user.staff_profiles.exists() and not user.is_superuser:
            user.delete()
    svc.log_event('STAFF', f'{name} ({username}) deleted permanently, with their records', request=request,
                  user=by, category='ACCESS')
    return name
