"""
users/account.py
────────────────
"My profile": every signed-in person (staff, students, parents) manages their
picture, contact details and password.

Pictures are re-drawn as a 400×400 JPEG, which squares them, keeps the file
small and strips anything hidden in the original (camera details, location).
Names are the school's record and are changed by the office, not here.

Passwords: staff have an ordinary password. Students sign in with their term
password and parents with their child's parent password, so a change here
updates those too — otherwise they could not sign in with the new one.
"""
import io
import re
import uuid

from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.validators import validate_email

MAX_PHOTO_BYTES = 5 * 1024 * 1024
PHOTO_SIZE = 400
PHONE = re.compile(r'^\+?[0-9][0-9 \-()]{6,18}$')


class ProfileError(ValueError):
    pass


def _profile(user):
    from users.models import AccountProfile
    p, _ = AccountProfile.objects.get_or_create(user=user)
    user._profile_cache = p
    return p


# ─────────────────────────────────────────────────────────────────────────────
# Who this is
# ─────────────────────────────────────────────────────────────────────────────

def kind_of(user):
    if user.is_superuser:
        return 'admin'
    if user.is_student:
        return 'student'
    if user.is_parent:
        return 'parent'
    return 'staff'


def child_of_parent(user):
    """A parent account belongs to one child (username parent_<student id>)."""
    from users.models import Student
    m = re.fullmatch(r'parent_(\d+)', user.username or '')
    if not m:
        return None
    return Student._default_manager.filter(pk=int(m.group(1)), tenant_id=user.tenant_id).first()


def facts(user):
    """What the school records about them, for the read-only part of the page."""
    rows = [('Username', user.username)]
    kind = kind_of(user)
    if kind == 'student' and user.student:
        s = user.student
        rows += [('Admission number', s.admission_number), ('Class', s.class_assigned.name if s.class_assigned else '—'),
                 ('Status', s.status)]
    elif kind == 'parent':
        child = child_of_parent(user)
        if child:
            rows += [('Child', f'{child.full_name} ({child.admission_number})'),
                     ('Class', child.class_assigned.name if child.class_assigned else '—')]
    else:
        staff = user.staff
        if staff:
            rows += [('Role', staff.get_role_display())]
            forms = list(staff.form_classes.values_list('name', flat=True))
            if forms:
                rows.append(('Form teacher of', ', '.join(forms)))
        elif user.is_superuser:
            rows.append(('Role', 'School administrator'))
    if user.last_login:
        from django.utils import timezone
        rows.append(('Last signed in', timezone.localtime(user.last_login).strftime('%a %d %b %Y, %-I:%M %p')))
    return rows


# ─────────────────────────────────────────────────────────────────────────────
# Picture
# ─────────────────────────────────────────────────────────────────────────────

def save_photo(user, upload):
    from PIL import Image, ImageOps
    if upload is None:
        raise ProfileError('Choose a picture first.')
    if upload.size > MAX_PHOTO_BYTES:
        raise ProfileError('That picture is too big. Use one under 5 MB.')
    try:
        Image.open(upload).verify()                       # a real image, not something renamed
        upload.seek(0)
        img = Image.open(upload)
        if img.format not in ('JPEG', 'PNG', 'WEBP', 'GIF', 'MPO'):
            raise ProfileError('Use a JPG, PNG or WebP picture.')
        img = ImageOps.exif_transpose(img)                # phones store photos sideways
        img = ImageOps.fit(img.convert('RGB'), (PHOTO_SIZE, PHOTO_SIZE), Image.LANCZOS, centering=(0.5, 0.4))
        out = io.BytesIO()
        img.save(out, 'JPEG', quality=86, optimize=True)  # a fresh file: nothing hidden carried over
    except ProfileError:
        raise
    except Exception:
        raise ProfileError("That file isn't a picture we can read. Try a JPG or PNG.")
    p = _profile(user)
    old = p.photo.name if p.photo else ''
    p.photo.save(f'{uuid.uuid4().hex}.jpg', ContentFile(out.getvalue()), save=False)
    p.save(update_fields=['photo', 'updated_at'])
    if old:
        p.photo.storage.delete(old)


def remove_photo(user):
    p = _profile(user)
    if p.photo:
        name = p.photo.name
        p.photo = None
        p.save(update_fields=['photo', 'updated_at'])
        p.photo.storage.delete(name)


# ─────────────────────────────────────────────────────────────────────────────
# Contact details
# ─────────────────────────────────────────────────────────────────────────────

def save_details(user, data):
    """Email and phone. Returns the names of what changed."""
    from users.models import User
    email = (data.get('email') or '').strip().lower()
    phone = re.sub(r'\s+', ' ', (data.get('phone') or '').strip())
    if email:
        try:
            validate_email(email)
        except ValidationError:
            raise ProfileError('That email address does not look right.')
        if User._default_manager.filter(tenant_id=user.tenant_id, email__iexact=email).exclude(pk=user.pk).exists():
            raise ProfileError('Another account at this school already uses that email address.')
    if phone and not PHONE.match(phone):
        raise ProfileError('Enter the phone number with digits only, e.g. 0803 123 4567.')
    changed = [name for name, old, new in (('email', user.email or '', email), ('phone', user.phone or '', phone))
               if old != new]
    if 'email' in changed:
        user.email = email
        user.save(update_fields=['email'])
    if 'phone' in changed:
        p = _profile(user)
        p.phone = phone
        p.save(update_fields=['phone', 'updated_at'])
    return changed


# ─────────────────────────────────────────────────────────────────────────────
# Password
# ─────────────────────────────────────────────────────────────────────────────

def _current_ok(user, typed):
    from users.passwords import term_password_matches
    if user.check_password(typed):
        return True
    kind = kind_of(user)
    if kind == 'student':
        return term_password_matches(typed, user.term_password)
    if kind == 'parent':
        child = child_of_parent(user)
        return bool(child and term_password_matches(typed, child.parent_term_password))
    return False


def change_password(request, current, new, confirm):
    user = request.user
    if not _current_ok(user, current):
        raise ProfileError('Your current password is not right.')
    if new != confirm:
        raise ProfileError('The new password and its confirmation are different.')
    if new == current:
        raise ProfileError('Choose a new password that is different from the current one.')
    try:
        validate_password(new, user)                      # the school's password rules
    except ValidationError as problem:
        raise ProfileError(' '.join(problem.messages))
    kind = kind_of(user)
    user.set_password(new)
    user.must_change_password = False
    fields = ['password', 'must_change_password']
    if kind == 'student':
        user.term_password = new                          # what the student sign-in checks
        fields.append('term_password')
    user.save(update_fields=fields)
    if kind == 'parent':
        child = child_of_parent(user)
        if child:
            child.parent_term_password = new              # what the parent sign-in checks
            child.save(update_fields=['parent_term_password'])
    from security import services as svc
    svc.remember_password(user, user.password)
    svc.log_event('PASSWORD', 'Changed their own password from My profile', request=request)
    update_session_auth_hash(request, user)               # stay signed in here; other devices are signed out


# ─────────────────────────────────────────────────────────────────────────────
# Personal details
# ─────────────────────────────────────────────────────────────────────────────

# (heading, icon, fields) per section; which sections each kind of person fills in
_ABOUT = ('About you', 'person-badge', ['title', 'gender', 'date_of_birth', 'marital_status', 'nationality',
                                        'state_of_origin', 'lga', 'religion', 'languages'])
_ABOUT_STUDENT = ('About you', 'person-badge', ['gender', 'date_of_birth', 'nationality', 'state_of_origin', 'lga',
                                                'religion', 'languages'])
_REACH = ('Where to reach you', 'geo-alt', ['address', 'city', 'state_of_residence', 'alt_phone', 'whatsapp'])
_HEALTH = ('Health', 'heart-pulse', ['blood_group', 'genotype', 'medical_notes'])
_KIN = ('Next of kin', 'people', ['next_of_kin_name', 'next_of_kin_relationship', 'next_of_kin_phone',
                                  'next_of_kin_address'])
_EMERGENCY = ('Emergency contact', 'telephone-plus', ['emergency_name', 'emergency_phone'])
_WORK = ('Education and work', 'mortarboard', ['qualification', 'course', 'institution', 'graduation_year',
                                               'experience_years', 'trcn_number', 'previous_employer'])
_PARENT = ('Work and family', 'briefcase', ['relationship_to_child', 'occupation', 'employer', 'office_address'])
_STUDENT = ('Interests', 'stars', ['hobbies', 'ambition'])
_BIO = ('A little about you', 'chat-quote', ['bio'])

SECTIONS = {
    'staff': [_ABOUT, _REACH, _WORK, _HEALTH, _KIN, _EMERGENCY, _BIO],
    'admin': [_ABOUT, _REACH, _WORK, _HEALTH, _KIN, _EMERGENCY, _BIO],
    'student': [_ABOUT_STUDENT, _REACH, _HEALTH, _STUDENT, _EMERGENCY],
    'parent': [_ABOUT, _REACH, _PARENT, _KIN, _BIO],
}
PHONE_FIELDS = {'alt_phone', 'whatsapp', 'next_of_kin_phone', 'emergency_phone'}
WIDE_FIELDS = {'address', 'next_of_kin_address', 'office_address', 'medical_notes', 'bio', 'previous_employer',
               'institution', 'hobbies', 'languages'}


def personal(user):
    """The person's details, filled in from the school's records where they have not said yet."""
    from users.models import PersonalDetails
    d, created = PersonalDetails.objects.get_or_create(user=user)
    kind = kind_of(user)
    changed = []

    def take(field, value):
        if value and not getattr(d, field):
            setattr(d, field, value)
            changed.append(field)
    if kind in ('staff', 'admin') and user.staff:
        rec = getattr(user.staff, 'record', None) if _has_record(user.staff) else None
        if rec:
            take('date_of_birth', rec.date_of_birth)
            take('address', rec.address)
            take('emergency_name', rec.emergency_name)
            take('emergency_phone', rec.emergency_phone)
    elif kind == 'student' and user.student:
        s = user.student
        take('date_of_birth', s.date_of_birth)
        take('gender', s.gender)
        take('address', s.address)
    if changed:
        d.save(update_fields=changed + ['updated_at'])
    return d


def _has_record(staff):
    try:
        return staff.record is not None
    except Exception:
        return False


def locked_fields(user):
    """Details the school keeps itself and the person cannot change here (a student's date of birth and gender,
    once the school has recorded them)."""
    if kind_of(user) == 'student' and user.student:
        s = user.student
        return {n for n in ('date_of_birth', 'gender') if getattr(s, n)}
    return set()


def sections_for(user, details):
    """[{'title', 'icon', 'fields': [{'name', 'label', 'type', 'value', 'choices', 'wide'}]}] for the form."""
    from users.models import PersonalDetails
    meta = {f.name: f for f in PersonalDetails._meta.get_fields() if hasattr(f, 'verbose_name')}
    out, locked = [], locked_fields(user)
    for title, icon, names in SECTIONS[kind_of(user)]:
        fields = []
        for name in names:
            f = meta[name]
            value = getattr(details, name)
            kind = ('select' if f.choices else 'date' if name == 'date_of_birth'
                    else 'number' if name in ('graduation_year', 'experience_years')
                    else 'tel' if name in PHONE_FIELDS else 'textarea' if name == 'bio' else 'text')
            fields.append({'name': name, 'label': f.verbose_name[:1].upper() + f.verbose_name[1:], 'type': kind,
                           'value': value.isoformat() if kind == 'date' and value else ('' if value is None else value),
                           'choices': f.choices or [], 'wide': name in WIDE_FIELDS,
                           'max': getattr(f, 'max_length', None), 'locked': name in locked})
        out.append({'title': title, 'icon': icon, 'fields': fields})
    return out


def completeness(user, details):
    names = [n for _t, _i, fields in SECTIONS[kind_of(user)] for n in fields]
    filled = sum(1 for n in names if getattr(details, n) not in (None, ''))
    return round(100 * filled / len(names)) if names else 100


def save_personal(user, data):
    """Save what the person filled in; returns the labels of what changed. Keeps the school's own copies in step:
    a staff member's HR record, and a student's record where the school has not filled it in."""
    from datetime import date, datetime
    from users.models import PersonalDetails
    d = personal(user)
    locked = locked_fields(user)
    allowed = [n for _t, _i, fields in SECTIONS[kind_of(user)] for n in fields if n not in locked]
    meta = {f.name: f for f in PersonalDetails._meta.get_fields() if hasattr(f, 'verbose_name')}
    changed = []
    for name in allowed:
        if name not in data:
            continue
        f, raw = meta[name], (data.get(name) or '').strip()
        label = f.verbose_name
        if name == 'date_of_birth':
            if raw:
                try:
                    value = datetime.strptime(raw, '%Y-%m-%d').date()
                except ValueError:
                    raise ProfileError('Enter your date of birth as a date.')
                if not date(1930, 1, 1) <= value <= date.today():
                    raise ProfileError('That date of birth does not look right.')
            else:
                value = None
        elif name in ('graduation_year', 'experience_years'):
            if raw and not raw.isdigit():
                raise ProfileError(f'{label[:1].upper() + label[1:]} must be a number.')
            value = int(raw) if raw else None
            if name == 'graduation_year' and value and not 1950 <= value <= date.today().year:
                raise ProfileError('That year does not look right.')
            if name == 'experience_years' and value and value > 60:
                raise ProfileError('Years of experience must be 60 or fewer.')
        else:
            value = re.sub(r'\s+', ' ', raw) if name != 'bio' else raw
            if f.choices and value and value not in dict(f.choices):
                raise ProfileError(f'Choose your {label} from the list.')
            if name in PHONE_FIELDS and value and not PHONE.match(value):
                raise ProfileError(f'Enter the {label} with digits only, e.g. 0803 123 4567.')
            value = value[:f.max_length] if getattr(f, 'max_length', None) else value
        if getattr(d, name) != value:
            setattr(d, name, value)
            changed.append(label)
    if changed:
        d.save()
        _sync_records(user, d)
    return changed


def _sync_records(user, d):
    kind = kind_of(user)
    if kind in ('staff', 'admin') and user.staff:
        from hr.models import StaffRecord
        rec, _ = StaffRecord.objects.get_or_create(staff=user.staff, defaults={'tenant_id': user.staff.tenant_id})
        fields = []
        for src, dst in (('date_of_birth', 'date_of_birth'), ('address', 'address'),
                         ('emergency_name', 'emergency_name'), ('emergency_phone', 'emergency_phone')):
            value = getattr(d, src)
            if value and getattr(rec, dst) != value:
                setattr(rec, dst, value)
                fields.append(dst)
        if fields:
            rec.save(update_fields=fields)
    elif kind == 'student' and user.student:
        s, fields = user.student, []
        for name in ('date_of_birth', 'gender', 'address'):    # the school's record wins once it is filled in
            if getattr(d, name) and not getattr(s, name):
                setattr(s, name, getattr(d, name))
                fields.append(name)
        if fields:
            s.save(update_fields=fields)


def shared_view(user):
    """What the person has filled in, grouped, for the school's view of them (HR file, student profile)."""
    from users.models import PersonalDetails
    if user is None:
        return []
    d = PersonalDetails.objects.filter(user=user).first()
    if d is None:
        return []
    meta = {f.name: f for f in PersonalDetails._meta.get_fields() if hasattr(f, 'verbose_name')}
    out = []
    for title, icon, names in SECTIONS[kind_of(user)]:
        rows = []
        for name in names:
            value = getattr(d, name)
            if value in (None, ''):
                continue
            if name == 'date_of_birth':
                value = value.strftime('%-d %B %Y')
            label = meta[name].verbose_name
            rows.append((label[:1].upper() + label[1:], value))
        if rows:
            out.append({'title': title, 'icon': icon, 'rows': rows})
    return out
