from django.contrib import admin

from .models import AppDevice


@admin.register(AppDevice)
class AppDeviceAdmin(admin.ModelAdmin):
    list_display = ('user', 'platform', 'app_version', 'device_name', 'active', 'last_seen')
    list_filter = ('platform', 'active', 'app_version')
    search_fields = ('user__username', 'user__first_name', 'user__last_name', 'device_name')
    readonly_fields = ('token', 'created_at', 'last_seen')
