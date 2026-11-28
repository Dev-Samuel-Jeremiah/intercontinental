"""
My Class: everything a form teacher does for their own class, from one sidebar section. The class chosen (when a
teacher has more than one form class) is remembered for the session.
"""
from users.models import Class

SESSION_KEY = 'my_class_id'


def form_classes(user):
    staff = getattr(user, 'staff', None)
    if staff is None:
        return []
    return list(Class.objects.filter(form_teachers=staff).order_by('name'))


def current(request):
    """The form class this teacher is working on (the one they chose, or their first)."""
    classes = getattr(request, '_my_form_classes', None)
    if classes is None:
        classes = request._my_form_classes = form_classes(request.user)
    if not classes:
        return None
    chosen = request.session.get(SESSION_KEY)
    return next((c for c in classes if c.pk == chosen), classes[0])


def context(request):
    """{{ my_class }} and {{ my_form_classes }} for the sidebar: only for signed-in staff who are form teachers."""
    user = getattr(request, 'user', None)
    if not (user and user.is_authenticated and getattr(user, 'is_staff_user', False)) or user.is_student \
            or user.is_parent:
        return {}
    try:
        cls = current(request)
    except Exception:                                   # never break a page for the menu
        return {}
    return {'my_class': cls, 'my_form_classes': request._my_form_classes} if cls else {}
