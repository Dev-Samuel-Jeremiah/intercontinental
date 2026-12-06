"""Importing a section's scores from its old software's printed cumulative score sheets (results/score_import.py)."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from academics.models import Term
from academics.utils import get_active_term
from users.models import ENROLLED_STATUSES, Class, ClassSubject, Student, Subject

from . import locks, parts as score_parts, score_import
from .models import AssessmentScheme, ScoreImport, TermResult
from .sections import limit_classes

MAX_FILES = 10
MAX_BYTES = 25 * 1024 * 1024


def _may_import(user):
    from .views import _every_score_sheet, _is_admin_or_super
    return _is_admin_or_super(user) or _every_score_sheet(user)


def _detailed_classes(request):
    """The classes (that this person may handle) whose section keeps a detailed score sheet."""
    out = []
    for c in limit_classes(request.user, Class.objects.order_by('name')):
        if score_parts.of(AssessmentScheme.for_class(c, request.tenant)):
            out.append(c)
    return out


@login_required
def upload(request):
    if not _may_import(request.user):
        messages.error(request, 'Only the school office and staff who handle all score sheets can import scores.')
        return redirect('dashboard:router')
    classes = _detailed_classes(request)
    terms = Term.objects.select_related('session').order_by('-start_date', '-id')[:9]
    if request.method == 'POST':
        school_class = next((c for c in classes if str(c.pk) == request.POST.get('class')), None)
        term = Term.objects.select_related('session').filter(pk=request.POST.get('term') or 0).first()
        files = request.FILES.getlist('pdf')[:MAX_FILES]
        if school_class is None or term is None or not files:
            messages.error(request, 'Choose the class and term, and the PDF of their score sheets.')
            return redirect('results:score_import')
        sheets, names = [], []
        try:
            for f in files:
                if f.size > MAX_BYTES:
                    raise score_import.ImportError_(f'{f.name} is larger than 25 MB.')
                data = f.read()
                if not data.startswith(b'%PDF'):
                    raise score_import.ImportError_(f'{f.name} is not a PDF.')
                sheets += score_import.read_pdf(data)
                names.append(f.name)
            scheme = AssessmentScheme.for_class(school_class, request.tenant)
            unknown = sorted({u for s in sheets for u in score_import.match_columns(s['columns'],
                                                                                   score_parts.of(scheme))[1]})
            if unknown:
                raise score_import.ImportError_(
                    'These columns are not on ' + school_class.name + '’s score sheet: ' + ', '.join(unknown)
                    + '. Check the section’s Detailed score sheet (Sections › Marking) has the same parts.')
        except score_import.ImportError_ as problem:
            messages.error(request, f'Nothing was read. {problem}')
            return redirect('results:score_import')
        job = ScoreImport.objects.create(school_class=school_class, term=term, sheets=sheets,
                                         file_names=', '.join(names)[:500], created_by=request.user)
        return redirect('results:score_import_preview', job.pk)
    return render(request, 'results/score_import.html', {
        'classes': classes, 'terms': terms, 'active_term': get_active_term(),
        'recent': ScoreImport.objects.select_related('school_class', 'term', 'created_by')[:12],
    })


def _plan(job, request):
    """What will go in: each sheet with its learner, each sheet subject with the class subject, and the warnings."""
    school_class = job.school_class
    learners = list(Student.objects.filter(class_assigned=school_class, status__in=ENROLLED_STATUSES)
                    .order_by('full_name'))
    subjects = list(Subject.objects.filter(pk__in=ClassSubject.objects.filter(school_class=school_class)
                                           .values('subject_id')).order_by('name'))
    picked_students = {s.pk: s for s in learners}
    rows, taken = [], {}
    for i, sh in enumerate(job.sheets):
        chosen = request.POST.get(f'st_{i}') if request.method == 'POST' else None
        if chosen is not None:
            sid, how = (int(chosen), 'chosen') if chosen.isdigit() and int(chosen) in picked_students else (None, None)
        else:
            sid, how = score_import.best_match(sh['name'], [(s.pk, s.full_name) for s in learners])
        rows.append({'i': i, 'sheet': sh, 'student_id': sid, 'how': how,
                     'scores': sum(1 for r in sh['rows'] if any(v is not None for v in r['marks'].values()))})
        if sid:
            taken.setdefault(sid, []).append(i)
    for r in rows:
        r['twice'] = bool(r['student_id'] and len(taken.get(r['student_id'], [])) > 1)
    labels = sorted({r['subject'] for sh in job.sheets for r in sh['rows'] if r['subject']})
    subject_rows = []
    for n, label in enumerate(labels):
        chosen = request.POST.get(f'sub_{n}') if request.method == 'POST' else None
        if chosen is not None:
            sid, how = (int(chosen), 'chosen') if chosen.isdigit() else (None, None)
        else:
            sid, how = score_import.best_match(label, [(s.pk, s.name) for s in subjects])
        subject_rows.append({'n': n, 'label': label, 'subject_id': sid, 'how': how,
                             'learners': sum(1 for sh in job.sheets if any(r['subject'] == label for r in sh['rows']))})
    return learners, subjects, rows, subject_rows


@login_required
def preview(request, pk):
    if not _may_import(request.user):
        return redirect('dashboard:router')
    job = get_object_or_404(ScoreImport.objects.select_related('school_class', 'term__session'), pk=pk)
    if job.school_class_id not in {c.pk for c in limit_classes(request.user, Class.objects.all())}:
        return redirect('results:score_import')
    learners, subjects, rows, subject_rows = _plan(job, request)
    if request.method == 'POST' and request.POST.get('do') == 'apply':
        try:
            locks.check_open(job.term)
        except locks.ScoresLocked as problem:
            messages.error(request, f'Nothing was imported. {problem}')
            return redirect('results:score_import_preview', job.pk)
        twice = [r for r in rows if r['twice']]
        if twice:
            messages.error(request, 'Nothing was imported: two sheets are matched to the same learner — choose the '
                                    'right learner for each (or “Skip”).')
        else:
            _apply(job, rows, subject_rows, request)
            return redirect('results:score_import_preview', job.pk)
    existing = TermResult.objects.filter(class_assigned=job.school_class, term=job.term, total_score__gt=0).count()
    return render(request, 'results/score_import_preview.html', {
        'job': job, 'learners': learners, 'subjects': subjects, 'rows': rows, 'subject_rows': subject_rows,
        'problems': [(r['sheet']['name'], p) for r in rows for p in r['sheet']['problems']],
        'unmatched': sum(1 for r in rows if not r['student_id']),
        'close': sum(1 for r in rows if r['how'] == 'close') + sum(1 for s in subject_rows if s['how'] == 'close'),
        'unmatched_subjects': sum(1 for s in subject_rows if not s['subject_id']),
        'not_in_file': [s for s in learners if s.pk not in {r['student_id'] for r in rows}],
        'existing': existing, 'columns': job.sheets[0]['columns'] if job.sheets else [],
    })


def _apply(job, rows, subject_rows, request):
    scheme = AssessmentScheme.for_class(job.school_class, request.tenant)
    sheet_parts = score_parts.of(scheme)
    subject_of = {s['label']: s['subject_id'] for s in subject_rows if s['subject_id']}
    term, saved, learners = job.term, 0, 0
    with transaction.atomic():
        for r in rows:
            if not r['student_id']:
                continue
            student = Student.objects.get(pk=r['student_id'])
            col_map, _ = score_import.match_columns(r['sheet']['columns'], sheet_parts)
            done = False
            for line in r['sheet']['rows']:
                subject_id = subject_of.get(line['subject'])
                if not subject_id:
                    continue
                typed = {p['key']: None for p in sheet_parts}
                for label, mark in line['marks'].items():
                    if label in col_map:
                        typed[col_map[label]] = mark
                tr, _ = TermResult.objects.get_or_create(
                    tenant_id=job.school_class.tenant_id, student=student, subject_id=subject_id, term=term,
                    session=term.session, defaults={'class_assigned': job.school_class})
                tr.class_assigned = job.school_class
                tr.is_not_offering = False
                tr.parts = typed
                score_parts.fold(tr, scheme)
                tr.save()
                saved += 1
                done = True
            learners += done
        job.applied_at = timezone.now()
        job.summary = f'{saved} subject scores for {learners} learners'
        job.save(update_fields=['applied_at', 'summary'])
    messages.success(request, f'Imported {saved} subject scores for {learners} learner{"s" if learners != 1 else ""} '
                              f'in {job.school_class.name}. Totals, grades, positions and report sheets are worked out '
                              'from them.')
    return saved
