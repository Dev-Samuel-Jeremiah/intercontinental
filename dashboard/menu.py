"""
dashboard/menu.py
─────────────────
What each kind of staff sees: the school's administrators choose, per role
(teachers, account officers, librarians, proprietors), which sidebar sections
and links show, and which cards appear on their dashboard.

The list of sections and links is read from the sidebar template itself, so a
link added to the sidebar shows up on the settings page without more work.
A hidden section is also closed: its pages send the person back to their
dashboard, so hiding is not just cosmetic. Administrators always see everything.
"""
import re
from functools import lru_cache
from types import SimpleNamespace

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect
from django.template import Context, Template, TemplateSyntaxError
from django.template.loader import get_template
from django.urls import Resolver404, resolve

ROLES = [('TEACHER', 'Teachers'), ('HOD', 'Heads of department'), ('QA', 'Quality assurance'),
         ('ACCOUNT', 'Account officers'), ('LIB', 'Librarians'),
         ('PROPRIETOR', 'Proprietors'),
         ('HEAD_SCHOOL', 'Head of School'), ('PRINCIPAL', 'Principal'), ('HEAD_TEACHER', 'Head Teacher'),
         ('HEAD_ISLAMIYYA', 'Head of Islamiyya'), ('HEAD_DARUNNOR', 'Head of Darunnor')]
LEADERS = ('HEAD_SCHOOL', 'PRINCIPAL', 'HEAD_TEACHER', 'HEAD_ISLAMIYYA', 'HEAD_DARUNNOR')

# School administrators see everything — unless the super admin (the developer's account) limits one of them on
# Security → Administrator Permissions. Their limits are a person rule with this role.
ADMIN = 'ADMIN'
SUPER_ONLY = {'security:admin_access'}          # never offered to anyone else, so never limited away

# Which dashboard each role lands on (see dashboard.views.dashboard_router)
DASHBOARD_OF = {'TEACHER': 'teacher', 'HOD': 'teacher', 'QA': 'quality', 'ACCOUNT': 'admin', 'LIB': 'admin', 'PROPRIETOR': 'proprietor', ADMIN: 'admin',
                **{r: 'admin' for r in LEADERS}}        # the school's heads land on the school overview

CARDS = {
    'teacher': [('kpis', 'Numbers at the top'), ('today', "Today's timetable"), ('marking', 'Marking & tasks'),
                ('classes', 'My classes today'), ('form', 'My form class — who needs me'), ('exams', 'My exams'),
                ('homework', 'Homework I set'), ('events', 'Coming up')],
    'admin': [('kpis', 'Numbers at the top'), ('today', 'Today (attendance and lessons)'),
              ('waiting', 'Needs your attention'), ('results', 'Results'), ('support', 'Students to support'),
              ('fees', 'Fees this term'), ('events', 'Coming up'), ('targets', 'School targets')],
    'proprietor': [('kpis', 'Numbers at the top'), ('money', 'Money this term'), ('debts', 'How long debts have waited'),
                   ('enrolment', 'Enrolment'), ('ai', 'School intelligence'), ('sections', 'Sections side by side'),
                   ('targets', 'Targets'), ('fee_classes', 'Fee collection by class'), ('results', 'Results by class')],
}

# Hidden until an administrator says otherwise
DEFAULT_HIDDEN_GROUPS = {'TEACHER': ['grp-admissions', 'grp-idcards-safety'], 'HOD': ['grp-admissions', 'grp-idcards-safety'],
                         'QA': ['grp-admissions', 'grp-idcards-safety'], 'LIB': ['grp-admissions']}

# Links that can never be hidden or closed
LOCKED = {'dashboard:router'}
ALWAYS_OPEN_NAMESPACES = {'dashboard'}
# These apps also hold pages everyone needs (my profile, my results…), so hiding all their links keeps the rest open
SHARED_NAMESPACES = {'users', 'security', 'idcards', 'safety', 'results', 'timetable', 'payroll', 'finance',
                     'moments', 'staffchat', 'schoolai'}
ALWAYS_OPEN = {'users:change_password', 'users:logout', 'security:verify', 'security:setup', 'security:me',
               'security:backup_codes', 'idcards:my_id_card'}

PORTAL_GROUPS = {'grp-student', 'grp-parent'}        # the student and parent menus, not staff

# A subject teacher can always enter scores for their own classes and subjects (from My Classes), even when the
# school hides these links from the menu; the pages themselves only show the teacher's own classes.
OWN_CLASS_VIEWS = {'teaching:my_classes', 'results:manual_score_entry', 'results:cbt_scores_reference',
                   'results:score_sheet', 'results:score_upload', 'results:sheet_action'}


def _teaches(request):
    staff = getattr(request.user, 'staff', None)
    if staff is None:
        return False
    from users.models import StaffSubjectClass
    return StaffSubjectClass.objects.filter(staff=staff).exists()


# ─────────────────────────────────────────────────────────────────────────────
# Reading the sidebar
# ─────────────────────────────────────────────────────────────────────────────

class _Staff(SimpleNamespace):
    def __getattr__(self, name):                     # permission switches (can_…) may be on for anyone
        if name.startswith('can_'):
            return True
        if name == 'is_leader':
            return self.role in LEADERS
        raise AttributeError(name)


def _person(role):
    return SimpleNamespace(is_superuser=False, is_staff_user=True, is_student=False, is_parent=False,
                           is_authenticated=True, staff=_Staff(role=role))


def _holds(cond, role):
    """Would this {% if %} condition be true for a member of staff with this role?"""
    if 'menu_hidden' in cond or not re.search(r'\buser\b(?![s:])', cond):
        return True                                  # about the data or the menu settings, not the person
    try:
        return Template('{% if ' + cond + ' %}1{% endif %}').render(Context({'user': _person(role)})) == '1'
    except (TemplateSyntaxError, Exception):
        return True


_TAG = re.compile(r"\{%\s*(if|elif|else|endif)\b\s*(.*?)\s*%\}"
                  r"|<div class=\"nav-group\" id=\"(grp-[\w-]+)\">"
                  r"|<a href=\"\{% url '([\w:]+)'[^>]*class=\"nav-item\"(.*?)</a>", re.S)


@lru_cache(maxsize=1)
def sidebar():
    """[{'id', 'label', 'items': [{'name', 'label', 'roles'}]}] in sidebar order, staff menus only.
    'roles' are the roles that can see the link at all (some links are for administrators only)."""
    source = get_template('dashboard/base.html').template.source
    groups, stack, current = [], [], None        # stack: one list of (condition, wanted) per open {% if %}
    labels = dict(re.findall(r'id="(grp-[\w-]+)">\s*<div class="nav-section-hdr".*?class="sec-label">([^<]+)<',
                             source, re.S))
    for m in _TAG.finditer(source):
        tag, cond, gid, name, body = m.groups()
        if tag == 'if':
            stack.append([(cond, True)])
        elif tag == 'elif' and stack:
            stack[-1] = [(c, False) for c, _ in stack[-1]] + [(cond, True)]
        elif tag == 'else' and stack:
            stack[-1] = [(c, False) for c, _ in stack[-1]]
        elif tag == 'endif' and stack:
            stack.pop()
        elif gid:
            current = {'id': gid, 'label': _clean(labels.get(gid, gid)), 'items': []}
            if gid not in PORTAL_GROUPS:
                groups.append(current)
        elif name and current is not None:
            label = re.search(r'class="ni-label">([^<]+)<', body)
            conds = [c for level in stack for c in level]
            roles = [r for r, _ in ROLES if all(_holds(c, r) == wanted for c, wanted in conds)]
            current['items'].append({'name': name, 'label': _clean(label.group(1) if label else name), 'roles': roles})
    return groups


def _clean(text):
    return re.sub(r'\s+', ' ', text.replace('&amp;', '&')).strip()


def sections_for(role):
    """The sections (and links) this role can see at all — what the settings page offers to hide."""
    from dashboard.access import ADMIN_ONLY
    out = []
    for g in sidebar():
        if role == ADMIN:                         # administrators can be given (or refused) every page
            items = [i for i in g['items'] if i['name'] not in LOCKED and i['name'] not in SUPER_ONLY]
        else:
            items = [i for i in g['items'] if role in i['roles'] and i['name'] not in LOCKED and i['name'] not in ADMIN_ONLY]
        if items:
            out.append({'id': g['id'], 'label': g['label'], 'items': items})
    return out


# ─────────────────────────────────────────────────────────────────────────────
# The school's choices
# ─────────────────────────────────────────────────────────────────────────────

def default_hidden(role):
    hidden = set()
    for g in sections_for(role):
        if g['id'] in DEFAULT_HIDDEN_GROUPS.get(role, []):
            hidden.update(i['name'] for i in g['items'])
    return hidden


def person_rule(tenant, staff):
    """A person's own settings, or None when they follow their role's."""
    from security.models import MenuRule
    if tenant is None or staff is None:
        return None
    return MenuRule._default_manager.filter(tenant=tenant, staff=staff).first()


def saved_hidden(tenant, role, staff=None):
    """What is hidden: the person's own settings if they have some, else their role's (or the recommended)."""
    from security.models import MenuRule
    own = person_rule(tenant, staff)
    if own:
        return set(own.hidden)
    rule = MenuRule._default_manager.filter(tenant=tenant, role=role, staff__isnull=True).first() if tenant else None
    return set(rule.hidden) if rule else default_hidden(role)


def save(tenant, role, hidden, user=None, staff=None):
    """Store a role's choices, or one person's (staff given), keeping only names that exist."""
    from security.models import MenuRule
    allowed = {i['name'] for g in sections_for(role) for i in g['items']}
    dash = DASHBOARD_OF.get(role)
    allowed |= {f'{dash}:{k}' for k, _ in CARDS.get(dash, [])}
    clean = sorted(h for h in set(hidden) if h in allowed)
    if staff is not None:
        MenuRule._default_manager.update_or_create(tenant=tenant, staff=staff,
                                                   defaults={'role': role, 'hidden': clean, 'updated_by': user})
    else:
        MenuRule._default_manager.update_or_create(tenant=tenant, role=role, staff=None,
                                                   defaults={'hidden': clean, 'updated_by': user})
    return clean


def expand(role, hidden):
    """Add the ids of sections with nothing left to show (so the whole section disappears)."""
    out = set(hidden)
    offered = {g['id']: g['items'] for g in sections_for(role)}
    for g in sidebar():
        if all(i['name'] in out for i in offered.get(g['id'], [])):
            out.add(g['id'])
    return out


def is_admin_account(user, staff):
    return bool(user.is_superuser or (staff is not None and staff.role == ADMIN))


def restricted_role(user, tenant):
    """The role whose menu is limited, or None (unlimited administrators, students, parents, platform staff).
    An administrator is limited only when the super admin has set limits for them."""
    if not getattr(user, 'is_authenticated', False) or tenant is None:
        return None
    from maintenance.services import is_super_admin
    if is_super_admin(user):
        return None
    staff = getattr(user, 'staff', None)
    if is_admin_account(user, staff):
        return ADMIN if staff is not None and person_rule(tenant, staff) else None
    if staff is None or staff.role not in dict(ROLES):
        return None
    return staff.role


def hidden_for(request):
    """What the school has hidden from the signed-in person's role (these pages are closed too)."""
    if not hasattr(request, '_menu_hidden'):
        tenant = getattr(request, 'tenant', None)
        role = restricted_role(getattr(request, 'user', None), tenant)
        request._menu_hidden = expand(role, saved_hidden(tenant, role, request.user.staff)) if role else frozenset()
        request._menu_role = role
        request._menu_limits = {}
        if role == ADMIN:
            rule = person_rule(tenant, request.user.staff)
            request._menu_limits = dict(rule.limits or {}) if rule else {}
    return request._menu_hidden


def not_shown(request):
    """Everything left out of the person's sidebar: what the school hid, plus links they could only be
    turned away from (admin-only pages, a permission switch they do not have, a job they do not do)."""
    if not hasattr(request, '_menu_not_shown'):
        hidden = hidden_for(request)
        role = request._menu_role
        if role and role != ADMIN:                    # admin-only pages are theirs unless the super admin hid them
            from dashboard.access import closed_to
            user, tenant = request.user, request.tenant
            hidden = expand(role, set(hidden) | closed_to(user, tenant, user.staff))
        request._menu_not_shown = hidden
    return request._menu_not_shown


def blocked(role, hidden, view_name):
    """Is this page closed to the role? Hidden links are closed, and so is any page of an app
    whose every link is hidden (e.g. every admissions page when Admissions is hidden)."""
    if not role or not view_name or view_name in ALWAYS_OPEN:
        return False
    ns = view_name.split(':')[0]
    if ns in ALWAYS_OPEN_NAMESPACES:
        return False
    offered = {i['name'] for g in sections_for(role) for i in g['items']}
    if view_name in offered:
        return view_name in hidden
    if view_name in hidden:
        return True
    same_app = {name for name in offered if name.split(':')[0] == ns}
    return ns not in SHARED_NAMESPACES and bool(same_app) and same_app <= hidden


# ─────────────────────────────────────────────────────────────────────────────
# Wiring
# ─────────────────────────────────────────────────────────────────────────────

def context(request):
    return {'menu_hidden': not_shown(request)}


def can_open(request, target):
    """May the signed-in person open this page? target is a URL name ('security:audit') or a path ('/settings/').
    The same rule that closes pages (what the super admin or the school has hidden), so dashboards can leave out
    buttons and cards that would only turn them away."""
    hidden = hidden_for(request)
    role = getattr(request, '_menu_role', None)
    if not role or not target:
        return True
    name = target
    if target.startswith('/'):
        try:
            name = resolve(target.split('?')[0].split('#')[0]).view_name
        except Resolver404:
            return True
    return not blocked(role, hidden, name)


def _review_staff(request):
    """The app store reviewers' demo teacher: its menu only tidies the sidebar, security/review.py decides what
    opens (only its own class), so My Class's shortcuts work for it."""
    from security.review import accounts, kind
    return bool(accounts()) and kind(getattr(request, 'user', None)) == 'staff'


class MenuAccessMiddleware:
    """Closes the pages of hidden sections and links for the roles they are hidden from."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        hidden = hidden_for(request)
        refused = _admin_limit(request)
        if refused:
            return _refuse(request, refused)
        if hidden and not _review_staff(request):
            try:
                view_name = resolve(request.path_info).view_name
            except Resolver404:
                view_name = None
            if blocked(request._menu_role, hidden, view_name) and not (
                    view_name in OWN_CLASS_VIEWS and _teaches(request)):
                text = ('The super admin has not given you access to that page.' if request._menu_role == ADMIN
                        else 'The school has not given your role access to that page.')
                if request.headers.get('x-requested-with') == 'XMLHttpRequest' or \
                        'application/json' in request.headers.get('Accept', ''):
                    return JsonResponse({'ok': False, 'message': text}, status=403)
                messages.error(request, text)
                return redirect('dashboard:router')
        return self.get_response(request)


# ─────────────────────────────────────────────────────────────────────────────
# Administrators limited by the super admin: look but don't change, or change but don't delete
# ─────────────────────────────────────────────────────────────────────────────

# Things anyone may still do while view-only: their own account, reading and reacting, notifications and chat
VIEW_ONLY_ALLOWED = ALWAYS_OPEN | {'announcements:like', 'announcements:react', 'announcements:mark_read',
                                  'announcements:detail', 'users:my_profile', 'users:profile_update'}
VIEW_ONLY_ALLOWED_NAMESPACES = {'notifications', 'staffchat', 'dashboard', 'schoolai'}
_DELETE = re.compile(r'(^|[_:-])(delete|remove|destroy|purge|wipe)([_-]|$)')


def _admin_limit(request):
    """The message for a refused request from a limited administrator, or ''."""
    if request.method != 'POST' or getattr(request, '_menu_role', None) != ADMIN:
        return ''
    limits = getattr(request, '_menu_limits', {}) or {}
    if not limits:
        return ''
    try:
        view_name = resolve(request.path_info).view_name or ''
    except Resolver404:
        return ''
    if limits.get('read_only'):
        if view_name in VIEW_ONLY_ALLOWED or view_name.split(':')[0] in VIEW_ONLY_ALLOWED_NAMESPACES:
            return ''
        return 'The super admin has given you view-only access: you can look, but not make changes.'
    if limits.get('no_delete'):
        action = (request.POST.get('action') or '').lower()
        if _DELETE.search(view_name.split(':')[-1]) or _DELETE.search(action) or request.POST.get('delete'):
            return 'The super admin has not allowed you to delete records.'
    return ''


def _refuse(request, text):
    if request.headers.get('x-requested-with') == 'XMLHttpRequest' or \
            'application/json' in request.headers.get('Accept', ''):
        return JsonResponse({'ok': False, 'message': text}, status=403)
    messages.error(request, text)
    back = request.META.get('HTTP_REFERER') or ''
    from django.utils.http import url_has_allowed_host_and_scheme
    if back and url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()}):
        return redirect(back)
    return redirect('dashboard:router')
