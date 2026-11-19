"""
General Settings (/settings/) is now its own tickable page in the School Settings section. An administrator whose
School Settings section was already unticked had every other page of it hidden but General Settings still open:
hide it for them too, as the super admin meant.
"""
from django.db import migrations

SECTION = {'platform_school:branding', 'platform_school:campuses', 'academics:manage_sessions',
           'academics:manage_terms'}
PAGE = 'school_settings:home'


def forwards(apps, schema_editor):
    MenuRule = apps.get_model('security', 'MenuRule')
    for rule in MenuRule._default_manager.filter(role='ADMIN', staff__isnull=False):
        hidden = list(rule.hidden or [])
        if SECTION <= set(hidden) and PAGE not in hidden:
            rule.hidden = hidden + [PAGE]
            rule.save(update_fields=['hidden'])


class Migration(migrations.Migration):

    dependencies = [('security', '0008_admin_limits')]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
