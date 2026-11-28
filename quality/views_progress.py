"""2-weekly learner progress reports (teachers), the tracker and open-day reports (quality assurance), and the
open-day report for parents."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from academics.models import Term
from users.models import Class, Student, Subject

from . import progress as pg
from . import services as svc
from .models import RATINGS, OpenDayReport, ProgressReport


def _term(request):
    raw = request.GET.get('term') or request.POST.get('term')
    return Term.objects.filter(pk=raw).first() if str(raw or '').isdigit() else svc.current_term()


def _fortnight(request, term):
    raw = request.GET.get('f') or request.POST.get('f')
    valid = {n for n, _a, _b in pg.fortnights(term)}
    return int(raw) if str(raw or '').isdigit() and int(raw) in valid else pg.current_fortnight(term)


# ── Teachers ────────────────────────────────────────────────────────────────

@login_required
def mine(request):
    me = svc.staff_of(request.user)
    if me is None:
        return redirect('dashboard:router')
    term = _term(request)
    if term is None:                     # no term yet: say so here rather than turning the teacher away
        return render(request, 'quality/progress_mine.html', {'term': None, 'rows': [], 'spans': []})
    n = _fortnight(request, term)
    pairs = pg.pairs_for(me)
    reports = {(r.school_class_id, r.subject_id, r.fortnight): r
               for r in ProgressReport.objects.filter(teacher=me, term=term)}
    spans = pg.fortnights(term)
    rows = []
    for c, s in pairs:
        r = reports.get((c.pk, s.pk if s else None, n))
        history = [(i, reports.get((c.pk, s.pk if s else None, i))) for i, _a, _b in spans if i <= n]
        rows.append({'cls': c, 'subject': s, 'report': r, 'history': history})
    a, b = pg.span(term, n)
    return render(request, 'quality/progress_mine.html', {
        'term': term, 'n': n, 'starts': a, 'ends': b, 'rows': rows, 'spans': spans,
        'current': pg.current_fortnight(term)})


@login_required
def write(request):
    me = svc.staff_of(request.user)
    term = _term(request)
    cls = get_object_or_404(Class, pk=request.GET.get('class') or request.POST.get('class') or 0)
    raw_subject = request.GET.get('subject') or request.POST.get('subject') or ''
    subject = Subject.objects.filter(pk=raw_subject).first() if raw_subject.isdigit() else None
    if me is None or term is None or not pg.may_write(me, cls, subject):
        messages.error(request, 'You can write progress reports for the classes and subjects you teach (and your form '
                                'class).')
        return redirect('quality:progress')
    n = _fortnight(request, term)
    report = pg.report_for(me, cls, subject, term, n)
    if request.method == 'POST':
        report = report or pg.report_for(me, cls, subject, term, n, create=True)
        try:
            pg.save(report, request.POST, submit=bool(request.POST.get('submit')))
            messages.success(request, 'Submitted to quality assurance. You can still correct it.' if request.POST.get('submit')
                             else 'Saved. Submit it when every learner is done.')
            return redirect(reverse('quality:progress') + f'?term={term.pk}&f={n}')
        except pg.ProgressError as problem:
            messages.error(request, str(problem))
    entries = {e.student_id: e for e in report.entries.all()} if report else {}
    prev = pg.previous_entries(me, cls, subject, term, n) if not entries else {}
    start_from = request.GET.get('copy') == '1'
    a, b = pg.span(term, n)
    rows = []
    for s in pg.learners(cls):
        e = entries.get(s.pk) or (prev.get(s.pk) if start_from else None)
        rows.append({'s': s, 'e': e, 'last': prev.get(s.pk)})
    return render(request, 'quality/progress_write.html', {
        'term': term, 'n': n, 'starts': a, 'ends': b, 'cls': cls, 'subject': subject, 'report': report,
        'rows': rows, 'ratings': RATINGS, 'has_prev': bool(prev), 'start_from': start_from,
        'posted': request.POST if request.method == 'POST' else None})


# ── Quality assurance ───────────────────────────────────────────────────────

def _qa_or_deny(request):
    if svc.is_qa(request.user):
        return None
    messages.error(request, 'Quality assurance and the school leadership use this page.')
    return redirect('quality:progress')


@login_required
def tracker(request):
    denied = _qa_or_deny(request)
    if denied:
        return denied
    term = _term(request)
    if term is None:
        messages.error(request, 'Set the current term first.')
        return redirect('quality:dashboard')
    n = _fortnight(request, term)
    rows, counts = pg.tracker(request.tenant, term, n)
    state = request.GET.get('state') or ''
    if state in ('done', 'started', 'missing'):
        rows = [r for r in rows if r['state'] == state]
    a, b = pg.span(term, n)
    return render(request, 'quality/progress_tracker.html', {
        'term': term, 'n': n, 'starts': a, 'ends': b, 'rows': rows, 'counts': counts, 'state': state,
        'spans': pg.fortnights(term), 'classes': Class.objects.order_by('name')})


@login_required
def view_report(request, pk):
    r = get_object_or_404(ProgressReport.objects.select_related('teacher', 'school_class', 'subject', 'term'),
                          pk=pk, tenant=request.tenant)
    me = svc.staff_of(request.user)
    if not (svc.is_qa(request.user) or (me and r.teacher_id == me.pk)):
        raise Http404
    return render(request, 'quality/progress_view.html', {
        'r': r, 'entries': r.entries.select_related('student').order_by('student__full_name'),
        'labels': dict(RATINGS)})


@login_required
def open_day(request):
    denied = _qa_or_deny(request)
    if denied:
        return denied
    term = _term(request)
    cls = Class.objects.filter(pk=request.GET.get('class') or request.POST.get('class') or 0).first()
    if request.method == 'POST' and cls and request.POST.get('action') == 'share':
        ready = OpenDayReport.objects.filter(student__class_assigned=cls, term=term).select_related('student')
        n = pg.share(ready, request.user)
        messages.success(request, f"{n} report{'s' if n != 1 else ''} shared with the parents." if n else
                         'Write the open-day reports first (open each learner below).')
        return redirect(reverse('quality:open_day') + f'?class={cls.pk}&term={term.pk}')
    return render(request, 'quality/open_day.html', {
        'term': term, 'cls': cls, 'classes': Class.objects.order_by('name'),
        'terms': Term.objects.select_related('session').order_by('-start_date')[:9],
        'rows': pg.class_overview(cls, term) if cls and term else []})


@login_required
def open_day_student(request, pk):
    denied = _qa_or_deny(request)
    if denied:
        return denied
    student = get_object_or_404(Student.objects.select_related('class_assigned'), pk=pk)
    term = _term(request)
    report = OpenDayReport.objects.filter(student=student, term=term).first()
    if request.method == 'POST':
        report = pg.save_open_day(student, term, request.POST, request.user)
        if request.POST.get('share'):
            pg.share([report], request.user)
            messages.success(request, f"Saved and shared with {student.full_name.split(' ')[0].title()}'s parents.")
        else:
            messages.success(request, 'Saved.')
        nxt = request.POST.get('next_student')
        if nxt and nxt.isdigit():
            return redirect(reverse('quality:open_day_student', args=[int(nxt)]) + f'?term={term.pk}')
        return redirect(reverse('quality:open_day_student', args=[student.pk]) + f'?term={term.pk}')
    siblings = pg.learners(student.class_assigned) if student.class_assigned_id else [student]
    ids = [s.pk for s in siblings]
    nxt = ids[ids.index(student.pk) + 1] if student.pk in ids and ids.index(student.pk) + 1 < len(ids) else None
    return render(request, 'quality/open_day_student.html', {
        'student': student, 'term': term, 'report': report, 'rec': pg.learner_record(student, term),
        'next_student': nxt, 'print': request.GET.get('print') == '1', 'school': request.tenant})


@login_required
def open_day_print(request):
    """Every learner's open-day report in a class, one page each, to print for open day."""
    denied = _qa_or_deny(request)
    if denied:
        return denied
    term = _term(request)
    cls = get_object_or_404(Class, pk=request.GET.get('class') or 0)
    pages = [{'student': s, 'report': OpenDayReport.objects.filter(student=s, term=term).first(),
              'rec': pg.learner_record(s, term)} for s in pg.learners(cls)]
    return render(request, 'quality/open_day_print.html', {'term': term, 'cls': cls, 'pages': pages,
                                                           'school': request.tenant})


# ── Parents ─────────────────────────────────────────────────────────────────

@login_required
def open_day_family(request):
    """Parents (and students) see the open-day reports quality assurance shared."""
    from family.services import children_of
    if getattr(request.user, 'is_parent', False):
        children = list(children_of(request.user, request.tenant))
    elif getattr(request.user, 'is_student', False) and request.user.student:
        children = [request.user.student]
    else:
        return redirect('quality:open_day')
    pages = []
    for r in (OpenDayReport.objects.filter(student__in=children, shared_at__isnull=False)
              .select_related('student', 'student__class_assigned', 'term').order_by('-term__start_date')):
        pages.append({'student': r.student, 'report': r, 'rec': pg.learner_record(r.student, r.term), 'term': r.term})
    return render(request, 'quality/open_day_family.html', {'pages': pages, 'school': request.tenant})
