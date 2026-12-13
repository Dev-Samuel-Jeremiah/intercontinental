"""The Staff Queries badge on the menu: queries waiting for my reply, and replies waiting for my review."""


def query_counts(request):
    user = getattr(request, 'user', None)
    tenant = getattr(request, 'tenant', None)
    if not getattr(user, 'is_authenticated', False) or tenant is None or getattr(user, 'is_parent', False) \
            or getattr(user, 'is_student', False):
        return {}
    try:
        from .queries import menu_counts
        return {'query_pending': menu_counts(user, tenant)}
    except Exception:                                       # noqa: BLE001 — the menu never breaks a page
        return {}
