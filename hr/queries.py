"""
hr/queries.py
─────────────
Staff queries: a formal written query to a member of staff, their reply (with
a letter or document if they wish), and the issuer's review.

Who may issue a query, and to whom, follows the school's line of authority:

    5  the super admin
    4  administrators and the proprietor
    3  the head of school and the principal
    2  the head teacher and the heads of Islamiyya and Darunnor
    1  heads of department (by role, or as head of a department) and quality assurance
    0  everyone else

Anyone ranked 1 or above may query staff ranked below them, never themselves.
Administrators, the proprietor, the head of school and the principal oversee
every query; others see the queries issued to them and those they issued.

The life of a query:

    OPEN (awaiting reply) ──reply──▶ ANSWERED (awaiting review) ──accept──▶ ACCEPTED
         ▲                                │                     ──reject──▶ REJECTED
         └────── ask for more ────────────┘
    OPEN or ANSWERED ──withdraw──▶ WITHDRAWN
    OPEN and past the deadline with no reply ──reject──▶ REJECTED

Only the person who issued the query, or an administrator, may decide it.
"""
import os
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape

from users.models import Staff

from .models import StaffQuery, StaffQueryEntry

Q = StaffQuery
MAX_TEXT = 8000
MIN_DETAILS = 30
MAX_FILE_BYTES = 10 * 1024 * 1024
DEFAULT_DAYS = 3                   # the usual time given to reply
MAX_DAYS = 60

ROLE_RANK = {'ADMIN': 4, 'PROPRIETOR': 4, 'HEAD_SCHOOL': 3, 'PRINCIPAL': 3,
             'HEAD_TEACHER': 2, 'HEAD_ISLAMIYYA': 2, 'HEAD_DARUNNOR': 2, 'HOD': 1, 'QA': 1}
OVERSEERS = ('ADMIN', 'PROPRIETOR', 'HEAD_SCHOOL', 'PRINCIPAL')

# Documents a reply (or the query's evidence) may carry, checked by their first bytes, not just their name
_SIGNATURES = {
    '.pdf': [b'%PDF'], '.doc': [b'\xd0\xcf\x11\xe0'], '.docx': [b'PK\x03\x04'],
    '.jpg': [b'\xff\xd8\xff'], '.jpeg': [b'\xff\xd8\xff'], '.png': [b'\x89PNG\r\n\x1a\n'], '.webp': [b'RIFF'],
}
CONTENT_TYPES = {
    '.pdf': 'application/pdf', '.doc': 'application/msword',
    '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png', '.webp': 'image/webp',
}
OPENS_IN_BROWSER = ('.pdf', '.jpg', '.jpeg', '.png', '.webp')


class QueryError(ValueError):
    pass


# ─────────────────────────────────────────────────────────────────────────────
# Who may do what
# ─────────────────────────────────────────────────────────────────────────────

def staff_of(user, tenant=None):
    if not getattr(user, 'is_authenticated', False):
        return None
    tenant_id = getattr(tenant, 'pk', None) or getattr(user, 'tenant_id', None)
    return Staff.objects.filter(user=user, tenant_id=tenant_id).first() if tenant_id else getattr(user, 'staff', None)


def _leads_department(staff):
    from curriculum.models import Department
    return Department.objects.filter(tenant_id=staff.tenant_id, hod=staff).exists()


def rank_of_staff(staff, heads=None):
    """The staff member's place in the line of authority. `heads`: ids of staff who head a department, when
    ranking many at once."""
    user = staff.user
    if user is not None and user.is_superuser:
        return 5 if user.is_staff else 4
    rank = ROLE_RANK.get(staff.role, 0)
    if rank == 0 and (staff.pk in heads if heads is not None else _leads_department(staff)):
        rank = 1
    return rank


def rank(user, tenant=None):
    if not getattr(user, 'is_authenticated', False):
        return 0
    if user.is_superuser:
        return 5 if user.is_staff else 4
    staff = staff_of(user, tenant)
    return rank_of_staff(staff) if staff else 0


def can_issue(user, tenant=None):
    return rank(user, tenant) >= 1


def oversees(user, tenant=None):
    """Sees every query in the school."""
    if not getattr(user, 'is_authenticated', False):
        return False
    if user.is_superuser:
        return True
    staff = staff_of(user, tenant)
    return bool(staff and staff.role in OVERSEERS)


def is_admin(user):
    return bool(getattr(user, 'is_authenticated', False) and user.is_superuser)


def targets(user, tenant):
    """The current staff this person may query: everyone ranked below them, never themselves."""
    mine = rank(user, tenant)
    if mine < 1:
        return []
    from curriculum.models import Department
    heads = set(Department.objects.filter(tenant=tenant, hod__isnull=False).values_list('hod_id', flat=True))
    people = (Staff.objects.filter(tenant=tenant, user__is_active=True).exclude(user=user)
              .select_related('user').order_by('full_name'))
    return [s for s in people if rank_of_staff(s, heads) < mine]


def can_view(user, query):
    return bool(getattr(user, 'is_authenticated', False)) and (
        query.staff.user_id == user.pk or query.issued_by_id == user.pk or oversees(user, query.tenant))


def is_subject(user, query):
    """The member of staff the query was issued to."""
    return query.staff.user_id == user.pk


def can_decide(user, query):
    if is_subject(user, query):
        return False
    return query.issued_by_id == user.pk or is_admin(user)


def visible(user, tenant):
    """Every query this person may open."""
    qs = Q.objects.filter(tenant=tenant)
    if oversees(user, tenant):
        return qs
    from django.db.models import Q as Where
    return qs.filter(Where(staff__user=user) | Where(issued_by=user))


# ─────────────────────────────────────────────────────────────────────────────
# Files
# ─────────────────────────────────────────────────────────────────────────────

def check_file(upload):
    """The file's lower-case extension, or QueryError saying what is wrong."""
    ext = os.path.splitext(upload.name or '')[1].lower()
    if ext not in _SIGNATURES:
        raise QueryError('Attach a PDF, a Word document (DOC or DOCX) or a photo (JPG, PNG or WEBP).')
    if upload.size > MAX_FILE_BYTES:
        raise QueryError('The document is larger than 10 MB. Save a smaller copy (for a scan, a lower resolution) '
                         'and try again.')
    head = upload.read(12)
    upload.seek(0)
    if not any(head.startswith(sig) for sig in _SIGNATURES[ext]) or (ext == '.webp' and head[8:12] != b'WEBP'):
        raise QueryError(f'That file is not a real {ext[1:].upper()} file. Open it, save it again, and attach it.')
    return ext


def _clean_name(name):
    base = os.path.basename(name or 'document')
    keep = ''.join(c for c in base if c.isalnum() or c in ' ._-()').strip() or 'document'
    return keep[-160:]


# ─────────────────────────────────────────────────────────────────────────────
# Issuing
# ─────────────────────────────────────────────────────────────────────────────

def default_deadline(today=None):
    return (today or timezone.localdate()) + timedelta(days=DEFAULT_DAYS)


def _title_of(user, tenant):
    if user.is_superuser and user.is_staff:
        return 'Administrator'
    staff = staff_of(user, tenant)
    if staff is None:
        return 'Administrator'
    if staff.role in ('TEACHER',) and _leads_department(staff):
        return 'Head of Department'
    return staff.get_role_display()


def name_of(user, tenant):
    staff = staff_of(user, tenant)
    return (staff.full_name if staff else '') or user.get_full_name() or user.username


def _next_reference(tenant, year):
    prefix = f'QRY/{year}/'
    taken = Q.objects.filter(tenant=tenant, reference__startswith=prefix).values_list('reference', flat=True)
    numbers = [int(r[len(prefix):]) for r in taken if r[len(prefix):].isdigit()]
    return f'{prefix}{(max(numbers) if numbers else 0) + 1:03d}'


def issue(user, tenant, staff, *, subject, details, category, respond_by, incident_date=None, attachment=None):
    if not can_issue(user, tenant):
        raise QueryError('Only administrators, the school\'s heads, heads of department and quality assurance '
                         'can issue a query.')
    if staff is None or staff.tenant_id != tenant.pk:
        raise QueryError('Choose the member of staff to query.')
    if staff.pk not in {s.pk for s in targets(user, tenant)}:
        raise QueryError(f'You cannot query {staff.full_name}: a query goes to staff below you, '
                         'and never to yourself.')
    subject = ' '.join((subject or '').split())[:160]
    details = (details or '').strip()[:MAX_TEXT]
    if category not in dict(Q.CATEGORIES):
        raise QueryError('Choose what the query is about.')
    if len(subject) < 5:
        raise QueryError('Give the query a subject line (for example "Lateness to school on 12 December").')
    if len(details) < MIN_DETAILS:
        raise QueryError('Set out the matter in full: what happened, when, and what the staff member must explain.')
    today = timezone.localdate()
    if respond_by is None:
        raise QueryError('Choose the date the reply is due.')
    if respond_by < today:
        raise QueryError('The reply cannot be due before today.')
    if respond_by > today + timedelta(days=MAX_DAYS):
        raise QueryError(f'Give at most {MAX_DAYS} days to reply.')
    if incident_date and incident_date > today:
        raise QueryError('The date of the incident cannot be in the future.')
    if attachment:
        check_file(attachment)
    for _ in range(5):
        query = Q(tenant=tenant, staff=staff, issued_by=user, issuer_name=name_of(user, tenant)[:255],
                  issuer_title=_title_of(user, tenant)[:80], category=category, subject=subject,
                  details=details, incident_date=incident_date, respond_by=respond_by,
                  reference=_next_reference(tenant, today.year))
        if attachment:
            query.attachment, query.attachment_name = attachment, _clean_name(attachment.name)
        try:
            with transaction.atomic():
                query.save()
            break
        except IntegrityError:           # two queries issued at the same moment took the same number
            continue
    else:
        raise QueryError('The query could not be numbered. Please try again.')
    _audit(user, query, 'QUERY_ISSUED', f'Query {query.reference} issued to {staff.full_name}: {subject}')
    _tell_staff(query, f'You have been issued a query: {query.subject}',
                f'Ref {query.reference} · reply by {query.respond_by:%d %b %Y}', level='warning', email=True)
    return query


# ─────────────────────────────────────────────────────────────────────────────
# The exchange
# ─────────────────────────────────────────────────────────────────────────────

def mark_seen(query, user):
    if is_subject(user, query) and not query.seen_at:
        query.seen_at = timezone.now()
        query.save(update_fields=['seen_at', 'updated_at'])


def reply(query, user, body, attachment=None):
    if not is_subject(user, query):
        raise QueryError('Only the member of staff the query was issued to can reply to it.')
    if query.status != Q.OPEN:
        raise QueryError('This query is not waiting for your reply.' if not query.is_closed
                         else 'This query has been closed.')
    body = (body or '').strip()[:MAX_TEXT]
    if attachment:
        check_file(attachment)
    if len(body) < 20 and not attachment:
        raise QueryError('Write your reply (at least a sentence or two), or attach your reply letter.')
    now = timezone.now()
    with transaction.atomic():
        entry = StaffQueryEntry(tenant_id=query.tenant_id, query=query, kind=StaffQueryEntry.REPLY, author=user,
                                author_name=query.staff.full_name, body=body)
        if attachment:
            entry.attachment, entry.attachment_name = attachment, _clean_name(attachment.name)
        entry.save()
        query.status, query.responded_at = Q.ANSWERED, now
        query.seen_at = query.seen_at or now
        query.save(update_fields=['status', 'responded_at', 'seen_at', 'updated_at'])
    late = timezone.localdate() > query.respond_by
    _audit(user, query, 'QUERY_REPLIED', f'{query.staff.full_name} replied to query {query.reference}'
           + (' (after the deadline)' if late else ''))
    _tell_issuer(query, f'{query.staff.full_name} has replied to query {query.reference}',
                 query.subject + (' · replied after the deadline' if late else ''),
                 level='warning' if late else 'info')
    return entry


def ask_more(query, user, body, respond_by, attachment=None):
    """The issuer is not satisfied yet: ask for more, and give a new date to reply by."""
    if not can_decide(user, query):
        raise QueryError('Only the person who issued this query, or an administrator, can do that.')
    if query.status != Q.ANSWERED:
        raise QueryError('You can ask for more once the staff member has replied.')
    body = (body or '').strip()[:MAX_TEXT]
    if len(body) < 10:
        raise QueryError('Say what more you need the staff member to explain.')
    today = timezone.localdate()
    if respond_by is None or respond_by < today or respond_by > today + timedelta(days=MAX_DAYS):
        raise QueryError(f'Choose a new date to reply by, from today up to {MAX_DAYS} days ahead.')
    if attachment:
        check_file(attachment)
    with transaction.atomic():
        entry = StaffQueryEntry(tenant_id=query.tenant_id, query=query, kind=StaffQueryEntry.REQUEST, author=user,
                                author_name=name_of(user, query.tenant), body=body)
        if attachment:
            entry.attachment, entry.attachment_name = attachment, _clean_name(attachment.name)
        entry.save()
        query.status, query.respond_by = Q.OPEN, respond_by
        query.save(update_fields=['status', 'respond_by', 'updated_at'])
    _audit(user, query, 'QUERY_MORE', f'Further explanation asked on query {query.reference}')
    _tell_staff(query, f'More explanation needed on query {query.reference}',
                f'{query.subject} · reply by {respond_by:%d %b %Y}', level='warning', email=True)
    return entry


def decide(query, user, accept, note='', action=''):
    """Accept or reject the staff member's explanation. A query whose deadline passed without a reply may
    be rejected too."""
    if not can_decide(user, query):
        raise QueryError('Only the person who issued this query, or an administrator, can decide it.')
    note = (note or '').strip()[:MAX_TEXT]
    if accept:
        if query.status != Q.ANSWERED:
            raise QueryError('You can accept a reply once the staff member has replied.')
        action = action if action in dict(Q.ACTIONS) else 'NONE'
        status = Q.ACCEPTED
    else:
        if not (query.status == Q.ANSWERED or query.overdue):
            raise QueryError('You can reject the query once the staff member has replied, or once the date to '
                             'reply by has passed without a reply.')
        if action not in dict(Q.ACTIONS):
            raise QueryError('Choose the action taken.')
        if len(note) < 10:
            raise QueryError('Give the reason for rejecting the reply — the staff member will read it.')
        status = Q.REJECTED
    query.status, query.decision_note, query.action_taken = status, note, action
    query.decided_by, query.decided_at = user, timezone.now()
    query.save(update_fields=['status', 'decision_note', 'action_taken', 'decided_by', 'decided_at', 'updated_at'])
    verb = 'accepted' if accept else 'rejected'
    _audit(user, query, 'QUERY_DECIDED', f'Reply to query {query.reference} {verb} '
                                         f'({query.get_action_taken_display()})')
    _tell_staff(query, f'Your reply to query {query.reference} was {verb}',
                (note[:200] if note else query.get_action_taken_display()),
                level='success' if accept else 'danger', email=not accept)
    return query


def withdraw(query, user, note=''):
    if not can_decide(user, query):
        raise QueryError('Only the person who issued this query, or an administrator, can withdraw it.')
    if query.is_closed:
        raise QueryError('This query is already closed.')
    note = (note or '').strip()[:MAX_TEXT]
    if len(note) < 5:
        raise QueryError('Say why the query is being withdrawn.')
    query.status, query.decision_note, query.action_taken = Q.WITHDRAWN, note, ''
    query.decided_by, query.decided_at = user, timezone.now()
    query.save(update_fields=['status', 'decision_note', 'action_taken', 'decided_by', 'decided_at', 'updated_at'])
    _audit(user, query, 'QUERY_WITHDRAWN', f'Query {query.reference} withdrawn')
    _tell_staff(query, f'Query {query.reference} has been withdrawn', note[:200], level='info')
    return query


# ─────────────────────────────────────────────────────────────────────────────
# Lists and counts
# ─────────────────────────────────────────────────────────────────────────────

def counts(qs):
    today = timezone.localdate()
    return {
        'open': qs.filter(status=Q.OPEN).count(),
        'overdue': qs.filter(status=Q.OPEN, respond_by__lt=today).count(),
        'review': qs.filter(status=Q.ANSWERED).count(),
        'closed': qs.filter(status__in=Q.CLOSED).count(),
        'all': qs.count(),
    }


def menu_counts(user, tenant):
    """For the sidebar badge: queries waiting for my reply, and replies waiting for my review."""
    mine = Q.objects.filter(tenant=tenant, staff__user=user, status=Q.OPEN).count()
    review = Q.objects.filter(tenant=tenant, issued_by=user, status=Q.ANSWERED).exclude(staff__user=user).count()
    return mine + review


# ─────────────────────────────────────────────────────────────────────────────
# Notices and the audit log
# ─────────────────────────────────────────────────────────────────────────────

def _url(query):
    return reverse('hr:query', args=[query.pk])


def _tell_staff(query, title, body, level='info', email=False):
    from notifications import services as notify
    user = query.staff.user
    notify.to_user(user, 'query', title[:160], tenant=query.tenant, body=body[:300], url=_url(query),
                   level=level, admin_feed=False, actor=query.decided_by or query.issued_by)
    if email and user and user.email:
        _email(user.email, query, title)


def _tell_issuer(query, title, body, level='info'):
    from notifications import services as notify
    if query.issued_by_id:
        notify.to_user(query.issued_by, 'query', title[:160], tenant=query.tenant, body=body[:300],
                       url=_url(query), level=level, admin_feed=False, actor=query.staff.user)


def _email(address, query, title):
    try:
        from communications.services import send_email
        send_email(address, f'{title} — {query.tenant.name}',
                   f'<p>Dear {escape(query.staff.full_name)},</p>'
                   f'<p>{escape(title)} (ref. {escape(query.reference)}).</p>'
                   f'<p>Please sign in to the staff portal and open <b>Staff Queries</b> to read it'
                   f'{"" if query.is_closed else f" and reply by {query.respond_by:%d %B %Y}"}.</p>')
    except Exception:                                   # noqa: BLE001 — an email must never undo the action
        pass


def _audit(user, query, action, summary):
    try:
        from security import services as sec
        sec.log_event(action, summary, user=user, tenant=query.tenant, obj=query, category='ADMIN')
    except Exception:                                   # noqa: BLE001
        pass
