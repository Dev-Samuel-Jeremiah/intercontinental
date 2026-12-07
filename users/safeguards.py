"""
Scores are never erased by deleting something else. A subject or a learner that has scores cannot be deleted
(deleting either would silently remove every score in it): a duplicate learner is merged, a learner who left is
marked Withdrawn or Graduated, and a subject is kept (or its scores moved to the subject that replaces it first).
"""
from django.db.models import Q


def _scored(qs):
    return qs.filter(Q(total_score__gt=0) | Q(parts__isnull=False) | Q(exam_score__gt=0) | Q(ca1_score__gt=0))


def subject_scores(subject):
    from results.models import TermResult
    return _scored(TermResult._default_manager.filter(subject=subject)).count()


def student_scores(student):
    from results.models import TermResult
    return _scored(TermResult._default_manager.filter(student=student)).count()


def subject_refusal(subject):
    n = subject_scores(subject)
    if not n:
        return ''
    return (f'"{subject.name}" has {n} score{"s" if n != 1 else ""} entered, so it cannot be deleted — deleting it '
            f'would erase them. Take it off the classes that no longer offer it instead (Subject assignment).')


def student_refusal(student):
    n = student_scores(student)
    if not n:
        return ''
    return (f'{student.full_name} ({student.admission_number}) has {n} score{"s" if n != 1 else ""}, so the record '
            f'cannot be deleted — deleting it would erase them. If this is the same child entered twice, use Merge on '
            f'Possible duplicates; if the child has left, mark them Withdrawn or Graduated.')
