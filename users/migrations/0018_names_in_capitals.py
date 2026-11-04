from django.db import migrations
from django.db.models.functions import Upper


def to_capitals(apps, schema_editor):
    """Every name already on record in capital letters (new ones are saved that way: users/models.py)."""
    for model, fields in (('Student', ('full_name', 'parent_name')), ('Staff', ('full_name',)),
                          ('Guardian', ('full_name',)), ('User', ('first_name', 'last_name'))):
        Model = apps.get_model('users', model)
        Model._base_manager.update(**{f: Upper(f) for f in fields})


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0017_account_profile'),
    ]

    operations = [
        migrations.RunPython(to_capitals, migrations.RunPython.noop),
    ]
