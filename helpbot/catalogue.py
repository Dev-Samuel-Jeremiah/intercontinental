"""
Every page of the sidebar, where it sits (Module › Section › Link), and what the page is for — read from the sidebar
template itself, so a page added to the sidebar is known to Ask Me without more work.

`open_to(request)` answers the question Ask Me asks before every answer: which of these pages can THIS person open?
It evaluates the sidebar's own {% if %} conditions for the real signed-in user, then applies the same rule that closes
pages (what the school or the super admin has hidden from their role). So Ask Me never explains a page the person
cannot reach.
"""
import html
import re
from functools import lru_cache

from django.template import Context, Template
from django.template.loader import get_template
from django.urls import NoReverseMatch, URLPattern, URLResolver, get_resolver, reverse

# Pages everyone signed in can open, though they are not sidebar links (their account, notifications…)
ACCOUNT_PAGES = {
    'users:my_profile': ('My profile', 'Your name and photo (top right) › My profile'),
    'users:change_password': ('Change password', 'Your name and photo (top right) › Change password'),
    'security:me': ('My sign-in & security', 'Your name and photo (top right) › My sign-in & security'),
    'notifications:list': ('Notifications', 'The bell at the top of every page'),
}

# Pages opened from a button on a sidebar page: (label, the sidebar page, the button)
SUB_PAGES = {
    'safety:staff_attendance_download': ('Download staff attendance', 'safety:staff_attendance', 'Download'),
}

_TOKENS = re.compile(
    r"\{%\s*(if|elif|else|endif)\b\s*(.*?)\s*%\}"
    r"|<span class=\"mod-label\">(.*?)</span>"
    r"|<div class=\"nav-group\" id=\"(grp-[\w-]+)\">\s*<div class=\"nav-section-hdr\"[^>]*>\s*<span class=\"sec-label\">([^<]+)<"
    r"|<a href=\"\{% url '([\w:]+)'[^>]*class=\"nav-item\"(.*?)</a>", re.S)


def clean(text):
    text = re.sub(r'\{%.*?%\}|\{\{.*?\}\}', '', text or '')
    text = html.unescape(re.sub(r'<[^>]+>', '', text))
    return re.sub(r'\s+', ' ', text).strip(' ·-–')


@lru_cache(maxsize=1)
def pages():
    """{url_name: {'name', 'label', 'module', 'section', 'group', 'path', 'conds': [(condition, wanted)]}} in sidebar
    order. The same link may sit in two menus (the student's and the parent's): each place is kept in 'places'."""
    source = get_template('dashboard/base.html').template.source
    start = source.find('<nav')
    source = source[start:] if start > 0 else source
    out, stack = {}, []
    module, section, group = 'Home', '', ''
    for m in _TOKENS.finditer(source):
        tag, cond, mod, gid, sec, name, body = m.groups()
        if tag == 'if':
            stack.append([(cond, True)])
        elif tag == 'elif' and stack:
            stack[-1] = [(c, False) for c, _ in stack[-1]] + [(cond, True)]
        elif tag == 'else' and stack:
            stack[-1] = [(c, False) for c, _ in stack[-1]]
        elif tag == 'endif' and stack:
            stack.pop()
        elif mod is not None:
            module, section, group = clean(mod) or 'Home', '', ''
            if module.startswith('My Class'):
                module = 'My Class'
        elif gid:
            group, section = gid, clean(sec)
        elif name:
            label = re.search(r'class="ni-label">(.*?)</span>', body or '', re.S)
            label = clean(label.group(1)) if label else name
            conds = [c for level in stack for c in level]
            path = ' › '.join(dict.fromkeys(p for p in (module, section, label) if p))
            place = {'module': module, 'section': section, 'group': group, 'path': path, 'conds': conds}
            if name in out:
                out[name]['places'].append(place)
            else:
                out[name] = {'name': name, 'label': label, **place, 'places': [place]}
    for name, (label, parent, button) in SUB_PAGES.items():
        if parent in out:
            places = [{**pl, 'path': f'{pl["path"]} › {button}'} for pl in out[parent]['places']]
            out[name] = {**out[parent], 'name': name, 'label': label, 'path': places[0]['path'], 'places': places}
    for name, (label, path) in ACCOUNT_PAGES.items():
        out.setdefault(name, {'name': name, 'label': label, 'module': 'Account', 'section': '', 'group': '',
                              'path': path, 'conds': [], 'places': [{'path': path, 'conds': [], 'group': ''}],
                              'account': True})
    return out


@lru_cache(maxsize=1)
def _views():
    """{url_name: view function} for every named URL (to read what each page is for from its docstring)."""
    found = {}

    def walk(patterns, ns):
        for p in patterns:
            if isinstance(p, URLResolver):
                walk(p.url_patterns, f'{ns}{p.namespace}:' if p.namespace else ns)
            elif isinstance(p, URLPattern) and p.name:
                found.setdefault(ns + p.name, p.callback)
    walk(get_resolver('lms_project.tenant_urls').url_patterns, '')
    return found


@lru_cache(maxsize=512)
def about(name):
    """The first sentence or two of the page's view docstring: what the page is for."""
    view = _views().get(name)
    view = getattr(view, 'view_class', None) or view
    doc = (getattr(view, '__doc__', '') or '').strip()
    if not doc or doc.startswith(('Display', 'Dispatch')) and 'class' in doc[:40]:
        return ''
    doc = re.split(r'\n\s*\n', doc)[0]
    return re.sub(r'\s+', ' ', doc)[:300]


def url_of(name):
    try:
        return reverse(name)
    except NoReverseMatch:
        return ''


# ─────────────────────────────────────────────────────────────────────────────
# Who can open what
# ─────────────────────────────────────────────────────────────────────────────

@lru_cache(maxsize=256)
def _compiled(cond):
    return Template('{% if ' + cond + ' %}1{% endif %}')


def _holds(cond, ctx):
    try:
        return _compiled(cond).render(ctx) == '1'
    except Exception:                                  # noqa: BLE001 — an odd condition never breaks the help
        return False


def open_to(request):
    """The url names this person can open: sidebar links whose conditions hold for them and that the school has not
    closed to their role, plus their own account pages. Worked out once per request."""
    if hasattr(request, '_helpbot_open'):
        return request._helpbot_open
    from dashboard import menu
    user = request.user
    try:
        not_shown = menu.not_shown(request)
    except Exception:                                  # noqa: BLE001
        not_shown = frozenset()
    my = {}
    try:
        from teaching.my_class import context as my_class
        my = my_class(request)
    except Exception:                                  # noqa: BLE001
        pass
    ctx = Context({'user': user, 'request': request, 'menu_hidden': not_shown,
                   'tenant': getattr(request, 'tenant', None), **my})
    teaches = None
    allowed, where = set(), {}
    for name, page in pages().items():
        if page.get('account'):
            allowed.add(name)
            continue
        held = next((place for place in page['places']
                     if all(_holds(c, ctx) == wanted for c, wanted in place['conds'])), None)
        if held is None:
            if name in menu.OWN_CLASS_VIEWS:            # subject teachers keep score entry for their own classes
                teaches = menu._teaches(request) if teaches is None else teaches
                if teaches:
                    allowed.add(name)
            continue
        try:
            if menu.can_open(request, name):
                allowed.add(name)
                where[name] = held['path']
        except Exception:                              # noqa: BLE001
            allowed.add(name)
    _dashboard_tools(request, allowed, where, not_shown, bool(my.get('my_class')))
    request._helpbot_open, request._helpbot_where = allowed, where
    return allowed


def _dashboard_tools(request, allowed, where, not_shown, form_teacher):
    """Teachers also reach pages from the day-to-day tools card on their dashboard (some, such as lesson notes, are
    not in their sidebar)."""
    from dashboard import menu
    from teaching.templatetags.teacher_cards import TOOLS
    staff = getattr(request.user, 'staff', None)
    if staff is None or request.user.is_superuser:
        return
    if menu.DASHBOARD_OF.get(staff.role) != 'teacher' and not menu._teaches(request):
        return
    for name, _icon, label, _sub, needs_form in TOOLS:
        if name in allowed or name in not_shown or (needs_form and not form_teacher):
            continue
        try:
            ok = menu.can_open(request, name)
        except Exception:                              # noqa: BLE001
            ok = False
        if ok and name in pages():
            allowed.add(name)
            where[name] = f'Dashboard › Day-to-day tools › {label}'


def place_for(name, request=None):
    """The menu path to show this person (the student's or the parent's place when a link is in both)."""
    where = getattr(request, '_helpbot_where', None) or {}
    if name in where:
        return where[name]
    page = pages().get(name)
    return page['path'] if page else ''
