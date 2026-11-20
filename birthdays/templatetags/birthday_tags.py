from django import template
from django.utils import timezone

register = template.Library()


@register.inclusion_tag('birthdays/_staff_card.html', takes_context=True)
def birthdays_card(context):
    """A staff dashboard card: today's birthdays (colleagues, and students — a teacher's own classes first),
    and a celebration when it is the viewer's own birthday. Hidden when there is nobody to celebrate."""
    from birthdays import services as svc
    from birthdays.models import Wish
    request = context.get('request')
    user = getattr(request, 'user', None)
    if request is None or not svc.can_wish(user):
        return {'people': []}
    tenant, today = request.tenant, timezone.localdate()
    svc.announce(tenant, today)
    people = svc.today_people(tenant, today)
    mine = svc.my_classes(user)
    me = getattr(user, 'staff', None)
    own = next((p for p in people if p['kind'] == 'staff' and me is not None and p['id'] == me.pk), None)
    others = [p for p in people if p is not own]
    if mine:                                       # a teacher: colleagues, then their students, then the rest
        others.sort(key=lambda p: (p['kind'] != 'staff', not (p['kind'] == 'student' and p['obj'].class_assigned_id in mine)))
    wished = {(w['staff_id'], w['student_id']) for w in Wish.objects.filter(author=user, year=today.year)
              .values('staff_id', 'student_id')}
    for p in others:
        p['self'] = False
        p['wished'] = ((p['id'], None) if p['kind'] == 'staff' else (None, p['id'])) in wished
    return {'people': others[:8], 'more': max(0, len(others) - 8), 'own': own,
            'own_wishes': Wish.objects.filter(staff=me, year=today.year).count() if own else 0, 'request': request}


@register.inclusion_tag('birthdays/_celebrate.html', takes_context=True)
def birthday_celebration(context, student):
    """For a student (their dashboard) or their parents: the wishes from teachers around the child's birthday."""
    from birthdays import services as svc
    if student is None:
        return {}
    day = svc.current_birthday('student', student)
    if day is None:
        return {}
    wishes = list(svc.wishes_for('student', student, day.year))
    return {'student': student, 'day': day, 'is_today': day == timezone.localdate(), 'wishes': wishes,
            'age': day.year - student.date_of_birth.year if student.date_of_birth else None,
            'request': context.get('request')}
