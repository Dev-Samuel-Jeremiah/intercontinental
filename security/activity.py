"""
security/activity.py
────────────────────
User activity for the school's superuser: when each person signed in and out, and what they did —
every page they opened and every form they sent (only which page and which button, never what they
typed). Sign-in sessions and the audit trail fill in the rest.
"""
import re
from datetime import timedelta
from functools import lru_cache

from django.core.cache import cache
from django.db.models import Count, Max, Min, Q
from django.template.loader import get_template
from django.urls import Resolver404, resolve
from django.utils import timezone

from .models import ActivityLog, AuditEvent, LoginFailure, UserSession
from .services import client_ip, device_label

KEEP_DAYS = 180
ONLINE_MINUTES = 5
REPEAT_SECONDS = 60                  # the same page reopened within a minute is one visit

# Requests that are the page talking to itself, not the person doing something
_QUIET = re.compile(r'/(api|static|media|healthz?|heartbeat|ping|poll|unread|presence|typing|favicon)\b|'
                    r'\.(png|jpe?g|gif|svg|webp|ico|css|js|map|woff2?|pdf|csv|xlsx?)$', re.I)
_TITLE = re.compile(rb'<title[^>]*>(.*?)</title>', re.I | re.S)
_WORD = re.compile(r'^[a-z][a-z0-9_]{0,29}$')


@lru_cache(maxsize=1)
def _menu_labels():
    """{'users:class_arms': 'Classes & Arms', …} from the sidebar, staff and portal menus alike."""
    src = get_template('dashboard/base.html').template.source
    found = re.findall(r"<a href=\"\{% url '([\w:]+)'[^>]*class=\"nav-item\".*?class=\"ni-label\">([^<]+)<", src, re.S)
    labels = {}
    for name, label in found:
        labels.setdefault(name, re.sub(r'\s+', ' ', label.replace('&amp;', '&')).strip())
    return labels


def page_label(view_name, title=''):
    label = _menu_labels().get(view_name)
    if label:
        return label
    if title:
        return title
    word = (view_name or '').split(':')[-1].replace('_', ' ').strip()
    return word[:1].upper() + word[1:] if word else 'a page'


def _title(response, tenant):
    try:
        m = _TITLE.search(response.content[:6000])
    except Exception:
        return ''
    if not m:
        return ''
    text = re.sub(r'\s+', ' ', m.group(1).decode('utf-8', 'ignore')).strip()
    text = text.replace('&amp;', '&').replace('&#x27;', "'").replace('&quot;', '"')
    name = getattr(tenant, 'name', '') or ''
    for sep in (' | ', ' · ', ' — ', ' - '):
        if name and text.endswith(sep + name):
            text = text[:-len(sep + name)]
    return text[:120]


def _describe(request, response, view_name):
    tenant = request.tenant
    if request.method == 'GET':
        return 'Opened ' + page_label(view_name, _title(response, tenant))
    label = page_label(view_name)
    button = next((request.POST.get(k) for k in ('action', 'op') if _WORD.match(request.POST.get(k) or '')), '')
    verb = f'Pressed “{button.replace("_", " ")}”' if button else 'Sent a form'
    outcome = ' (refused)' if response.status_code in (401, 403) else \
        ' (failed)' if response.status_code >= 400 else ''
    return f'{verb} on {label}{outcome}'


def record(request, response):
    """Keep one line for a page opened or a form sent. Never raises."""
    try:
        user, tenant = getattr(request, 'user', None), getattr(request, 'tenant', None)
        if tenant is None or not getattr(user, 'is_authenticated', False) or _QUIET.search(request.path):
            return
        if getattr(response, 'streaming', False):
            return
        if request.method == 'GET':
            kind = response.get('Content-Type', '')
            if response.status_code != 200 or 'text/html' not in kind or \
                    request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.GET.get('format'):
                return
            if not cache.add(f'act:{user.pk}:{request.path}', 1, REPEAT_SECONDS):
                return
        elif request.method not in ('POST', 'PUT', 'PATCH', 'DELETE'):
            return
        try:
            view_name = resolve(request.path_info).view_name or ''
        except Resolver404:
            view_name = ''
        ActivityLog.objects.create(
            tenant=tenant, user=user, session_key=(getattr(request.session, 'session_key', '') or '')[:64],
            method=request.method, path=request.path[:255], view_name=view_name[:120],
            summary=_describe(request, response, view_name)[:255], status=response.status_code,
            ip=client_ip(request))
    except Exception:
        pass


def prune(tenant):
    if cache.add(f'act-prune:{tenant.pk}', 1, 24 * 3600):
        ActivityLog.objects.filter(tenant=tenant, at__lt=timezone.now() - timedelta(days=KEEP_DAYS)).delete()


# ─────────────────────────────────────────────────────────────────────────────
# Reading it back
# ─────────────────────────────────────────────────────────────────────────────

PERIODS = [('today', 'Today'), ('yesterday', 'Yesterday'), ('7', 'Last 7 days'), ('30', 'Last 30 days'),
           ('90', 'Last 90 days')]
KINDS = [('', 'Everyone'), ('admin', 'Administrators'), ('staff', 'Staff'), ('student', 'Students'),
         ('parent', 'Parents')]


def period_range(choice):
    today = timezone.localdate()
    start = {'today': today, 'yesterday': today - timedelta(days=1)}.get(choice)
    if start is None:
        days = int(choice) if str(choice).isdigit() and int(choice) in (7, 30, 90) else 7
        start = today - timedelta(days=days - 1)
    end = today - timedelta(days=1) if choice == 'yesterday' else today
    return start, end


def kind_of(user):
    if user.is_superuser:
        return 'admin', 'Administrator'
    if user.is_student:
        return 'student', 'Student'
    if user.is_parent:
        return 'parent', 'Parent'
    staff = user.staff if user.is_staff_user else None
    if staff and staff.role == 'ADMIN':
        return 'admin', staff.get_role_display()
    return 'staff', staff.get_role_display() if staff else 'Staff'


def _kind_q(kind):
    return {'admin': Q(is_superuser=True) | Q(staff_profiles__role='ADMIN'),
            'staff': Q(is_staff_user=True, is_superuser=False) & ~Q(staff_profiles__role='ADMIN'),
            'student': Q(is_student=True), 'parent': Q(is_parent=True)}.get(kind)


def _online_ids(tenant):
    since = timezone.now() - timedelta(minutes=ONLINE_MINUTES)
    recent = set(ActivityLog.objects.filter(tenant=tenant, at__gte=since).values_list('user_id', flat=True))
    live = set(UserSession.objects.filter(tenant=tenant, ended_at__isnull=True, last_seen__gte=since)
               .values_list('user_id', flat=True))
    return recent | live


def overview(tenant, start, end, kind='', q='', host=''):
    """The figures at the top and one row per person who signed in or did anything in the period."""
    from users.models import User
    sessions = UserSession.objects.filter(tenant=tenant, created_at__date__gte=start, created_at__date__lte=end)
    acts = ActivityLog.objects.filter(tenant=tenant, at__date__gte=start, at__date__lte=end)
    people = User.objects.filter(Q(pk__in=sessions.values('user_id')) | Q(pk__in=acts.values('user_id')))
    if _kind_q(kind) is not None:
        people = people.filter(_kind_q(kind))
    if q:
        people = people.filter(Q(username__icontains=q) | Q(first_name__icontains=q) | Q(last_name__icontains=q) |
                               Q(staff_profiles__full_name__icontains=q) | Q(student_profiles__full_name__icontains=q))
    people = list(people.distinct()[:500])
    ids = [p.pk for p in people]
    s_by = {r['user_id']: r for r in sessions.filter(user_id__in=ids).values('user_id')
            .annotate(n=Count('id'), first=Min('created_at'), last=Max('created_at'))}
    a_by = {r['user_id']: r for r in acts.filter(user_id__in=ids).values('user_id')
            .annotate(pages=Count('id', filter=Q(method='GET')), actions=Count('id', filter=~Q(method='GET')),
                      last=Max('at'))}
    latest = {}
    for us in UserSession.objects.filter(tenant=tenant, user_id__in=ids).order_by('user_id', '-created_at'):
        latest.setdefault(us.user_id, us)
    online = _online_ids(tenant)
    rows = []
    for p in people:
        s, a, us = s_by.get(p.pk, {}), a_by.get(p.pk, {}), latest.get(p.pk)
        last_seen = max([t for t in (a.get('last'), us.last_seen if us else None) if t], default=None)
        rows.append({'user': p, 'kind': kind_of(p), 'signins': s.get('n', 0), 'first_in': s.get('first'),
                     'last_in': us.created_at if us else None, 'last_seen': last_seen,
                     'pages': a.get('pages', 0), 'actions': a.get('actions', 0), 'online': p.pk in online,
                     'device': device_label(us.user_agent) if us else '', 'ip': us.ip if us else ''})
    rows.sort(key=lambda r: (not r['online'], -(r['last_seen'].timestamp() if r['last_seen'] else 0)))
    failed = LoginFailure.objects.filter(at__date__gte=start, at__date__lte=end)
    if host:
        failed = failed.filter(host=host)
    stats = {'people': len({r['user'].pk for r in rows if r['signins']}), 'online': len(online),
             'signins': sessions.count(), 'actions': acts.exclude(method='GET').count(),
             'pages': acts.filter(method='GET').count(), 'failed': failed.count()}
    return stats, rows


def known(tenant, user_id):
    """A person of this school, or someone who signed in or did something here; None otherwise."""
    from users.models import User
    return User.objects.filter(pk=user_id or 0).filter(
        Q(tenant=tenant) | Q(pk__in=UserSession.objects.filter(tenant=tenant).values('user_id')) |
        Q(pk__in=ActivityLog.objects.filter(tenant=tenant).values('user_id'))).first()


def person(tenant, user, start, end):
    """One person's sign-in sessions and a timeline of what they did, newest first, grouped by day."""
    sessions = list(UserSession.objects.filter(tenant=tenant, user=user, created_at__date__gte=start,
                                               created_at__date__lte=end).order_by('-created_at')[:100])
    now = timezone.now()
    for s in sessions:
        stop = s.ended_at or s.last_seen
        s.device = device_label(s.user_agent)
        s.minutes = max(0, int((stop - s.created_at).total_seconds() // 60)) if stop else 0
        s.live = s.ended_at is None and s.last_seen >= now - timedelta(minutes=ONLINE_MINUTES)
        h, m = divmod(s.minutes, 60)
        s.duration = (f'{h} h {m} min' if m else f'{h} h') if h else f'{m} min'
    items = []
    for a in ActivityLog.objects.filter(tenant=tenant, user=user, at__date__gte=start, at__date__lte=end)[:800]:
        items.append({'at': a.at, 'kind': 'action' if a.is_action else 'page', 'text': a.summary, 'path': a.path,
                      'ip': a.ip, 'bad': a.status >= 400})
    for e in AuditEvent.objects.filter(tenant=tenant, user=user, at__date__gte=start, at__date__lte=end)[:400]:
        kind = {'LOGIN': 'in', 'LOGOUT': 'out'}.get(e.action, 'change')
        text = {'in': 'Signed in', 'out': 'Signed out'}.get(kind, e.summary)
        items.append({'at': e.at, 'kind': kind, 'text': text, 'path': '', 'ip': e.ip, 'bad': False,
                      'device': device_label(e.user_agent) if kind == 'in' else ''})
    items.sort(key=lambda i: i['at'], reverse=True)
    days = []
    for item in items:
        day = timezone.localtime(item['at']).date()
        if not days or days[-1][0] != day:
            days.append((day, []))
        days[-1][1].append(item)
    totals = {'pages': sum(i['kind'] == 'page' for i in items), 'actions': sum(i['kind'] == 'action' for i in items),
              'changes': sum(i['kind'] == 'change' for i in items), 'signins': len(sessions)}
    return sessions, days, totals


def csv_rows(tenant, start, end, user=None):
    qs = ActivityLog.objects.filter(tenant=tenant, at__date__gte=start, at__date__lte=end).select_related('user')
    if user is not None:
        qs = qs.filter(user=user)
    yield ['When', 'Username', 'Name', 'What', 'Page', 'IP']
    for a in qs[:20000]:
        yield [timezone.localtime(a.at).strftime('%Y-%m-%d %I:%M %p'), a.user.username, a.user.display_name,
               a.summary, a.path, a.ip or '']
