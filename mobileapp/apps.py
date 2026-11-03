from django.apps import AppConfig


class MobileappConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'mobileapp'
    verbose_name = 'Mobile app'

    def ready(self):
        from django.contrib.auth.signals import user_logged_out
        user_logged_out.connect(_stop_pushes_on_sign_out, dispatch_uid='mobileapp_sign_out')


def _stop_pushes_on_sign_out(sender, request=None, user=None, **kwargs):
    """Signing out of the app stops that phone's notifications until someone signs in again."""
    token = request.session.get('app_push_token') if request is not None and hasattr(request, 'session') else None
    if token:
        from .models import AppDevice
        AppDevice.objects.filter(token=token).update(active=False)
