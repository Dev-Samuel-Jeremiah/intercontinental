from django import template
from django.utils import timezone

register = template.Library()


@register.inclusion_tag('quality/_hod_card.html', takes_context=True)
def hod_card(context):
    """On a head of department's dashboard: their review queue (and how old it is), with a link to the HOD desk."""
    from curriculum.models import LessonNote
    from quality import services as svc
    request = context.get('request')
    user = getattr(request, 'user', None)
    if request is None or not svc.is_hod(user):
        return {}
    me = svc.staff_of(user)
    depts = list(svc.hod_departments(me))
    _teachers, subjects = svc.department_teachers(depts)
    waiting = list(LessonNote.objects.filter(subject_id__in=subjects, status=LessonNote.SUBMITTED).exclude(teacher=me)
                   .values_list('submitted_at', flat=True))
    cfg = svc.settings_for(request.tenant)
    now = timezone.now()
    overdue = sum(1 for s in waiting if s and (now - s).total_seconds() / 3600 > cfg.review_target_hours)
    return {'show': True, 'depts': depts, 'waiting': len(waiting), 'overdue': overdue, 'target': cfg.review_target_hours}
