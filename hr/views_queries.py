"""
hr/views_queries.py
───────────────────
Staff Queries: the register (queries to me, queries I issued, and every query
for those who oversee them), issuing a query, the query itself with its
exchange and review, and its documents. The rules are in hr/queries.py.
"""
import os

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q as Where
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone


from . import queries as qs
from .models import StaffQuery, StaffQueryEntry
from .views import _date, _deny, _pk

Q = StaffQuery


def _staff_user(request):
    return request.user.is_superuser or qs.staff_of(request.user, request.tenant) is not None


@login_required
def queries(request):
    if not _staff_user(request):
        return _deny(request, 'Staff queries are for staff.')
    tenant, user = request.tenant, request.user
    issuer, overseer = qs.can_issue(user, tenant), qs.oversees(user, tenant)
    me = qs.staff_of(user, tenant)
    tabs = [t for t, ok in (('mine', me is not None), ('issued', issuer), ('all', overseer)) if ok]
    tab = request.GET.get('tab')
    if tab not in tabs:
        tab = tabs[0] if tabs else 'mine'
    base = Q.objects.filter(tenant=tenant)
    scoped = {'mine': base.filter(staff__user=user), 'issued': base.filter(issued_by=user),
              'all': base}.get(tab, base.none())
    stats = qs.counts(scoped)
    rows = scoped.select_related('staff', 'staff__user', 'issued_by')
    status = request.GET.get('status') or ''
    today = timezone.localdate()
    if status == 'open':
        rows = rows.filter(status=Q.OPEN)
    elif status == 'overdue':
        rows = rows.filter(status=Q.OPEN, respond_by__lt=today)
    elif status == 'review':
        rows = rows.filter(status=Q.ANSWERED)
    elif status == 'closed':
        rows = rows.filter(status__in=Q.CLOSED)
    else:
        status = ''
    term = (request.GET.get('q') or '').strip()[:80]
    if term:
        rows = rows.filter(Where(staff__full_name__icontains=term) | Where(reference__icontains=term) |
                           Where(subject__icontains=term) | Where(issuer_name__icontains=term))
    page = Paginator(rows, 20).get_page(request.GET.get('page'))
    tab_counts = {
        'mine': base.filter(staff__user=user, status=Q.OPEN).count() if 'mine' in tabs else 0,
        'issued': base.filter(issued_by=user, status=Q.ANSWERED).count() if 'issued' in tabs else 0,
        'all': base.filter(status__in=(Q.OPEN, Q.ANSWERED)).count() if 'all' in tabs else 0,
    }
    return render(request, 'hr/queries.html', {
        'tab': tab, 'tabs': tabs, 'tab_counts': tab_counts, 'issuer': issuer, 'overseer': overseer,
        'stats': stats, 'page': page, 'status': status, 'term': term, 'today': today,
    })


@login_required
def query_new(request):
    tenant, user = request.tenant, request.user
    if not qs.can_issue(user, tenant):
        return _deny(request, 'Only administrators, the school\'s heads, heads of department and quality '
                              'assurance can issue a query.')
    people = qs.targets(user, tenant)
    if request.method == 'POST':
        staff = next((s for s in people if s.pk == _pk(request.POST.get('staff'))), None)
        try:
            query = qs.issue(user, tenant, staff, subject=request.POST.get('subject'),
                             details=request.POST.get('details'), category=request.POST.get('category'),
                             respond_by=_date(request.POST.get('respond_by')),
                             incident_date=_date(request.POST.get('incident_date')),
                             attachment=request.FILES.get('attachment'))
        except qs.QueryError as problem:
            messages.error(request, str(problem))
        else:
            messages.success(request, f'Query {query.reference} issued — {query.staff.full_name} has been '
                                      'notified and asked to reply on the portal.')
            return redirect('hr:query', query.pk)
    chosen = _pk(request.POST.get('staff') or request.GET.get('staff'))
    groups = {}
    for s in people:
        groups.setdefault(s.get_role_display(), []).append(s)
    return render(request, 'hr/query_new.html', {
        'groups': sorted(groups.items()), 'chosen': chosen, 'categories': Q.CATEGORIES, 'form': request.POST,
        'due': request.POST.get('respond_by') or qs.default_deadline().isoformat(), 'today': timezone.localdate(),
        'max_days': qs.MAX_DAYS, 'no_one': not people,
    })


@login_required
def query_detail(request, pk):
    query = get_object_or_404(Q.objects.select_related('staff', 'staff__user', 'issued_by', 'decided_by'),
                              pk=pk, tenant=request.tenant)
    user = request.user
    if not qs.can_view(user, query):
        raise Http404
    subject, decider = qs.is_subject(user, query), qs.can_decide(user, query)
    if request.method == 'POST':
        action = request.POST.get('action')
        try:
            if action == 'reply':
                qs.reply(query, user, request.POST.get('body'), request.FILES.get('attachment'))
                messages.success(request, 'Your reply has been sent. You will be notified of the decision.')
            elif action == 'more':
                qs.ask_more(query, user, request.POST.get('body'), _date(request.POST.get('respond_by')),
                            request.FILES.get('attachment'))
                messages.success(request, f'{query.staff.full_name} has been asked to explain further.')
            elif action in ('accept', 'reject'):
                qs.decide(query, user, action == 'accept', request.POST.get('note'), request.POST.get('action_taken'))
                messages.success(request, f'Reply {"accepted" if action == "accept" else "rejected"} — '
                                          f'{query.staff.full_name} has been notified.')
            elif action == 'withdraw':
                qs.withdraw(query, user, request.POST.get('note'))
                messages.success(request, 'Query withdrawn.')
        except qs.QueryError as problem:
            messages.error(request, str(problem))
        return redirect('hr:query', query.pk)
    qs.mark_seen(query, user)
    entries = list(query.entries.select_related('author'))
    history = []
    if not subject and (decider or qs.oversees(user, request.tenant)):
        history = list(Q.objects.filter(tenant=request.tenant, staff=query.staff).exclude(pk=query.pk)[:8])
    return render(request, 'hr/query_detail.html', {
        'query': query, 'entries': entries, 'subject': subject, 'decider': decider, 'history': history,
        'actions': Q.ACTIONS, 'today': timezone.localdate(), 'default_deadline': qs.default_deadline(),
        'max_days': qs.MAX_DAYS, 'can_reject': query.status == Q.ANSWERED or query.overdue,
        'role': query.staff.get_role_display(), 'tenant': request.tenant,
        'decided_name': qs.name_of(query.decided_by, request.tenant) if query.decided_by else '',
    })


@login_required
def query_file(request, pk, entry=None):
    query = get_object_or_404(Q.objects.select_related('staff'), pk=pk, tenant=request.tenant)
    if not qs.can_view(request.user, query):
        raise Http404
    holder = query if entry is None else get_object_or_404(StaffQueryEntry, pk=entry, query=query)
    field = holder.attachment
    if not field:
        raise Http404
    try:
        handle = field.open('rb')
    except (FileNotFoundError, OSError):
        raise Http404
    ext = os.path.splitext(field.name)[1].lower()
    name = holder.attachment_name or f'document{ext}'
    if not name.lower().endswith(ext):
        name += ext
    response = FileResponse(handle, content_type=qs.CONTENT_TYPES.get(ext, 'application/octet-stream'),
                            as_attachment=ext not in qs.OPENS_IN_BROWSER or request.GET.get('download') == '1',
                            filename=f'{query.reference.replace("/", "-")} {name}')
    response['X-Content-Type-Options'] = 'nosniff'
    return response


def staff_queries(staff):
    """For the HR file and My HR."""
    return Q.objects.filter(staff=staff).select_related('issued_by')

