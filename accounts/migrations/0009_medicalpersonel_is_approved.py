from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('accounts', '0008_medicalpersonel_hospital'),
    ]

    operations = [
        migrations.AddField(
            model_name='medicalpersonel',
            name='is_approved',
            field=models.BooleanField(
                default=False,
                verbose_name='approved for clinical access',
            ),
        ),
    ]
