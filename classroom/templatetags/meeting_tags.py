from datetime import timedelta

from django import template
from django.utils import timezone

register = template.Library()


@register.inclusion_tag('classroom/_meetings_card.html', takes_context=True)
def online_classes_card(context):
    """A dashboard card listing the next online classes (live ones first, with a Join button).
    Teachers see the ones they set; students and parents the ones for them. Hidden when there are none."""
    from classroom.models import OnlineMeeting
    from classroom.views_meetings import meetings_for
    request = context.get('request')
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return {'items': []}
    now = timezone.now()
    horizon = now + timedelta(days=7)
    host = not (getattr(user, 'is_student', False) or getattr(user, 'is_parent', False))
    if host:
        items = list(OnlineMeeting.objects.filter(created_by=user, cancelled=False, starts_at__lte=horizon,
                                                  starts_at__gte=now - timedelta(hours=6))
                     .prefetch_related('classes').order_by('starts_at'))
    else:
        items = meetings_for(user)[0]
    items = [m for m in items if m.ends_at >= now and m.starts_at <= horizon]
    items.sort(key=lambda m: (m.state != 'live', m.starts_at))
    return {'items': items[:4], 'more': max(0, len(items) - 4), 'host': host,
            'parent': getattr(user, 'is_parent', False)}
