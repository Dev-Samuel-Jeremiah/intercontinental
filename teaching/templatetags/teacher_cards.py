"""Teacher dashboard cards: this week's lesson plans (with a one-tap Write), and the day-to-day tools."""
from django import template
from django.urls import NoReverseMatch, reverse

register = template.Library()


@register.inclusion_tag('teaching/_lesson_plans_card.html', takes_context=True)
def lesson_plans_card(context):
    request = context.get('request')
    staff = getattr(getattr(request, 'user', None), 'staff', None)
    if staff is None:
        return {}
    from academics.utils import get_active_term
    from curriculum.models import LessonNote, SchemeTopic
    from curriculum.services import current_week
    from users.models import StaffSubjectClass
    term = get_active_term()
    if term is None:
        return {}
    week = current_week(term) or 1
    pairs = list(StaffSubjectClass.objects.filter(staff=staff).select_related('subject', 'school_class')
                 .order_by('school_class__name', 'subject__name'))
    if not pairs:
        return {}
    plans = {(n.subject_id, n.school_class_id): n for n in LessonNote.objects.filter(
        teacher=staff, term=term, week=week, kind=LessonNote.PLAN).order_by('created_at')}
    topics = {}
    for t in (SchemeTopic.objects.filter(scheme__term=term, week=week,
                                         scheme__subject_id__in={p.subject_id for p in pairs},
                                         scheme__school_class_id__in={p.school_class_id for p in pairs})
              .select_related('scheme').order_by('order')):
        topics.setdefault((t.scheme.subject_id, t.scheme.school_class_id), t)
    rows = []
    for p in pairs:
        key = (p.subject_id, p.school_class_id)
        rows.append({'subject': p.subject, 'cls': p.school_class, 'note': plans.get(key), 'topic': topics.get(key)})
    done = sum(1 for r in rows if r['note'] and r['note'].status in (LessonNote.SUBMITTED, LessonNote.APPROVED))
    return {'show': True, 'rows': rows, 'week': week, 'term': term, 'done': done, 'total': len(rows)}


# The day-to-day tools on the teacher's dashboard: (page, icon, label, line under it, only for form teachers)
TOOLS = [
    ('teaching:mc_register', 'check2-square', "Today's register", '', True),
    ('timetable:teacher_timetable', 'calendar-week', 'My timetable', 'Today and the week', False),
    ('timetable:my_lessons', 'journal-bookmark', 'Lesson registers', 'Who is in each lesson', False),
    ('teaching:my_classes', 'pencil-square', 'Enter scores', 'Tests, CA and exams', False),
    ('curriculum:notes', 'journal-richtext', 'Lesson plans & notes', 'Write, submit, track', False),
    ('curriculum:homework', 'journal-check', 'Set homework', 'For your classes', False),
    ('classroom:meetings', 'camera-video', 'Online class', 'Post a Meet link', False),
    ('teaching:gradebooks', 'table', 'Gradebook', 'Marks for each task', False),
    ('teaching:behaviour', 'star', 'Behaviour points', 'Stars and concerns', False),
    ('teaching:mc_message', 'megaphone', 'Message parents', '', True),
    ('curriculum:schemes', 'map', 'Schemes of work', 'This term, week by week', False),
    ('teaching:resources', 'folder2-open', 'Resources', 'Your teaching files', False),
]


@register.inclusion_tag('teaching/_daily_tools_card.html', takes_context=True)
def daily_tools_card(context):
    request = context.get('request')
    staff = getattr(getattr(request, 'user', None), 'staff', None)
    if staff is None:
        return {}
    hidden = context.get('menu_hidden') or ()
    form = context.get('my_class')
    tools = [(name, icon, label, (form.name + (' parents' if name == 'teaching:mc_message' else '')) if needs_form and form
              else sub, bool(form) or not needs_form) for name, icon, label, sub, needs_form in TOOLS]
    out = []
    for name, icon, label, sub, ok in tools:
        if not ok or name in hidden:
            continue
        try:
            out.append({'url': reverse(name), 'icon': icon, 'label': label, 'sub': sub})
        except NoReverseMatch:
            continue
    return {'show': bool(out), 'tools': out}
