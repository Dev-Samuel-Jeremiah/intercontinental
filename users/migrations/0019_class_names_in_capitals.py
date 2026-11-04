from django.db import migrations


def to_capitals(apps, schema_editor):
    """Class names, levels and arms in capital letters (new ones are saved that way). A class is left as it
    is if its capitalised name would clash with another class of the same school."""
    Class = apps.get_model('users', 'Class')
    for cls in Class._base_manager.all():
        name = ' '.join((cls.name or '').split()).upper()
        if name != cls.name and Class._base_manager.filter(tenant_id=cls.tenant_id, name=name).exclude(pk=cls.pk).exists():
            continue
        Class._base_manager.filter(pk=cls.pk).update(name=name, level=(cls.level or '').upper(), arm=(cls.arm or '').upper())


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0018_names_in_capitals'),
    ]

    operations = [
        migrations.RunPython(to_capitals, migrations.RunPython.noop),
    ]
