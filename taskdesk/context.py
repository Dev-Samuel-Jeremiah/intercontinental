"""The task counts on the menu: open tasks for a member of staff, reports waiting for a reviewer."""


def counts(request):
    user = getattr(request, 'user', None)
    if not getattr(user, 'is_authenticated', False) or getattr(user, 'is_parent', False) \
            or getattr(user, 'is_student', False) or getattr(request, 'tenant', None) is None:
        return {}
    try:
        from .services import my_counts
        c = my_counts(user)
    except Exception:                                       # noqa: BLE001 — the menu never breaks a page
        return {}
    return {'task_mine': c['mine'], 'task_review': c['review']}
