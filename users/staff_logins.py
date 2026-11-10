"""
users/staff_logins.py
─────────────────────
The Staff Logins page (school administrators only): every staff member's username and the password
the office gave them, for as long as it still works. A password a staff member chose for themselves is
never kept in readable form, so the page only says it was changed; the administrator can issue a new one.
"""
from django.db import transaction

from .models import Staff, User
from .passwords import generate_term_password


def remember(user, password):
    """Keep the password the office just set (creating, importing or resetting a staff account)."""
    user.term_password = password
    user.term_password_hash = user.password
    User.objects.filter(pk=user.pk).update(term_password=password, term_password_hash=user.password)


def issue(user, by=None, request=None, must_change=False):
    """A new password for this staff member, kept for the Staff Logins page. Returns it."""
    from security import services as svc
    password = generate_term_password(10)
    user.set_password(password)
    user.must_change_password = must_change
    user.save(update_fields=['password', 'must_change_password'])
    remember(user, password)
    try:
        svc.remember_password(user, user.password)
    except Exception:                                   # the password history must not stop a reset
        pass
    svc.log_event('PASSWORD', f'New password issued for staff {user.username} from Staff Logins',
                  request=request, user=by, obj=user, category='ACCESS')
    return password


def current(user):
    """The office-issued password if it still works, otherwise '' (never the staff member's own)."""
    if not user.term_password:
        return ''
    if user.term_password_hash and user.password == user.term_password_hash:
        return user.term_password
    if user.has_usable_password() and user.check_password(user.term_password):
        # Still the same password, only stored differently (e.g. after a security upgrade)
        User.objects.filter(pk=user.pk).update(term_password_hash=user.password)
        return user.term_password
    # They chose their own: forget the old one for good
    User.objects.filter(pk=user.pk).update(term_password='', term_password_hash='')
    user.term_password = user.term_password_hash = ''
    return ''


def rows(tenant, q='', role=''):
    staff = (Staff.objects.filter(tenant=tenant).select_related('user')
             .order_by('full_name'))
    if role:
        staff = staff.filter(role=role)
    if q:
        from django.db.models import Q
        for word in q.split()[:5]:
            staff = staff.filter(Q(full_name__icontains=word) | Q(user__username__icontains=word)
                                 | Q(user__email__icontains=word))
    staff = list(staff)
    phones = {}
    try:
        from hr.models import StaffRecord
        phones = dict(StaffRecord.objects.filter(staff__in=staff).values_list('staff_id', 'phone'))
    except Exception:
        pass
    out = []
    for s in staff:
        u = s.user
        out.append({'staff': s, 'user': u, 'password': current(u), 'phone': phones.get(s.pk) or '',
                    'is_admin_account': u.is_superuser})
    return out


@transaction.atomic
def issue_many(tenant, staff_ids, by=None, request=None, must_change=False):
    """New passwords for the chosen staff. Administrator accounts are left alone. Returns [(staff, password)]."""
    done = []
    for s in Staff.objects.filter(tenant=tenant, pk__in=staff_ids).select_related('user').order_by('full_name'):
        if s.user.is_superuser:
            continue
        done.append((s, issue(s.user, by=by, request=request, must_change=must_change)))
    return done
