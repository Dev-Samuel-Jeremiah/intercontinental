from cbt.models import ExamAttempt
from .models import TermResult, SessionResult

def update_term_result(attempt: ExamAttempt):
    """
    Pass a submitted CBT score to the student's result sheet.

    The score is always kept as the CBT reference (raw_exam_score for exams).
    It only fills the result column when that is safe: the column is in use
    and the score fits its maximum, score entry for the term is open, the
    subject sheet isn't with a reviewer or approved, and the student takes the
    subject. Otherwise staff import it later from the CBT scores page, with
    the same checks.
    """
    from .assessment import AssessmentScheme
    from .locks import lock_for
    from .release import may_edit_scores

    exam = attempt.exam_part.exam
    student = attempt.student
    if not (exam.session_id and exam.term_id and student.class_assigned_id):
        return None
    column = {'CA1': 'ca1', 'CA2': 'ca2', 'EXAM': 'exam'}.get(exam.exam_type)
    if not column:
        return None
    term_result, _ = TermResult.objects.get_or_create(
        tenant_id=exam.tenant_id, student=student, subject=exam.subject, session=exam.session, term=exam.term,
        defaults={'class_assigned': student.class_assigned})
    if column == 'exam':
        term_result.raw_exam_score = attempt.score
    scheme = AssessmentScheme.for_class(term_result.class_assigned or student.class_assigned, exam.tenant)
    from . import parts as score_parts
    if score_parts.of(scheme):
        # A detailed score sheet: the CBT fills its own part (e.g. exCBT), and the columns are worked out again
        part = next((p for p in score_parts.of(scheme) if p.get('cbt') == exam.exam_type), None)
        lock = lock_for(exam.term)
        from django.contrib.auth.models import AnonymousUser
        allowed, _why = may_edit_scores(student.user if student.user_id else AnonymousUser(),
                                        student.class_assigned, exam.subject, exam.term)
        if (part and attempt.score <= part['max'] and not term_result.is_not_offering
                and not (lock and lock.is_locked) and allowed):
            typed = dict(term_result.parts or {})
            typed[part['key']] = attempt.score
            term_result.parts = typed
            score_parts.fold(term_result, scheme)
        term_result.save()
        return term_result
    top = getattr(scheme, f'{column}_max')
    lock = lock_for(exam.term)
    from django.contrib.auth.models import AnonymousUser
    # Judged as the student: never a reviewer, so a sheet under review or approved is left alone.
    allowed, _why = may_edit_scores(student.user if student.user_id else AnonymousUser(),
                                    student.class_assigned, exam.subject, exam.term)
    if (top and attempt.score <= top and not term_result.is_not_offering
            and not (lock and lock.is_locked) and allowed):
        setattr(term_result, f'{column}_score', attempt.score)
    term_result.save()          # recalculates total, grade and remark
    return term_result


def generate_session_results(session, school_class=None, student=None):
    """
    Aggregate TermResults into SessionResults for a session (or just one class / one student): first_term,
    second_term and third_term from each term's total, then the session total and average.
    Read in one query and written in bulk — only the rows that changed — so the session results page stays
    quick however many students the school has.
    """
    from django.db.models import Q
    terms = TermResult.objects.filter(session=session, class_assigned__isnull=False)
    if student is not None:
        terms = terms.filter(student=student)
    elif school_class is not None:
        terms = terms.filter(Q(class_assigned=school_class) | Q(student__class_assigned=school_class))
    found = {}
    for sid, subject_id, class_id, term_name, total in (
            terms.order_by('term__start_date', 'term_id')
            .values_list('student_id', 'subject_id', 'class_assigned_id', 'term__name', 'total_score')):
        row = found.setdefault((sid, subject_id), {'class_assigned_id': class_id, 'first_term': 0,
                                                   'second_term': 0, 'third_term': 0})
        row['class_assigned_id'] = class_id                 # the latest term's class
        name = (term_name or '').lower()
        column = 'first_term' if '1st' in name else 'second_term' if '2nd' in name else \
            'third_term' if '3rd' in name else None
        if column:
            row[column] = total or 0
    if not found:
        return 0
    existing = {(r.student_id, r.subject_id): r for r in SessionResult.objects.filter(
        session=session, student_id__in={k[0] for k in found}, subject_id__in={k[1] for k in found})}
    fields = ['class_assigned_id', 'first_term', 'second_term', 'third_term', 'total_score', 'average_score']
    create, update = [], []
    for (sid, subject_id), row in found.items():
        row['total_score'] = row['first_term'] + row['second_term'] + row['third_term']
        row['average_score'] = row['total_score'] / 3
        sr = existing.get((sid, subject_id))
        if sr is None:
            create.append(SessionResult(tenant_id=session.tenant_id, student_id=sid, subject_id=subject_id,
                                        session=session, **row))
        elif any(getattr(sr, f) != row[f] for f in fields):
            for f in fields:
                setattr(sr, f, row[f])
            update.append(sr)
    SessionResult.objects.bulk_create(create, batch_size=500)
    SessionResult.objects.bulk_update(update, fields, batch_size=500)
    return len(create) + len(update)