"""Everyone given the Administrator role gets a full administrator account (see Staff.sync_admin_account), and
Django's is_staff (the Django admin) is kept for the super admin only."""
from django.db import migrations


def forwards(apps, schema_editor):
    Staff = apps.get_model('users', 'Staff')
    User = apps.get_model('users', 'User')
    super_admins = set(User.objects.filter(is_superuser=True, is_staff=True).values_list('pk', flat=True))
    admin_ids = set(Staff.objects.filter(role='ADMIN').values_list('user_id', flat=True)) - super_admins
    User.objects.filter(pk__in=admin_ids).update(is_superuser=True, is_staff=False, is_staff_user=True)
    # Staff created on the old Create Staff page were given is_staff by mistake: only the super admin keeps it
    User.objects.filter(is_staff=True, is_superuser=False).update(is_staff=False)


class Migration(migrations.Migration):
    dependencies = [('users', '0022_staff_left_on')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
