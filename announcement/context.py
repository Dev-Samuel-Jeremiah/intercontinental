"""Every portal page: the number of unread announcements (sidebar badge) and the newest unread urgent one (banner).
Also releases announcements whose send-later time has come. Cheap: cached for a minute per person."""
import logging


def announcements(request):
    user, tenant = getattr(request, 'user', None), getattr(request, 'tenant', None)
    if tenant is None or not getattr(user, 'is_authenticated', False):
        return {}
    try:
        from . import services as svc
        svc.release_due(tenant)
        n, urgent = svc.badge(user, tenant)
        return {'ann_unread': n, 'ann_urgent': urgent}
    except Exception:                                   # a badge must never break a page
        logging.getLogger(__name__).exception('Announcement badge failed')
        return {}
