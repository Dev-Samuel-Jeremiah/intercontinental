"""
Evidence from book inspections: photos of students' books (or a scanned PDF / document) that show the teacher doing
the right thing — or what needs attention. Kept private: quality assurance, the teacher's head of department and
(once the inspection is shared) the teacher can see them.
"""
import os

from .models import BookEvidence

ALLOWED = ('.jpg', '.jpeg', '.png', '.webp', '.gif', '.pdf', '.doc', '.docx')
MAX_BYTES = 10 * 1024 * 1024
MAX_FILES = 12


class EvidenceError(ValueError):
    pass


def add(check, files, user, caption='', verdict=''):
    """Attach uploaded files to a book inspection. Returns how many were added."""
    files = [f for f in files if f]
    if not files:
        return 0
    if check.evidence.count() + len(files) > MAX_FILES * 2:
        raise EvidenceError(f'An inspection can hold at most {MAX_FILES * 2} files.')
    if len(files) > MAX_FILES:
        raise EvidenceError(f'Add at most {MAX_FILES} files at a time.')
    for f in files:
        ext = os.path.splitext(f.name or '')[1].lower()
        if ext not in ALLOWED:
            raise EvidenceError(f'{f.name}: add photos (JPG, PNG), PDF or Word files.')
        if f.size > MAX_BYTES:
            raise EvidenceError(f'{f.name} is larger than 10 MB.')
    verdict = verdict if verdict in dict(BookEvidence.VERDICTS) else ''
    for f in files:
        BookEvidence.objects.create(tenant_id=check.tenant_id, inspection=check, file=f, name=(f.name or '')[:160],
                                    caption=(caption or '').strip()[:255], verdict=verdict, uploaded_by=user)
    return len(files)


def remove(item):
    from safety.clock_selfie import delete_photo
    delete_photo(item.file)
    item.delete()
