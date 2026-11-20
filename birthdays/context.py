"""How many birthdays today (the menu's badge), worked out once a day per school."""
from django.core.cache import cache
from django.utils import timezone


def today_count(request):
    user = getattr(request, 'user', None)
    tenant = getattr(request, 'tenant', None)
    if tenant is None or not getattr(user, 'is_authenticated', False) or \
            not (getattr(user, 'is_superuser', False) or getattr(user, 'is_staff_user', False)):
        return {}
    key = f'birthdays-today:{tenant.pk}:{timezone.localdate():%Y%m%d}'
    n = cache.get(key)
    if n is None:
        try:
            from .services import today_people
            n = len(today_people(tenant))
        except Exception:                                   # noqa: BLE001 — the menu never breaks a page
            n = 0
        cache.set(key, n, 3600)
    return {'birthdays_today': n}
