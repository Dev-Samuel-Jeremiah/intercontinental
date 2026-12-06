"""
Merging a child entered twice. Everything held by the extra record (results, remarks, attendance, fees and wallet
money, documents, library, health, CBT…) moves to the record kept. Where the two cannot both exist — e.g. two scores
for the same subject and term — the kept record's stays, unless the office chose the other one's (results), and the
other is left on the extra record so nothing is lost. The extra record is marked Duplicate (not "left the school"),
its login is switched off and it points to the kept record.
"""
from django.apps import apps
from django.db import IntegrityError, transaction
from django.db.models import ForeignKey, OneToOneField

from .models import Student, StudentMerge

SKIP = {('users', 'DuplicateDismissal'), ('users', 'StudentMerge')}
# Result fields copied when the office keeps the extra record's score for a subject
RESULT_FIELDS = ('ca1_score', 'ca2_score', 'ca3_score', 'essay_score', 'exam_score', 'raw_exam_score', 'parts',
                 'is_not_offering', 'published', 'class_assigned_id')


class MergeError(ValueError):
    pass


def relations():
    """[(model, field)] of everything that points at a student (the student's own links aside)."""
    out = []
    for m in apps.get_models():
        if (m._meta.app_label, m.__name__) in SKIP or m is Student:
            continue
        for f in m._meta.get_fields():
            if isinstance(f, ForeignKey) and f.related_model is Student:
                out.append((m, f))
    return out


def _unique_sets(model, field):
    sets = [tuple(u) for u in model._meta.unique_together if field.name in u]
    sets += [tuple(c.fields) for c in model._meta.constraints if getattr(c, 'fields', None) and field.name in c.fields]
    return sets


def holdings(student):
    """{'Results': 17, …}: what a record holds, for the office to compare two records."""
    out = {}
    for m, f in relations():
        n = m._default_manager.filter(**{f.name: student}).count()
        if n:
            label = m._meta.verbose_name_plural.capitalize()
            out[label] = out.get(label, 0) + n
    return out


def result_conflicts(kept, other):
    """[{subject, term, kept, other}] where both records have a result for the same subject and term."""
    from results.models import TermResult
    mine = {(r.subject_id, r.term_id, r.session_id): r for r in TermResult.objects.filter(student=kept)
            .select_related('subject', 'term')}
    out = []
    for r in TermResult.objects.filter(student=other).select_related('subject', 'term'):
        k = mine.get((r.subject_id, r.term_id, r.session_id))
        if k is not None:
            out.append({'key': f'{r.subject_id}-{r.term_id}-{r.session_id}', 'subject': r.subject, 'term': r.term,
                        'kept': k, 'other': r,
                        'prefer_other': not (k.total_score or 0) and bool(r.total_score)})
    return out


def _move_wallet(kept, other, by):
    """Money on the extra record's wallet goes to the kept record's (or the wallet moves when it has none)."""
    from finance.models import Wallet
    w_other = Wallet.objects.filter(student=other).first()
    if w_other is None:
        return None
    w_kept = Wallet.objects.filter(student=kept).first()
    if w_kept is None:
        w_other.student = kept
        w_other.save(update_fields=['student'])
        return f'wallet moved (₦{w_other.balance:,.2f})'
    amount = w_other.balance
    if amount > 0:
        ref = f'MERGE-{other.pk}-{kept.pk}'
        w_other.debit(amount, f'Moved to {kept.full_name} ({kept.admission_number}): duplicate record merged',
                      ref=f'{ref}-OUT', performed_by=by, category='OTHER')
        w_kept.credit(amount, f'From duplicate record {other.admission_number} (merged)', ref=f'{ref}-IN',
                      performed_by=by, category='OTHER')
        return f'₦{amount:,.2f} moved to the kept wallet'
    if amount < 0:
        return f'the extra wallet owes ₦{-amount:,.2f} — settle it on the Fee Desk'
    return None


@transaction.atomic
def merge(kept, other, by=None, take_other_results=()):
    """Merge `other` into `kept`. `take_other_results`: keys from result_conflicts() where the extra record's score
    is the right one. Returns the StudentMerge log."""
    from results.models import TermResult
    if kept.pk == other.pk:
        raise MergeError('Choose two different records.')
    if kept.tenant_id != other.tenant_id:
        raise MergeError('Those records belong to different schools.')
    if other.merged_into_id or kept.merged_into_id:
        raise MergeError('One of these records has already been merged.')
    moved, stayed, notes = {}, {}, []

    # Results where both records have the subject: copy the extra record's score over where the office chose it
    for c in result_conflicts(kept, other):
        if c['key'] in take_other_results:
            k, o = c['kept'], c['other']
            for f in RESULT_FIELDS:
                setattr(k, f, getattr(o, f))
            k.save()
            notes.append(f"{c['subject'].name}, {c['term'].name}: kept the score from {other.admission_number}")

    wallet_note = _move_wallet(kept, other, by)
    if wallet_note:
        notes.append(wallet_note)

    for m, f in relations():
        if m.__name__ == 'Wallet':
            continue
        rows = list(m._default_manager.filter(**{f.name: other}))
        if not rows:
            continue
        label = m._meta.verbose_name_plural.capitalize()
        uniques = _unique_sets(m, f)
        is_one = isinstance(f, OneToOneField)
        for row in rows:
            clash = False
            if is_one:
                clash = m._default_manager.filter(**{f.name: kept}).exists()
            for fields in uniques:
                look = {}
                for fn in fields:
                    fld = m._meta.get_field(fn)
                    look[fld.attname] = kept.pk if fn == f.name else getattr(row, fld.attname)
                if m._default_manager.filter(**look).exclude(pk=row.pk).exists():
                    clash = True
                    break
            if clash:
                stayed[label] = stayed.get(label, 0) + 1
                continue
            try:
                with transaction.atomic():
                    m._default_manager.filter(pk=row.pk).update(**{f.name: kept})
                moved[label] = moved.get(label, 0) + 1
            except IntegrityError:
                stayed[label] = stayed.get(label, 0) + 1

    # The child's other sections (linked records) and parent details
    Student.objects.filter(main_record=other).exclude(pk=kept.pk).update(main_record=kept)
    changed = []
    if other.main_record_id and not kept.main_record_id and other.main_record_id != kept.pk:
        kept.main_record_id = other.main_record_id
        changed.append('main_record')
    for f in ('parent_name', 'parent_phone', 'parent_email', 'date_of_birth', 'gender', 'address', 'nin', 'passport'):
        if not getattr(kept, f) and getattr(other, f):
            setattr(kept, f, getattr(other, f))
            changed.append(f)
    if changed:
        kept.save(update_fields=changed)

    other.merged_into = kept
    other.main_record = None
    other.status = 'Duplicate'
    other.status_reason = f'Duplicate of {kept.admission_number} — merged into that record'
    other.save(update_fields=['merged_into', 'main_record', 'status', 'status_reason'])
    if other.user_id and other.user_id != kept.user_id:
        other.user.is_active = False
        other.user.save(update_fields=['is_active'])
    from .models import DuplicateDismissal
    DuplicateDismissal.objects.filter(first=other).delete()
    DuplicateDismissal.objects.filter(second=other).delete()
    # Results recorded against the extra record's class now count in the kept record's class
    if kept.class_assigned_id and other.class_assigned_id and kept.class_assigned_id != other.class_assigned_id:
        TermResult.objects.filter(student=kept, class_assigned_id=other.class_assigned_id).update(
            class_assigned_id=kept.class_assigned_id)
    return StudentMerge.objects.create(tenant_id=kept.tenant_id, kept=kept, merged=other, by=by,
                                       summary={'moved': moved, 'stayed': stayed, 'notes': notes})


def current(student):
    """The record in use for this child (following merges), e.g. for a parent login made for a merged record."""
    seen = set()
    while student is not None and student.merged_into_id and student.pk not in seen:
        seen.add(student.pk)
        student = student.merged_into
    return student
