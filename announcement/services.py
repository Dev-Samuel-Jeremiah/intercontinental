"""
announcement/services.py
────────────────────────
School announcements: who may post, who sees each one, what is unread, sending them (the notification bell
and the school's phone app always; SMS and email when asked — once per family, not once per child), and
releasing announcements that were set to go out later.

Audiences: parents · students · both (students & parents) · staff · everyone. An announcement can be for the
whole school or for any number of classes (`classes`; older ones use the single `school_class`).
"""
import logging
from datetime import timedelta

from django.core.cache import cache
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape, linebreaks

from users.models import ENROLLED_STATUSES, Student

from .models import Announcement, AnnouncementRead, AnnouncementReaction

log = logging.getLogger(__name__)

PARENT_AUDIENCES = ('parents', 'both', 'everyone')
STUDENT_AUDIENCES = ('students', 'both', 'everyone')
STAFF_AUDIENCES = ('staff', 'everyone')

# Ready-made starters for the composer: (button, title, message)
STARTERS = [
    ('School closure', 'School closed', 'Dear parents, please note that the school will be closed on [day/date] because '
     '[reason]. Classes resume on [day/date]. Thank you.'),
    ('Reminder', 'Reminder', 'Dear parents, this is a reminder that [what] is on [day/date]. Thank you.'),
    ('Event', 'You are invited', 'Dear parents, you are warmly invited to [event] on [day/date] at [time], at '
     '[venue]. We look forward to seeing you.'),
    ('Fees', 'School fees', 'Dear parents, kindly note that [term] fees are due by [date]. You can pay from the '
     'family wallet on the parent portal or at the bursary. Thank you.'),
    ('Exams', 'Examinations', 'Dear parents, [term] examinations begin on [date]. Please make sure your child '
     'comes to school early and well prepared. Thank you.'),
    ('Holiday', 'Holiday', 'Dear parents, school will be on holiday from [date] to [date] for [holiday]. School '
     'resumes on [date]. We wish you a happy holiday.'),
]


# ─────────────────────────────────────────────────────────────────────────────
# Who is who
# ─────────────────────────────────────────────────────────────────────────────

def role_of(user, tenant):
    from notifications.services import role_of as r
    return r(user, tenant)


def can_post(user, tenant=None):
    """Administrators, and staff with the "Send messages to parents" permission."""
    if not getattr(user, 'is_authenticated', False):
        return False
    if user.is_superuser:
        return True
    staff = getattr(user, 'staff', None)
    return bool(staff and (staff.role == 'ADMIN' or getattr(staff, 'can_send_messages', False)))


def class_ids(ann):
    ids = set(ann.classes.values_list('pk', flat=True))
    if ann.school_class_id:
        ids.add(ann.school_class_id)
    return ids


def _children(user, tenant):
    from family.services import children_of
    return [k for k in children_of(user, tenant) if k.status in ENROLLED_STATUSES]


# ─────────────────────────────────────────────────────────────────────────────
# What each person sees
# ─────────────────────────────────────────────────────────────────────────────

def _live():
    now = timezone.now()
    return Q(published=True) & (Q(expires_at__isnull=True) | Q(expires_at__gt=now))


def _for_classes(ids):
    """Announcements for the whole school, or for one of these classes."""
    whole = Q(school_class__isnull=True) & ~Q(pk__in=Announcement.classes.through.objects.values('announcement_id'))
    return whole | Q(school_class_id__in=ids) | Q(classes__in=ids)


def visible(user, tenant, include_all=False):
    """Live announcements this person may see, pinned first then newest. Posters see every live one."""
    qs = Announcement.objects.filter(tenant=tenant).filter(_live())
    if include_all and can_post(user, tenant):
        return qs.distinct()
    role = role_of(user, tenant)
    from security import review
    if review.kind(user) == 'staff':                # the App Review demo teacher: only its own class's notices
        own = review.own_classes(user)
        return qs.filter(Q(classes__in=own) | Q(school_class__in=own)).distinct()
    if role in ('admin', 'staff'):
        qs = qs.filter(audience__in=STAFF_AUDIENCES)
    elif role == 'parent':
        kids = _children(user, tenant)
        qs = qs.filter(audience__in=PARENT_AUDIENCES).filter(_for_classes({k.class_assigned_id for k in kids if k.class_assigned_id}))
    elif role == 'student':
        st = user.student_profiles.filter(tenant=tenant).first()
        qs = qs.filter(audience__in=STUDENT_AUDIENCES).filter(_for_classes({st.class_assigned_id} if st and st.class_assigned_id else set()))
    else:
        return Announcement.objects.none()
    return qs.distinct()


def can_see(user, tenant, ann):
    return can_post(user, tenant) or visible(user, tenant).filter(pk=ann.pk).exists()


def read_ids(user, ids=None):
    qs = AnnouncementRead.objects.filter(user=user)
    if ids is not None:
        qs = qs.filter(announcement_id__in=ids)
    return set(qs.values_list('announcement_id', flat=True))


def unread(user, tenant):
    return visible(user, tenant).exclude(reads__user=user)


def mark_read(user, anns, tenant=None):
    have = read_ids(user, [a.pk for a in anns])
    new = [AnnouncementRead(tenant_id=a.tenant_id, announcement=a, user=user) for a in anns if a.pk not in have]
    AnnouncementRead.objects.bulk_create(new, ignore_conflicts=True)
    if new and tenant is not None:
        forget_badges(tenant, user)


def badge(user, tenant):
    """(number unread, the newest unread urgent one or None) for the sidebar and the banner. Cached briefly."""
    if not getattr(user, 'is_authenticated', False) or tenant is None:
        return 0, None
    key = _badge_key(tenant, user)
    hit = cache.get(key)
    if hit is None:
        qs = unread(user, tenant)
        urgent = qs.filter(priority='urgent').order_by('-published_at').values_list('pk', 'title').first()
        hit = (qs.count(), urgent)
        cache.set(key, hit, 60)
    return hit


def _version(tenant):
    return cache.get_or_set(f'ann-ver:{tenant.pk}', 1, None)


def _badge_key(tenant, user):
    return f'ann-badge:{tenant.pk}:{_version(tenant)}:{user.pk}'


def forget_badges(tenant, user=None):
    """Recount after a change: for one person (they read something), or everyone (something was posted)."""
    if user is not None:
        cache.delete(_badge_key(tenant, user))
        return
    try:
        cache.incr(f'ann-ver:{tenant.pk}')
    except ValueError:
        cache.set(f'ann-ver:{tenant.pk}', 2, None)


# ─────────────────────────────────────────────────────────────────────────────
# Writing and sending
# ─────────────────────────────────────────────────────────────────────────────

class AnnouncementError(ValueError):
    pass


def save(tenant, user, data, files=None, ann=None):
    """Create or change an announcement from the composer. Returns (announcement, published_now)."""
    from users.models import Class
    title = ' '.join((data.get('title') or '').split())[:255]
    message = (data.get('message') or '').strip()
    if not title or not message:
        raise AnnouncementError('Give the announcement a title and a message.')
    audience = data.get('audience') if data.get('audience') in dict(Announcement.AUDIENCES) else 'parents'
    priority = data.get('priority') if data.get('priority') in dict(Announcement.PRIORITIES) else 'normal'
    getlist = data.getlist if hasattr(data, 'getlist') else (lambda k: data.get(k) or [])
    picked = [c for c in getlist('classes') if str(c).isdigit()]
    classes = list(Class.objects.filter(tenant=tenant, pk__in=picked)) if audience not in ('staff',) else []
    sms, email = bool(data.get('sms')), bool(data.get('email'))

    def when(key):
        raw = (data.get(key) or '').strip()
        if not raw:
            return None
        try:
            from datetime import datetime
            return timezone.make_aware(datetime.fromisoformat(raw))
        except ValueError:
            raise AnnouncementError('Check the date and time.')

    scheduled = when('scheduled_for')
    expires = when('expires_at')
    if expires and expires <= timezone.now():
        raise AnnouncementError('The removal date must be in the future.')
    draft = data.get('action') == 'draft'

    upload = (files or {}).get('attachment')
    if upload:
        if upload.size > 10 * 1024 * 1024:
            raise AnnouncementError('Attachments can be up to 10 MB.')
        ext = upload.name.lower().rsplit('.', 1)[-1]
        if ext not in ('pdf', 'jpg', 'jpeg', 'png', 'webp', 'gif', 'doc', 'docx', 'xls', 'xlsx'):
            raise AnnouncementError('Attach a PDF, a picture, or a Word or Excel file.')

    creating = ann is None
    ann = ann or Announcement(tenant=tenant, created_by=user)
    ann.title, ann.message, ann.audience, ann.priority = title, message, audience, priority
    ann.pinned = bool(data.get('pinned'))
    ann.notify_parents = sms or email
    ann.notify_channel = 'BOTH' if sms and email else ('SMS' if sms else 'EMAIL')
    ann.expires_at = expires
    if creating:
        ann.school_class = None
    if upload:
        ann.attachment = upload
    elif data.get('remove_attachment'):
        ann.attachment = None
    publish_now = not draft and not ann.published and not (scheduled and scheduled > timezone.now())
    if not ann.published:
        ann.scheduled_for = None if draft else scheduled
    ann._via_service = True                       # the old post_save handlers leave sending to deliver()
    ann.save()
    ann.classes.set(classes)
    if publish_now:
        publish(ann)
    forget_badges(tenant)
    if ann.published:
        mark_read(user, [ann], tenant=tenant)      # the writer has read it (no banner about their own notice)
    return ann, publish_now


def publish(ann):
    """Publish now (once) and send it out."""
    now = timezone.now()
    if not Announcement.objects.filter(pk=ann.pk, published=False).update(published=True, published_at=now, scheduled_for=None):
        return False
    ann.published, ann.published_at, ann.scheduled_for = True, now, None
    from lms_project.tasks import run_in_background
    run_in_background(deliver, ann.pk, tenant=ann.tenant)
    return True


def release_due(tenant, force=False):
    """Publish announcements whose send-later time has come (checked at most once a minute per school)."""
    if tenant is None:
        return 0
    key = f'ann-release:{tenant.pk}'
    if cache.get(key) and not force:
        return 0
    cache.set(key, 1, 60)
    n = 0
    for ann in Announcement.objects.filter(tenant=tenant, published=False, scheduled_for__isnull=False,
                                           scheduled_for__lte=timezone.now()):
        n += 1 if publish(ann) else 0
    if n:
        forget_badges(tenant)
    return n


def target_students(ann):
    """The enrolled students an announcement concerns (for parents and students audiences)."""
    if ann.audience == 'staff':
        return Student.objects.none()
    qs = Student.objects.filter(tenant_id=ann.tenant_id, status__in=ENROLLED_STATUSES)
    ids = class_ids(ann)
    if ids:
        qs = qs.filter(class_assigned_id__in=ids)
    return qs.select_related('class_assigned').order_by('full_name')


def _sms_text(ann):
    words = ' '.join(ann.message.split())
    body = words if len(words) <= 300 else words[:297].rstrip() + '…'
    return f'{ann.tenant.name}: {ann.title}. {body}'


def _email_html(ann, url):
    attach = f'<p>Attachment: <a href="{escape(url)}">{escape(ann.attachment_name)}</a></p>' if ann.attachment else ''
    tag = {'urgent': '<p style="color:#b91c1c;font-weight:700;margin:0 0 6px">URGENT</p>',
           'important': '<p style="color:#b45309;font-weight:700;margin:0 0 6px">IMPORTANT</p>'}.get(ann.priority, '')
    return (f'<div style="font-family:Arial,Helvetica,sans-serif;max-width:600px;margin:0 auto">'
            f'<h2 style="margin:0 0 4px;color:#0a1f44">{escape(ann.tenant.name)}</h2>'
            f'<div style="border-left:4px solid #f4d21f;background:#fffbea;padding:14px 16px;border-radius:0 8px 8px 0;margin:14px 0">'
            f'{tag}<h3 style="margin:0 0 8px;color:#0a1f44">{escape(ann.title)}</h3>{linebreaks(escape(ann.message))}</div>'
            f'{attach}<p><a href="{escape(url)}">Read it on the portal</a></p></div>')


def deliver(ann_id):
    """Send a newly published announcement: the bell and phone app always; SMS and email when asked."""
    from communications.services import send_email, send_sms
    from notifications import services as notes
    from notifications.models import Notification as N
    from notifications.services import family_key
    from users.records import contacts
    ann = Announcement.objects.select_related('tenant', 'created_by').get(pk=ann_id)
    if ann.delivered_at:
        return ann.delivery
    tenant = ann.tenant
    url = reverse('announcements:detail', args=[ann.pk])
    full_url = tenant.portal_url.rstrip('/') + url if getattr(tenant, 'portal_url', '') else url
    body = ' '.join(ann.message.split())[:200]
    level = {'urgent': 'danger', 'important': 'warning'}.get(ann.priority, 'info')
    from users.models import Class
    ids = sorted(class_ids(ann))
    class_of = {c.pk: c for c in Class.objects.filter(pk__in=ids)}
    groups = []
    if ann.audience in PARENT_AUDIENCES:
        groups.append(('parents', N.ALL_PARENTS, N.CLASS_PARENTS))
    if ann.audience in STUDENT_AUDIENCES:
        groups.append(('students', N.ALL_STUDENTS, N.CLASS_STUDENTS))
    first = True
    for name, everyone, per_class in groups:
        targets = [(per_class, cid) for cid in ids] or [(everyone, None)]
        for audience, cid in targets:
            notes.notify(tenant, 'announcement', ann.title, audience, school_class=class_of.get(cid), body=body, url=url,
                         actor=ann.created_by, level=level, admin_feed=first, dedupe=f'ann:{ann.pk}:{name}:{cid or 0}')
            first = False
    if ann.audience in STAFF_AUDIENCES:
        notes.notify(tenant, 'announcement', ann.title, N.ALL_STAFF, body=body, url=url, actor=ann.created_by,
                     level=level, admin_feed=first, dedupe=f'ann:{ann.pk}:staff')

    sent = {'sms': 0, 'email': 0, 'families': 0}
    if ann.notify_parents:
        want_sms = ann.notify_channel in ('SMS', 'BOTH')
        want_email = ann.notify_channel in ('EMAIL', 'BOTH')
        sms_text, html = _sms_text(ann), _email_html(ann, full_url)
        subject = f'{"URGENT: " if ann.priority == "urgent" else ""}{ann.title}'
        phones, emails, families = set(), set(), set()
        if ann.audience in PARENT_AUDIENCES:
            for st in target_students(ann):
                families.add(family_key(st))
                if want_sms:
                    for _n, phone in contacts(st, 'SMS'):
                        k = ''.join(ch for ch in phone if ch.isdigit())[-10:]
                        if k and k not in phones:
                            phones.add(k)
                            sent['sms'] += 1 if send_sms(phone, sms_text)[0] else 0
                if want_email:
                    for _n, address in contacts(st, 'EMAIL'):
                        k = address.lower()
                        if k not in emails:
                            emails.add(k)
                            sent['email'] += 1 if send_email(address, subject, html, st)[0] else 0
        if ann.audience in STAFF_AUDIENCES:
            from users.models import Staff
            for s in Staff.objects.filter(tenant=tenant).select_related('user'):
                u = s.user
                if want_email and u.email and u.email.lower() not in emails:
                    emails.add(u.email.lower())
                    sent['email'] += 1 if send_email(u.email, subject, html)[0] else 0
                phone = getattr(u, 'phone', '') or ''
                k = ''.join(ch for ch in phone if ch.isdigit())[-10:]
                if want_sms and k and k not in phones:
                    phones.add(k)
                    sent['sms'] += 1 if send_sms(phone, sms_text)[0] else 0
        sent['families'] = len(families)
    Announcement.objects.filter(pk=ann.pk).update(delivered_at=timezone.now(), delivery=sent)
    return sent


# ─────────────────────────────────────────────────────────────────────────────
# Reach (for the composer) and reading (for the list)
# ─────────────────────────────────────────────────────────────────────────────

def reach(tenant):
    """Families and students per class, and the number of staff — the composer adds them up as you choose."""
    from notifications.services import family_key
    from users.models import Staff
    per = {}
    for st in Student.objects.filter(tenant=tenant, status__in=ENROLLED_STATUSES).only(
            'pk', 'class_assigned_id', 'parent_email', 'parent_phone', 'full_name', 'tenant_id', 'admission_number'):
        row = per.setdefault(st.class_assigned_id or 0, {'students': 0, 'families': set()})
        row['students'] += 1
        row['families'].add(family_key(st))
    everyone = set().union(*[r['families'] for r in per.values()]) if per else set()
    return {'classes': {str(k): {'students': v['students'], 'families': len(v['families'])} for k, v in per.items()},
            'all_families': len(everyone), 'all_students': sum(v['students'] for v in per.values()),
            'staff': Staff.objects.filter(tenant=tenant).count()}


def read_counts(anns):
    """{announcement id: number of people who opened it}"""
    from django.db.models import Count
    ids = [a.pk for a in anns]
    return dict(AnnouncementRead.objects.filter(announcement_id__in=ids).values('announcement_id')
                .annotate(n=Count('id')).values_list('announcement_id', 'n'))


def like_counts(anns, user):
    from django.db.models import Count
    ids = [a.pk for a in anns]
    counts = dict(AnnouncementReaction.objects.filter(announcement_id__in=ids, liked=True).values('announcement_id')
                  .annotate(n=Count('id')).values_list('announcement_id', 'n'))
    mine = set(AnnouncementReaction.objects.filter(announcement_id__in=ids, user=user, liked=True)
               .values_list('announcement_id', flat=True))
    return counts, mine


def audience_label(ann):
    names = sorted(ann.classes.values_list('name', flat=True))
    if ann.school_class_id and ann.school_class.name not in names:
        names.append(ann.school_class.name)
    who = dict(Announcement.AUDIENCES).get(ann.audience, ann.audience)
    return f'{who} · {", ".join(names)}' if names and ann.audience != 'staff' else f'{who} · whole school' \
        if ann.audience != 'staff' else who
