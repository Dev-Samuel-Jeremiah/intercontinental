"""School fees paid by bank transfer.

The school's bank account is the one the super administrator keeps in Admission settings. A parent transfers the
fees, then reports it (who paid, how much, when, the bank's reference and, if they like, the receipt). The office
checks the account:

* received: the amount goes into the family wallet and at once pays the child's unpaid fees from it, oldest first,
  as far as the amount goes (each fee in full, as when the parent taps Pay), so the fees show Paid. What is left
  stays in the family wallet.
* not received: nothing changes and the parent is told why.

The parent is told either way. A report is a TopUpRequest with for_fees set, so it sits with the other top-ups the
office approves.
"""
from decimal import Decimal

from django.db import transaction as db_transaction
from django.urls import reverse
from django.utils import timezone

from finance.models import FeePayment, FeeStructure, TopUpRequest
from finance.scope import for_student, student_q


def school_account(tenant):
    """The school's bank account (Admission settings), or None while it is not filled in."""
    if tenant is None:
        return None
    from admissions.models import AdmissionSettings
    acct = AdmissionSettings.objects.filter(tenant=tenant).first()
    return acct if acct and acct.takes_transfers else None


def naira(amount):
    return f'₦{Decimal(amount):,.2f}'.replace('.00', '')


def unpaid_fees(student):
    """The child's fees still to pay this term, oldest first: what the wallet page lists as unpaid."""
    settled = FeePayment.objects.filter(student=student, status__in=['PAID', 'WAIVED']).values_list(
        'fee_structure_id', flat=True)
    fees = FeeStructure.objects.filter(is_active=True).filter(student_q(student)).exclude(id__in=settled)
    return [f for f in fees.select_related('term').order_by('term__start_date', 'id')
            if for_student(f, student, f.term if f.term_id else None)]


def owing(student):
    return sum((f.amount for f in unpaid_fees(student)), Decimal('0'))


def _approvers(tenant):
    """Finance staff who may approve payments (administrators see it in their own feed)."""
    from security.access import allowed
    from users.models import Staff
    people = Staff.objects.filter(tenant=tenant, user__isnull=False).exclude(role='ADMIN').select_related('user')
    return [s.user for s in people if s.user.is_active and allowed(s.user, 'can_approve_payments')]


def claim(wallet, student, data, proof=None):
    """The parent says they transferred school fees for `student` (FeeTransferForm's cleaned data)."""
    from notifications import services as notes
    topup = TopUpRequest(wallet=wallet, student=student, for_fees=True, method='BANK_TRANSFER',
                         amount=data['amount'], paid_on=data['paid_on'], payer_name=data['payer_name'].strip(),
                         reference=(data.get('reference') or '').strip(), status='PENDING')
    if proof:
        topup.payment_proof.save(proof.name, proof, save=False)
    topup.save()
    what = describe(topup)
    title = f'School fees transfer to confirm: {student.full_name}'
    url = reverse('finance:admin_dashboard') + '#topups'
    notes.to_admins(student.tenant, 'payment', title, body=what, url=url, student=student,
                    dedupe=f'fee-transfer:{topup.pk}')
    for user in _approvers(student.tenant):
        notes.to_user(user, 'payment', title, body=what, url=url, student=student, tenant=student.tenant,
                      dedupe=f'fee-transfer:{topup.pk}:{user.pk}')
    return topup


def describe(topup):
    return (f'{naira(topup.amount)} on {topup.paid_on:%d %b %Y} from {topup.payer_name}'
            + (f', ref {topup.reference}' if topup.reference else ''))


def confirm(topup, actor, note=''):
    """The money is in the school's account: credit the family wallet and pay the child's fees from it.

    Returns (fees paid, amount left in the wallet)."""
    from finance.services.payment_service import _audit, _gen_ref
    with db_transaction.atomic():
        topup = TopUpRequest.objects.select_for_update().get(pk=topup.pk)
        if topup.status != 'PENDING':
            raise ValueError('This transfer has already been dealt with.')
        wallet, student = topup.wallet, topup.student
        txn = wallet.credit(amount=topup.amount, ref=_gen_ref('TRF'), performed_by=actor, category='TOPUP',
                            description=f'School fees bank transfer — {topup.payer_name}'
                                        + (f' (ref {topup.reference})' if topup.reference else ''))
        paid, left = [], topup.amount
        for fee in (unpaid_fees(student) if student else []):
            if fee.amount > left:
                break
            wallet.refresh_from_db()
            if wallet.balance < fee.amount:
                break
            fee_txn = wallet.debit(amount=fee.amount, ref=_gen_ref('FEE'), performed_by=actor, category='FEE',
                                   description=f'Fee: {fee.name} — {student.full_name}')
            fp, _ = FeePayment.objects.get_or_create(student=student, fee_structure=fee,
                                                     defaults={'balance_due': fee.amount})
            fp.amount_paid, fp.balance_due, fp.status = fee.amount, Decimal('0'), 'PAID'
            fp.transaction, fp.paid_at = fee_txn, timezone.now()
            fp.save()
            paid.append(fee)
            left -= fee.amount
        outcome = (('Paid: ' + ', '.join(f'{f.name} ({naira(f.amount)})' for f in paid) + '.') if paid
                   else 'No fee paid yet.')
        if left > 0:
            outcome += f' {naira(left)} kept in the family wallet.'
        topup.status, topup.transaction = 'APPROVED', txn
        topup.reviewed_by, topup.reviewed_at = actor, timezone.now()
        topup.note = f'{note} {outcome}'.strip() if note else outcome
        topup.save()
        _audit(actor, 'TOPUP_APPROVE', f'Confirmed school fees transfer {describe(topup)} for '
                                       f'{student.full_name if student else wallet.student.full_name}. {outcome}',
               model='TopUpRequest', obj_id=topup.pk)
    if student:
        _sync_billing(student)
        _tell_family(topup, f'School fees received for {student.full_name.split(" ")[0]}',
                     f'The school confirmed your transfer of {naira(topup.amount)}. {outcome}')
    return paid, left


def not_received(topup, actor, reason):
    """The money is not in the school's account: nothing changes; the parent is told why."""
    from finance.services.payment_service import _audit
    if topup.status != 'PENDING':
        raise ValueError('This transfer has already been dealt with.')
    topup.status, topup.note = 'REJECTED', reason
    topup.reviewed_by, topup.reviewed_at = actor, timezone.now()
    topup.save()
    _audit(actor, 'TOPUP_REJECT', f'School fees transfer not received: {describe(topup)}. {reason}',
           model='TopUpRequest', obj_id=topup.pk)
    if topup.student:
        _tell_family(topup, 'School fees transfer not received yet',
                     f'The school could not find your transfer of {naira(topup.amount)} on '
                     f'{topup.paid_on:%d %b %Y}. {reason}'.strip())


def _sync_billing(student):
    """Refresh the term's bill so the dashboards show the new figure at once."""
    from academics.utils import get_active_session, get_active_term
    from finance.services.payment_service import ensure_child_billing
    session, term = get_active_session(), get_active_term()
    if session and term:
        ensure_child_billing(student, term, session)


def _tell_family(topup, title, body):
    from notifications import services as notes
    notes.to_family(topup.student, 'payment', title, body=body, url=reverse('finance:parent_wallet')
                    + f'?child={topup.student_id}', dedupe=f'fee-transfer-done:{topup.pk}')
