from users.models import ENROLLED_STATUSES
import json
from users.support import report_awards
from users.attendance import report_card_days
from datetime import date
from decimal import Decimal
from django.views.decorators.csrf import csrf_exempt
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from django.utils import timezone
from django.urls import reverse

from academics.models import AcademicSession, Term
from results import head_remarks
from results import parts as score_parts
from results import views_sheets
from results.sections import profile as section_profile, skills as section_skills, term_facts
from academics.utils import get_active_session, get_active_term

from users.models import Attendance, Class, ClassSubject, Staff, Student, Subject

from cbt.models import Exam, ExamAttempt

from results.services import generate_session_results, update_term_result
from curriculum.progression import offers
from results.locks import lock_for
from results.models import (
    AssessmentScheme,
    Grading,
    HeadTeacherSignature,
    HosRemark,
    ResultSheetSettings,
    SessionResult,
    Skill,
    SkillAssessment,
    StudentTermAttendance,
    SubjectTeacherRemark,
    TeacherRemark,
    TermResult,
    AIStudentComment,
)
from results.ai_comments import (
    generate_comments_for_student,
    generate_comments_for_class,
)


# ---------------------------------------------------------------------------
# Permission helpers
# ---------------------------------------------------------------------------

def _is_admin_or_super(user):
    if user.is_superuser:
        return True
    staff = getattr(user, 'staff', None)
    return staff and staff.role == 'ADMIN'

def _is_staff_member(user):
    """School staff (or the school admin): the only people who may open any student's results."""
    return user.is_superuser or getattr(user, 'staff', None) is not None

def _report_classes(user):
    own = _own_report_classes(user)
    if own is None:                       # sees every class — unless they belong to sections: then theirs
        from results.sections import section_class_ids
        return section_class_ids(user)
    return own


def _own_report_classes(user):
    """Class ids whose report sheets this person works on, or None for every class. School leaders, the
    administrator, the proprietor, quality assurance and anyone allowed to view all results see every class; other
    staff see the classes they teach a subject in or are a form teacher of."""
    if user.is_superuser:
        return None
    staff = getattr(user, 'staff', None)
    if staff is None:
        return set()
    if (staff.role in ('ADMIN', 'PROPRIETOR', 'QA') + Staff.LEADERSHIP_ROLES
            or getattr(staff, 'can_view_all_results', False)):
        return None
    from users.models import StaffSubjectClass
    ids = set(StaffSubjectClass.objects.filter(staff=staff).values_list('school_class_id', flat=True))
    ids.update(staff.form_classes.values_list('pk', flat=True))
    return ids


def _may_write_report(user, student_id):
    """May this person save ticks and remarks on this learner's report sheet? With the score permission, or for
    a learner in one of their own classes."""
    if _can_enter_scores(user):
        return True
    own = _report_classes(user)
    if own is None:
        return False
    return Student.objects.filter(pk=student_id, class_assigned_id__in=own).exists()


def _own_teaching_pairs(request):
    """(class id, subject id) pairs the signed-in teacher is assigned to teach."""
    staff = getattr(request.user, 'staff', None)
    if staff is None:
        return set()
    from teaching.services import teaching_pairs
    return teaching_pairs(staff)


def _every_score_sheet(user):
    """Enter Scores (and CBT scores, sheet download/upload) for every class and subject: the score permission held by
    the administrator, the proprietor, quality assurance, the school heads or staff allowed to view all results.
    Every other teacher works on the classes and subjects assigned to them, even with the score permission."""
    return bool(_can_enter_scores(user)) and _report_classes(user) is None


def can_enter_for(user, class_id, subject_id):
    """May this person enter scores for this class and subject? Yes for the people who work on every sheet, and
    for a teacher assigned to teach that subject in that class."""
    if _every_score_sheet(user):
        return True
    staff = getattr(user, 'staff', None)
    if staff is None or not str(class_id).isdigit() or not str(subject_id).isdigit():
        return False
    from teaching.services import teaching_pairs
    return (int(class_id), int(subject_id)) in teaching_pairs(staff)


def _can_enter_scores(user):
    if _is_admin_or_super(user):
        return True
    staff = getattr(user, 'staff', None)
    return staff and getattr(staff, 'can_enter_scores', False)

def _can_publish_results(user):
    if _is_admin_or_super(user):
        return True
    staff = getattr(user, 'staff', None)
    return staff and getattr(staff, 'can_publish_results', False)

def _can_mark_attendance(user):
    if _is_admin_or_super(user):
        return True
    staff = getattr(user, 'staff', None)
    return staff and getattr(staff, 'can_mark_attendance', False)



def _get_grading_list(school_class=None):
    """The grading scale for a class's section (or the school's), highest first."""
    from tenants.middleware import get_current_tenant
    from .sections import grading_rows
    tenant = get_current_tenant()
    if tenant is None:
        return list(Grading.objects.all().order_by('-min_score'))
    return grading_rows(tenant.pk, getattr(school_class, 'pk', school_class))

def _get_result_settings(tenant, school_class=None):
    """The report-sheet layout for a class's section, or the school's own."""
    from .sections import result_settings
    return result_settings(tenant, school_class)


def _resolve_grade(score, grading_list):
    """Return the first Grading whose min_score <= score (highest match)."""
    score_decimal = Decimal(str(score))
    return next((g for g in grading_list if score_decimal >= g.min_score), None)


def _class_age_avg(class_obj):
    dob_list = (
        Student.objects
        .filter(class_assigned=class_obj, date_of_birth__isnull=False)
        .values_list('date_of_birth', flat=True)
    )
    if not dob_list:
        return '-'
    today = date.today()
    total = sum(
        today.year - d.year - ((today.month, today.day) < (d.month, d.day))
        for d in dob_list
    )
    return round(total / len(dob_list), 1)


def _enrich_results(results, grading_list, remark_dict):
    """
    Attach .percent, .grade, .remark to each TermResult object in-place.
    Subject teacher remark overrides the grading description when present.
    """
    from .analysis import whole
    for r in results:
        score   = whole(r.total_score)   # 74.5 → 75 (round() would give 74)
        r.percent = score
        grading = _resolve_grade(score, grading_list)
        r.grade = grading.grade if grading else ''
        subject_remark = remark_dict.get(r.subject_id, '').strip()
        r.remark = subject_remark if subject_remark else (
            grading.description if grading else ''
        )
    return results




def _compute_subject_averages(results, student, term, session):
    """
    For each TermResult in *results*, attach two attributes:
      .subject_avg  — class average total score for that subject this term
      .class_avg    — overall class average (avg of all subject totals) this term

    Only offering students (is_not_offering=False) are counted in both averages.
    """
    from django.db.models import Avg

    if not results:
        return

    class_obj   = student.class_assigned
    subject_ids = [r.subject_id for r in results]

    # For each subject: average total_score across all offering students in the class
    subject_avg_qs = (
        TermResult.objects
        .filter(
            class_assigned=class_obj,
            term=term,
            session=session,
            subject_id__in=subject_ids,
            is_not_offering=False,
        )
        .values('subject_id')
        .annotate(avg=Avg('total_score'))
    )
    subject_avg_map = {row['subject_id']: round(row['avg'] or 0, 1) for row in subject_avg_qs}

    # Overall class average: average total_score across ALL subjects and ALL offering students
    overall = (
        TermResult.objects
        .filter(
            class_assigned=class_obj,
            term=term,
            session=session,
            subject_id__in=subject_ids,
            is_not_offering=False,
        )
        .aggregate(avg=Avg('total_score'))
    )
    class_avg_val = round(overall['avg'] or 0, 1)

    for r in results:
        r.subject_avg = subject_avg_map.get(r.subject_id, 0)
        r.class_avg   = class_avg_val


def _head_teacher_signature():
    sig = HeadTeacherSignature.objects.first()
    return sig.signature.url if sig and sig.signature else None


def _build_pdf_response(request, template, context, filename):
    try:
        import pdfkit
    except ImportError:
        return HttpResponse('<h3>pdfkit is not installed. PDF generation is unavailable.</h3>')

    # wkhtmltopdf's rendering engine evaluates our mobile @media breakpoints
    # as if the viewport were narrow regardless of any viewport-size option,
    # which collapses the multi-column report card (info band, totals band,
    # remarks, skills & behaviour) into a single stacked column. Flagging
    # is_pdf lets the templates skip those responsive rules entirely for the
    # PDF render, so it matches the desktop layout the browser shows.
    pdf_context = {**context, 'is_pdf': True}

    # print-media-type makes wkhtmltopdf honour the @media print rules in the
    # template (which hide the on-screen header/download-button chrome); the
    # A4 size and margins keep the sheet on a single page.
    from lms_project.pdf import A4, html_to_pdf
    html = render(request, template, pdf_context).content.decode()
    try:
        pdf  = html_to_pdf(html, **A4)
        resp = HttpResponse(pdf, content_type='application/pdf')
        resp['Content-Disposition'] = f'attachment; filename="{filename}"'
        return resp
    except OSError as exc:
        return HttpResponse(f'<h3>PDF generation failed:</h3><p>{exc}</p>')


def _verify_ref(student, term):
    from .release import reference
    return reference(student, term)


def _verify_qr(student, ref):
    """The verification QR as an inline image, so it also prints in PDF downloads."""
    import base64
    from django.urls import reverse as _reverse
    from idcards.utils import qr_png_bytes
    url = student.tenant.portal_url + _reverse('results:verify', args=[ref], urlconf='lms_project.tenant_urls')
    return 'data:image/png;base64,' + base64.b64encode(qr_png_bytes(url)).decode()


def _result_context_for_student(student, term, session, published_only=False):
    """
    Build the shared result context dict used by the admin term_results view,
    parent_result_detail, and student_result_detail.
    Keeps the three views DRY.
    """
    assigned_subject_ids = ClassSubject.objects.filter(
        school_class=student.class_assigned
    ).values_list('subject_id', flat=True)

    # Fetch all results then EXCLUDE not-offering subjects entirely.
    # is_not_offering=True rows must not appear on the report card at all.
    all_results = list(
        TermResult.objects
        .filter(
            student=student,
            term=term,
            session=session,
            subject_id__in=assigned_subject_ids,
            **({'published': True} if published_only else {}),
        )
        .select_related('subject')
    )

    # Keep only subjects the student is actually offering
    results = [r for r in all_results if not getattr(r, 'is_not_offering', False)]

    grading_list = _get_grading_list(student.class_assigned)
    remark_dict  = {
        r.subject_id: r.remark
        for r in SubjectTeacherRemark.objects.filter(
            student=student, term=term, session=session
        )
    }
    _enrich_results(results, grading_list, remark_dict)
    _compute_subject_averages(results, student, term, session)

    from .analysis import class_positions, ordinal, subject_positions, whole
    positions, _ = class_positions(student.class_assigned, term, session) if student.class_assigned else ({}, {})
    subject_pos = subject_positions(student.class_assigned, term, session) if student.class_assigned else {}
    for r in results:
        r.subject_position = ordinal(subject_pos.get((student.id, r.subject_id)))

    total_obtained   = whole(sum(r.total_score for r in results))
    total_obtainable = len(results) * 100
    overall_percentage = (
        round(sum(r.total_score for r in results) / total_obtainable * 100, 2)
        if total_obtainable else 0
    )

    tr_obj  = TeacherRemark.objects.filter(student=student, term=term, session=session).first()
    hos_obj = HosRemark.objects.filter(student=student, term=term, session=session).first()

    skills = section_skills(student.tenant, student.class_assigned)
    assessment_dict = {
        a.skill_id: a.score
        for a in SkillAssessment.objects.filter(student=student, term=term, session=session)
    }

    return {
        'student':               student,
        'term':                  term,
        'session':               session,
        'results':               results,
        'school_days_open':      term_facts(term, student.class_assigned)['school_days'],
        'total_present':         _get_days_present(student, term, session),
        'total_absent':          _get_days_absent(student, term, session),
        'letterhead':            section_profile(student.tenant, student.class_assigned),
        'class_teacher_remark':  tr_obj.remark  if tr_obj  else '',
        'hos_remark':            (hos_obj.remark if hos_obj and hos_obj.remark.strip()
                                  else head_remarks.ensure(student, term, session)),
        'head_teacher_signature': _head_teacher_signature(),
        'gender':                student.gender,
        'age':                   student.age,
        'class_age_avg':         _class_age_avg(student.class_assigned),
        'no_in_class':           Student.objects.filter(status__in=ENROLLED_STATUSES, class_assigned=student.class_assigned).count(),
        'awards':                report_awards(student, term, session),
        'total_obtained':        total_obtained,
        'total_obtainable':      total_obtainable,
        'overall_percentage':    overall_percentage,
        'skills':                skills,
        'assessment_dict':       assessment_dict,
        'ratings':               [5, 4, 3, 2, 1],
        'resumption_date_next_term': term_facts(term, student.class_assigned)['next_term_begins'],
        'class_position':        ordinal(positions.get(student.id)),
        'verify_ref':            (ref := _verify_ref(student, term)),
        'verify_qr':             _verify_qr(student, ref),
        'ranked_in_class':       len(positions),
    }


# ---------------------------------------------------------------------------
# Admin / Staff: Term Results (filterable report card)
# ---------------------------------------------------------------------------

def _get_days_present(student, term, session):
    """Days present this term: the school's manual figure if set, else counted from the register."""
    return report_card_days(student, term, session)[0]


def _get_days_absent(student, term, session):
    """Days absent this term — never the student's whole history."""
    return report_card_days(student, term, session)[1]


@login_required
def my_results(request):
    """Students and parents: their own published report cards, never anyone else's."""
    student = getattr(request.user, 'student', None)
    if student is not None:
        published = TermResult.objects.filter(student=student, published=True)
        wanted = published.filter(term_id=request.GET.get('term') or 0)
        latest = (wanted.first() or published.order_by('-session__start_date', '-term__start_date', '-term_id').first())
        if latest is None:
            messages.info(request, 'Your results have not been published yet.')
            return redirect('dashboard:student')
        return redirect('results:student_result_detail', latest.session_id, latest.term_id)
    if getattr(request.user, 'is_parent', False):
        return redirect('results:dashboard')
    return redirect('dashboard:router')


@login_required
def term_results(request):
    # The filterable report sheet is a staff page: it can open any student.
    if not _is_staff_member(request.user):
        return my_results(request)
    selected_class   = request.GET.get('class')
    selected_student = request.GET.get('student')
    selected_term    = request.GET.get('term')
    selected_session = request.GET.get('session')

    classes  = Class.objects.all()
    students = Student.objects.all()
    own_classes = _report_classes(request.user)
    if own_classes is not None:                  # a teacher: only their own classes and learners
        classes  = classes.filter(pk__in=own_classes)
        students = students.filter(class_assigned_id__in=own_classes)
        if selected_class and (not str(selected_class).isdigit() or int(selected_class) not in own_classes):
            selected_class = None
        if selected_student and not students.filter(pk=selected_student if str(selected_student).isdigit() else 0).exists():
            if str(selected_student).strip():
                messages.error(request, 'You can open the report sheets of learners in your own classes only.')
            selected_student = None
    classes  = classes.order_by('name')
    terms    = Term.objects.select_related('session').order_by('-session__name', 'start_date', 'name')
    sessions = AcademicSession.objects.all().order_by('-name')

    # Defaults — fall back to active session / term
    session = get_active_session()
    term    = get_active_term()

    student               = None
    class_teacher_remark  = ''
    hos_remark            = ''
    class_age_avg         = None
    no_in_class           = None
    total_obtained        = 0
    total_obtainable      = 0
    overall_percentage    = 0
    age                   = None
    gender                = None
    total_present         = 0
    total_absent          = 0
    school_days_open      = 0
    skills                = []
    assessment_dict       = {}
    ratings               = [5, 4, 3, 2, 1]
    resumption_date_next_term = None
    prev_student = next_student = student_place = None

    selected_class_name   = None
    selected_student_name = None
    selected_term_name    = None
    selected_session_name = None

    results = TermResult.objects.select_related('student', 'subject', 'term', 'session')

    # ── session filter ──────────────────────────────────────────────────────
    if selected_session:
        session = get_object_or_404(AcademicSession, id=selected_session)
        selected_session_name = session.name

    # ── term filter ─────────────────────────────────────────────────────────
    if selected_term:
        term = get_object_or_404(Term, id=selected_term)
        selected_term_name        = term.name
        school_days_open          = term.number_of_school_days or 0
        resumption_date_next_term = term.resumption_date_next_term
        # A term belongs to one session: ticks and remarks are saved (and read) under the term's own session,
        # whatever the session box says, so a mismatched pair can never hide or misfile them.
        if term.session_id:
            session = term.session
            selected_session_name = session.name
        results = results.filter(term=term)
    else:
        # No term chosen: the current term, or (for another session) that session's current or latest term,
        # so a report card always shows, and saves to, one term
        if selected_session and (term is None or term.session_id != session.pk):
            term = (Term.objects.filter(session=session, is_active=True).first()
                    or Term.objects.filter(session=session).order_by('-start_date').first())
        if term is not None:
            if term.session_id:
                session = term.session
            selected_term_name        = term.name
            school_days_open          = term.number_of_school_days or 0
            resumption_date_next_term = term.resumption_date_next_term
            results = results.filter(term=term)

    # ── class filter ────────────────────────────────────────────────────────
    if selected_class:
        try:
            class_obj           = Class.objects.get(id=selected_class)
            selected_class_name = class_obj.name
            results             = results.filter(class_assigned_id=selected_class)
            students            = students.filter(class_assigned_id=selected_class)
        except Class.DoesNotExist:
            pass

    # ── student filter ──────────────────────────────────────────────────────
    if selected_student and term and session:
        student               = get_object_or_404(Student, id=selected_student)
        selected_student_name = student.full_name
        facts = term_facts(term, student.class_assigned)            # the section's own term dates, if any
        school_days_open, resumption_date_next_term = facts['school_days'], facts['next_term_begins']

        assigned_subject_ids = ClassSubject.objects.filter(
            school_class=student.class_assigned
        ).values_list('subject_id', flat=True)

        results = results.filter(
            student=student,
            subject_id__in=assigned_subject_ids,
        )

        # Attendance
        total_present = _get_days_present(student, term, session)
        total_absent  = _get_days_absent(student, term, session)

        # Remarks — safe get_or_create now that TeacherRemark has unique_together
        tr_obj, _ = TeacherRemark.objects.get_or_create(
            student=student,
            term=term,
            session=session,
            defaults={'remark': ''},
        )
        class_teacher_remark = tr_obj.remark or ''

        hos_obj    = HosRemark.objects.filter(student=student, term=term, session=session).first()
        hos_remark = (hos_obj.remark if hos_obj and hos_obj.remark.strip()
                      else head_remarks.ensure(student, term, session))

        # Student info
        age           = student.age
        gender        = student.gender
        no_in_class   = Student.objects.filter(status__in=ENROLLED_STATUSES, class_assigned=student.class_assigned).count()
        class_age_avg = _class_age_avg(student.class_assigned)

        # Enrich results
        grading_list = _get_grading_list(student.class_assigned)
        remark_dict  = {
            r.subject_id: r.remark
            for r in SubjectTeacherRemark.objects.filter(
                student=student, term=term, session=session
            )
        }
        results = [r for r in list(results) if not getattr(r, 'is_not_offering', False)]
        _enrich_results(results, grading_list, remark_dict)
        _compute_subject_averages(results, student, term, session)

        total_obtained    = int(round(sum(r.total_score for r in results)))
        total_obtainable  = len(results) * 100
        overall_percentage = (
            int(round((total_obtained / total_obtainable) * 100))
            if total_obtainable else 0
        )

        # Previous / next learner in the class, to move through the class without the filter
        if student.class_assigned_id:
            ids = list(Student.objects.filter(class_assigned_id=student.class_assigned_id,
                                              status__in=ENROLLED_STATUSES)
                       .order_by('full_name').values_list('id', flat=True))
            if student.id in ids:
                i = ids.index(student.id)
                prev_student = ids[i - 1] if i > 0 else None
                next_student = ids[i + 1] if i + 1 < len(ids) else None
                student_place = (i + 1, len(ids))

        # Skills & behaviour
        skills = section_skills(request.tenant, student.class_assigned)
        assessment_dict = {
            a.skill_id: a.score
            for a in SkillAssessment.objects.filter(student=student, term=term, session=session)
        }
    else:
        results = []            # nothing until a student is chosen (and never every result in the school)

    context = {
        'results':               results,
        'classes':               classes,
        'students':              students,
        'terms':                 terms,
        'sessions':              sessions,
        'selected_class':        selected_class,
        'selected_student':      selected_student,
        'selected_term':         selected_term,
        'selected_session':      selected_session,
        'selected_class_name':   selected_class_name,
        'selected_student_name': selected_student_name,
        'selected_term_name':    selected_term_name,
        'selected_session_name': selected_session_name,
        'student':               student,
        'session':               session,
        'term':                  term,
        'school_days_open':      school_days_open,
        'total_present':         total_present,
        'total_absent':          total_absent,
        'age':                   age,
        'gender':                gender,
        'class_age_avg':         class_age_avg,
        'no_in_class':           no_in_class,
        'awards':                report_awards(student, term, session),
        'total_obtained':        total_obtained,
        'total_obtainable':      total_obtainable,
        'overall_percentage':    overall_percentage,
        'class_teacher_remark':  class_teacher_remark,
        'hos_remark':            hos_remark,
        'head_teacher_signature': _head_teacher_signature(),
        'skills':                skills,
        'assessment_dict':       assessment_dict,
        'ratings':               ratings,
        'resumption_date_next_term': resumption_date_next_term,
        'result_settings':       _get_result_settings(request.tenant, student.class_assigned if student else None),
        'letterhead':            section_profile(request.tenant, student.class_assigned if student else None),
        'prev_student':          prev_student,
        'next_student':          next_student,
        'student_place':         student_place,
        'active_term_id':        (get_active_term() or Term()).pk,
        'no_own_classes':        own_classes is not None and not own_classes,
        'sheet_links':           (views_sheets.links(request.tenant, student.class_assigned, term, student)
                                  if student else None),
    }
    return render(request, 'results/term_results.html', context)


# ---------------------------------------------------------------------------
# Admin / Staff: Manual score entry
# ---------------------------------------------------------------------------

def _sheet_context(request, class_id, subject_id, term_id):
    from .release import may_review_subject, settings_for
    if not (class_id and subject_id and term_id) or not settings_for(request.tenant).require_approval:
        return None
    from .models import SubjectSheet
    subject = Subject.objects.filter(pk=subject_id).first()
    sheet = SubjectSheet.objects.filter(school_class_id=class_id, subject_id=subject_id, term_id=term_id).first()
    return {'obj': sheet, 'status': sheet.status if sheet else 'ENTERED',
            'can_review': bool(subject) and may_review_subject(request.user, subject)}


@login_required
def manual_score_entry(request):
    """
    Manual CA + Exam score entry.
    - Toggle students as "Not Offering" (grade=ABS, scores=0, excluded from stats).
    - Not-offering students are excluded from averages, highest, lowest, position.
    - No essay column (as per school config).
    - Accurate class statistics only count offering students.
    """
    # 🔐 PERMISSION CHECK: everyone with the score permission, and every teacher for the classes and
    # subjects assigned to them (so a subject teacher never has to ask for access to their own class)
    full_access = _every_score_sheet(request.user)
    own_pairs = _own_teaching_pairs(request)
    if not full_access and not own_pairs:
        messages.error(request, "No class and subject is assigned to you yet. Ask the administrator to assign "
                                "your subjects and classes in Subject Assignment.")
        return redirect('dashboard:router')

    active_session = get_active_session()
    scheme   = AssessmentScheme.for_tenant(getattr(request, 'tenant', None))
    classes  = Class.objects.all().order_by('name')
    terms    = Term.objects.select_related('session').order_by('-session__name', 'start_date', 'name')
    subjects = Subject.objects.all()

    selected_class   = request.POST.get('class')   or request.GET.get('class')
    selected_subject = request.POST.get('subject') or request.GET.get('subject')
    selected_term    = request.POST.get('term')    or request.GET.get('term')
    if not selected_term:
        current = Term.objects.filter(is_active=True).first()
        selected_term = str(current.pk) if current else selected_term

    if selected_class:
        subjects = Subject.objects.filter(
            classsubject__school_class_id=selected_class
        ).distinct().order_by('name')
        if str(selected_class).isdigit():           # a class that does no CA: the exam alone, out of 100
            scheme = AssessmentScheme.for_class(Class.objects.filter(pk=selected_class).first(),
                                                getattr(request, 'tenant', None))

    if not full_access:
        # Only my own classes, and in each class only the subjects I teach there
        classes = classes.filter(pk__in={c for c, _ in own_pairs})
        if selected_class and str(selected_class).isdigit():
            subjects = Subject.objects.filter(pk__in={s for c, s in own_pairs if c == int(selected_class)}).order_by('name')
            if not selected_subject and len(subjects) == 1:      # one subject in this class: open its sheet
                selected_subject = str(subjects[0].pk)
        else:
            subjects = Subject.objects.none()
        if selected_class and selected_subject and (
                not (str(selected_class).isdigit() and str(selected_subject).isdigit())
                or (int(selected_class), int(selected_subject)) not in own_pairs):
            messages.error(request, 'You can enter scores only for the subjects you teach in your own classes.')
            return redirect('teaching:my_classes')

    rows = []
    term_obj = Term.objects.select_related('session').filter(pk=selected_term).first() \
        if str(selected_term or '').isdigit() else None
    if term_obj and term_obj.session_id:
        active_session = term_obj.session          # the sheet is the chosen term's, in that term's session

    if selected_class and selected_subject and selected_term:
        students = Student.objects.filter(
            class_assigned_id=selected_class, status__in=ENROLLED_STATUSES
        ).order_by('full_name')

        # A learner whose own subject list leaves this subject out does not offer it, unless nobody in the class
        # has it on their list and it is no stream's subject: then the lists were made before the subject was given
        # to the class, and everyone takes it (a class is never left with no score boxes for one of its subjects).
        students = list(students)
        takers = {s.pk for s in students if offers(s, int(selected_subject))}
        from curriculum.models import Stream                 # a stream's elective nobody chose stays not offered
        from django.db.models import Q
        in_a_stream = Stream.objects.filter(Q(compulsory=selected_subject) | Q(electives=selected_subject)).exists()
        nobody_listed = bool(students) and not takers and not in_a_stream
        if nobody_listed:
            # a learner in a stream keeps the stream's list; the others take the subject
            from curriculum.models import StudentStream
            streamed = set(StudentStream.objects.filter(student__in=students).values_list('student_id', flat=True))
            takers = {s.pk for s in students if s.pk not in streamed}
            nobody_listed = not streamed
        for student in students:
            # One result per learner, subject and term: a learner who changed class keeps theirs, which now
            # counts in the class they are in (looking it up by class would try to add a second one)
            tr, created = TermResult.objects.get_or_create(
                student=student,
                subject_id=selected_subject,
                session=active_session,
                term_id=selected_term,
                defaults={'class_assigned_id': selected_class},
            )
            if not created and str(tr.class_assigned_id) != str(selected_class):
                TermResult.objects.filter(pk=tr.pk).update(class_assigned_id=selected_class)
                tr.class_assigned_id = int(selected_class)
            if created and student.pk not in takers:
                tr.is_not_offering = True   # not on the student's subject list (stream/electives)
                tr.save()
            rows.append({
                'student': student,
                'tr':      tr,
                'cbt':     round(tr.raw_exam_score or 0, 1),
            })

        # Repair a sheet opened before that rule: the whole class marked Not Offering, no marks anywhere and the
        # subject on nobody's list — everyone takes it, so the score boxes show.
        if nobody_listed and rows and all(r['tr'].is_not_offering and not (r['tr'].total_score or 0)
                                          and not (r['tr'].raw_exam_score or 0) for r in rows):
            TermResult.objects.filter(pk__in=[r['tr'].pk for r in rows]).update(is_not_offering=False, grade='',
                                                                                 remark='')
            for r in rows:
                r['tr'].is_not_offering, r['tr'].grade, r['tr'].remark = False, '', ''

    # ── POST: save scores + not-offering toggles ──────────────────────
    if request.method == 'POST':
        from .assessment import AssessmentError, clean_score
        from .locks import ScoresLocked, check_open
        back = (f"{request.path}?class={selected_class}"
                f"&subject={selected_subject}&term={selected_term}")
        try:
            check_open(Term.objects.filter(pk=selected_term).first())
        except ScoresLocked as problem:
            messages.error(request, str(problem))
            return redirect(back)
        from .release import may_edit_scores
        allowed, why = may_edit_scores(request.user, Class.objects.get(pk=selected_class),
                                       Subject.objects.get(pk=selected_subject), Term.objects.get(pk=selected_term))
        if not allowed:
            messages.error(request, why)
            return redirect(back)
        tr_ids = set()
        for key in request.POST:
            for prefix in ('ca1_', 'ca2_', 'ca3_', 'essay_', 'exam_', 'not_offering_', 'p_'):
                if key.startswith(prefix):
                    try:
                        tr_ids.add(int(key.rsplit('_', 1)[-1]))
                    except (ValueError, IndexError):
                        pass
        sheet_parts = score_parts.of(scheme)

        # Check every score before saving any, so a typo can't half-save a class.
        pending, problems = [], []
        # Only this sheet's rows (this class, subject and term): a score can never land on another sheet
        for tr in TermResult.objects.filter(id__in=tr_ids, class_assigned_id=selected_class,
                                            subject_id=selected_subject, term_id=selected_term
                                            ).select_related('student'):
            not_offering = f'not_offering_{tr.id}' in request.POST
            tr.is_not_offering = not_offering
            if not not_offering and sheet_parts:
                # A detailed score sheet: the parts are typed, the report columns are worked out from them. A row
                # scored before the sheet had parts keeps its columns until a part is typed for it.
                typed = {}
                for p in sheet_parts:
                    try:
                        typed[p['key']] = score_parts.number(request.POST.get(f"p_{p['key']}_{tr.id}"), p['max'],
                                                             p['label'])
                    except score_parts.PartsError as problem:
                        problems.append(f'{tr.student.full_name}: {problem}')
                if tr.parts is not None or any(v is not None for v in typed.values()):
                    tr.parts = typed
                    score_parts.fold(tr, scheme)
            elif not not_offering:
                for col in AssessmentScheme.COLUMNS:
                    top = getattr(scheme, f'{col}_max')
                    if not top:
                        setattr(tr, f'{col}_score', 0)
                        continue
                    try:
                        setattr(tr, f'{col}_score', clean_score(request.POST.get(f'{col}_{tr.id}'), top,
                                                                getattr(scheme, f'{col}_label')))
                    except AssessmentError as problem:
                        problems.append(f'{tr.student.full_name}: {problem}')
            pending.append(tr)
        if problems:
            messages.error(request, 'Nothing was saved. ' + ' '.join(problems[:6])
                           + (f' …and {len(problems) - 6} more.' if len(problems) > 6 else ''))
            return redirect(back)
        saved = 0
        for tr in pending:
            tr.save()  # model zeroes not-offering rows and recalcs total, grade, remark
            saved += 1

        messages.success(request, f'Scores saved for {saved} student(s).')
        return redirect(back)

    # ── Compute stats — offering students only ────────────────────────
    offering = [r for r in rows if not r['tr'].is_not_offering]
    not_off  = [r for r in rows if r['tr'].is_not_offering]

    stats = {
        'total':    len(rows),
        'offering': len(offering),
        'not_offering': len(not_off),
        'highest':  max((r['tr'].total_score for r in offering), default=None),
        'lowest':   min((r['tr'].total_score for r in offering), default=None),
    }

    # Class averages — only offering students
    n = len(offering)
    if n:
        class_avg = {
            'ca1':   round(sum(r['tr'].ca1_score       or 0 for r in offering) / n, 1),
            'ca2':   round(sum(r['tr'].ca2_score       or 0 for r in offering) / n, 1),
            'ca3':   round(sum(r['tr'].ca3_score       or 0 for r in offering) / n, 1),
            'essay': round(sum(r['tr'].essay_score     or 0 for r in offering) / n, 1),
            'exam':  round(sum(r['tr'].exam_score      or 0 for r in offering) / n, 1),
            'cbt':   round(sum(r['cbt']                or 0 for r in offering) / n, 1),
            'total': round(sum(r['tr'].total_score     or 0 for r in offering) / n, 1),
        }
    else:
        class_avg = {}

    # Position ranking — offering students sorted by total_score desc
    sorted_offering = sorted(offering, key=lambda r: r['tr'].total_score or 0, reverse=True)
    positions = {}
    pos = 1
    for i, r in enumerate(sorted_offering):
        if i > 0 and r['tr'].total_score == sorted_offering[i-1]['tr'].total_score:
            positions[r['tr'].id] = positions[sorted_offering[i-1]['tr'].id]
        else:
            positions[r['tr'].id] = pos
        pos += 1

    for r in rows:
        r['position'] = positions.get(r['tr'].id, '—')

    return render(request, 'results/manual_score_entry.html', {
        'classes':          classes,
        'subjects':         subjects,
        'terms':            terms,
        'rows':             rows,
        'selected_class':   selected_class,
        'selected_subject': selected_subject,
        'selected_term':    selected_term,
        'sheet_class':      next((c for c in classes if str(c.pk) == str(selected_class)), None),
        'sheet_subject':    next((x for x in subjects if str(x.pk) == str(selected_subject)), None),
        'sheet_term':       term_obj,
        'scheme':           scheme,
        'sheet_parts':      score_parts.of(scheme),
        'parts_span':       len(score_parts.of(scheme)) + len(scheme.columns) + 1,
        'parts_def':        ({col: {'keys': [p['key'] for p in ps], 'out_of': sum(p['max'] for p in ps),
                                    'top': getattr(scheme, f'{col}_max')}
                              for col, ps in score_parts.groups(scheme).items()} if score_parts.of(scheme) else None),
        'lock':             lock_for(Term.objects.filter(pk=selected_term).first()) if selected_term else None,
        'now':              timezone.now(),
        'sheet':            _sheet_context(request, selected_class, selected_subject, selected_term),
        'class_avg':        class_avg,
        'active_session':   active_session,
        'stats':            stats,
    })



# ---------------------------------------------------------------------------
# CBT Scores Reference page
# ---------------------------------------------------------------------------

@login_required
def cbt_scores_reference(request):
    """
    Read-only view of locked CBT (raw_exam_score) results per class/subject/term.
    Teachers use this to copy scores into manual_score_entry.
    Also provides a one-click "Import CBT → exam_score" action.
    """
    # 🔐 PERMISSION CHECK: the score permission, or a teacher for their own classes and subjects
    full_access = _every_score_sheet(request.user)
    own_pairs = set() if full_access else _own_teaching_pairs(request)
    if not full_access and not own_pairs:
        messages.error(request, "No class and subject is assigned to you yet. Ask the administrator to assign "
                                "your subjects and classes in Subject Assignment.")
        return redirect('dashboard:router')

    active_session = get_active_session()

    classes  = Class.objects.all()
    terms    = Term.objects.all()
    subjects = Subject.objects.all()

    selected_class   = request.GET.get('class')
    selected_subject = request.GET.get('subject')
    selected_term    = request.GET.get('term')

    if selected_class:
        subjects = Subject.objects.filter(
            classsubject__school_class_id=selected_class
        ).distinct()

    if not full_access:
        classes = classes.filter(pk__in={c for c, _ in own_pairs})
        subjects = (Subject.objects.filter(pk__in={s for c, s in own_pairs if str(c) == str(selected_class)})
                    if selected_class else Subject.objects.none())
        if selected_class and selected_subject and not can_enter_for(request.user, selected_class, selected_subject):
            messages.error(request, 'You can see CBT scores only for the subjects you teach in your own classes.')
            return redirect('teaching:my_classes')

    rows = []
    session = active_session

    if selected_term:
        try:
            from academics.models import Term as TermModel
            t = TermModel.objects.get(id=selected_term)
            session = t.session
        except Exception:
            pass

    if selected_class and selected_subject and selected_term:
        students = Student.objects.filter(
            class_assigned_id=selected_class
        ).order_by('full_name')

        exams = Exam.objects.filter(
            classes__id=selected_class,
            subject_id=selected_subject,
            session=session,
            term_id=selected_term,
            published=True,
        ).prefetch_related('parts')

        for student in students:
            # Pull CBT score fresh from ExamAttempt
            cbt_score = 0
            for exam in exams:
                for part in exam.parts.all():
                    attempt = ExamAttempt.objects.filter(
                        student=student, exam_part=part, completed=True
                    ).first()
                    if attempt:
                        cbt_score += attempt.score

            tr = TermResult.objects.filter(
                student=student,
                class_assigned_id=selected_class,
                subject_id=selected_subject,
                session=session,
                term_id=selected_term,
            ).first()

            rows.append({
                'student':          student,
                'cbt_score':        round(cbt_score, 1),
                'current_exam':     round(tr.exam_score, 1) if tr else 0,
                'raw_exam_score':   round(tr.raw_exam_score or 0, 1) if tr else 0,
                'tr_id':            tr.id if tr else None,
                'synced':           tr and round(tr.exam_score, 1) == round(cbt_score, 1),
            })

    # One-click import: copy CBT score → exam_score for all rows
    if request.method == 'POST' and request.POST.get('action') == 'import_cbt':
        from .locks import ScoresLocked, check_open
        back = (f"{request.path}?class={selected_class}"
                f"&subject={selected_subject}&term={selected_term}")
        try:
            check_open(Term.objects.filter(pk=selected_term).first())
        except ScoresLocked as problem:
            messages.error(request, str(problem))
            return redirect(back)
        from .release import may_edit_scores
        allowed, why = may_edit_scores(request.user, Class.objects.get(pk=selected_class),
                                       Subject.objects.get(pk=selected_subject), Term.objects.get(pk=selected_term))
        if not allowed:
            messages.error(request, why)
            return redirect(back)
        exam_max = AssessmentScheme.for_class(Class.objects.filter(pk=selected_class).first(),
                                              getattr(request, 'tenant', None)).exam_max
        too_high = [r['student'].full_name for r in rows if r['cbt_score'] > exam_max]
        if too_high:
            messages.error(request, f"Nothing imported: {', '.join(too_high[:5])} scored above the exam column's "
                                    f"maximum of {exam_max}. Check the CBT exam's total marks or the assessment structure.")
            return redirect(back)
        imported = 0
        new_scores = {r['tr_id']: r['cbt_score'] for r in rows if r['tr_id'] and r['cbt_score'] > 0}
        # Save each row normally, so totals are recalculated and the change is in the audit trail
        for tr in TermResult.objects.filter(id__in=list(new_scores)):
            tr.exam_score = tr.raw_exam_score = new_scores[tr.id]
            tr.save()
            imported += 1
        messages.success(request, f'Imported CBT scores for {imported} student(s). Totals recalculated.')
        return redirect(
            f"{request.path}?class={selected_class}"
            f"&subject={selected_subject}&term={selected_term}"
        )

    return render(request, 'results/cbt_scores_reference.html', {
        'classes':          classes,
        'subjects':         subjects,
        'terms':            terms,
        'rows':             rows,
        'selected_class':   selected_class,
        'selected_subject': selected_subject,
        'selected_term':    selected_term,
        'session':          session,
    })


# ---------------------------------------------------------------------------
# Admin / Staff: Generate session results
# ---------------------------------------------------------------------------

@login_required
def generate_session_results_view(request):
    if not _can_publish_results(request.user):
        messages.error(request, 'You do not have permission to generate session results.')
        return redirect('dashboard:router')
    session = get_active_session()
    if not session:
        messages.error(request, 'No active session found.')
        return redirect('results:cumulative_results')
    generate_session_results(session)
    messages.success(request, f'Session results for {session.name} generated successfully!')
    return redirect('results:cumulative_results')


# ---------------------------------------------------------------------------
# Admin / Staff: Cumulative (session) results
# ---------------------------------------------------------------------------

@login_required
def cumulative_results(request):
    if not _is_staff_member(request.user):
        return my_results(request)
    selected_class   = request.GET.get('class')
    selected_student = request.GET.get('student')
    selected_session = request.GET.get('session')

    classes  = Class.objects.all()
    sessions = AcademicSession.objects.all().order_by('-name')
    students = Student.objects.all()

    if selected_class:
        students = students.filter(class_assigned_id=selected_class)

    # Resolve session object (default to active session)
    session_obj = None
    if selected_session:
        session_obj = AcademicSession.objects.filter(id=selected_session).first()
    if not session_obj:
        session_obj = get_active_session()

    # ── Bring the chosen class's (or student's) session results up to date from their term results ──
    if session_obj and (selected_class or selected_student):
        generate_session_results(session_obj,
                                 school_class=Class.objects.filter(pk=selected_class).first()
                                 if str(selected_class).isdigit() else None,
                                 student=Student.objects.filter(pk=selected_student).first()
                                 if str(selected_student).isdigit() else None)

    qs = SessionResult.objects.select_related('student', 'class_assigned', 'session', 'subject')
    if selected_class:
        qs = qs.filter(class_assigned_id=selected_class)
    if selected_student:
        qs = qs.filter(student_id=selected_student)
    if session_obj:
        qs = qs.filter(session=session_obj)

    student_obj  = get_object_or_404(Student, id=selected_student) if selected_student else None
    grading_list = _get_grading_list(student_obj.class_assigned if student_obj else None)
    results      = []
    total_obtained = 0

    if student_obj:
        for r in qs.filter(student=student_obj).order_by('subject__name'):
            avg     = r.average_score or 0
            grading = _resolve_grade(avg, grading_list)
            results.append({
                'subject':       r.subject,
                'first_term':    r.first_term  if r.first_term  else '-',
                'second_term':   r.second_term if r.second_term else '-',
                'third_term':    r.third_term  if r.third_term  else '-',
                'total_score':   r.total_score,
                'average_score': round(avg, 2),
                'grade':         grading.grade       if grading else '-',
                'remark':        grading.description if grading else '-',
            })
            total_obtained += avg

    total_obtainable = len(results) * 100

    # ── Class position (cumulative) ───────────────────────────────────────
    cumulative_position = None
    class_size = None
    if student_obj and session_obj:
        class_obj = student_obj.class_assigned
        # Get every student in the class and sum their average_score across subjects
        class_students = Student.objects.filter(status__in=ENROLLED_STATUSES, class_assigned=class_obj)
        student_totals = {}
        for sr in SessionResult.objects.filter(session=session_obj, class_assigned=class_obj):
            student_totals.setdefault(sr.student_id, 0)
            student_totals[sr.student_id] += sr.average_score or 0

        class_size = len(student_totals)
        student_grand_total = student_totals.get(student_obj.id, 0)
        better_than = sum(1 for v in student_totals.values() if v > student_grand_total)
        cumulative_position = better_than + 1

    # ── Teacher remark (session-wide, no term) ────────────────────────────
    teacher_remark_obj = None
    if student_obj and session_obj:
        teacher_remark_obj = TeacherRemark.objects.filter(
            student=student_obj, session=session_obj, term__isnull=True
        ).first()
        if not teacher_remark_obj:
            # Fall back to any remark in this session
            teacher_remark_obj = TeacherRemark.objects.filter(
                student=student_obj, session=session_obj
            ).last()

    return render(request, 'results/cumulative_results.html', {
        'classes':              classes,
        'students':             students,
        'sessions':             sessions,
        'results':              results,
        'selected_class':       selected_class,
        'selected_student':     selected_student,
        'selected_session':     selected_session or (str(session_obj.id) if session_obj else ''),
        'student':              student_obj,
        'session':              session_obj,
        'total_obtained':       round(total_obtained, 2),
        'total_obtainable':     total_obtainable,
        'overall_percentage':   round((total_obtained / total_obtainable) * 100, 2) if total_obtainable else 0,
        'head_teacher_signature': _head_teacher_signature(),
        # Extra student info
        'gender':               getattr(student_obj, 'gender', '-') if student_obj else '-',
        'age':                  getattr(student_obj, 'age', '-')    if student_obj else '-',
        'class_age_avg':        _class_age_avg(student_obj.class_assigned) if student_obj else '-',
        'no_in_class':          class_size or (
                                    Student.objects.filter(status__in=ENROLLED_STATUSES, class_assigned=student_obj.class_assigned).count()
                                    if student_obj else '-'),
        'cumulative_position':  cumulative_position,
        'class_teacher_remark': teacher_remark_obj.remark if teacher_remark_obj else '',
    })


# ---------------------------------------------------------------------------
# Admin / Staff: Publish results
# ---------------------------------------------------------------------------

@login_required
def publish_results_page(request):
    # 🔐 PERMISSION CHECK
    if not _can_publish_results(request.user):
        messages.error(request, "You do not have permission to publish results.")
        return redirect('dashboard:router')

    # ── All sessions and terms for the filter dropdowns ──────────────────
    all_sessions = AcademicSession.objects.all().order_by('-name')
    all_terms    = Term.objects.all().order_by('session__name', 'name')
 
    # ── GET filters ───────────────────────────────────────────────────────
    selected_session_id = request.GET.get('session', '').strip()
    selected_term_id    = request.GET.get('term', '').strip()
    selected_class      = request.GET.get('class', '').strip()
    selected_status     = request.GET.get('status', '').strip()
 
    # Resolve session & term — fall back to active if not selected
    active_session = get_active_session()
    active_term    = get_active_term()
 
    if selected_session_id:
        session = get_object_or_404(AcademicSession, id=selected_session_id)
    else:
        session = active_session
 
    if selected_term_id:
        term = get_object_or_404(Term, id=selected_term_id)
    else:
        term = active_term
 
    # Terms belonging to the selected session (for cascading dropdown)
    session_terms = Term.objects.filter(session=session).order_by('name') if session else Term.objects.none()
 
    # ── Base queryset ─────────────────────────────────────────────────────
    results_qs = TermResult.objects.filter(
        session=session, term=term
    ).select_related('student', 'class_assigned', 'subject') if (session and term) else TermResult.objects.none()
 
    if selected_class:
        results_qs = results_qs.filter(class_assigned_id=selected_class)
 
    # ── POST: publish / unpublish ─────────────────────────────────────────
    if request.method == 'POST':
        action        = request.POST.get('action', '')   # 'publish' or 'unpublish'
        student_ids   = request.POST.getlist('student_ids')
        post_session  = request.POST.get('post_session', '')
        post_term     = request.POST.get('post_term', '')
 
        # Re-build queryset from posted session/term (not GET params)
        post_qs = TermResult.objects.filter(
            session_id=post_session, term_id=post_term
        ) if (post_session and post_term) else TermResult.objects.none()
 
        if not student_ids:
            messages.warning(request, 'No students selected.')
        elif action == 'publish':
            from .release import notify_published, publishable_class_ids
            allowed_classes = publishable_class_ids(request.tenant, Term.objects.filter(pk=post_term).first())
            if allowed_classes is not None:
                held = post_qs.filter(student_id__in=student_ids).exclude(class_assigned_id__in=allowed_classes)
                held_classes = sorted(set(held.values_list('class_assigned__name', flat=True)))
                if held_classes:
                    messages.warning(request, f"Not published — waiting for the principal's approval: "
                                              f"{', '.join(held_classes)}.")
                post_qs = post_qs.filter(class_assigned_id__in=allowed_classes)
            newly = set(post_qs.filter(student_id__in=student_ids, published=False, is_not_offering=False)
                        .values_list('student_id', flat=True))
            updated = post_qs.filter(student_id__in=student_ids).update(published=True)
            done = set(post_qs.filter(student_id__in=student_ids).values_list('student_id', flat=True))
            if done:
                names = ', '.join(Student.objects.filter(id__in=done).values_list('full_name', flat=True))
                messages.success(request, f'Published results for {len(done)} student(s): {names}')
                notify_published(request.tenant, newly, post_term,
                                 request.build_absolute_uri(reverse('users:parent_dashboard')), actor=request.user)
        elif action == 'unpublish':
            updated = post_qs.filter(student_id__in=student_ids).update(published=False)
            names   = ', '.join(
                Student.objects.filter(id__in=student_ids).values_list('full_name', flat=True)
            )
            messages.warning(request, f'Unpublished results for {len(student_ids)} student(s): {names}')
 
        # Preserve filters on redirect
        params = f'?session={post_session}&term={post_term}'
        if selected_class:
            params += f'&class={selected_class}'
        return redirect(f"{request.path}{params}")
 
    # ── Build student list ────────────────────────────────────────────────
    STATUS_MAP = {
        'published':     'Published',
        'not_published': 'Not Published',
        'partial':       'Partially Published',
    }
 
    students = []
    from django.db.models import Count as _Count, Q as _Q
    tally = {row['student_id']: row for row in results_qs.filter(is_not_offering=False).order_by()
             .values('student_id').annotate(total=_Count('id'), pub=_Count('id', filter=_Q(published=True)),
                                            empty=_Count('id', filter=_Q(total_score__lte=0)))}
    for data in results_qs.values(
        'student_id', 'student__full_name', 'class_assigned__name'
    ).distinct().order_by('class_assigned__name', 'student__full_name'):
        sid        = data['student_id']
        t          = tally.get(sid, {})
        total      = t.get('total', 0)
        pub_count  = t.get('pub', 0)
        incomplete = bool(t.get('empty'))
 
        if pub_count == 0:
            status = 'Not Published'
        elif pub_count == total:
            status = 'Published'
        else:
            status = 'Partially Published'
 
        # Status filter
        if selected_status and status != STATUS_MAP.get(selected_status, ''):
            continue
 
        students.append({
            'id':                    sid,
            'name':                  data['student__full_name'],
            'class':                 data['class_assigned__name'],
            'status':                status,
            'published_count':       pub_count,
            'total_subjects':        total,
            'has_incomplete_scores': incomplete,
        })
 
    # Class dropdown (from current results only)
    classes = results_qs.values_list(
        'class_assigned__id', 'class_assigned__name'
    ).distinct().order_by('class_assigned__name')
 
    # Stats for the info bar
    total_students    = len(students)
    published_count   = sum(1 for s in students if s['status'] == 'Published')
    unpublished_count = sum(1 for s in students if s['status'] == 'Not Published')
    partial_count     = sum(1 for s in students if s['status'] == 'Partially Published')
 
    return render(request, 'results/publish_results.html', {
        'students':            students,
        'classes':             classes,
        'all_sessions':        all_sessions,
        'all_terms':           all_terms,
        'session_terms':       session_terms,
        'selected_session_id': selected_session_id or (str(session.id) if session else ''),
        'selected_term_id':    selected_term_id    or (str(term.id)    if term    else ''),
        'selected_class':      selected_class,
        'selected_status':     selected_status,
        'session':             session,
        'term':                term,
        'total_students':      total_students,
        'published_count':     published_count,
        'unpublished_count':   unpublished_count,
        'partial_count':       partial_count,
    })
 

# ---------------------------------------------------------------------------
# Parent: result list dashboard
# ---------------------------------------------------------------------------

@login_required
def parent_view_results(request):
    """
    A parent's results: their dashboard lists each child's published report cards, so send them there
    (for the child they chose). It finds the children the same way as the rest of the parent pages.
    """
    if not getattr(request.user, 'is_parent', False):
        return redirect('results:my_results' if getattr(request.user, 'student', None) else 'dashboard:router')
    from users.views_achievements import _parent_children
    children = list(_parent_children(request))
    chosen = request.GET.get('student', '')
    if chosen.isdigit() and any(c.pk == int(chosen) for c in children):
        children = [c for c in children if c.pk == int(chosen)] + [c for c in children if c.pk != int(chosen)]
    from .report_pdfs import for_family
    pdfs = for_family(children)
    # A child in two sections: both sections' report cards, side by side and labelled by section
    from users import enrolments
    first = children[0].pk if children else None
    linked = {c.pk for c in children if c.main_record_id} | {c.main_record_id for c in children if c.main_record_id}
    children.sort(key=lambda c: (0 if first in (c.pk, c.main_record_id) else 1, c.main_record_id or c.pk, c.pk))
    rows = [{'student': c, 'periods': _published_periods(c), 'pdfs': pdfs.get(c.pk, []),
             'section': enrolments.label(c) if c.pk in linked else ''} for c in children]
    return render(request, 'parents/results.html', {'rows': rows})


def _published_periods(student):
    """The terms with a published report card for this learner, newest first."""
    subjects = ClassSubject.objects.filter(school_class=student.class_assigned).values_list('subject_id', flat=True)
    rows = (TermResult.objects.filter(student=student, published=True, subject_id__in=subjects)
            .values('session_id', 'session__name', 'term_id', 'term__name', 'term__start_date')
            .distinct().order_by('-session__name', '-term__start_date'))
    out, seen = [], set()
    for r in rows:
        if (r['session_id'], r['term_id']) not in seen:
            seen.add((r['session_id'], r['term_id']))
            out.append({'session_id': r['session_id'], 'session_name': r['session__name'],
                        'term_id': r['term_id'], 'term_name': r['term__name']})
    return out


# ---------------------------------------------------------------------------
# Parent: result detail  (read-only, published only)
# ---------------------------------------------------------------------------

@login_required
def parent_result_detail(request, student_id, session_id, term_id):
    """A parent's view of one child's published report card."""
    student = get_object_or_404(Student, id=student_id)
    if not (_is_admin_or_super(request.user) or getattr(request.user, 'is_staff_user', False)):
        from users.views_achievements import _parent_children
        if not _parent_children(request).filter(pk=student.pk).exists():
            return HttpResponse('Unauthorized', status=403)
    term    = get_object_or_404(Term,            id=term_id)
    session = get_object_or_404(AcademicSession, id=session_id)
    from .release import ReleaseError, access, redeem
    if request.method == 'POST' and request.POST.get('pin') is not None:
        try:
            redeem(request, request.POST.get('pin'), student, term)
        except ReleaseError as problem:
            messages.error(request, str(problem))
        return redirect(request.path)
    blocked = access(request, student, term)
    if blocked:
        return render(request, 'results/access_gate.html', {'student': student, 'term': term, 'session': session,
                                                             'blocked': blocked, 'school': request.tenant})
    if views_sheets.is_cumulative(request.tenant, student.class_assigned):
        page = views_sheets.one_card(request, student, term, session, reverse('results:dashboard'))
        if page is not None:
            return page
    context = _result_context_for_student(student, term, session, published_only=True)
    context.update({'readonly': True, 'result_settings': _get_result_settings(request.tenant, student.class_assigned)})
    if not context['results']:
        context.update({'results': None, 'message': 'Results have not been published yet.'})
        return render(request, 'parents/result_detail.html', context)
    if request.GET.get('download') == 'pdf':
        return _build_pdf_response(request, 'parents/result_detail.html', context, f'{student.full_name}_result.pdf')
    return render(request, 'parents/result_detail.html', context)


# ---------------------------------------------------------------------------
# Student: result detail  (read-only, published only)
# ---------------------------------------------------------------------------

@login_required
def student_result_detail(request, session_id, term_id):
    """A student's view of their own published report card."""
    student = getattr(request.user, 'student', None)
    if student is None:
        return HttpResponse('Unauthorized', status=403)
    term    = get_object_or_404(Term,            id=term_id)
    session = get_object_or_404(AcademicSession, id=session_id)
    from .release import ReleaseError, access, redeem
    if request.method == 'POST' and request.POST.get('pin') is not None:
        try:
            redeem(request, request.POST.get('pin'), student, term)
        except ReleaseError as problem:
            messages.error(request, str(problem))
        return redirect(request.path)
    blocked = access(request, student, term)
    if blocked:
        return render(request, 'results/access_gate.html', {'student': student, 'term': term, 'session': session,
                                                             'blocked': blocked, 'school': request.tenant})
    if views_sheets.is_cumulative(request.tenant, student.class_assigned):
        page = views_sheets.one_card(request, student, term, session, reverse('results:dashboard'))
        if page is not None:
            return page
    context = _result_context_for_student(student, term, session, published_only=True)
    context.update({'readonly': True, 'result_settings': _get_result_settings(request.tenant, student.class_assigned)})
    if not context['results']:
        context.update({'results': None, 'message': 'Results have not been published yet.'})
        return render(request, 'students/result_detail.html', context)
    if request.GET.get('download') == 'pdf':
        return _build_pdf_response(request, 'students/result_detail.html', context, f'{student.full_name}_result.pdf')
    return render(request, 'students/result_detail.html', context)


# ---------------------------------------------------------------------------
# Skills & Behaviour (standalone view)
# ---------------------------------------------------------------------------

@login_required
def skills_behaviour_view(request, student_id, term_id, session_id):
    student = get_object_or_404(Student,         id=student_id)
    term    = get_object_or_404(Term,            id=term_id)
    session = get_object_or_404(AcademicSession, id=session_id)

    assessment_map = {
        a.skill_id: a.score
        for a in SkillAssessment.objects.filter(student=student, term=term, session=session)
    }

    return render(request, 'results/skills_behaviour.html', {
        'student':        student,
        'term':           term,
        'session':        session,
        'skills':         section_skills(request.tenant, student.class_assigned).filter(category='skill'),
        'behaviours':     section_skills(request.tenant, student.class_assigned).filter(category='behaviour'),
        'assessment_map': assessment_map,
        'ratings':        [5, 4, 3, 2, 1],
    })


# ---------------------------------------------------------------------------
# Teacher: score view (class scoreboard)
# ---------------------------------------------------------------------------

@login_required
def teacher_score_view(request):
    # 🔐 PERMISSION CHECK
    if not _can_enter_scores(request.user):
        messages.error(request, "You do not have permission to view or enter scores.")
        return redirect('dashboard:router')

    active_session = get_active_session()

    selected_class   = request.GET.get('class')
    selected_subject = request.GET.get('subject')
    selected_term    = request.GET.get('term')
    selected_student = request.GET.get('student')
    sort_by          = request.GET.get('sort', 'name')

    classes  = Class.objects.all().order_by('name')
    terms    = Term.objects.all().order_by('-id')
    subjects = Subject.objects.all().order_by('name')
    students = Student.objects.all().order_by('full_name')

    if selected_class:
        subjects = Subject.objects.filter(
            classsubject__school_class_id=selected_class
        ).distinct().order_by('name')
        students = students.filter(class_assigned_id=selected_class)

    term    = get_active_term()
    session = active_session

    if selected_term:
        term    = get_object_or_404(Term, id=selected_term)
        session = term.session

    rows        = []
    class_stats = {}
    grading_list = _get_grading_list(selected_class if str(selected_class or "").isdigit() else None)
    subject_obj  = None
    class_obj    = None

    if selected_class and selected_subject and selected_term:
        subject_obj = get_object_or_404(Subject, id=selected_subject)
        class_obj   = get_object_or_404(Class,   id=selected_class)

        qs = TermResult.objects.filter(
            class_assigned_id=selected_class,
            subject_id=selected_subject,
            term=term,
            session=session,
        ).select_related('student', 'subject')

        if selected_student:
            qs = qs.filter(student_id=selected_student)

        order_map = {'score_desc': '-total_score', 'score_asc': 'total_score'}
        qs = qs.order_by(order_map.get(sort_by, 'student__full_name'))

        for r in qs:
            score   = r.total_score or 0
            grading = _resolve_grade(score, grading_list)
            display_exam = (
                r.raw_exam_score
                if (r.raw_exam_score is not None and r.raw_exam_score > 0)
                else r.exam_score or 0
            )
            rows.append({
                'student':   r.student,
                'exam':      display_exam,
                'total':     int(round(score)),
                'grade':     grading.grade       if grading else '-',
                'remark':    grading.description if grading else '-',
                'published': r.published,
            })

        if rows:
            totals = [r['total'] for r in rows]
            passed = [t for t in totals if t >= 40]
            class_stats = {
                'count':     len(rows),
                'highest':   max(totals),
                'lowest':    min(totals),
                'average':   round(sum(totals) / len(totals), 1),
                'pass_rate': round(len(passed) / len(totals) * 100, 1),
            }

    return render(request, 'results/teacher_score_view.html', {
        'classes':          classes,
        'subjects':         subjects,
        'terms':            terms,
        'students':         students,
        'rows':             rows,
        'class_stats':      class_stats,
        'selected_class':   selected_class,
        'selected_subject': selected_subject,
        'selected_term':    selected_term,
        'selected_student': selected_student,
        'sort_by':          sort_by,
        'term':             term,
        'session':          session,
        'subject_obj':      subject_obj,
        'class_obj':        class_obj,
    })


# ---------------------------------------------------------------------------
# AJAX: Save remarks and skills
# ---------------------------------------------------------------------------

def _report_keys(student_id, term_id, session_id):
    """(student id, term id, session id) for a report-card save, checked: the learner and the term exist in this
    school, and the session is always the term's own (a term belongs to one session). None when they don't."""
    try:
        student_id, term_id = int(student_id), int(term_id)
    except (TypeError, ValueError):
        return None
    term = Term.objects.filter(pk=term_id).only('id', 'session_id').first()
    if term is None or not Student.objects.filter(pk=student_id).exists():
        return None
    if term.session_id:
        return student_id, term_id, term.session_id
    try:
        session_id = int(session_id)
    except (TypeError, ValueError):
        return None
    return (student_id, term_id, session_id) if AcademicSession.objects.filter(pk=session_id).exists() else None


@login_required
def save_teacher_remark(request):
    """Auto-save class teacher remark. Uses csrf_exempt so the JS
    X-CSRFToken header approach works regardless of middleware quirks."""
    if request.method != 'POST':
        return JsonResponse({'status': 'method_not_allowed'}, status=405)

    # 🔐 PERMISSION CHECK
    student_id  = request.POST.get('student_id', '').strip()
    if not student_id.isdigit() or not _may_write_report(request.user, student_id):
        return JsonResponse({'status': 'unauthorized', 'detail': 'No permission to enter scores.'}, status=403)
    term_id     = request.POST.get('term_id', '').strip()
    session_id  = request.POST.get('session_id', '').strip()
    remark_text = request.POST.get('remark', '').strip()

    if not all([student_id, term_id, session_id]):
        return JsonResponse(
            {'status': 'invalid', 'detail': 'Missing student_id, term_id or session_id'},
            status=400,
        )

    keys = _report_keys(student_id, term_id, session_id)
    if keys is None:
        return JsonResponse({'status': 'invalid', 'detail': 'Unknown learner or term.'}, status=400)
    student_id, term_id, session_id = keys
    try:
        obj, _ = TeacherRemark.objects.get_or_create(
            student_id=student_id,
            term_id=term_id,
            session_id=session_id,
            defaults={'remark': remark_text},
        )
        if obj.remark != remark_text:
            obj.remark = remark_text
            obj.save(update_fields=['remark'])
        return JsonResponse({'status': 'success'})
    except Exception as e:
        return JsonResponse({'status': 'error', 'detail': str(e)}, status=500)


@require_POST
@login_required
def save_hos_remark(request):
    """Auto-save Head of School remark (staff / superuser only)."""
    if not (getattr(request.user, 'is_staff_user', False) or request.user.is_superuser):
        return JsonResponse({'status': 'unauthorized'}, status=403)

    student_id  = request.POST.get('student_id')
    term_id     = request.POST.get('term_id')
    session_id  = request.POST.get('session_id')
    remark_text = request.POST.get('remark', '').strip()

    keys = _report_keys(student_id, term_id, session_id)
    if keys is None:
        return JsonResponse({'status': 'invalid'}, status=400)
    student_id, term_id, session_id = keys

    with transaction.atomic():
        obj, created = HosRemark.objects.get_or_create(
            student_id=student_id,
            term_id=term_id,
            session_id=session_id,
            defaults={'remark': remark_text},
        )
        if not created and obj.remark != remark_text:
            obj.remark = remark_text
            obj.save(update_fields=['remark'])

    return JsonResponse({'status': 'success', 'created': created})


@require_POST
@login_required
def save_subject_remark(request):
    """Auto-save subject teacher remark."""
    # 🔐 PERMISSION CHECK
    student_id  = request.POST.get('student_id')
    if not str(student_id or '').isdigit() or not _may_write_report(request.user, student_id):
        return JsonResponse({'status': 'unauthorized', 'detail': 'No permission to enter scores.'}, status=403)
    subject_id  = request.POST.get('subject_id')
    term_id     = request.POST.get('term_id')
    session_id  = request.POST.get('session_id')
    remark_text = request.POST.get('remark', '').strip()

    keys = _report_keys(student_id, term_id, session_id)
    if keys is None or not str(subject_id or '').isdigit() or not Subject.objects.filter(pk=subject_id).exists():
        return JsonResponse({'status': 'invalid'}, status=400)
    student_id, term_id, session_id = keys

    obj, _ = SubjectTeacherRemark.objects.get_or_create(
        student_id=student_id,
        subject_id=subject_id,
        term_id=term_id,
        session_id=session_id,
        defaults={'remark': ''},
    )
    obj.remark = remark_text
    obj.save(update_fields=['remark', 'updated_at'])
    return JsonResponse({'status': 'saved'})


@require_POST
@login_required
def save_skill_assessment(request):
    """Auto-save a skill/behaviour rating."""
    # 🔐 PERMISSION CHECK
    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, ValueError):
        return JsonResponse({'status': 'invalid'}, status=400)

    if not isinstance(data, dict):
        return JsonResponse({'status': 'invalid'}, status=400)
    if not str(data.get('student') or '').isdigit() or not _may_write_report(request.user, data['student']):
        return JsonResponse({'status': 'unauthorized', 'detail': 'No permission to enter scores.'}, status=403)
    keys = _report_keys(data.get('student'), data.get('term'), data.get('session'))
    skill_id = str(data.get('skill') or '')
    if keys is None or not skill_id.isdigit() or not Skill.objects.filter(pk=skill_id).exists():
        return JsonResponse({'status': 'invalid', 'detail': 'Unknown learner, term or skill.'}, status=400)
    student_id, term_id, session_id = keys
    where = dict(student_id=student_id, skill_id=int(skill_id), term_id=term_id, session_id=session_id)

    score = str(data.get('score') if data.get('score') is not None else '').strip()
    if score in ('', '0'):                          # the tick was taken off: no rating for this skill
        SkillAssessment.objects.filter(**where).delete()
        return JsonResponse({'status': 'saved', 'score': None})
    if score not in ('1', '2', '3', '4', '5'):
        return JsonResponse({'status': 'invalid', 'detail': 'A rating is 1 to 5.'}, status=400)
    SkillAssessment.objects.update_or_create(**where, defaults={'score': int(score)})
    return JsonResponse({'status': 'saved', 'score': int(score)})


# ---------------------------------------------------------------------------
# Manual Term Attendance Entry
# ---------------------------------------------------------------------------

@login_required
def manual_term_attendance(request):
    """
    Page to manually enter days-present for every student in a class for a term.
    Supports both GET (display) and POST (save).
    Auto-detects active term/session; also allows manual filter.
    """
    # 🔐 PERMISSION CHECK: every class with the "Mark attendance" switch (and for the school's leaders);
    # every other teacher for the classes they teach or are form teacher of
    if _can_mark_attendance(request.user):
        from results.sections import section_class_ids
        own = section_class_ids(request.user)            # every class, or the person's sections' classes
    else:
        own = _report_classes(request.user)
    if own is not None and not own:
        messages.error(request, "No class is assigned to you yet. Ask the administrator to assign your classes "
                                "in Subject Assignment or make you a form teacher.")
        return redirect('dashboard:router')

    from django.contrib import messages as django_messages

    terms    = Term.objects.all().order_by('-start_date')
    sessions = AcademicSession.objects.all().order_by('-start_date')
    classes  = Class.objects.all().order_by('name')
    if own is not None:
        classes = classes.filter(pk__in=own)

    active_term    = get_active_term()
    active_session = get_active_session()

    selected_term_id    = request.GET.get('term')    or request.POST.get('term')    or (str(active_term.id)    if active_term    else '')
    selected_session_id = request.GET.get('session') or request.POST.get('session') or (str(active_session.id) if active_session else '')
    selected_class_id   = request.GET.get('class')   or request.POST.get('class')   or ''

    selected_term    = Term.objects.filter(id=selected_term_id).first()    if selected_term_id    else None
    selected_session = AcademicSession.objects.filter(id=selected_session_id).first() if selected_session_id else None
    selected_class   = classes.filter(id=selected_class_id).first() if str(selected_class_id).isdigit() else None

    students = []
    attendance_map = {}

    if selected_term and selected_session and selected_class:
        students = Student.objects.filter(
            class_assigned=selected_class
        ).select_related('user').order_by('user__last_name', 'user__first_name')

        # Build a dict: student_id -> days_present
        attendance_map = {
            a.student_id: a.days_present
            for a in StudentTermAttendance.objects.filter(
                term=selected_term,
                session=selected_session,
                student__in=students,
            )
        }

    if request.method == 'POST' and selected_term and selected_session and selected_class:
        saved = 0
        for student in students:
            key = f'days_{student.id}'
            raw = request.POST.get(key, '').strip()
            if raw == '':
                continue
            try:
                days = int(raw)
                if days < 0:
                    days = 0
            except ValueError:
                continue
            StudentTermAttendance.objects.update_or_create(
                student=student,
                term=selected_term,
                session=selected_session,
                defaults={'days_present': days},
            )
            saved += 1
        django_messages.success(request, f'Attendance saved for {saved} student(s).')
        # Redirect to same filter so user sees updated data
        base = request.path
        return redirect(
            f"{base}?term={selected_term_id}&session={selected_session_id}&class={selected_class_id}"
        )

    # Attach days_present to each student for easy template use
    for student in students:
        student.days_present = attendance_map.get(student.id, '')

    return render(request, 'results/manual_term_attendance.html', {
        'terms':              terms,
        'sessions':           sessions,
        'classes':            classes,
        'selected_term':      selected_term,
        'selected_session':   selected_session,
        'selected_class':     selected_class,
        'selected_term_id':   selected_term_id,
        'selected_session_id': selected_session_id,
        'selected_class_id':  selected_class_id,
        'students':           students,
        'school_days_open':   selected_term.number_of_school_days if selected_term else 0,
    })


# ---------------------------------------------------------------------------
# Batch Results — all students in a class, one result card per student
# ---------------------------------------------------------------------------

@login_required
def batch_results(request):
    """
    Filter by class + term + session and display every student's full
    result card (identical layout to result_detail.html) on one page.
    Teachers can scroll through or print all at once.
    """
    if not _is_staff_member(request.user):
        return my_results(request)
    classes  = Class.objects.all().order_by('name')
    own = _report_classes(request.user)                  # a teacher's or a section's classes only
    if own is not None:
        classes = classes.filter(pk__in=own)
    terms    = Term.objects.all()
    sessions = AcademicSession.objects.all().order_by('-name')

    selected_class   = request.GET.get('class',   '').strip()
    selected_term    = request.GET.get('term',    '').strip()
    selected_session = request.GET.get('session', '').strip()

    session_obj = None
    term_obj    = None
    class_obj   = None
    student_cards = []   # list of context dicts, one per student

    if selected_session:
        session_obj = AcademicSession.objects.filter(id=selected_session).first()
    if not session_obj:
        session_obj = get_active_session()

    if selected_term:
        term_obj = Term.objects.filter(id=selected_term).first()
    if not term_obj:
        term_obj = get_active_term()

    if selected_class and session_obj and term_obj:
        class_obj = classes.filter(id=selected_class).first() if str(selected_class).isdigit() else None
        # A section with its own report-sheet layout (e.g. Conventional College's cumulative report sheet) shows
        # that layout here; ?layout=standard shows the standard cards instead.
        if class_obj and request.GET.get('layout') != 'standard' and views_sheets.is_cumulative(request.tenant, class_obj):
            return views_sheets.render_cards(
                request, views_sheets.class_cards(class_obj, term_obj), school_class=class_obj, term=term_obj,
                staff_view=True, from_batch=True, classes=classes,
                terms=Term.objects.select_related('session').order_by('-start_date', '-id')[:9])
        if class_obj:
            students = Student.objects.filter(
                class_assigned=class_obj,
                status__in=ENROLLED_STATUSES,
            ).order_by('full_name')

            for student in students:
                ctx = _result_context_for_student(student, term_obj, session_obj)
                # skip students with no results at all
                if not ctx['results']:
                    continue
                student_cards.append(ctx)

    context = {
        'classes':         classes,
        'terms':           terms,
        'sessions':        sessions,
        'selected_class':  selected_class,
        'selected_term':   selected_term,
        'selected_session': selected_session,
        'session_obj':     session_obj,
        'term_obj':        term_obj,
        'class_obj':       class_obj,
        'student_cards':   student_cards,
        'total_students':  len(student_cards),
        'result_settings': _get_result_settings(request.tenant, class_obj),
        'letterhead':      section_profile(request.tenant, class_obj),
        'sheet_links':     views_sheets.links(request.tenant, class_obj, term_obj),
    }
    return render(request, 'results/batch_results.html', context)

import logging
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# AI Comment: Generate for a single student (AJAX POST)
# ---------------------------------------------------------------------------

@require_POST
@login_required
def generate_ai_comment(request):
    if not _can_enter_scores(request.user):
        return JsonResponse(
            {'status': 'error', 'detail': 'You do not have permission to generate AI comments.'},
            status=403,
        )

    student_id = request.POST.get('student_id', '').strip()
    term_id    = request.POST.get('term_id',    '').strip()
    session_id = request.POST.get('session_id', '').strip()

    if not all([student_id, term_id, session_id]):
        return JsonResponse(
            {'status': 'error', 'detail': 'Missing student_id, term_id, or session_id.'},
            status=400,
        )

    try:
        student = get_object_or_404(Student, id=int(student_id))
        term    = get_object_or_404(Term,    id=int(term_id))
        session = get_object_or_404(AcademicSession, id=int(session_id))

        assigned_subject_ids = ClassSubject.objects.filter(
            school_class=student.class_assigned
        ).values_list('subject_id', flat=True)

        results = list(
            TermResult.objects.filter(
                student=student,
                term=term,
                session=session,
                subject_id__in=assigned_subject_ids,
            ).select_related('subject')
        )
        results = [r for r in results if not getattr(r, 'is_not_offering', False)]

        if not results:
            return JsonResponse(
                {'status': 'error',
                 'detail': 'No results found for this student in the selected term/session. '
                           'Please enter scores before generating comments.'},
                status=400,
            )

        total_obtained   = sum(r.total_score or 0 for r in results)
        total_obtainable = len(results) * 100
        overall_pct = (
            round((total_obtained / total_obtainable) * 100, 1)
            if total_obtainable else 0.0
        )

        comment_obj = generate_comments_for_student(
            student, term, session, results, overall_pct, tone=request.POST.get('tone') or 'warm'
        )

        if not comment_obj.generation_ok:
            return JsonResponse(
                {'status': 'error', 'detail': comment_obj.error_message},
                status=500,
            )

        return JsonResponse({
            'status':             'success',
            'teacher_comment':    comment_obj.teacher_comment,
            'hos_comment':        comment_obj.hos_comment,
            'overall_summary':    comment_obj.overall_summary,
            'overall_percentage': comment_obj.overall_percentage,
            'generated_at':       comment_obj.generated_at.strftime('%d %b %Y, %I:%M %p')
                                  if comment_obj.generated_at else '',
        })

    except Exception as e:
        logger.error("generate_ai_comment view error: %s", e, exc_info=True)
        return JsonResponse({'status': 'error', 'detail': str(e)}, status=500)


# ---------------------------------------------------------------------------
# AI Comment: Generate for a whole class (AJAX POST)
# ---------------------------------------------------------------------------

@require_POST
@login_required
def generate_ai_comments_bulk(request):
    if not _is_admin_or_super(request.user):
        return JsonResponse(
            {'status': 'error', 'detail': 'Only admins can run bulk AI comment generation.'},
            status=403,
        )

    class_id   = request.POST.get('class_id',   '').strip()
    term_id    = request.POST.get('term_id',     '').strip()
    session_id = request.POST.get('session_id',  '').strip()

    if not all([class_id, term_id, session_id]):
        return JsonResponse(
            {'status': 'error', 'detail': 'Missing class_id, term_id, or session_id.'},
            status=400,
        )

    try:
        class_obj = get_object_or_404(Class, id=int(class_id))
        term      = get_object_or_404(Term,  id=int(term_id))
        session   = get_object_or_404(AcademicSession, id=int(session_id))

        summary = generate_comments_for_class(class_obj, term, session, tone=request.POST.get('tone') or 'warm')

        return JsonResponse({
            'status':  'done',
            'total':   summary['total'],
            'success': summary['success'],
            'failed':  summary['failed'],
            'errors':  summary['errors'],
        })

    except Exception as e:
        logger.error("generate_ai_comments_bulk view error: %s", e, exc_info=True)
        return JsonResponse({'status': 'error', 'detail': str(e)}, status=500)


# ---------------------------------------------------------------------------
# AI Comment: Get existing comments for a student (GET, for page load prefill)
# ---------------------------------------------------------------------------

@login_required
def get_ai_comment(request):
    if not _is_staff_member(request.user):
        return JsonResponse({'status': 'unauthorized'}, status=403)
    student_id = request.GET.get('student_id', '').strip()
    term_id    = request.GET.get('term_id',    '').strip()
    session_id = request.GET.get('session_id', '').strip()

    if not all([student_id, term_id, session_id]):
        return JsonResponse({'status': 'none'})

    try:
        obj = AIStudentComment.objects.filter(
            student_id=int(student_id),
            term_id=int(term_id),
            session_id=int(session_id),
            generation_ok=True,
        ).first()

        if not obj:
            return JsonResponse({'status': 'none'})

        return JsonResponse({
            'status':             'found',
            'teacher_comment':    obj.teacher_comment,
            'hos_comment':        obj.hos_comment,
            'overall_summary':    obj.overall_summary,
            'overall_percentage': obj.overall_percentage,
            'generated_at':       obj.generated_at.strftime('%d %b %Y, %I:%M %p')
                                  if obj.generated_at else '',
        })

    except Exception as e:
        logger.error("get_ai_comment view error: %s", e)
        return JsonResponse({'status': 'error', 'detail': str(e)}, status=500)