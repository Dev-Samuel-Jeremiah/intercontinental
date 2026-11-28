"""
The accountant's dashboard: money in and out, what is owed and by whom, and what is waiting for the accounts office.
Built on the same figures as the rest of finance (approved payments, paid expenses, the term's billing).
"""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

from .accounts import expenses_by_category, expenses_total, income_by_method, income_total, petty_cash_balance
from lms_project import dates as _d

ZERO = Decimal('0')


def _sum(qs, field='amount'):
    return qs.aggregate(t=Sum(field))['t'] or ZERO


def _month_start(d):
    return d.replace(day=1)


def accounts(tenant):
    from analytics import metrics
    from finance.models import BankLine, Expense, Payment, PaymentPlanInstallment, Refund, TopUpRequest
    now = timezone.localtime()
    today = now.date()
    week_start = today - timedelta(days=today.weekday())
    month_start = _month_start(today)
    session, term = metrics.active_period(tenant)
    term_start = term.start_date if term and term.start_date else month_start
    approved = Payment.objects.filter(tenant=tenant, status=Payment.APPROVED)

    # Money in
    today_qs = approved.filter(**_d.on_days('created_at', today))
    collected = {
        'today': _sum(today_qs), 'today_n': today_qs.count(),
        'week': _sum(approved.filter(**_d.since('created_at', week_start))),
        'month': _sum(approved.filter(**_d.since('created_at', month_start))),
        'term': income_total(tenant, term_start, today),
    }
    # Fees this term
    fees = metrics.fee_position(tenant)

    # Waiting for the accounts office
    pending_pay = Payment.objects.filter(tenant=tenant, status=Payment.PENDING).select_related('wallet__student')
    pending = {
        'payments': pending_pay.count(), 'payments_amount': _sum(pending_pay),
        'topups': TopUpRequest.objects.filter(tenant=tenant, status='PENDING').count(),
        'expenses': Expense.objects.filter(tenant=tenant, status=Expense.PENDING).count(),
        'expenses_amount': _sum(Expense.objects.filter(tenant=tenant, status=Expense.PENDING)),
        'refunds': Refund.objects.filter(tenant=tenant, status=Refund.REQUESTED).count(),
        'bank': BankLine.objects.filter(tenant=tenant, status=BankLine.UNMATCHED).count(),
    }
    pending['total'] = pending['payments'] + pending['topups'] + pending['expenses'] + pending['refunds']

    # Cash position this term
    spent = expenses_total(tenant, term_start, today)
    cash = {'income': collected['term'], 'spent': spent, 'net': collected['term'] - spent,
            'petty': petty_cash_balance(tenant)}

    # Daily collections, 30 days
    start30 = today - timedelta(days=29)
    by_day = defaultdict(lambda: ZERO)
    for amount, at in approved.filter(**_d.since('created_at', start30)).values_list('amount', 'created_at'):
        by_day[timezone.localtime(at).date()] += amount
    days = [start30 + timedelta(days=i) for i in range(30)]
    daily = [{'day': d.strftime('%d %b'), 'amount': float(by_day[d])} for d in days]
    for i, row in enumerate(daily):
        window = daily[max(0, i - 6):i + 1]
        row['avg'] = round(sum(r['amount'] for r in window) / len(window), 2)

    # Income vs expenses, 6 months
    months = []
    m = _month_start(today)
    for _ in range(6):
        months.append(m)
        m = _month_start(m - timedelta(days=1))
    months.reverse()
    paid_exp = Expense.objects.filter(tenant=tenant, status=Expense.PAID)
    monthly = []
    for i, ms in enumerate(months):
        me = months[i + 1] - timedelta(days=1) if i + 1 < len(months) else today
        inc = _sum(approved.filter(**_d.on_days('created_at', ms, me)))
        exp = _sum(paid_exp.filter(spent_on__gte=ms, spent_on__lte=me))
        monthly.append({'month': ms.strftime('%b %Y'), 'income': float(inc), 'expenses': float(exp), 'net': float(inc - exp)})

    # Who owes most this term
    billings, _t = metrics._billings(tenant)
    owing = sorted((b for b in billings if b.balance > 0), key=lambda b: -b.balance)
    debtors = [{'student': b.student, 'balance': b.balance, 'due': b.amount_due, 'paid': b.paid} for b in owing[:10]]

    overdue_installments = PaymentPlanInstallment.objects.filter(
        tenant=tenant, due_date__lt=today, paid_at__isnull=True).select_related('plan__student')
    return {
        'today': today, 'term': term, 'session': session, 'collected': collected, 'fees': fees, 'pending': pending,
        'cash': cash, 'daily': daily, 'monthly': monthly,
        'by_class': sorted(metrics.collection_by_class(tenant), key=lambda r: (r['rate'] if r['rate'] is not None else 0)),
        'ageing': [{'label': b['label'], 'amount': float(b['amount']), 'families': b['families']} for b in metrics.debt_ageing(tenant)],
        'methods': [{'label': r['label'], 'total': float(r['total'])} for r in income_by_method(tenant, term_start, today)],
        'spending': [{'category': r['category'] or 'Other', 'total': float(r['total'])} for r in expenses_by_category(tenant, term_start, today)],
        'debtors': debtors, 'debtor_count': fees.get('debtors', 0),
        'pending_payments': pending_pay.order_by('created_at')[:8],
        'pending_expenses': Expense.objects.filter(tenant=tenant, status=Expense.PENDING).select_related('category').order_by('spent_on')[:6],
        'pending_refunds': Refund.objects.filter(tenant=tenant, status=Refund.REQUESTED).select_related('student')[:6],
        'recent': approved.select_related('wallet__student').order_by('-created_at')[:8],
        'overdue_installments': overdue_installments.count(),
        'overdue_amount': sum((i.amount - i.amount_paid for i in overdue_installments), ZERO),
    }
