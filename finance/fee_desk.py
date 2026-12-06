"""
The Fee Desk: the accountant picks a class and sees, for every student, what is due this term, what has been paid,
what is left, the family wallet, any payment plan and the last follow-up — with the next thing to do.

From the same place they act: take money into the family wallet (cash, transfer, POS), pay fees from the wallet
(all that is owed, or one fee, part payments allowed), remind the parents, or note a call.

Fees that apply to a student are the active fee structures for the term and session (or for every term / session),
for their class or for every class — the same rule as the billing report.
"""
from finance.scope import applies, for_class_q, for_student, future_term_ids
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal

from django.db import transaction as db_transaction
from django.db.models import F, Q
from django.utils import timezone

from finance.models import DebtorContact, FeePayment, FeeStructure, PaymentPlan, PaymentPlanInstallment
from finance.services.wallets import family_wallets

ZERO = Decimal('0')
SETTLED = ('PAID', 'WAIVED')
METHODS = [('CASH', 'Cash'), ('TRANSFER', 'Bank transfer'), ('POS', 'POS / card'), ('CHEQUE', 'Cheque')]


class DeskError(ValueError):
    pass


@dataclass
class FeeLine:
    fee: FeeStructure
    paid: Decimal = ZERO
    status: str = 'UNPAID'
    payment: FeePayment = None

    @property
    def balance(self):
        return ZERO if self.status in SETTLED else max(ZERO, self.fee.amount - self.paid)


@dataclass
class Standing:
    student: object
    fees: list = field(default_factory=list)
    wallet: object = None
    plan: object = None
    next_instalment: object = None
    last_contact: object = None

    @property
    def expected(self):
        return sum((l.fee.amount for l in self.fees if l.status != 'WAIVED'), ZERO)

    @property
    def paid(self):
        return sum((l.paid for l in self.fees), ZERO)

    @property
    def balance(self):
        return sum((l.balance for l in self.fees), ZERO)

    @property
    def wallet_balance(self):
        return self.wallet.balance if self.wallet else ZERO

    @property
    def state(self):
        """cleared | part (something paid, more due) | none (nothing paid yet) | nofees."""
        if not self.fees:
            return 'nofees'
        if self.balance <= 0:
            return 'cleared'
        return 'part' if self.paid > 0 else 'none'

    @property
    def overdue_fees(self):
        today = timezone.localdate()
        return [l for l in self.fees if l.balance > 0 and l.fee.due_date and l.fee.due_date < today]

    @property
    def next_step(self):
        """(what to do, tone, action) — the one thing that would help most, in plain words."""
        bal, wal = self.balance, self.wallet_balance
        today = timezone.localdate()
        if self.state == 'nofees':
            return ('No fees set for this class this term.', 'grey', '')
        if bal <= 0:
            return ('Cleared — nothing to do.', 'green', '')
        if wal >= bal:
            return (f'The family wallet can clear it: pay ₦{bal:,.0f} from the wallet.', 'gold', 'apply')
        if wal > 0:
            return (f'Pay ₦{wal:,.0f} from the wallet, then collect ₦{bal - wal:,.0f}.', 'gold', 'apply')
        inst = self.next_instalment
        if inst is not None and inst.due_date < today:
            return (f'Instalment of ₦{inst.balance:,.0f} overdue since {inst.due_date:%-d %b} — remind the parent.',
                    'red', 'remind')
        c = self.last_contact
        if c is not None and c.outcome == DebtorContact.PROMISED and c.promise_date and c.promise_date < today:
            return (f'Promised to pay by {c.promise_date:%-d %b} — call to follow up.', 'red', 'follow')
        if self.overdue_fees:
            return (f'₦{bal:,.0f} owed and past the due date — remind or call the parent.', 'red', 'remind')
        if self.state == 'none':
            return (f'Nothing paid yet (₦{bal:,.0f}) — remind the parent.', 'amber', 'remind')
        return (f'₦{bal:,.0f} left to pay — collect the balance.', 'amber', 'fund')


def fees_for(session, term):
    """The active fee structures for this term and session (and those for every term / session)."""
    return fees_and_scope(session, term)[0]


def fees_and_scope(session, term):
    """(fees, 'term' | 'all' | 'none'). When no active fee is set for the term, every active fee counts — the same
    fees parents see as unpaid in their wallet — so the desk never shows ₦0 for a school that bills differently."""
    order = (F('due_date').asc(nulls_last=True), '-is_compulsory', 'category', 'name')   # earliest due first
    active = FeeStructure.objects.filter(is_active=True).exclude(term_id__in=future_term_ids(term))
    qs = active
    if term is not None:
        qs = qs.filter(Q(term=term) | Q(term__isnull=True))
    if session is not None:
        qs = qs.filter(Q(session=session) | Q(session__isnull=True))
    fees = list(qs.order_by(*order))
    if fees:
        return fees, 'term'
    fees = list(active.order_by(*order))
    return fees, ('all' if fees else 'none')


def standings(students, session, term, fees=None, create_wallets=True):
    """[Standing] for these students, in a handful of queries whatever their number."""
    students = list(students)
    if not students:
        return []
    fees = fees_for(session, term) if fees is None else fees
    payments = {(p.student_id, p.fee_structure_id): p
                for p in FeePayment.objects.filter(student__in=students, fee_structure__in=fees)}
    wallets = family_wallets(students, create=create_wallets)
    plans, next_inst = {}, {}
    for plan in PaymentPlan.objects.filter(student__in=students, status=PaymentPlan.ACTIVE).order_by('-id'):
        plans.setdefault(plan.student_id, plan)
    if plans:
        for inst in (PaymentPlanInstallment.objects.filter(plan__in=plans.values()).select_related('plan')
                     .order_by('due_date')):
            if not inst.is_paid:
                next_inst.setdefault(inst.plan.student_id, inst)
    contacts = {}
    for c in DebtorContact.objects.filter(student__in=students).order_by('-created_at'):
        contacts.setdefault(c.student_id, c)
    out = []
    for s in students:
        lines = []
        for fee in fees:
            if not for_student(fee, s, term):
                continue
            p = payments.get((s.pk, fee.pk))
            lines.append(FeeLine(fee=fee, paid=p.amount_paid if p else ZERO, status=p.status if p else 'UNPAID',
                                 payment=p))
        out.append(Standing(student=s, fees=lines, wallet=wallets.get(s.pk), plan=plans.get(s.pk),
                            next_instalment=next_inst.get(s.pk), last_contact=contacts.get(s.pk)))
    return out


def summary(rows):
    totals = {'expected': ZERO, 'paid': ZERO, 'balance': ZERO, 'wallets': ZERO,
              'cleared': 0, 'part': 0, 'none': 0, 'students': 0, 'to_apply': 0, 'to_chase': 0}
    for r in rows:
        if r.state == 'nofees':
            continue
        totals['students'] += 1
        totals['expected'] += r.expected
        totals['paid'] += r.paid
        totals['balance'] += r.balance
        totals[r.state] += 1
        _text, _tone, action = r.next_step
        if action == 'apply':
            totals['to_apply'] += 1
        elif action in ('remind', 'follow'):
            totals['to_chase'] += 1
    seen = set()
    for r in rows:                                    # a family wallet counts once, however many children
        if r.wallet and r.wallet.pk not in seen:
            seen.add(r.wallet.pk)
            totals['wallets'] += r.wallet.balance
    totals['rate'] = round(100 * totals['paid'] / totals['expected']) if totals['expected'] else None
    return totals


def class_overview(classes, session, term, fees=None):
    """Per class: students, owed, collected, rate and how many owe — for the class tiles (only reads)."""
    from users.models import ENROLLED_STATUSES, Student
    students = list(Student.objects.filter(status__in=ENROLLED_STATUSES, class_assigned__in=classes))
    by_class = defaultdict(list)
    for r in standings(students, session, term, fees=fees, create_wallets=False):
        by_class[r.student.class_assigned_id].append(r)
    out = []
    for c in classes:
        t = summary(by_class.get(c.pk, []))
        out.append({'cls': c, **t, 'owing': t['part'] + t['none']})
    return out


# ─────────────────────────────────────────────────────────────────────────────
# Acting
# ─────────────────────────────────────────────────────────────────────────────

def _money(raw):
    try:
        amount = Decimal(str(raw).replace(',', '').strip())
    except Exception:                                     # noqa: BLE001
        raise DeskError('Enter an amount in naira, e.g. 25000.')
    if amount <= 0:
        raise DeskError('The amount must be more than ₦0.')
    return amount.quantize(Decimal('0.01'))


PAYMENT_METHOD = {'CASH': 'CASH', 'TRANSFER': 'BANK_TRANSFER', 'POS': 'POS', 'CHEQUE': 'CHEQUE'}


def fund_wallet(student, user, amount, method='CASH', reference=''):
    """Money received for the family (cash, transfer, POS…) goes into the family wallet. It is recorded as an
    approved payment too, so it counts in "collected today", the collection reports and the books. Returns the
    wallet transaction."""
    from finance.models import Payment
    from finance.views import _gen_ref, _get_family_wallet_for_student
    amount = _money(amount)
    label = dict(METHODS).get(method, 'Payment')
    wallet = _get_family_wallet_for_student(student)
    ref = (reference or '').strip()[:60]
    note = f'{label} received at the fee desk for {student.full_name}' + (f' (ref {ref})' if ref else '')
    with db_transaction.atomic():
        payment = Payment.objects.create(
            tenant_id=wallet.tenant_id, wallet=wallet, amount=amount, reference=_gen_ref('PMT'),
            method=PAYMENT_METHOD.get(method, 'CASH'), status=Payment.APPROVED, description=note[:300],
            approved_by=user, approved_at=timezone.now(), created_by=user)
        # The fee desk pays the fees itself (pay_from_wallet), so the payment is not split over the fees here
        return wallet.credit(amount, note, ref=_gen_ref('DESK'), performed_by=user, category='TOPUP',
                             related_payment=payment)


def pay_from_wallet(standing, user, amount=None, fee_id=None):
    """Pay this student's fees from the family wallet: everything owed (oldest due first) or one fee; part payments
    are allowed. Returns (transaction, [(fee, amount)])."""
    from finance.views import _gen_ref, _get_family_wallet_for_student
    student = standing.student
    lines = [l for l in standing.fees if l.balance > 0 and (fee_id is None or l.fee.pk == fee_id)]
    owed = sum((l.balance for l in lines), ZERO)
    if owed <= 0:
        raise DeskError('Nothing is owed on that.' if fee_id else f'{student.full_name} owes nothing this term.')
    with db_transaction.atomic():
        wallet = _get_family_wallet_for_student(student)
        wallet = type(wallet).objects.select_for_update().get(pk=wallet.pk)
        cap = min(owed, wallet.balance) if amount in (None, '') else min(_money(amount), owed)
        if cap <= 0:
            raise DeskError('The family wallet is empty. Take the payment into the wallet first.')
        if cap > wallet.balance:
            raise DeskError(f'The wallet has ₦{wallet.balance:,.2f}; that is less than ₦{cap:,.2f}.')
        names = ', '.join(l.fee.name for l in lines[:3]) + ('…' if len(lines) > 3 else '')
        txn = wallet.debit(cap, f'[Fee desk] {names} — {student.full_name}', ref=_gen_ref('DFEE'),
                           performed_by=user, category='FEE')
        left, done = cap, []
        now = timezone.now()
        for l in lines:
            if left <= 0:
                break
            pay = min(left, l.balance)
            fp, _ = FeePayment.objects.get_or_create(student=student, fee_structure=l.fee,
                                                     defaults={'balance_due': l.fee.amount})
            fp.amount_paid = (fp.amount_paid or ZERO) + pay
            fp.balance_due = max(ZERO, l.fee.amount - fp.amount_paid)
            fp.status = 'PAID' if fp.balance_due <= 0 else 'PARTIAL'
            fp.transaction, fp.paid_at = txn, now
            fp.save()
            done.append((l.fee, pay))
            left -= pay
        if standing.plan is not None:
            from finance.services.plans import record_instalment_payment
            record_instalment_payment(standing.plan, cap)
    from finance.models import AuditLog
    AuditLog.objects.create(performed_by=user, action='PAYMENT_APPROVE',
                            description=f'Fee desk: paid ₦{cap:,.2f} from the wallet for {student.full_name} '
                                        f'({", ".join(f.name for f, _ in done)})')
    return txn, done


def remind(standing, user):
    """Tell the parents what is owed: on the app (notification bell), by SMS and by email when the school has them.
    Noted as a follow-up so everyone sees it was done. Returns the channels used."""
    from notifications import services as notes
    s = standing.student
    school = getattr(s.tenant, 'name', '') or 'The school'
    bal = standing.balance
    if bal <= 0:
        raise DeskError(f'{s.full_name} owes nothing this term.')
    first = s.full_name.split(' ')[0].title()
    lines = '; '.join(f'{l.fee.name} ₦{l.balance:,.0f}' for l in standing.fees if l.balance > 0)
    text = (f'{school}: {first} has ₦{bal:,.0f} of school fees outstanding ({lines}). '
            f'Please pay into the family wallet on the app or at the school. Thank you.')
    used = []
    try:
        notes.to_family(s, 'payment', f'School fees: ₦{bal:,.0f} outstanding for {first}', body=text,
                        url='/finance/wallet/', icon='wallet2', actor=user,
                        dedupe=f'feedesk-remind-{s.pk}-{timezone.localdate():%Y%m%d}')
        used.append('the app')
    except Exception:                                     # noqa: BLE001 — a reminder still goes by SMS / email
        pass
    try:
        from communications.services import send_email, send_sms
        if s.parent_phone:
            ok, _ref = send_sms(s.parent_phone, text)
            if ok:
                used.append('SMS')
        if s.parent_email:
            ok, _ref = send_email(s.parent_email, f'{school}: school fees for {first}',
                                  f'<p>Dear {s.parent_name or "Parent/Guardian"},</p><p>{text}</p>', s)
            if ok:
                used.append('email')
    except Exception:                                     # noqa: BLE001
        pass
    DebtorContact.objects.create(tenant=s.tenant, student=s, method=DebtorContact.SMS, outcome=DebtorContact.OTHER,
                                 note=f'Reminder sent from the fee desk ({", ".join(used) or "nothing could be sent"}): '
                                      f'₦{bal:,.0f} outstanding.', contacted_by=user)
    return used


def follow_up(student, user, method, outcome, note='', promise_date=None, amount=None):
    return DebtorContact.objects.create(
        tenant=student.tenant, student=student,
        method=method if method in dict(DebtorContact.METHOD_CHOICES) else DebtorContact.CALL,
        outcome=outcome if outcome in dict(DebtorContact.OUTCOME_CHOICES) else DebtorContact.OTHER,
        promise_date=promise_date, amount_promised=_money(amount) if amount not in (None, '') else None,
        note=(note or '').strip()[:1000], contacted_by=user)


def recent_activity(standing, limit=6):
    """The family wallet's latest movements (money in and out)."""
    if not standing.wallet:
        return []
    return list(standing.wallet.transactions.order_by('-id')[:limit])


def week_ahead(standings_list, days=7):
    """Instalments and fees falling due in the coming week (for the reminder strip)."""
    today = timezone.localdate()
    soon = today + timedelta(days=days)
    out = []
    for r in standings_list:
        if r.next_instalment is not None and today <= r.next_instalment.due_date <= soon:
            out.append((r, r.next_instalment.due_date, r.next_instalment.balance))
    return sorted(out, key=lambda x: x[1])
