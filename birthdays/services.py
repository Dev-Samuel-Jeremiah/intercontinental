"""
Birthdays: who has a birthday when, colleagues' and teachers' wishes, and telling people.

Staff birthdays come from their HR record (they can add it on My HR); students' from their student record.
A staff member's age is never shown; a student's new age is shown to staff ("turns 9").
"""
from datetime import date, timedelta

from django.core.cache import cache
from django.urls import reverse
from django.utils import timezone

from users.models import ENROLLED_STATUSES, Staff, Student

from .models import Wish

BELATED_DAYS = 7               # wishes can still be sent this many days after the birthday
SUGGESTIONS = [
    'Happy birthday! Wishing you a wonderful year ahead.',
    'Many happy returns of the day! May God bless you abundantly.',
    'Happy birthday! Thank you for all you do for our school.',
    'Wishing you good health, joy and long life. Happy birthday!',
    'Happy birthday! Have a lovely day and a great year ahead.',
]


class WishError(Exception):
    pass


def birthday_in(dob, year):
    """The day the birthday falls in a year (29 February → 28 February in other years)."""
    try:
        return date(year, dob.month, dob.day)
    except ValueError:
        return date(year, 2, 28)


def _occurrence(dob, start, end):
    for year in (start.year, start.year + 1):
        day = birthday_in(dob, year)
        if start <= day <= end:
            return day
    return None


def _months(start, end):
    months, d = set(), start
    while d <= end:
        months.add(d.month)
        d += timedelta(days=1)
    return months


def staff_dob(staff):
    from hr.models import StaffRecord
    return StaffRecord.objects.filter(staff=staff).values_list('date_of_birth', flat=True).first()


def people_between(tenant, start, end, kinds=('staff', 'student'), class_ids=None):
    """Everyone whose birthday falls between two dates (at most a couple of months apart), soonest first."""
    from hr.models import StaffRecord
    months = _months(start, end)
    out = []
    if 'staff' in kinds:
        for rec in (StaffRecord.objects.filter(tenant=tenant, date_of_birth__month__in=months | ({2} if 2 in months else set()),
                                               left_on__isnull=True, staff__user__is_active=True)
                    .select_related('staff__user')):
            day = _occurrence(rec.date_of_birth, start, end)
            if day:
                s = rec.staff
                out.append({'kind': 'staff', 'id': s.pk, 'obj': s, 'name': s.full_name, 'day': day, 'user_id': s.user_id,
                            'sub': s.get_role_display(), 'photo': s.user.avatar_url if s.user_id else '', 'age': None})
    if 'student' in kinds:
        qs = Student.objects.filter(tenant=tenant, status__in=ENROLLED_STATUSES, date_of_birth__month__in=months) \
            .select_related('class_assigned', 'user')
        if class_ids is not None:
            qs = qs.filter(class_assigned_id__in=class_ids)
        for st in qs:
            day = _occurrence(st.date_of_birth, start, end)
            if day:
                out.append({'kind': 'student', 'id': st.pk, 'obj': st, 'name': st.full_name, 'day': day, 'user_id': None,
                            'sub': st.class_assigned.name if st.class_assigned_id else 'No class',
                            'photo': st.passport.url if st.passport else '', 'age': day.year - st.date_of_birth.year})
    return sorted(out, key=lambda p: (p['day'], p['kind'] != 'staff', p['name']))


def today_people(tenant, today=None, kinds=('staff', 'student'), class_ids=None):
    today = today or timezone.localdate()
    return people_between(tenant, today, today, kinds, class_ids)


# ── Wishes ──────────────────────────────────────────────────────────────────

def can_wish(user):
    return bool(getattr(user, 'is_authenticated', False)
                and (getattr(user, 'is_superuser', False) or getattr(user, 'staff', None) is not None))


def person_of(kind, pk):
    if kind == 'staff':
        return Staff.objects.select_related('user').filter(pk=pk).first()
    if kind == 'student':
        return Student.objects.select_related('class_assigned', 'user').filter(pk=pk).first()
    return None


def dob_of(kind, person):
    return staff_dob(person) if kind == 'staff' else person.date_of_birth


def current_birthday(kind, person, today=None):
    """The birthday wishes are for now (today, or up to a week ago), or None."""
    today = today or timezone.localdate()
    dob = dob_of(kind, person)
    if not dob:
        return None
    return _occurrence(dob, today - timedelta(days=BELATED_DAYS), today)


def can_view(user, kind, person):
    """Staff see every wall; the person sees their own; a student's parents see their child's."""
    if can_wish(user):
        return True
    if kind == 'student':
        if getattr(user, 'is_student', False) and person.user_id == user.pk:
            return True
        if getattr(user, 'is_parent', False):
            from users.views_achievements import _parent_children
            from types import SimpleNamespace
            return _parent_children(SimpleNamespace(user=user, tenant=person.tenant)).filter(pk=person.pk).exists()
    return False


def wall_url(kind, person):
    return reverse('birthdays:wall', args=[kind, person.pk])


def wishes_for(kind, person, year):
    flt = {'staff': person} if kind == 'staff' else {'student': person}
    return Wish.objects.filter(year=year, **flt).select_related('author')


def author_name(user):
    staff = getattr(user, 'staff', None)
    return (staff.full_name if staff else '') or user.get_full_name() or user.username


def wish(user, kind, person, message, sticker='🎂'):
    if not can_wish(user):
        raise WishError('Only members of staff can send birthday wishes.')
    if kind == 'staff' and person.user_id == user.pk:
        raise WishError('You cannot wish yourself — but happy birthday!')
    day = current_birthday(kind, person)
    if day is None:
        raise WishError('Wishes open on their birthday (and stay open for a week after).')
    message = ' '.join((message or '').split())[:400]
    if len(message) < 3:
        raise WishError('Write a short birthday message.')
    if sticker not in Wish.STICKERS:
        sticker = '🎂'
    flt = {'staff': person} if kind == 'staff' else {'student': person}
    w, created = Wish.objects.update_or_create(
        tenant_id=person.tenant_id, author=user, year=day.year, **flt,
        defaults={'message': message, 'sticker': sticker})
    if created:
        _tell(kind, person, user, w)
    return w, created


def _tell(kind, person, user, w):
    try:
        from notifications import services as notes
        name, url = author_name(user), wall_url(kind, person)
        if kind == 'staff':
            notes.to_user(person.user, 'birthday', f'{w.sticker} {name} wished you a happy birthday', body=w.message,
                          url=url, icon='gift', actor=user)
        else:
            first = person.full_name.split()[0].title() if person.full_name else 'your child'
            notes.to_student(person, 'birthday', f'{w.sticker} {name} wished you a happy birthday', body=w.message,
                             url=url, icon='gift', actor=user)
            notes.to_family(person, 'birthday', f'{w.sticker} {name} wished {first} a happy birthday', body=w.message,
                            url=url, icon='gift', actor=user)
    except Exception:                                       # noqa: BLE001 — a notice never stops a wish
        pass


def delete_wish(user, w):
    if w.author_id != user.pk and not getattr(user, 'is_superuser', False):
        raise WishError('You can only remove your own wish.')
    w.delete()


# ── Telling everyone in the morning ─────────────────────────────────────────

def announce(tenant, today=None):
    """Once a day: every member of staff hears of colleagues' birthdays; form teachers hear of their students'.
    The birthday person gets the school's own greeting on the bell."""
    today = today or timezone.localdate()
    key = f'birthdays-announced:{tenant.pk}:{today:%Y%m%d}'
    if cache.get(key):
        return 0
    cache.set(key, 1, 26 * 3600)
    from notifications import services as notes
    from notifications.models import Notification
    n = 0
    for p in today_people(tenant, today):
        person, url = p['obj'], wall_url(p['kind'], p['obj'])
        if p['kind'] == 'staff':
            notes.notify(tenant, 'birthday', f"🎂 Today is {p['name']}'s birthday", Notification.ALL_STAFF,
                         body='Send your wishes on the Birthdays page.', url=url, icon='gift', admin_feed=False,
                         dedupe=f'bday-staff-{person.pk}-{today:%Y%m%d}')
            notes.notify(tenant, 'birthday', f'🎉 Happy birthday, {p["name"].split()[0].title()}!', Notification.USER,
                         recipient=person.user, body=f'Everyone at {tenant.name} wishes you a wonderful day.',
                         url=url, icon='gift', admin_feed=False, dedupe=f'bday-self-{person.pk}-{today:%Y%m%d}')
        else:
            cls = person.class_assigned
            for teacher in (cls.form_teachers.select_related('user') if cls else []):
                notes.notify(tenant, 'birthday', f"🎂 {p['name']} ({cls.name}) turns {p['age']} today", Notification.USER,
                             recipient=teacher.user, body='Send a birthday wish.', url=url, icon='gift',
                             admin_feed=False, dedupe=f'bday-stu-{person.pk}-{teacher.pk}-{today:%Y%m%d}')
        n += 1
    return n


def my_classes(user):
    """Class ids a teacher looks after (form class or teaches), for 'My classes' on the board."""
    staff = getattr(user, 'staff', None)
    if staff is None:
        return None
    ids = set(staff.form_classes.values_list('pk', flat=True))
    ids |= set(staff.subject_classes.values_list('school_class_id', flat=True))
    return ids
