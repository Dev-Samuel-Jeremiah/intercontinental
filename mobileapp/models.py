"""
mobileapp/models.py
───────────────────
The phones that have the school's Android or iPhone app installed and signed in.

One row per push token. A token belongs to whoever last signed in on that phone,
so a family sharing one phone gets the notices of whoever is signed in now.
"""
from django.conf import settings
from django.db import models


class AppDevice(models.Model):
    ANDROID, IOS = 'android', 'ios'
    PLATFORMS = [(ANDROID, 'Android'), (IOS, 'iPhone / iPad')]

    tenant = models.ForeignKey('tenants.Tenant', on_delete=models.CASCADE, null=True, blank=True,
                               related_name='+', db_index=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='app_devices')
    token = models.CharField(max_length=512, unique=True, help_text='Firebase Cloud Messaging token.')
    platform = models.CharField(max_length=10, choices=PLATFORMS)
    app_version = models.CharField(max_length=20, blank=True)
    device_name = models.CharField(max_length=120, blank=True)
    active = models.BooleanField(default=True, help_text='Off after sign-out or when Firebase says the '
                                                         'app was removed from the phone.')
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-last_seen']
        verbose_name = 'App device'
        indexes = [models.Index(fields=['tenant', 'active'])]

    def __str__(self):
        return f'{self.user} — {self.get_platform_display()}'
