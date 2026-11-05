"""The maintenance switch on the Django admin home page. Superusers only."""
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from django.views.decorators.http import require_POST

from . import services


@require_POST
def _toggle(request):
    if not services.is_super_admin(request.user):
        raise PermissionDenied
    turn_on = request.POST.get('state') == 'on'
    services.switch(turn_on, user=request.user, request=request,
                    title=request.POST.get('title'), message=request.POST.get('message'),
                    contact_name=request.POST.get('contact_name'), contact_phone=request.POST.get('contact_phone'),
                    contact_email=request.POST.get('contact_email'))
    if turn_on:
        messages.warning(request, 'Maintenance mode is ON. Everyone except you (super admins) now sees the maintenance '
                                  'message. Turn it off here when you are done.')
    else:
        messages.success(request, 'Maintenance mode is off. The site is open to everyone again.')
    return redirect('admin:index')


toggle = admin.site.admin_view(_toggle)


def preview(request):
    """What visitors see, for the superuser to check (admin only)."""
    from django.shortcuts import render
    if not services.is_super_admin(request.user):
        raise PermissionDenied
    return render(request, 'maintenance/page.html', {'m': services.current(), 'preview': True})


preview = admin.site.admin_view(preview)
