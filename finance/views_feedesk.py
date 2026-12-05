"""
The Fee Desk (Finance › Fees & Billing): pick a class, see who is defaulting, part-paid or cleared and what to do
next; open a student to take money into the family wallet, pay fees from it, remind the parents or note a call.
"""
from datetime import date
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from academics.models import AcademicSession, Term
from academics.utils import get_active_session, get_active_term
from users.models import ENROLLED_STATUSES, Class, Student

from . import fee_desk as desk
from .views import _require_finance_staff


def _can_move_money(user):
    from security.access import allowed
    return allowed(user, 'can_approve_payments')


def _period(request):
    data = request.GET if request.method == 'GET' else request.POST
    session = AcademicSession.objects.filter(pk=data.get('session') or 0).first() or get_active_session()
    term = Term.objects.filter(pk=data.get('term') or 0).first() or get_active_term()
    return session, term


def _my_students(request):
    """Students this person may handle on the desk: everyone, or their section's (a section's own staff)."""
    from results.sections import section_class_ids
    mine = section_class_ids(request.user)
    return Student.objects.all() if mine is None else Student.objects.filter(class_assigned_id__in=mine)


def _class_of(request):
    data = request.GET if request.method == 'GET' else request.POST
    raw = data.get('class') or ''
    from results.sections import limit_classes
    return limit_classes(request.user, Class.objects.all()).filter(pk=raw).first() if str(raw).isdigit() else None


def _back(request, student=None):
    """Back to the class on the fee desk (and the student's window open again)."""
    q = {k: request.POST.get(k) for k in ('class', 'session', 'term') if request.POST.get(k)}
    if student is not None:
        q.setdefault('class', student.class_assigned_id or '')
        q['open'] = student.pk
    return redirect(reverse('finance:fee_desk') + ('?' + urlencode(q) if q else ''))


@login_required
@_require_finance_staff
def fee_desk(request):
    session, term = _period(request)
    cls = _class_of(request)
    from results.sections import limit_classes
    classes = list(limit_classes(request.user, Class.objects.all()).order_by('name'))     # a section's own
    ctx = {'session': session, 'term': term, 'cls': cls, 'classes': classes,
           'sessions': AcademicSession.objects.order_by('-name'),
           'terms': Term.objects.filter(session=session).order_by('start_date', 'id') if session else Term.objects.none(),
           'can_move_money': _can_move_money(request.user), 'methods': desk.METHODS,
           'open': request.GET.get('open') or ''}
    fees, scope = desk.fees_and_scope(session, term)
    ctx['fee_scope'] = scope
    if cls is None:
        tiles = desk.class_overview(classes, session, term, fees=fees)
        school = {'expected': sum(t['expected'] for t in tiles), 'paid': sum(t['paid'] for t in tiles),
                  'balance': sum(t['balance'] for t in tiles), 'owing': sum(t['owing'] for t in tiles),
                  'students': sum(t['students'] for t in tiles)}
        school['rate'] = round(100 * school['paid'] / school['expected']) if school['expected'] else None
        return render(request, 'finance/fee_desk.html', {**ctx, 'tiles': tiles, 'school': school})
    students = Student.objects.filter(class_assigned=cls, status__in=ENROLLED_STATUSES).order_by('full_name')
    rows = desk.standings(students, session, term, fees=fees)
    if request.GET.get('format') in ('xlsx', 'csv'):
        from analytics.export import respond
        head = ['Student', 'Admission no.', 'Parent', 'Parent phone', 'Fees due (₦)', 'Paid (₦)', 'Balance (₦)',
                'Family wallet (₦)', 'Status', 'Next step']
        data = [[r.student.full_name, r.student.admission_number, r.student.parent_name or '',
                 r.student.parent_phone or '', float(r.expected), float(r.paid), float(r.balance),
                 float(r.wallet_balance), {'cleared': 'Cleared', 'part': 'Part-paid', 'none': 'Nothing paid',
                                           'nofees': 'No fees'}[r.state], r.next_step[0]] for r in rows]
        return respond(request.GET['format'], f'Fees {cls.name} {term or ""}', head, data, request.tenant.name)
    return render(request, 'finance/fee_desk.html', {
        **ctx, 'rows': rows, 't': desk.summary(rows), 'due_soon': desk.week_ahead(rows)})


@login_required
@_require_finance_staff
def fee_desk_student(request, pk):
    """The window that opens for one student."""
    from results.sections import section_class_ids
    mine = section_class_ids(request.user)
    student = get_object_or_404(Student.objects.select_related('class_assigned')
                                .filter(**({'class_assigned_id__in': mine} if mine is not None else {})), pk=pk)
    session, term = _period(request)
    fees, _scope = desk.fees_and_scope(session, term)
    standing = desk.standings([student], session, term, fees=fees)[0]
    siblings = []
    if student.parent_email:
        others = list(Student.objects.filter(parent_email=student.parent_email, status__in=ENROLLED_STATUSES)
                      .exclude(pk=student.pk).select_related('class_assigned'))
        siblings = desk.standings(others, session, term, fees=fees)
    return render(request, 'finance/_fee_desk_student.html', {
        'r': standing, 'session': session, 'term': term, 'siblings': siblings,
        'activity': desk.recent_activity(standing), 'methods': desk.METHODS,
        'can_move_money': _can_move_money(request.user), 'today': date.today(),
        'contact_methods': desk.DebtorContact.METHOD_CHOICES, 'outcomes': desk.DebtorContact.OUTCOME_CHOICES})


@login_required
@_require_finance_staff
@require_POST
def fee_desk_act(request):
    """fund (take money into the wallet, and pay the fees with it), pay (from the wallet: all owed or one fee),
    remind, follow (note a call)."""
    student = get_object_or_404(_my_students(request), pk=request.POST.get('student'))
    session, term = _period(request)
    action = request.POST.get('action')
    if action in ('fund', 'pay') and not _can_move_money(request.user):
        messages.error(request, 'Only staff allowed to take payments can do that. Ask an administrator to give you '
                                '"Approve payments" on Roles & Permissions.')
        return _back(request, student)
    try:
        if action == 'fund':
            txn = desk.fund_wallet(student, request.user, request.POST.get('amount'),
                                   request.POST.get('method') or 'CASH', request.POST.get('reference') or '')
            text = f'₦{txn.amount:,.2f} received into the family wallet.'
            if request.POST.get('apply'):
                standing = desk.standings([student], session, term, fees=desk.fees_and_scope(session, term)[0])[0]
                if standing.balance > 0:
                    pay_txn, done = desk.pay_from_wallet(standing, request.user, amount=txn.amount)
                    text += f' ₦{pay_txn.amount:,.2f} paid towards: ' + ', '.join(f.name for f, _ in done) + '.'
            messages.success(request, text)
        elif action == 'pay':
            standing = desk.standings([student], session, term, fees=desk.fees_and_scope(session, term)[0])[0]
            fee_id = int(request.POST['fee']) if str(request.POST.get('fee') or '').isdigit() else None
            txn, done = desk.pay_from_wallet(standing, request.user, amount=request.POST.get('amount') or None,
                                             fee_id=fee_id)
            messages.success(request, f'₦{txn.amount:,.2f} paid from the family wallet for {student.full_name}: '
                                      + ', '.join(f'{f.name} ₦{a:,.0f}' for f, a in done) + '.')
        elif action == 'remind':
            standing = desk.standings([student], session, term, fees=desk.fees_and_scope(session, term)[0])[0]
            used = desk.remind(standing, request.user)
            messages.success(request, f"{student.full_name}'s parents were reminded" +
                             (f' by {", ".join(used)}.' if used else ' (noted; no phone, email or app account to '
                                                                     'send to).'))
        elif action == 'follow':
            raw = request.POST.get('promise_date') or ''
            try:
                promise = date.fromisoformat(raw) if raw else None
            except ValueError:
                promise = None
            desk.follow_up(student, request.user, request.POST.get('method'), request.POST.get('outcome'),
                           request.POST.get('note'), promise, request.POST.get('amount_promised'))
            messages.success(request, f'Follow-up noted for {student.full_name}.')
        else:
            messages.error(request, 'Unknown action.')
    except (desk.DeskError, ValueError) as problem:
        messages.error(request, str(problem))
    return _back(request, student)


@login_required
@_require_finance_staff
@require_POST
def fee_desk_bulk(request):
    """For the students ticked: pay what the wallet can, or remind the parents."""
    session, term = _period(request)
    ids = [int(x) for x in request.POST.getlist('students') if str(x).isdigit()]
    students = list(_my_students(request).filter(pk__in=ids).select_related('class_assigned'))
    action = request.POST.get('action')
    if not students:
        messages.error(request, 'Tick at least one student.')
        return _back(request)
    if action == 'pay':
        if not _can_move_money(request.user):
            messages.error(request, 'Only staff allowed to take payments can pay from wallets.')
            return _back(request)
        paid, total = 0, 0
        for s in students:                                # one at a time: brothers and sisters share a wallet
            standing = desk.standings([s], session, term, fees=desk.fees_and_scope(session, term)[0])[0]
            if standing.balance > 0 and standing.wallet_balance > 0:
                try:
                    txn, _done = desk.pay_from_wallet(standing, request.user)
                    paid, total = paid + 1, total + txn.amount
                except desk.DeskError:
                    continue
        messages.success(request, f'Paid ₦{total:,.2f} from family wallets for {paid} student{"s" if paid != 1 else ""}.'
                         if paid else 'None of the students ticked had money in their family wallet to pay with.')
    elif action == 'remind':
        sent = 0
        for standing in desk.standings(students, session, term, fees=desk.fees_and_scope(session, term)[0]):
            if standing.balance > 0:
                try:
                    desk.remind(standing, request.user)
                    sent += 1
                except desk.DeskError:
                    continue
        messages.success(request, f'Reminders sent to the parents of {sent} student{"s" if sent != 1 else ""}.')
    else:
        messages.error(request, 'Unknown action.')
    return _back(request)
