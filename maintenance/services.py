"""Reading and changing the maintenance switch. The state is cached briefly so every page does not ask
the database; changing it clears the cache at once."""
from django.core.cache import cache
from django.utils import timezone

KEY = 'maintenance-mode-v1'
TTL = 15            # seconds: other server processes notice within this time even without a shared cache


def is_super_admin(user):
    """The developer's account: a superuser who can use the Django admin. (School administrators are
    superusers too in this app, but cannot open the Django admin, so they are closed out like everyone.)"""
    return bool(getattr(user, 'is_authenticated', False) and user.is_active and user.is_superuser and user.is_staff)


def current():
    from .models import MaintenanceMode
    obj, _ = MaintenanceMode.objects.get_or_create(pk=1)
    return obj


def is_on():
    state = cache.get(KEY)
    if state is None:
        from django.db import DatabaseError
        from .models import MaintenanceMode
        try:
            state = MaintenanceMode.objects.filter(pk=1, is_on=True).exists()
        except DatabaseError:                         # the table is not there yet (before migrate)
            return False
        cache.set(KEY, state, TTL)
    return state


def forget():
    cache.delete(KEY)


def switch(on, user=None, request=None, **details):
    obj = current()
    for field in ('title', 'message', 'contact_name', 'contact_phone', 'contact_email'):
        if field in details and details[field] is not None:
            value = ' '.join(str(details[field]).split()) if field != 'message' else str(details[field]).strip()
            setattr(obj, field, value[:obj._meta.get_field(field).max_length or 2000] if value else
                    obj._meta.get_field(field).get_default())
    if on and not obj.is_on:
        obj.turned_on_at = timezone.now()
    obj.is_on = bool(on)
    obj.changed_by = user if getattr(user, 'is_authenticated', False) else None
    obj.save()
    try:
        from security import services as svc
        svc.log_event('MAINTENANCE', f'Maintenance mode turned {"ON" if on else "off"}', request=request, user=user,
                      category='ADMIN')
    except Exception:                                  # the switch must work even if the audit trail does not
        pass
    return obj
