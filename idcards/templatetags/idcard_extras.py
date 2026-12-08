from django import template

register = template.Library()


@register.filter
def id_session(student):
    """The session printed on a learner's ID card: their own, else the school's current session."""
    if getattr(student, 'current_session_id', None):
        return student.current_session
    from academics.utils import get_active_session
    return get_active_session() or ''


@register.filter
def id_term(student):
    """The term on the card: the school's current term (the learner's own field as a fallback)."""
    from academics.utils import get_active_term
    term = get_active_term()
    return term.name if term else (student.current_term or '')


@register.filter
def id_sections(student):
    """[(section name, class name)] for every section the child attends (one entry for most children)."""
    from results.sections import section_of
    from users.enrolments import group
    out = []
    for rec in group(student) or [student]:
        sec = section_of(rec.class_assigned) if rec.class_assigned_id else None
        out.append((sec.name if sec else '', rec.class_assigned.name if rec.class_assigned_id else ''))
    return out
