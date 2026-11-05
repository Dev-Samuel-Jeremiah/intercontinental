from django.contrib import admin

from .models import MaintenanceMode


@admin.register(MaintenanceMode)
class MaintenanceModeAdmin(admin.ModelAdmin):
    list_display = ('__str__', 'turned_on_at', 'changed_by', 'updated_at')
    fields = ('is_on', 'title', 'message', 'contact_name', 'contact_phone', 'contact_email')

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser and request.user.is_staff

    has_change_permission = has_view_permission

    def has_add_permission(self, request):
        return request.user.is_superuser and request.user.is_staff and not MaintenanceMode.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        from django.utils import timezone
        if obj.is_on and 'is_on' in form.changed_data:
            obj.turned_on_at = timezone.now()
        obj.changed_by = request.user
        super().save_model(request, obj, form, change)
