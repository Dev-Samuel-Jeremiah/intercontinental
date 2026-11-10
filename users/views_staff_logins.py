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
    })
