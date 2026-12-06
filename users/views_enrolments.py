"""The section switch for a child in two sections, and linking / unlinking their records."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import enrolments
from .models import Student
from .views_profile import can_manage


def _back(request, default='dashboard:router'):
    nxt = request.POST.get('next') or request.META.get('HTTP_REFERER') or ''
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()},
                                               require_https=request.is_secure()):
        return redirect(nxt)
    return redirect(default)


@login_required
@require_POST
def switch(request):
    """A child switches to another of their sections."""
    if not getattr(request.user, 'is_student', False):
        return _back(request)
    own = request.user.student
    chosen = enrolments.pick(own, request.POST.get('student')) if own else None
    if chosen is None:
        messages.error(request, 'Choose one of your own sections.')
        return _back(request)
    request.session[enrolments.SESSION_KEY] = chosen.pk
    messages.success(request, f'Now showing {enrolments.label(chosen)}.')
    return _back(request)


@login_required
@require_POST
def unlink(request, pk):
    if not can_manage(request.user):
        messages.error(request, 'Only the school office can change this.')
        return _back(request)
    student = get_object_or_404(Student, pk=pk)
    enrolments.unlink(student)
    messages.success(request, f'{student.full_name} ({student.admission_number}) is no longer linked to another section.')
    return _back(request)
