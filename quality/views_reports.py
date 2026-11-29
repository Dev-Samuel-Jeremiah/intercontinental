"""QA reports: HOD → quality assurance → principal / head of school."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render

from . import reports as rp
from . import services as svc
from .models import QualityReport


def _may_use(user):
    from users.views_profile import can_manage
    staff = svc.staff_of(user)
    return bool(rp.role_of(user) or can_manage(user) or (staff is not None and staff.role in rp.LEADER_ROLES))


@login_required
def reports(request):
    if not _may_use(request.user):
        messages.error(request, 'Reports here are for heads of department, quality assurance and the school\'s leaders.')
        return redirect('dashboard:router')
    me = svc.staff_of(request.user)
    role = rp.role_of(request.user)
    mine = QualityReport.objects.filter(author=me).prefetch_related('recipients', 'reads') if me else QualityReport.objects.none()
    received = rp.inbox(request.user).prefetch_related('reads')
    read_ids = set()
    if me:
        from .models import QualityReportRead
        read_ids = set(QualityReportRead.objects.filter(staff=me).values_list('report_id', flat=True))
    hod_reports = None
    if role == 'QA':
        hod_reports = (QualityReport.objects.filter(kind=QualityReport.HOD, status=QualityReport.SENT)
                       .select_related('author').prefetch_related('compiled_into')[:60])
    return render(request, 'quality/reports.html', {
        'role': role, 'mine': mine, 'received': received, 'read_ids': read_ids, 'hod_reports': hod_reports})


@login_required
def report_new(request):
    role = rp.role_of(request.user)
    me = svc.staff_of(request.user)
    if not role or me is None:
        messages.error(request, 'Heads of department and quality assurance write reports here.')
        return redirect('quality:reports')
    report = QualityReport(tenant=request.tenant, kind=role, author=me)
    return _edit(request, report)


@login_required
def report_edit(request, pk):
    report = get_object_or_404(QualityReport, pk=pk, tenant=request.tenant)
    me = svc.staff_of(request.user)
    if me is None or report.author_id != me.pk:
        raise Http404
    if report.status == QualityReport.SENT:
        messages.info(request, 'This report has been sent; it can no longer be changed.')
        return redirect('quality:report', pk=report.pk)
    return _edit(request, report)


def _edit(request, report):
    if request.method == 'POST':
        try:
            rp.save(report, request.POST, request.FILES, request.user)
            if request.POST.get('send'):
                n = rp.send(report, request.user)
                messages.success(request, f'Report sent to {n} {"person" if n == 1 else "people"}.')
            else:
                messages.success(request, 'Draft saved.')
            return redirect('quality:report', pk=report.pk)
        except rp.ReportError as problem:
            messages.error(request, str(problem))
    start, end = rp.recent_period()
    chosen = set(report.recipients.values_list('pk', flat=True)) if report.pk else \
        {s.pk for s in rp.leaders(request.tenant) if s.role in rp.Staff.LEADERSHIP_ROLES}
    return render(request, 'quality/report_form.html', {
        'r': report, 'start': report.period_start or start, 'end': report.period_end or end,
        'leaders': rp.leaders(request.tenant) if report.kind == QualityReport.QA else [],
        'qa_people': rp.qa_officers(request.tenant) if report.kind == QualityReport.HOD else [],
        'chosen': chosen, 'posted': request.POST if request.method == 'POST' else None})


@login_required
def report(request, pk):
    r = get_object_or_404(QualityReport.objects.select_related('author'), pk=pk, tenant=request.tenant)
    if not rp.may_see(request.user, r):
        raise Http404
    me = svc.staff_of(request.user)
    is_recipient = me is not None and r.recipients.filter(pk=me.pk).exists()
    if r.status == QualityReport.SENT and is_recipient:
        rp.mark_read(r, me)
    if request.method == 'POST':
        action = request.POST.get('action')
        try:
            if action == 'send' and me and r.author_id == me.pk:
                n = rp.send(r, request.user)
                messages.success(request, f'Report sent to {n} {"person" if n == 1 else "people"}.')
            elif action == 'respond':
                rp.respond(r, me, request.POST.get('response'), request.user)
                messages.success(request, 'Your reply was sent.')
            elif action == 'delete' and me and r.author_id == me.pk and r.status == QualityReport.DRAFT:
                r.delete()
                messages.success(request, 'Draft deleted.')
                return redirect('quality:reports')
        except rp.ReportError as problem:
            messages.error(request, str(problem))
        return redirect('quality:report', pk=r.pk)
    return render(request, 'quality/report.html', {
        'r': r, 'is_author': me is not None and r.author_id == me.pk, 'is_recipient': is_recipient,
        'reads': r.reads.select_related('staff'), 'sources': r.sources.select_related('author'),
        'recipients': r.recipients.all(),
        'my_read': r.reads.filter(staff=me).first() if me else None})


@login_required
def report_compile(request):
    """Quality assurance: tick the HODs' reports and make a draft QA report from them."""
    if rp.role_of(request.user) != 'QA' or request.method != 'POST':
        return redirect('quality:reports')
    ids = [int(x) for x in request.POST.getlist('hod_reports') if str(x).isdigit()]
    chosen = QualityReport.objects.filter(pk__in=ids, kind=QualityReport.HOD, status=QualityReport.SENT,
                                          tenant=request.tenant).select_related('author')
    try:
        draft = rp.compile_draft(request.user, chosen)
    except rp.ReportError as problem:
        messages.error(request, str(problem))
        return redirect('quality:reports')
    messages.success(request, f'Draft made from {len(ids)} HOD report{"s" if len(ids) != 1 else ""} with the quality '
                              'figures for the period. Read it, add your own findings, then send it.')
    return redirect('quality:report_edit', pk=draft.pk)


@login_required
def report_attachment(request, pk):
    r = get_object_or_404(QualityReport, pk=pk, tenant=request.tenant)
    if not (rp.may_see(request.user, r) and r.attachment):
        raise Http404
    try:
        return FileResponse(r.attachment.open('rb'), as_attachment=True, filename=r.attachment_name or None)
    except (FileNotFoundError, OSError):
        raise Http404


@login_required
def report_ai(request):
    """A draft of the report written by AI from the period's figures (and, for QA, the HODs' reports)."""
    from datetime import date
    from django.http import JsonResponse
    from assistant.providers import AIError
    from . import ai
    role = rp.role_of(request.user)
    me = svc.staff_of(request.user)
    if request.method != 'POST' or not role or me is None:
        return JsonResponse({'ok': False, 'message': 'Heads of department and quality assurance can use this.'}, status=403)
    try:
        start = date.fromisoformat(request.POST.get('period_start') or '')
        end = date.fromisoformat(request.POST.get('period_end') or '')
    except ValueError:
        return JsonResponse({'ok': False, 'message': 'Give the period (from and to) first.'}, status=400)
    if role == 'QA':
        facts = rp.figures(request.tenant, start, end)
        ids = [int(x) for x in request.POST.getlist('sources') if str(x).isdigit()]
        hod_reports = list(QualityReport.objects.filter(kind=QualityReport.HOD, status=QualityReport.SENT,
                                                        tenant=request.tenant)
                           .filter(pk__in=ids) if ids else
                           QualityReport.objects.filter(kind=QualityReport.HOD, status=QualityReport.SENT,
                                                        tenant=request.tenant, period_end__gte=start,
                                                        period_start__lte=end).select_related('author')[:12])
    else:
        facts, hod_reports = ai.department_facts(me, start, end), []
    try:
        draft = ai.draft_report(request.tenant, request.user, role, start, end, facts, hod_reports,
                                request.POST.get('notes') or '')
    except AIError as problem:
        return JsonResponse({'ok': False, 'message': str(problem)}, status=400)
    return JsonResponse({'ok': True, **draft, 'used': len(hod_reports)})
