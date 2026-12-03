from django.db import migrations


def normalize_absent_choice(apps, schema_editor):
    Order = apps.get_model('appfoodorder', 'Order')
    Order.objects.filter(choice_food=3).update(choice_food=0)


class Migration(migrations.Migration):
    dependencies = [
        ('appfoodorder', '0010_delete_surveycompletion'),
    ]

    operations = [
        migrations.RunPython(normalize_absent_choice, migrations.RunPython.noop),
    ]
