"""
maintenance/models.py
─────────────────────
One switch for the whole site. While it is on, everyone except super admins sees the
"under maintenance" pop-up instead of the site. Only super admins (superusers who can open the
Django admin) can turn it on or off,
from the Django admin home page.
"""
from django.conf import settings
from django.db import models

DEFAULT_MESSAGE = ('The site is down for maintenance at the moment. We are making improvements and will be '
                   'back shortly. If you need help urgently, please contact the developer.')


class MaintenanceMode(models.Model):
    is_on = models.BooleanField('Maintenance mode is on', default=False)
    title = models.CharField(max_length=120, default='We’ll be back soon')
    message = models.TextField(default=DEFAULT_MESSAGE)
    contact_name = models.CharField('Developer’s name', max_length=120, blank=True, default='The developer')
    contact_phone = models.CharField('Developer’s phone / WhatsApp', max_length=40, blank=True)
    contact_email = models.EmailField('Developer’s email', blank=True)
    turned_on_at = models.DateTimeField(null=True, blank=True)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Maintenance mode'
        verbose_name_plural = 'Maintenance mode'

    def __str__(self):
        return 'Maintenance mode: ON' if self.is_on else 'Maintenance mode: off'

    def save(self, *args, **kwargs):
        self.pk = 1                                   # only ever one row
        super().save(*args, **kwargs)
        from . import services
        services.forget()
