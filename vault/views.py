"""
vault/views.py
──────────────
The Learning Vault pages: the archive (every class the person may open), a
class (its subjects), a subject (its materials by term and topic), a material
(played or shown in the page), the file itself, and the office's add / edit /
remove. Who may do what is in vault/access.py.
"""
import os
import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Count, F, Max, Q, Sum
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from users.models import Class, ClassSubject, Subject

from . import access, media
from .models import TERMS, Material

TERM_KEYS = [k for k, _ in TERMS]
DOWNLOAD_THROUGH_SITE = 60 * media.MB          # smaller files download through the site (works in the iPhone app)


def _deny(request, text='The Learning Vault is for staff.'):
    messages.error(request, text)
    return redirect('dashboard:router')


def _int(raw):
    raw = str(raw or '').strip()
    return int(raw) if raw.isdigit() else 0


def _natural(text):
    return [int(p) if p.isdigit() else p for p in re.split(r'(\d+)', (text or '').upper())]


def _visible(user):
    """Every material the person may open."""
    ids = access.class_ids(user)
    rows = Material.objects.all()
    if ids is not None:
        rows = rows.filter(classes__in=ids).distinct()
    return rows


def _mono(name):
    """A short badge for a class or subject: 'JSS 1A' → 'J1A', 'BASIC SCIENCE' → 'BS', 'MATHEMATICS' → 'MA'."""
    words = [w for w in re.split(r'[\s/&().,-]+', (name or '').upper()) if w]
    if not words:
        return '?'
    digits = next((w for w in words if any(ch.isdigit() for ch in w)), '')
    if digits:
        first = words[0][0] if words[0] != digits else ''
        return (first + digits)[:3]
    letters = [w for w in words if w.isalpha() and w not in ('AND', 'OF', 'THE')]
    if len(letters) >= 2:
        return letters[0][0] + letters[1][0]
    return words[0][:2]


def _hue(pk):
    return (int(pk or 0) * 47) % 360


def _decorate(classes):
    for c in classes:
        c.mono, c.hue = _mono(c.name), _hue(c.pk)
    return classes


# The stages of a school, youngest first: classes are listed in this order, not the alphabet's
STAGES = [r'\bCR[EÈ]CHE\b|\bDAY ?CARE\b', r'\bPLAY ?GROUP\b|\bTODDLERS?\b', r'\bPRE[- ]?NURSERY\b|\bPRE[- ]?SCHOOL\b',
          r'\bNURSERY\b', r'\bK\.?G\.?\b|\bKINDERGARTEN\b|\bRECEPTION\b',
          r'\bPRIMARY\b|\bPRY\b|\bBASIC\b|\bGRADE\b|\bYEAR\b|\bCLASS\b|\bSTANDARD\b',
          r'\bJ\.?S\.?S?\b|\bJUNIOR\b', r'\bS\.?S\.?S?\b|\bSENIOR\b']
STAGE_RES = [re.compile(p) for p in STAGES]


def _stage(c):
    text = f'{c.level or ""} {c.name or ""}'.upper()
    return next((i for i, rx in enumerate(STAGE_RES) if rx.search(text)), len(STAGE_RES))


def _school_order(c):
    """Creche, nursery, KG, primary, JSS, SS, then everything else; within a stage JSS 1 before JSS 2, A before B."""
    return (_stage(c), _natural(c.level or c.name), _natural(c.name))


def _by_level(classes):
    """[(level, [class, …]), …] — year groups in school order (for ticking every arm of a year at once)."""
    groups = {}
    for c in sorted(classes, key=_school_order):
        groups.setdefault(c.level or c.name, []).append(c)
    return list(groups.items())


def _by_section(classes, tenant):
    """[(section name or '', [class, …]), …] — the school's sections, each class once, in school order. A school
    without sections gets one group with no name."""
    from saas_admin.models import Campus
    classes = sorted(classes, key=_school_order)
    if not classes:
        return []
    sections = list(Campus.objects.filter(tenant=tenant, active=True).order_by('pk').prefetch_related('classes'))
    if not sections:
        return [('', classes)]
    home = {}
    for sec in sections:
        for cid in (c.pk for c in sec.classes.all()):
            home.setdefault(cid, sec.pk)
    out = [(sec.name, [c for c in classes if home.get(c.pk) == sec.pk]) for sec in sections]
    out.append(('Other classes', [c for c in classes if c.pk not in home]))
    out = [(name, rows) for name, rows in out if rows]
    if len(out) == 1 and out[0][0] == 'Other classes':        # no class is in a section yet
        out = [('All classes', out[0][1])]
    return out


# ─────────────────────────────────────────────────────────────────────────────
# The archive
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def home(request):
    user = request.user
    if not access.may_enter(user):
        return _deny(request)
    ids = access.class_ids(user)
    mine = access.my_classes(user)
    classes = Class.objects.all() if ids is None else Class.objects.filter(pk__in=ids)
    classes = classes.annotate(
        n_materials=Count('vault_materials', distinct=True),
        n_videos=Count('vault_materials', filter=Q(vault_materials__kind=media.VIDEO), distinct=True),
        n_subjects=Count('class_subjects', distinct=True),
    )
    classes = list(classes)
    for c in _decorate(classes):
        c.mine = mine.get(c.pk, '')
    visible = _visible(user)
    q = ' '.join((request.GET.get('q') or '').split())[:80]
    results = []
    if q:
        results = list(visible.filter(Q(title__icontains=q) | Q(topic__icontains=q) | Q(description__icontains=q)
                                      | Q(subject__name__icontains=q))
                       .select_related('subject').prefetch_related('classes').order_by('-created_at')[:60])
    recent = list(visible.select_related('subject').prefetch_related('classes').order_by('-created_at')[:8])
    stats = None
    if access.may_manage(user):
        every = Material.objects.all()
        stats = every.aggregate(total=Count('id'), size=Sum('size'),
                                videos=Count('id', filter=Q(kind=media.VIDEO)),
                                docs=Count('id', filter=Q(kind__in=(media.DOCUMENT, media.SLIDES))))
        stats['size'] = media.nice_size(stats['size'] or 0) or '0 MB'
        stats['covered'] = sum(1 for c in classes if c.n_materials)
    own = [c for c in classes if c.mine]
    return render(request, 'vault/home.html', {
        'groups': _by_section(classes, request.tenant), 'own': sorted(own, key=_school_order),
        'sees_all': ids is None, 'manager': access.may_manage(user), 'can_add': access.may_upload(user),
        'stats': stats, 'total_classes': len(classes),
        'q': q, 'results': results, 'recent': recent,
    })


@login_required
def class_view(request, pk):
    user = request.user
    if not access.may_enter(user):
        return _deny(request)
    cls = get_object_or_404(Class, pk=pk)
    if not access.may_open_class(user, cls):
        return _deny(request, 'That class is not one of yours. Ask the office to add it to your subject allocation.')
    mine = access.taught_subjects(user, cls)
    counts = {}
    for row in (Material.objects.filter(classes=cls).order_by().values('subject_id', 'kind')
                .annotate(n=Count('id', distinct=True), last=Max('created_at'))):
        c = counts.setdefault(row['subject_id'], {'total': 0, 'videos': 0, 'docs': 0, 'other': 0, 'last': None})
        c['total'] += row['n']
        key = 'videos' if row['kind'] == media.VIDEO else 'docs' if row['kind'] in (media.DOCUMENT, media.SLIDES) \
            else 'other'
        c[key] += row['n']
        c['last'] = max(filter(None, (c['last'], row['last'])), default=None)
    subject_ids = set(ClassSubject.objects.filter(school_class=cls).values_list('subject_id', flat=True))
    subject_ids |= set(counts) | mine
    empty = {'total': 0, 'videos': 0, 'docs': 0, 'other': 0, 'last': None}
    rows = [{'subject': s, 'mine': s.pk in mine, 'mono': _mono(s.name), 'hue': _hue(s.pk), **counts.get(s.pk, empty)}
            for s in Subject.objects.filter(pk__in=subject_ids)]
    rows.sort(key=lambda r: (not r['mine'], r['subject'].name))
    return render(request, 'vault/class.html', {
        'cls': cls, 'rows': rows, 'manager': access.may_manage(user), 'can_add': access.may_upload(user, cls),
        'total': sum(r['total'] for r in rows), 'videos': sum(r['videos'] for r in rows),
        'with_materials': sum(1 for r in rows if r['total']),
    })


@login_required
def subject_view(request, cid, sid):
    user = request.user
    if not access.may_enter(user):
        return _deny(request)
    cls = get_object_or_404(Class, pk=cid)
    subject = get_object_or_404(Subject, pk=sid)
    if not access.may_open_class(user, cls):
        return _deny(request, 'That class is not one of yours. Ask the office to add it to your subject allocation.')
    base = Material.objects.filter(classes=cls, subject=subject)
    kind_counts = dict(base.order_by().values_list('kind').annotate(n=Count('id')))
    tabs = [{'key': k, 'label': media.KIND_PLURAL[k], 'icon': media.KIND_ICON[k], 'n': kind_counts[k]}
            for k, _ in media.KINDS if kind_counts.get(k)]
    kind = request.GET.get('kind') or ''
    term = request.GET.get('term') or ''
    q = ' '.join((request.GET.get('q') or '').split())[:80]
    rows = base.select_related('uploaded_by')
    if kind in kind_counts:
        rows = rows.filter(kind=kind)
    else:
        kind = ''
    if term in TERM_KEYS:
        rows = rows.filter(term=term)
    else:
        term = ''
    if q:
        rows = rows.filter(Q(title__icontains=q) | Q(topic__icontains=q) | Q(description__icontains=q))
    groups = []
    for t in TERM_KEYS + ['']:
        items = [m for m in rows if m.term == t]
        if not items:
            continue
        topics = {}
        for m in items:
            topics.setdefault(m.topic.strip() or '', []).append(m)
        groups.append({'term': t or 'Any term', 'count': len(items),
                       'topics': [{'topic': k or 'General', 'items': v}
                                  for k, v in sorted(topics.items(), key=lambda kv: (kv[0] == '', _natural(kv[0])))]})
    return render(request, 'vault/subject.html', {
        'cls': cls, 'subject': subject, 'groups': groups, 'tabs': tabs, 'kind': kind, 'term': term, 'q': q,
        'terms': TERM_KEYS, 'total': sum(kind_counts.values()), 'shown': sum(g['count'] for g in groups),
        'manager': access.may_manage(user), 'mine': subject.pk in access.taught_subjects(user, cls),
        'can_add': access.may_upload(user, cls, subject),
    })


# ─────────────────────────────────────────────────────────────────────────────
# One material
# ─────────────────────────────────────────────────────────────────────────────

def _context_class(request, m):
    """The class the person came from (?c=), else the first of the material's classes they may open."""
    ids = access.class_ids(request.user)
    classes = [c for c in m.classes.all() if ids is None or c.pk in ids]
    want = _int(request.GET.get('c'))
    for c in classes:
        if c.pk == want:
            return c, classes
    return (min(classes, key=_school_order) if classes else None), classes


@login_required
def item(request, pk):
    user = request.user
    if not access.may_enter(user):
        return _deny(request)
    m = get_object_or_404(Material.objects.select_related('subject', 'uploaded_by'), pk=pk)
    if not access.may_open_material(user, m):
        return _deny(request, 'That material is for classes you do not teach.')
    cls, classes = _context_class(request, m)
    prev_item = next_item = None
    siblings = []
    if cls is not None:
        siblings = list(Material.objects.filter(classes=cls, subject=m.subject).only('pk', 'title', 'kind', 'term',
                                                                                     'topic', 'link', 'file'))
        at = next((i for i, s in enumerate(siblings) if s.pk == m.pk), None)
        if at is not None:
            prev_item = siblings[at - 1] if at > 0 else None
            next_item = siblings[at + 1] if at + 1 < len(siblings) else None
    seen = request.session.get('vault_seen', [])
    if m.pk not in seen:
        Material.objects.filter(pk=m.pk).update(views=F('views') + 1)
        m.views += 1
        request.session['vault_seen'] = (seen + [m.pk])[-300:]
    return render(request, 'vault/item.html', {
        'm': m, 'cls': cls, 'classes': classes, 'all_classes': list(m.classes.all()),
        'prev_item': prev_item, 'next_item': next_item, 'siblings': siblings[:40],
        'manager': access.may_manage(user), 'can_edit': access.may_edit(user, m),
        'can_download': access.may_download(user),
        'file_url': reverse('vault:file', args=[m.pk]) if m.is_file else '',
        'office_viewer': _office_viewer(m) if m.is_file and not m.viewable_here else '',
    })


OFFICE_VIEWER = 'https://view.officeapps.live.com/op/embed.aspx?src='


def _office_viewer(m):
    """Word, Excel and PowerPoint files shown (not downloaded) in Microsoft's online viewer, which reads the file
    from a short-lived Cloudflare R2 link. '' when the files are not on R2 (the viewer needs a web address)."""
    from urllib.parse import quote
    storage = m.file.storage
    if m.ext not in media.OFFICE_EXTS or not hasattr(storage, 'link'):
        return ''
    return OFFICE_VIEWER + quote(storage.link(m.file.name, seconds=15 * 60, content_type=m.content_type), safe='')


RANGE = re.compile(r'bytes=(\d*)-(\d*)$')
CHUNK = 8 * media.MB


def _serve_local(request, path, ctype, download_name=None):
    """A file from the server's own disk, with byte ranges so videos can be scrubbed (and play on iPhones)."""
    try:
        size = os.path.getsize(path)
    except OSError:
        raise Http404
    rng = RANGE.match(request.headers.get('Range', '').strip())
    if rng and (rng.group(1) or rng.group(2)) and not download_name:
        start, end = rng.group(1), rng.group(2)
        if start:
            start, end = int(start), min(int(end) if end else size - 1, size - 1)
        else:
            start, end = max(0, size - int(end)), size - 1
        end = min(end, start + CHUNK - 1)
        if start >= size or start > end:
            resp = HttpResponse(status=416)
            resp['Content-Range'] = f'bytes */{size}'
            return resp
        with open(path, 'rb') as fh:
            fh.seek(start)
            data = fh.read(end - start + 1)
        resp = HttpResponse(data, status=206, content_type=ctype)
        resp['Content-Range'] = f'bytes {start}-{end}/{size}'
    else:
        resp = FileResponse(open(path, 'rb'), content_type=ctype, as_attachment=bool(download_name),
                            filename=download_name or '')
        resp['Content-Length'] = str(size)
    resp['Accept-Ranges'] = 'bytes'
    return resp


# What a browser fetches when someone opens the file itself (typing the address, a new tab, an iframe), not when the
# page's own player or PDF reader loads it
OPENED_DIRECTLY = ('document', 'iframe', 'frame', 'embed', 'object')


@login_required
def file(request, pk):
    user = request.user
    m = get_object_or_404(Material, pk=pk)
    if not access.may_enter(user) or not access.may_open_material(user, m) or not m.file:
        raise Http404
    # ?save=1 is ?download=1 for large videos: the iPhone app would try to load all of it into memory first
    download = bool(request.GET.get('download') or request.GET.get('save'))
    if not access.may_download(user):
        # View only: no download, nothing the browser can only save (Word, PowerPoint: see _office_viewer), and the
        # file only for the page's own player and PDF reader, not opened on its own (where the browser offers Save)
        if download or not m.viewable_here or request.headers.get('Sec-Fetch-Dest', '') in OPENED_DIRECTLY:
            raise PermissionDenied('Only the school administrator can download Learning Vault materials.')
    ctype = m.content_type
    storage = m.file.storage
    # Documents and pictures come through the site (same address: they show inside the page, and save in the
    # iPhone app); videos and audio stream from Cloudflare R2, which lets the player jump about.
    if m.size <= DOWNLOAD_THROUGH_SITE and (download or not m.plays_here):
        try:
            handle = m.file.open('rb')
        except (FileNotFoundError, OSError):
            raise Http404
        resp = FileResponse(handle, as_attachment=download, filename=m.download_name, content_type=ctype)
    elif hasattr(storage, 'link'):
        seconds = 4 * 3600 if m.plays_here else 15 * 60
        resp = redirect(storage.link(m.file.name, seconds=seconds, content_type=ctype,
                                     download_as=m.download_name if download else None))
    else:
        try:
            path = m.file.path
        except (NotImplementedError, ValueError):
            raise Http404
        resp = _serve_local(request, path, ctype, m.download_name if download else None)
    if not download and 'Content-Disposition' not in resp:
        resp['Content-Disposition'] = 'inline'
    resp['X-Frame-Options'] = 'SAMEORIGIN'                  # a PDF shows inside the material's own page
    resp['Content-Security-Policy'] = "frame-ancestors 'self'"
    resp['Cache-Control'] = 'private, max-age=600'
    resp['X-Content-Type-Options'] = 'nosniff'
    return resp


# ─────────────────────────────────────────────────────────────────────────────
# Adding, editing and removing (the office)
# ─────────────────────────────────────────────────────────────────────────────

def _form(request, m=None):
    user = request.user
    scope = access.upload_scope(user)
    if scope is not None and not scope:
        return _deny(request, 'You can add materials for the classes you teach or form-teach. Ask the office to '
                              'add your classes to your subject allocation.')
    if m is not None and not access.may_edit(user, m):
        return _deny(request, 'You can change only the materials you added.')
    ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    errors = []
    if request.method == 'POST':
        p = request.POST
        values = {'title': ' '.join((p.get('title') or '').split())[:200],
                  'subject': _int(p.get('subject')),
                  'classes': [_int(x) for x in p.getlist('classes') if _int(x)],
                  'term': p.get('term') if p.get('term') in TERM_KEYS else '',
                  'topic': ' '.join((p.get('topic') or '').split())[:160],
                  'description': (p.get('description') or '').strip()[:5000],
                  'source': 'link' if p.get('source') == 'link' else 'file',
                  'link': (p.get('link') or '').strip()[:500]}
        upload = request.FILES.get('file')
        subject = Subject.objects.filter(pk=values['subject']).first()
        classes = list(Class.objects.filter(pk__in=values['classes']))
        if not subject:
            errors.append('Choose the subject.')
        if not classes:
            errors.append('Tick the class or classes this material is for.')
        if subject and scope is not None:
            refused = [c.name for c in classes if not access.may_upload(user, c, subject)]
            if refused:
                errors.append(f"You don't teach {subject.name} in {', '.join(refused)}. Untick "
                              f"{'it' if len(refused) == 1 else 'them'}, or choose a subject you teach there.")
        kind = None
        if values['source'] == 'link':
            from django.core.exceptions import ValidationError
            from django.core.validators import URLValidator
            try:
                URLValidator(schemes=['http', 'https'])(values['link'])
                kind = media.link_kind(values['link'])
            except ValidationError:
                errors.append('Paste the full web address, starting with https://')
        elif upload:
            try:
                kind, _ext = media.check_file(upload)
            except media.FileProblem as problem:
                errors.append(str(problem))
        elif m is None or not m.file:
            errors.append('Choose the file to upload, or paste a link.')
        if not values['title']:
            if upload and values['source'] == 'file':
                values['title'] = os.path.splitext(upload.name)[0].replace('_', ' ').strip()[:200]
            if not values['title']:
                errors.append('Give the material a title.')
        if not errors:
            new = m is None
            if new:
                m = Material(tenant=request.tenant, uploaded_by=user)
            m.title, m.subject, m.term = values['title'], subject, values['term']
            m.topic, m.description = values['topic'], values['description']
            if values['source'] == 'link':
                if m.file:
                    m.file.delete(save=False)
                m.file, m.original_name, m.size = '', '', 0
                m.link, m.kind = values['link'], kind
            elif upload:
                if m.file:
                    m.file.delete(save=False)
                m.file.save(upload.name, upload, save=False)
                m.original_name, m.size, m.kind, m.link = upload.name[:255], upload.size, kind, ''
            m.save()
            m.classes.set(classes)
            url = reverse('vault:item', args=[m.pk]) + f'?c={min(classes, key=_school_order).pk}'
            messages.success(request, f'“{m.title}” {"added to" if new else "updated in"} the Learning Vault for '
                                      f'{subject.name}, {len(classes)} class{"es" if len(classes) != 1 else ""}.')
            if ajax:
                return JsonResponse({'ok': True, 'url': url})
            return redirect(url)
        if ajax:
            return JsonResponse({'ok': False, 'errors': errors}, status=400)
    elif m is not None:
        values = {'title': m.title, 'subject': m.subject_id, 'classes': list(m.classes.values_list('pk', flat=True)),
                  'term': m.term, 'topic': m.topic, 'description': m.description,
                  'source': 'file' if m.file else 'link', 'link': m.link}
    else:
        c = _int(request.GET.get('c'))
        values = {'title': '', 'subject': _int(request.GET.get('s')), 'classes': [c] if c else [], 'term': '',
                  'topic': '', 'description': '', 'source': 'file', 'link': ''}
    subjects, classes_offered = Subject.objects.order_by('name'), Class.objects.all()
    if scope is not None:                         # a teacher: their own classes and the subjects they teach there
        classes_offered = classes_offered.filter(pk__in=scope)
        if all(v is not None for v in scope.values()):
            subjects = subjects.filter(pk__in=set().union(*scope.values()))
    return render(request, 'vault/form.html', {
        'm': m, 'v': values, 'errors': errors, 'subjects': subjects, 'teacher': scope is not None,
        'groups': _by_level(classes_offered), 'terms': TERM_KEYS, 'accept': media.ACCEPT,
        'topics': sorted({t for t in Material.objects.exclude(topic='').values_list('topic', flat=True)})[:400],
        'largest': media.LARGEST_MB, 'limits': {ext: most for ext, (_k, most) in media.TYPES.items()},
        'back': request.GET.get('back') or (reverse('vault:item', args=[m.pk]) if m else reverse('vault:home')),
    })


@login_required
def new(request):
    return _form(request)


@login_required
def edit(request, pk):
    return _form(request, get_object_or_404(Material, pk=pk))


@login_required
@require_POST
def delete(request, pk):
    m = get_object_or_404(Material, pk=pk)
    if not access.may_edit(request.user, m):
        raise Http404
    cls = Class.objects.filter(pk=_int(request.POST.get('c'))).first() or m.classes.first()
    title, subject_id = m.title, m.subject_id
    m.delete()
    messages.success(request, f'“{title}” removed from the Learning Vault.')
    if cls is not None:
        return redirect('vault:subject', cls.pk, subject_id)
    return redirect('vault:home')
