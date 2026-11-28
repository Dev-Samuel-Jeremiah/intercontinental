"""
Login slips: for one class, a card per child with the school's name and logo, the class, and the student's and the
parent's portal logins, laid out ten to an A4 page with cut lines (like ID cards), to print, cut and hand out.
"""
import base64
import io

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from security.access import allowed, refused
from users.models import ENROLLED_STATUSES, Class, Student

PER_PAGE = 10                    # two columns, five rows on A4


def _logo_data(tenant):
    """The school logo for the slips (made once per logo and remembered: resizing it took most of the page's
    time)."""
    from django.core.cache import cache
    logo = getattr(tenant, 'logo', None)
    if not logo:
        return ''
    key = f'login-slip-logo:{tenant.pk}:{logo.name}'
    found = cache.get(key)
    if found is None:
        found = _make_logo_data(tenant)
        if found.startswith('data:'):
            cache.set(key, found, 7 * 24 * 3600)
    return found


def _make_logo_data(tenant):
    """The school logo for the slips. Small and inline when possible (it prints in the PDF without another
    request); otherwise the file as it is; otherwise its web address. Never blank when the school has a logo."""
    import logging
    import mimetypes
    log = logging.getLogger(__name__)
    logo = getattr(tenant, 'logo', None)
    if not logo:
        return ''
    try:
        from PIL import Image
        logo.open('rb')
        try:
            im = Image.open(logo)
            im.load()
        finally:
            logo.close()
        im.thumbnail((180, 180))
        if im.mode not in ('RGB', 'RGBA'):
            im = im.convert('RGBA')
        out = io.BytesIO()
        im.save(out, 'PNG', optimize=True)
        return 'data:image/png;base64,' + base64.b64encode(out.getvalue()).decode()
    except Exception:
        log.warning('Login slips: could not resize the school logo', exc_info=True)
    try:
        logo.open('rb')
        try:
            raw = logo.read()
        finally:
            logo.close()
        kind = mimetypes.guess_type(logo.name)[0] or 'image/png'
        return f'data:{kind};base64,' + base64.b64encode(raw).decode()
    except Exception:
        log.warning('Login slips: could not read the school logo', exc_info=True)
    try:
        url = logo.url
        return url if url.startswith('http') else tenant.portal_url.rstrip('/') + url
    except Exception:
        return ''


def login_address(tenant):
    """The short sign-in address printed on slips, e.g. www.intercontinentalschools.com.ng/login."""
    from urllib.parse import urlparse
    host = urlparse(tenant.portal_url).netloc or tenant.portal_url
    if host.count('.') >= 1 and ':' not in host and not host.startswith('www.') and host.count('.') <= 2 \
            and not host.split('.')[0].endswith(('portal', 'app')):
        host = 'www.' + host
    return f'{host}/login'


def _fill_missing(students):
    """Give a password to any student or parent who has none yet (existing passwords are kept)."""
    from users.passwords import generate_term_password
    made = 0
    for st in students:
        if st.user_id and not st.user.term_password:
            pw = generate_term_password()
            st.user.set_password(pw)
            st.user.term_password = pw
            st.user.save(update_fields=['password', 'term_password'])
            made += 1
        if not st.parent_term_password:
            st.parent_term_password = generate_term_password()
            st.save(update_fields=['parent_term_password'])
            made += 1
    return made


@login_required
def login_slips(request):
    if not allowed(request.user, 'can_generate_password'):
        refused(request, 'can_generate_password')
        messages.error(request, 'Login slips show passwords, so they are for staff who may issue passwords.')
        return redirect('dashboard:router')
    classes = Class.objects.order_by('name')
    cls = classes.filter(pk=request.GET.get('class') or request.POST.get('class') or 0).first()
    students = list(Student.objects.filter(class_assigned=cls, status__in=ENROLLED_STATUSES)
                    .select_related('user').order_by('full_name')) if cls else []

    if request.method == 'POST' and request.POST.get('action') == 'fill' and cls:
        made = _fill_missing(students)
        messages.success(request, f'{made} missing password{"s" if made != 1 else ""} created for {cls.name}.'
                         if made else f'Everyone in {cls.name} already has a password.')
        return redirect(f'{request.path}?class={cls.pk}')

    missing = sum(1 for s in students if not (s.user_id and s.user.term_password)) + \
        sum(1 for s in students if not s.parent_term_password)
    tenant = request.tenant
    ctx = {
        'classes': classes, 'cls': cls, 'students': students, 'missing': missing,
        'pages': [students[i:i + PER_PAGE] for i in range(0, len(students), PER_PAGE)],
        'school': tenant, 'logo': _logo_data(tenant), 'portal': tenant.portal_url, 'login_at': login_address(tenant),
    }
    if cls and request.GET.get('print'):
        return render(request, 'students/login_slips_print.html', ctx)
    if cls and request.GET.get('download') == 'pdf':
        from lms_project.pdf import html_to_pdf
        from django.http import HttpResponse
        html = render(request, 'students/login_slips_print.html', {**ctx, 'is_pdf': True}).content.decode()
        try:
            pdf = html_to_pdf(html, **{'page-size': 'A4', 'margin-top': '8mm', 'margin-bottom': '8mm',
                                       'margin-left': '8mm', 'margin-right': '8mm',
                                       'disable-smart-shrinking': None, 'print-media-type': None})
        except OSError as exc:
            messages.error(request, f'The PDF could not be made: {exc}')
            return redirect(f'{request.path}?class={cls.pk}')
        resp = HttpResponse(pdf, content_type='application/pdf')
        safe = ''.join(ch if ch.isalnum() else '_' for ch in cls.name)
        resp['Content-Disposition'] = f'attachment; filename="login_slips_{safe}.pdf"'
        return resp
    return render(request, 'students/login_slips.html', ctx)
