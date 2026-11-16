"""
hr/views_handbook.py
────────────────────
The staff handbook: administrators upload it (General Settings or this page); every member of staff can
read it on screen, download it, and confirm they have read and accept it (the handbook's Declaration of
Acceptance). Administrators see who has confirmed the current version.
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from users.models import Staff

from .models import HandbookAcknowledgement, StaffHandbook

MAX_BYTES = 20 * 1024 * 1024


def _is_admin(user):
    return bool(user.is_authenticated and user.is_superuser)


def _staff_of(request):
    return Staff.objects.filter(user=request.user, tenant=request.tenant).first()


def _allowed(request):
    return _is_admin(request.user) or _staff_of(request) is not None


def current(tenant):
    return StaffHandbook.objects.filter(tenant=tenant).first() if tenant else None


def _safe_back(request, default):
    from lms_project.redirects import safe_redirect
    nxt = request.POST.get('next') or ''
    return safe_redirect(request, nxt, default) if nxt.startswith('/') else redirect(default)


def upload(request):
    f = request.FILES.get('handbook')
    if not f:
        raise ValueError('Choose the handbook file (PDF) to upload.')
    if not f.name.lower().endswith('.pdf'):
        raise ValueError('The handbook must be a PDF file.')
    if f.size > MAX_BYTES:
        raise ValueError('The file is too big. Keep the handbook under 20 MB (a "compressed" or "reduced size" '
                         'PDF from your PDF program is fine).')
    head = f.read(5)
    f.seek(0)
    if head != b'%PDF-':
        raise ValueError('That file is not a real PDF. Save the handbook as PDF and try again.')
    title = ' '.join((request.POST.get('title') or '').split())[:120] or 'Staff Handbook'
    version = ' '.join((request.POST.get('version') or '').split())[:40]
    book = StaffHandbook.objects.create(tenant=request.tenant, title=title, version=version, file=f, size=f.size,
                                        uploaded_by=request.user)
    from security import services as svc
    svc.log_event('HANDBOOK', f'Staff handbook uploaded: {book}', request=request, obj=book, category='ADMIN')
    from django.urls import reverse
    from notifications import services as notes
    from notifications.models import Notification
    notes.notify(request.tenant, 'report', f'New {book.title} — please read and accept it', Notification.ALL_STAFF,
                 body='Read it in the portal, download a copy, and confirm that you accept it.',
                 url=reverse('hr:handbook'), icon='book-half', actor=request.user, dedupe=f'handbook-{book.pk}')
    return book


@login_required
def handbook(request):
    if not _allowed(request):
        messages.error(request, 'The staff handbook is for staff.')
        return redirect('dashboard:router')
    tenant = request.tenant
    admin = _is_admin(request.user)
    me = _staff_of(request)
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'upload' and admin:
            try:
                book = upload(request)
                messages.success(request, f'"{book.title}" is uploaded. Every member of staff can now read and '
                                          'download it under My Work, Staff Handbook.')
            except ValueError as problem:
                messages.error(request, str(problem))
            return _safe_back(request, 'hr:handbook')
        if action == 'remove' and admin:
            book = current(tenant)
            if book:
                book.file.delete(save=False)
                book.delete()
                messages.success(request, 'The staff handbook was removed.')
            return _safe_back(request, 'hr:handbook')
        if action == 'acknowledge' and me is not None:
            book = current(tenant)
            signed = ' '.join((request.POST.get('signed_name') or '').split())[:255]
            if not book:
                messages.error(request, 'There is no handbook to accept yet.')
            elif not request.POST.get('agree') or not signed:
                messages.error(request, 'Tick the box and type your full name to confirm.')
            else:
                HandbookAcknowledgement.objects.get_or_create(tenant=tenant, handbook=book, staff=me,
                                                              defaults={'signed_name': signed})
                messages.success(request, 'Thank you. Your acceptance of the staff handbook is recorded.')
            return redirect('hr:handbook')
    book = current(tenant)
    mine = None
    if book and me is not None:
        mine = HandbookAcknowledgement.objects.filter(handbook=book, staff=me).first()
    ctx = {'book': book, 'mine': mine, 'me': me, 'admin': admin}
    if admin and book:
        signed = {a.staff_id: a for a in HandbookAcknowledgement.objects.filter(handbook=book)}
        staff = list(Staff.objects.filter(tenant=tenant).select_related('user').order_by('full_name'))
        ctx['signed'] = [(s, signed[s.pk]) for s in staff if s.pk in signed]
        ctx['unsigned'] = [s for s in staff if s.pk not in signed]
    return render(request, 'hr/handbook.html', ctx)


@login_required
def handbook_file(request, pk):
    """The PDF itself: shown in the page, or downloaded with ?download=1. Staff only."""
    if not _allowed(request):
        raise Http404
    book = get_object_or_404(StaffHandbook, pk=pk, tenant=request.tenant)
    try:
        handle = book.file.open('rb')
    except (FileNotFoundError, OSError):
        raise Http404
    name = f"{book.title}{' ' + book.version if book.version else ''}.pdf".replace('/', '-')
    response = FileResponse(handle, content_type='application/pdf', as_attachment=bool(request.GET.get('download')),
                            filename=name)
    response['X-Frame-Options'] = 'SAMEORIGIN'                       # read inside the portal's own page only
    response['Content-Security-Policy'] = "frame-ancestors 'self'"
    response['Cache-Control'] = 'private, max-age=300'
    return response


def settings_context(tenant):
    """For the handbook card in General Settings."""
    book = current(tenant)
    if not book:
        return {'handbook': None}
    total = Staff.objects.filter(tenant=tenant).count()
    signed = HandbookAcknowledgement.objects.filter(handbook=book).count()
    return {'handbook': book, 'handbook_signed': signed, 'handbook_staff': total,
            'handbook_age_days': (timezone.now() - book.uploaded_at).days}
