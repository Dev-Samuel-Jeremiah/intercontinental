"""
Schemes of work uploaded by quality assurance: one document (PDF, Word, Excel, PowerPoint or a photo) for a
subject and term, attached to every class chosen. An Excel or CSV scheme with Week and Topic columns also fills in
the week-by-week topics, so teachers can tick them off as they teach. The teachers of those classes are told.
"""
import csv
import io
import os

from django.db import transaction
from django.utils import timezone

from .models import SchemeOfWork, SchemeTopic

MAX_BYTES = 20 * 1024 * 1024
CONTENT_TYPES = {
    '.pdf': 'application/pdf', '.doc': 'application/msword',
    '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    '.xls': 'application/vnd.ms-excel', '.xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    '.csv': 'text/csv', '.ppt': 'application/vnd.ms-powerpoint',
    '.pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
    '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png',
}
_ZIP, _OLE = b'PK\x03\x04', b'\xd0\xcf\x11\xe0'
_SIGNATURES = {'.pdf': (b'%PDF',), '.docx': (_ZIP,), '.xlsx': (_ZIP,), '.pptx': (_ZIP,), '.doc': (_OLE,),
               '.xls': (_OLE,), '.ppt': (_OLE,), '.jpg': (b'\xff\xd8',), '.jpeg': (b'\xff\xd8',),
               '.png': (b'\x89PNG',), '.csv': ()}


class SchemeUploadError(ValueError):
    pass


def check_file(upload):
    """The lower-case extension of a valid scheme document, or SchemeUploadError."""
    if not upload:
        raise SchemeUploadError('Choose the scheme of work file to upload.')
    ext = os.path.splitext(upload.name or '')[1].lower()
    if ext not in CONTENT_TYPES:
        raise SchemeUploadError('Upload a PDF, Word, Excel, CSV or PowerPoint file (or a photo).')
    if upload.size > MAX_BYTES:
        raise SchemeUploadError('That file is larger than 20 MB.')
    head = upload.read(8)
    upload.seek(0)
    sigs = _SIGNATURES[ext]
    if sigs and not any(head.startswith(s) for s in sigs):
        raise SchemeUploadError(f'That file is not really a {ext[1:].upper()} file. Save it again and re-upload.')
    if ext == '.csv' and b'\x00' in head:
        raise SchemeUploadError('That CSV file does not look like text.')
    return ext


def _rows(upload, ext):
    if ext == '.csv':
        text = upload.read().decode('utf-8-sig', errors='replace')
        upload.seek(0)
        return list(csv.reader(io.StringIO(text)))
    if ext == '.xlsx':
        from openpyxl import load_workbook
        wb = load_workbook(upload, read_only=True, data_only=True)
        rows = [list(r) for r in wb.active.iter_rows(values_only=True)]
        upload.seek(0)
        return rows
    return []


def read_topics(upload, ext, weeks):
    """[(week, topic, subtopics, objectives, resources)] from a sheet with Week and Topic columns; [] otherwise."""
    rows = _rows(upload, ext)
    for i, row in enumerate(rows[:15]):
        head = [str(c or '').strip().lower() for c in row]
        col = lambda *names: next((j for j, h in enumerate(head) if any(n in h for n in names)), None)  # noqa: E731
        w, t = col('week', 'wk'), col('topic', 'theme', 'content')
        if w is None or t is None:
            continue
        sub, obj, res = col('sub-topic', 'subtopic', 'sub topic'), col('objective', 'outcome'), \
            col('resource', 'material', 'teaching aid')
        out = []
        for r in rows[i + 1:]:
            cell = lambda j: str(r[j]).strip() if j is not None and j < len(r) and r[j] not in (None, '') else ''  # noqa: E731
            topic = cell(t)
            digits = ''.join(ch for ch in cell(w) if ch.isdigit())
            if not topic or not digits:
                continue
            week = max(1, min(weeks, int(digits)))
            out.append((week, topic[:200], cell(sub), cell(obj), cell(res)[:255]))
        return out
    return []


@transaction.atomic
def upload(tenant, subject, term, classes, upload_file, user, weeks=12, replace_topics=False):
    """Attach the file to the scheme of each class (creating the schemes as needed). Returns
    {'schemes': [...], 'topics': n imported per scheme, 'kept': [schemes whose taught topics were kept]}."""
    ext = check_file(upload_file)
    if not classes:
        raise SchemeUploadError('Choose at least one class.')
    weeks = max(1, min(16, int(weeks or 12)))
    topics = read_topics(upload_file, ext, weeks)
    staff = getattr(user, 'staff', None)
    first, schemes, kept = None, [], []
    for cls in classes:
        scheme, _ = SchemeOfWork.objects.get_or_create(
            tenant=tenant, subject=subject, school_class=cls, term=term,
            defaults={'created_by': staff, 'weeks': weeks})
        if first is None:
            scheme.document.save(f'scheme{ext}', upload_file, save=False)
            first = scheme.document.name
        else:
            scheme.document.name = first                   # the same stored file serves every class
        scheme.document_name = os.path.basename(upload_file.name)[:200]
        scheme.uploaded_by, scheme.uploaded_at = user, timezone.now()
        scheme.save()
        if topics:
            taught = scheme.topics.filter(taught_on__isnull=False).exists()
            if taught and not replace_topics:
                kept.append(scheme)
            else:
                if scheme.weeks < max(w for w, *_ in topics):
                    scheme.weeks = max(w for w, *_ in topics)
                    scheme.save(update_fields=['weeks'])
                if taught:                                 # replacing: keep what has been taught
                    scheme.topics.filter(taught_on__isnull=True).delete()
                else:
                    scheme.topics.all().delete()
                counts, objs = {}, []
                for w, t, sub, obj, res in topics:
                    counts[w] = counts.get(w, 0) + 1
                    objs.append(SchemeTopic(tenant_id=tenant.pk, scheme=scheme, week=w, order=counts[w], topic=t,
                                            subtopics=sub, objectives=obj, resources=res))
                SchemeTopic.objects.bulk_create(objs)
        schemes.append(scheme)
    _tell_teachers(tenant, schemes, user)
    return {'schemes': schemes, 'topics': len(topics), 'kept': kept}


def _tell_teachers(tenant, schemes, user):
    from django.urls import reverse
    from notifications import services as notes
    from users.models import StaffSubjectClass
    for scheme in schemes:
        teachers = StaffSubjectClass.objects.filter(tenant=tenant, subject=scheme.subject,
                                                    school_class=scheme.school_class).select_related('staff__user')
        for link in teachers:
            if link.staff.user_id and link.staff.user_id != getattr(user, 'pk', None):
                notes.to_user(link.staff.user, 'lessonnote',
                              f'Scheme of work: {scheme.subject.name} · {scheme.school_class.name}',
                              body=f'{scheme.term.name} scheme of work uploaded by quality assurance.',
                              url=reverse('curriculum:scheme', args=[scheme.pk]), icon='journal-bookmark',
                              actor=user, admin_feed=False,
                              dedupe=f'scheme:{scheme.pk}:{link.staff_id}:{timezone.now():%Y%m%d%H%M}')
