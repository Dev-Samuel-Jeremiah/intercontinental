"""
My Class: shortcuts that open each page on the form teacher's own class, choosing between form classes, and a
message to the class's parents (and students).
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse

from . import my_class as mc

TARGETS = {
    'register': lambda c, t: reverse('users:mark_attendance', args=[c.pk]),
    'attendance': lambda c, t: reverse('users:view_attendance', args=[c.pk]),
    'students': lambda c, t: reverse('teaching:my_class', args=[c.pk]),
    'results': lambda c, t: reverse('results:batch_results') + (
        f'?class={c.pk}&term={t.pk}&session={t.session_id}' if t else f'?class={c.pk}'),
    'remarks': lambda c, t: reverse('teaching:remarks') + f'?class={c.pk}',
    'behaviour': lambda c, t: reverse('teaching:behaviour') + f'?class={c.pk}',
    'homework': lambda c, t: reverse('curriculum:homework'),
    'timetable': lambda c, t: reverse('timetable:index') + f'?class_id={c.pk}',
    'print': lambda c, t: reverse('users:class_register') + f'?class={c.pk}',
}


def _no_class(request):
    messages.info(request, 'My Class is for form teachers. An administrator makes you the form teacher of a class '
                           'under Classes.')
    return redirect('dashboard:router')


@login_required
def go(request, where):
    """Open `where` on my form class."""
    from academics.utils import get_active_term
    cls = mc.current(request)
    if cls is None or where not in TARGETS:
        return _no_class(request)
    return redirect(TARGETS[where](cls, get_active_term()))


@login_required
def choose(request, class_id):
    """Switch My Class to another of my form classes."""
    classes = mc.form_classes(request.user)
    cls = next((c for c in classes if c.pk == class_id), None)
    if cls is None:
        return _no_class(request)
    request.session[mc.SESSION_KEY] = cls.pk
    messages.success(request, f'My Class is now {cls.name}.')
    back = request.GET.get('next') or ''
    return redirect(back if back.startswith('/') and not back.startswith('//') else
                    reverse('teaching:class_dashboard_for', args=[cls.pk]))


@login_required
def message_parents(request):
    """Send a notice to the parents of my class (and, if chosen, the students): their notification bell and the
    school's phone app."""
    from notifications import services as notes
    from notifications.models import Notification
    cls = mc.current(request)
    if cls is None:
        return _no_class(request)
    if request.method == 'POST':
        title = (request.POST.get('title') or '').strip()[:160]
        body = (request.POST.get('body') or '').strip()[:300]
        if not title:
            messages.error(request, 'Write a short title for the message.')
        else:
            sent = []
            url = reverse('users:parent_dashboard')
            notes.notify(request.tenant, 'message', title, Notification.CLASS_PARENTS, school_class=cls, body=body,
                         url=url, actor=request.user, admin_feed=False)
            sent.append('parents')
            if request.POST.get('students'):
                notes.notify(request.tenant, 'message', title, Notification.CLASS_STUDENTS, school_class=cls,
                             body=body, url=reverse('dashboard:router'), actor=request.user, admin_feed=False)
                sent.append('students')
            messages.success(request, f'Message sent to the {" and ".join(sent)} of {cls.name}.')
            return redirect('teaching:mc_message')
    sent = (Notification.objects.filter(tenant=request.tenant, school_class=cls, actor=request.user, kind='message',
                                        audience__in=(Notification.CLASS_PARENTS, Notification.CLASS_STUDENTS))
            .order_by('-created_at')[:12])
    return render(request, 'teaching/myclass_message.html', {'cls': cls, 'sent': sent})
