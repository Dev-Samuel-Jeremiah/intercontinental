from django import template

register = template.Library()


@register.inclusion_tag('taskdesk/_my_tasks_card.html', takes_context=True)
def my_tasks_card(context):
    """A staff dashboard card: the tasks given to this person that still need them (hidden when there are none)."""
    request = context.get('request')
    from taskdesk.models import TaskAssignment
    from taskdesk.services import staff_of
    staff = staff_of(getattr(request, 'user', None)) if request else None
    items = []
    if staff is not None:
        items = list(TaskAssignment.objects.filter(staff=staff).exclude(status__in=('DONE', 'SUBMITTED'))
                     .select_related('task').order_by('task__due_date', '-created_at')[:4])
    return {'items': items, 'request': request}
