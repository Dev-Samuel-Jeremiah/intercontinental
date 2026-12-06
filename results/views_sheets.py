"""
Printouts for sections that keep a detailed score sheet (Conventional College):

  • subject_score_sheet — one subject's sheet for a class: every learner × every part (blank to fill by hand, or
    with the scores typed so far);
  • student_score_sheets — each learner's cumulative score sheet: every subject × every part, with the learner's
    total and average (one page per learner);
  • report_sheets — the cumulative report sheet (one A4 page per learner), also what parents and students see
    when the section's report layout is "Cumulative report sheet".
"""
import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from academics.models import Term
from academics.utils import get_active_term
from users.models import ENROLLED_STATUSES, Class, Student, Subject

from . import analysis
from . import parts as score_parts
from .models import AssessmentScheme, TermResult
from .sections import profile as section_profile, section_of

# The overall grade beside the learner's name (from their final average)
OVERALL = analysis.PRESETS['letters'][1]


def overall_grade(avg):
    return next((g for g, low, *_ in OVERALL if avg >= low), '')


def _term(request):
    t = request.GET.get('term')
    term = Term.objects.select_related('session').filter(pk=t).first() if str(t or '').isdigit() else None
    return term or get_active_term()


def _class(request):
    c = request.GET.get('class')
    return Class.objects.filter(pk=c).first() if str(c or '').isdigit() else None


def _may_see_class(user, school_class):
    from .views import _is_staff_member, _report_classes
    if not _is_staff_member(user) or school_class is None:
        return False
    own = _report_classes(user)
    return own is None or school_class.pk in own


def header_lines(tenant, school_class):
    """The lines under the school's name: the section's own (Sections › Profile), else the school's details."""
    sec = section_of(school_class)
    if sec is not None and (sec.report_header or '').strip():
        return [ln.strip() for ln in sec.report_header.splitlines() if ln.strip()]
    lines = []
    if getattr(tenant, 'phone', ''):
        lines.append(f'Mobile: {tenant.phone}')
    prof = section_profile(tenant, school_class)
    if prof.get('motto'):
        lines.append(prof['motto'])
    if getattr(tenant, 'address', ''):
        lines.append(' '.join(tenant.address.split()))
    return lines


def _title_bits(school_class, term):
    return {'class_title': (school_class.name if school_class else '').upper(),
            'term_title': (term.name or '').upper(), 'session_title': term.session.name if term.session_id else ''}


# ─────────────────────────────────────────────────────────────────────────────
# One subject's score sheet
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def subject_score_sheet(request):
    from .views import can_enter_for
    school_class, term = _class(request), _term(request)
    subject = Subject.objects.filter(pk=request.GET.get('subject') or 0).first() \
        if str(request.GET.get('subject') or '').isdigit() else None
    if not (school_class and subject and term) or not (
            can_enter_for(request.user, school_class.pk, subject.pk) or _may_see_class(request.user, school_class)):
        messages.error(request, 'Choose a class, subject and term you may see.')
        return redirect('results:manual_score_entry')
    scheme = AssessmentScheme.for_class(school_class, request.tenant)
    sheet = score_parts.entry_columns(scheme)
    blank = bool(request.GET.get('blank'))
    rows = {tr.student_id: tr for tr in TermResult.objects.filter(
        class_assigned=school_class, subject=subject, term=term, session=term.session)}
    learners = []
    for st in Student.objects.filter(class_assigned=school_class, status__in=ENROLLED_STATUSES).order_by('full_name'):
        tr = rows.get(st.pk)
        if tr is not None and tr.is_not_offering:
            continue
        if blank or tr is None:
            cells, total = [''] * len(sheet), ''
        elif score_parts.of(scheme):
            cells, total = score_parts.cells(tr, scheme), analysis.whole(score_parts.raw_total(tr, scheme))
        else:
            cells, total = [analysis.whole(getattr(tr, c['field'])) for c in sheet], analysis.whole(tr.total_score)
        learners.append({'student': st, 'cells': cells, 'total': total})
    return render(request, 'results/print_subject_sheet.html', {
        'school_class': school_class, 'subject': subject, 'term': term, 'cols': sheet, 'learners': learners,
        'blank': blank, 'out_of': sum(c['max'] for c in sheet), 'letterhead': section_profile(request.tenant, school_class),
        **_title_bits(school_class, term),
    })


# ─────────────────────────────────────────────────────────────────────────────
# Each learner's cumulative score sheet
# ─────────────────────────────────────────────────────────────────────────────

def student_sheet(student, school_class, term, scheme):
    rows = list(TermResult.objects.filter(student=student, term=term, session=term.session, is_not_offering=False,
                                          subject__classsubject__school_class=school_class)
                .select_related('subject').distinct().order_by('subject__name'))
    detailed = bool(score_parts.of(scheme))
    out_of = score_parts.raw_max(scheme) if detailed else 100
    subjects = []
    for tr in rows:
        if detailed:
            cells, total = score_parts.cells(tr, scheme), score_parts.raw_total(tr, scheme)
        else:
            cells = [analysis.whole(getattr(tr, c['field'])) for c in scheme.columns]
            total = tr.total_score or 0
        subjects.append({'name': tr.subject.name, 'cells': cells, 'total': analysis.whole(total), 'raw': total})
    grand = sum(s['raw'] for s in subjects)
    return {'student': student, 'subjects': subjects, 'total': analysis.whole(grand),
            'average': round(grand / (len(subjects) * out_of) * 100, 2) if subjects and out_of else 0}


@login_required
def student_score_sheets(request):
    school_class, term = _class(request), _term(request)
    if not (term and _may_see_class(request.user, school_class)):
        messages.error(request, 'Choose one of your classes.')
        return redirect('results:batch_results')
    scheme = AssessmentScheme.for_class(school_class, request.tenant)
    learners = Student.objects.filter(class_assigned=school_class, status__in=ENROLLED_STATUSES).order_by('full_name')
    if str(request.GET.get('student') or '').isdigit():
        learners = learners.filter(pk=request.GET['student'])
    sheets = [s for s in (student_sheet(st, school_class, term, scheme) for st in learners) if s['subjects']]
    return render(request, 'results/print_student_sheets.html', {
        'school_class': school_class, 'term': term, 'sheets': sheets, 'cols': score_parts.entry_columns(scheme),
        'out_of': score_parts.raw_max(scheme) or 100, 'letterhead': section_profile(request.tenant, school_class),
        'signature': _signature(), **_title_bits(school_class, term),
    })


def _signature():
    from .views import _head_teacher_signature
    return _head_teacher_signature()


# ─────────────────────────────────────────────────────────────────────────────
# The cumulative report sheet
# ─────────────────────────────────────────────────────────────────────────────

def _bands_line(school_class):
    rows = analysis.class_bands(school_class) if school_class else []
    out, top = [], 100
    for g in rows:
        low = analysis.whole(g.min_score)
        out.append(f'{g.grade} = {low}-{top}')
        top = low - 1
    return ', '.join(out)


def card(ctx, class_stats=None):
    """Add what the cumulative report sheet shows to a learner's report context (from _result_context_for_student)."""
    student, term, session = ctx['student'], ctx['term'], ctx['session']
    school_class = student.class_assigned
    scheme = AssessmentScheme.for_class(school_class, student.tenant)
    if class_stats is None:
        class_stats = stats_for(school_class, term, session)
    results = ctx['results'] or []
    words = {g.grade: g.description for g in (analysis.class_bands(school_class) if school_class else [])}
    lines = []
    for r in results:
        pos = re.sub(r'\D', '', str(getattr(r, 'subject_position', '') or ''))
        total = analysis.whole(r.total_score)
        lines.append({
            'subject': r.subject.name,
            'cols': [('ABS' if score_parts.column_absent(r, scheme, c['key']) else analysis.whole(getattr(r, c['field'])))
                     for c in scheme.columns],
            'total': total, 'pos': pos, 'grade': r.grade, 'avg': getattr(r, 'subject_avg', ''),
            'remark': (words.get(r.grade) or r.remark or '').upper(), 'low': total < 40,
        })
    n = len(results)
    total = sum(analysis.whole(r.total_score) for r in results)       # the subject totals as printed, added up
    final = round(total / n, 2) if n else 0
    skills = list(ctx.get('skills') or [])
    rated = ctx.get('assessment_dict') or {}
    ctx.update({
        'scheme': scheme, 'cum_lines': lines, 'cum_total': total,
        'cum_final': final, 'cum_grade': overall_grade(final), 'cum_subjects': n,
        'cum_class_avg': class_stats['avg'], 'cum_high': class_stats['high'], 'cum_low': class_stats['low'],
        'cum_stream': class_stats['stream'], 'cum_bands': class_stats['bands'],
        'cum_affective': [(s, rated.get(s.pk, '')) for s in skills if s.category == 'behaviour'],
        'cum_psycho': [(s, rated.get(s.pk, '')) for s in skills if s.category == 'skill'],
        'cum_header': class_stats['header'], 'cum_form_teacher': class_stats['form_teacher'],
        'cum_student_id': (student.user.username if student.user_id and student.user.username else student.admission_number),
    })
    return ctx


def stats_for(school_class, term, session):
    """Class figures shared by every learner's sheet: average, highest and lowest of the learners' averages."""
    from collections import defaultdict
    from .analysis import _class_rows
    totals = defaultdict(list)                   # each learner's final average, from their printed subject totals
    for tr in (_class_rows(school_class, term, session) if school_class else []):
        totals[tr.student_id].append(analysis.whole(tr.total_score))
    vals = [round(sum(v) / len(v), 2) for v in totals.values() if v]
    stream = (Student.objects.filter(status__in=ENROLLED_STATUSES, class_assigned__level=school_class.level).count()
              if school_class and school_class.level else
              Student.objects.filter(status__in=ENROLLED_STATUSES, class_assigned=school_class).count())
    return {'avg': round(sum(vals) / len(vals), 2) if vals else 0, 'high': max(vals, default=0),
            'low': min(vals, default=0), 'stream': stream, 'bands': _bands_line(school_class),
            'header': header_lines(school_class.tenant if school_class else None, school_class),
            'form_teacher': school_class.form_teacher_names if school_class else ''}


def is_cumulative(tenant, school_class):
    from .sections import result_settings
    return getattr(result_settings(tenant, school_class), 'layout', '') == 'cumulative'


def render_cards(request, cards, **extra):
    return render(request, 'results/print_report_sheets.html', {'cards': cards, **extra})


@login_required
def report_sheets(request):
    from .views import _result_context_for_student
    school_class, term = _class(request), _term(request)
    if not (term and _may_see_class(request.user, school_class)):
        messages.error(request, 'Choose one of your classes.')
        return redirect('results:batch_results')
    session = term.session
    learners = Student.objects.filter(class_assigned=school_class, status__in=ENROLLED_STATUSES).order_by('full_name')
    if str(request.GET.get('student') or '').isdigit():
        learners = learners.filter(pk=request.GET['student'])
    return render_cards(request, class_cards(school_class, term, learners), school_class=school_class, term=term,
                        staff_view=True)


def class_cards(school_class, term, learners=None):
    """The cumulative report sheets of a class's learners who have results this term."""
    from .views import _result_context_for_student
    session = term.session
    if learners is None:
        learners = Student.objects.filter(class_assigned=school_class, status__in=ENROLLED_STATUSES).order_by('full_name')
    shared = stats_for(school_class, term, session)
    cards = []
    for st in learners:
        ctx = _result_context_for_student(st, term, session)
        if ctx['results']:
            cards.append(card(ctx, shared))
    return cards


def one_card(request, student, term, session, template_back=''):
    """A parent's or student's own report in the cumulative layout (page, or PDF with ?download=pdf)."""
    from .views import _build_pdf_response, _result_context_for_student
    ctx = _result_context_for_student(student, term, session, published_only=True)
    if not ctx['results']:
        return None
    page = {'cards': [card(ctx)], 'back': template_back, 'single': True}
    if request.GET.get('download') == 'pdf':
        return _build_pdf_response(request, 'results/print_report_sheets.html', page, f'{student.full_name}_result.pdf')
    return render(request, 'results/print_report_sheets.html', page)


def links(tenant, school_class, term, student=None):
    """The print links shown on the staff report pages for a class whose section prints its own sheets."""
    if school_class is None or term is None:
        return None
    detailed = bool(score_parts.of(AssessmentScheme.for_class(school_class, tenant)))
    cumulative = is_cumulative(tenant, school_class)
    if not (detailed or cumulative):
        return None
    sec = section_of(school_class)
    return {'section': sec.name if sec else school_class.name, 'detailed': detailed, 'cumulative': cumulative,
            'class_id': school_class.pk, 'term_id': term.pk, 'student_id': getattr(student, 'pk', None)}
