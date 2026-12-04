"""
Teachers' own PDF reports for a learner's term (an early-years progress report, a written report…).

Optional: a teacher uploads one for a learner, or many at once — each file is matched to the learner whose name
is in the file name ("Fatima_Abdul_Malik_Sani_Progress_Report.pdf"). A report reaches the family only when the
teacher sends it; the family is told, and sees it beside View results on the dashboard and on the Results page.
"""
import re

from django.utils import timezone

from .models import ReportDocument

MAX_BYTES = 10 * 1024 * 1024
NOISE = {'updated', 'update', 'progress', 'report', 'reports', 'final', 'copy', 'term', 'first', 'second', 'third',
         '1st', '2nd', '3rd', 'pdf', 'result', 'results', 'academic', 'the', 'of', 'and'}


class ReportPdfError(ValueError):
    pass


def check_pdf(upload):
    """A real PDF, at most 10 MB."""
    if not upload:
        raise ReportPdfError('Choose the PDF to upload.')
    if not (upload.name or '').lower().endswith('.pdf'):
        raise ReportPdfError(f'"{upload.name}" is not a PDF.')
    if upload.size > MAX_BYTES:
        raise ReportPdfError(f'"{upload.name}" is larger than 10 MB.')
    head = upload.read(5)
    upload.seek(0)
    if head != b'%PDF-':
        raise ReportPdfError(f'"{upload.name}" is not a real PDF; it may be damaged or renamed.')


def _words(text):
    return [w for w in re.split(r"[^a-z0-9']+", (text or '').lower().replace("'", '')) if w]


def match(filename, students):
    """The learner whose whole name is in the file name (the longest such name), or None when no one or several
    learners fit equally."""
    words = set(_words(filename.rsplit('.', 1)[0])) - NOISE
    best, best_len, tie = None, 0, False
    for s in students:
        name = [w for w in _words(s.full_name) if w]
        if name and set(name) <= words:
            if len(name) > best_len:
                best, best_len, tie = s, len(name), False
            elif len(name) == best_len:
                tie = True
    return None if tie else best


def save(student, term, upload, user, title='', send=False):
    """Store (or replace) this learner's report for the term; send it now if asked."""
    check_pdf(upload)
    doc = ReportDocument.objects.filter(student=student, term=term).first()
    old = doc.file.name if doc and doc.file else ''
    if doc is None:
        doc = ReportDocument(tenant_id=student.tenant_id, student=student, term=term, session_id=term.session_id)
    doc.title = (title or doc.title or 'Progress report')[:120]
    doc.original_name = (upload.name or '')[:200]
    doc.size = upload.size
    doc.uploaded_by = user if getattr(user, 'pk', None) else None
    doc.file.save(upload.name or 'report.pdf', upload, save=False)
    doc.save()
    if old and old != doc.file.name:
        try:
            doc.file.storage.delete(old)
        except OSError:
            pass
    if send:
        send_to_family(doc, user)
    return doc


def send_to_family(doc, user=None):
    if doc.sent:
        return doc
    doc.sent, doc.sent_at = True, timezone.now()
    doc.save(update_fields=['sent', 'sent_at', 'updated_at'])
    from django.urls import reverse
    from notifications.models import Notification as N
    from notifications.services import notify
    notify(doc.student.tenant, 'result', f"{doc.student.full_name.title()}'s {doc.title.lower()} is ready", N.FAMILY,
           student=doc.student, body=f'{doc.term.name}: open it from View results on your dashboard.',
           url=reverse('results:dashboard') + f'?student={doc.student_id}', actor=user,
           dedupe=f'reportpdf-{doc.pk}-{doc.sent_at:%Y%m%d%H%M%S}')
    return doc


def take_back(doc):
    doc.sent, doc.sent_at = False, None
    doc.save(update_fields=['sent', 'sent_at', 'updated_at'])


def remove(doc):
    name = doc.file.name if doc.file else ''
    storage = doc.file.storage if doc.file else None
    doc.delete()
    if name and storage:
        try:
            storage.delete(name)
        except OSError:
            pass


def for_family(students):
    """{student id: [sent reports, newest term first]}."""
    out = {}
    for d in (ReportDocument.objects.filter(student__in=students, sent=True)
              .select_related('term', 'session').order_by('-term__start_date', '-sent_at')):
        out.setdefault(d.student_id, []).append(d)
    return out
