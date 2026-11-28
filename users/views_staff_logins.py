"""Staff Logins: usernames and office-issued passwords of every staff member. School administrators only."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from . import staff_logins as svc
from .models import Staff


@login_required
def staff_logins(request):
    if not request.user.is_superuser:
        messages.error(request, 'Only a school administrator can see staff login details.')
        return redirect('dashboard:router')
    tenant = request.tenant
    if request.method == 'POST':
        one = request.POST.get('staff_id')
        ids = [one] if one else request.POST.getlist('pick')
        ids = [i for i in ids if i and str(i).isdigit()]
        must_change = request.POST.get('must_change') == '1'
        done = svc.issue_many(tenant, ids, by=request.user, request=request, must_change=must_change)
        if not done:
            messages.error(request, 'Choose at least one staff member (administrator accounts are reset from '
                                    'their own profile).')
        elif len(done) == 1:
            s, password = done[0]
            messages.success(request, f'New password for {s.full_name} ({s.user.username}): {password}'
                                      + (' (they will choose their own when they sign in)' if must_change else ''))
        else:
            messages.success(request, f'New passwords issued for {len(done)} staff. They are shown in the list below.')
        back = request.POST.get('back') or ''
        return redirect(f'{request.path}?{back}' if back else request.path)
    q, role = request.GET.get('q', '').strip()[:80], request.GET.get('role', '')
    role = role if role in dict(Staff.ROLE_CHOICES) else ''
    rows = svc.rows(tenant, q, role)
    every = svc.rows(tenant) if (q or role) else rows
    return render(request, 'users/staff_logins.html', {
        'rows': rows, 'q': q, 'role': role, 'roles': Staff.ROLE_CHOICES,
        'counts': {'all': len(every), 'on_record': sum(1 for r in every if r['password']),
                   'hidden': sum(1 for r in every if not r['password']),
                   'never': sum(1 for r in every if not r['user'].last_login)},
        'back': request.GET.urlencode(),
        # For the search box's suggestions as you type (names, usernames, emails and roles only)
        'people': [{'n': r['staff'].full_name, 'u': r['user'].username, 'e': r['user'].email or '',
                    'r': r['staff'].get_role_display()} for r in every],
        'removed': Staff.everyone.filter(tenant=tenant, left_on__isnull=False).select_related('user').order_by('-left_on'),
    })


# ── Editing and removing staff ───────────────────────────────────────────────

def _staff_or_404(request, staff_id, include_left=False):
    from django.shortcuts import get_object_or_404
    manager = Staff.everyone if include_left else Staff.objects
    return get_object_or_404(manager.select_related('user'), pk=staff_id, tenant=request.tenant)


@login_required
def edit_staff(request, staff_id):
    from . import staff_admin as admin
    if not admin.can_manage(request.user):
        messages.error(request, 'Only a school administrator can edit staff.')
        return redirect('dashboard:router')
    staff = _staff_or_404(request, staff_id)
    phone = ''
    try:
        from hr.models import StaffRecord
        rec = StaffRecord.objects.filter(staff=staff).first()
        phone = rec.phone if rec else ''
    except Exception:                                       # noqa: BLE001
        pass
    if request.method == 'POST':
        try:
            admin.save_details(staff, request.POST, by=request.user, request=request)
        except admin.StaffAdminError as problem:
            messages.error(request, str(problem))
            return render(request, 'users/staff_edit.html', {'staff': staff, 'data': request.POST,
                                                             'roles': Staff.ROLE_CHOICES})
        messages.success(request, f'{staff.full_name}\'s details are saved.')
        return redirect('users:staff_logins')
    return render(request, 'users/staff_edit.html', {
        'staff': staff, 'roles': Staff.ROLE_CHOICES,
        'data': {'full_name': staff.full_name, 'role': staff.role, 'username': staff.user.username,
                 'email': staff.user.email, 'phone': phone},
    })


@login_required
def remove_staff(request, staff_id):
    """Confirm, then remove (records kept) or delete permanently."""
    from . import staff_admin as admin
    if not admin.can_manage(request.user):
        messages.error(request, 'Only a school administrator can remove staff.')
        return redirect('dashboard:router')
    staff = _staff_or_404(request, staff_id, include_left=True)
    if request.method == 'POST':
        action = request.POST.get('action')
        try:
            if action == 'remove':
                admin.remove(staff, by=request.user, request=request)
                messages.success(request, f'{staff.full_name} has been removed. Their account is closed and their '
                                          'records are kept. You can bring them back under Removed staff.')
            elif action == 'delete':
                name = admin.delete_forever(staff, request.POST.get('confirm_username'), by=request.user,
                                            request=request)
                messages.success(request, f'{name} and all their records were deleted permanently.')
            elif action == 'restore':
                admin.restore(staff, by=request.user, request=request)
                messages.success(request, f'{staff.full_name} is back on the staff list and can sign in again. '
                                          'Give them their classes again under Who Teaches What.')
            return redirect('users:staff_logins')
        except admin.StaffAdminError as problem:
            messages.error(request, str(problem))
    return render(request, 'users/staff_remove.html', {'staff': staff, 'history': admin.history(staff)})


@login_required
def bulk_remove_staff(request):
    """Several staff at once, chosen on Staff Logins: confirm, then remove them (records kept) or delete them
    permanently (typing DELETE). Administrator accounts and your own are never included."""
    from . import staff_admin as admin
    if not admin.can_manage(request.user):
        messages.error(request, 'Only a school administrator can remove staff.')
        return redirect('dashboard:router')
    ids = [int(i) for i in request.POST.getlist('pick') if str(i).isdigit()]
    chosen = [s for s in Staff.everyone.filter(tenant=request.tenant, pk__in=ids).select_related('user')
              .order_by('full_name') if s.user_id != request.user.pk and not s.user.is_superuser]
    action = request.POST.get('action')
    if action in ('remove', 'delete') and chosen:
        done, problems = [], []
        if action == 'delete' and (request.POST.get('confirm') or '').strip().upper() != 'DELETE':
            messages.error(request, 'Nothing was deleted. Type DELETE in the box to confirm deleting permanently.')
        else:
            for s in chosen:
                try:
                    if action == 'remove':
                        if s.left_on:
                            continue
                        admin.remove(s, by=request.user, request=request)
                    else:
                        admin.delete_forever(s, s.user.username, by=request.user, request=request)
                    done.append(s.full_name)
                except admin.StaffAdminError as problem:
                    problems.append(f'{s.full_name}: {problem}')
            n = len(done)
            if n:
                messages.success(request, (f'{n} staff member{"s" if n != 1 else ""} removed. Their accounts are '
                                           'closed and their records kept.') if action == 'remove' else
                                 f'{n} staff member{"s" if n != 1 else ""} and all their records deleted permanently.')
            for p in problems:
                messages.error(request, p)
            return redirect('users:staff_logins')
    if not chosen:
        messages.error(request, 'Tick the staff you want to remove or delete first (administrator accounts and '
                                'your own cannot be chosen).')
        return redirect('users:staff_logins')
    return render(request, 'users/staff_bulk_remove.html', {
        'chosen': [(s, admin.history(s)) for s in chosen]})
