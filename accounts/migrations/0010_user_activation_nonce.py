from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('accounts', '0009_medicalpersonel_is_approved'),
    ]

    operations = [
        migrations.AddField(
            model_name='user',
            name='activation_nonce',
            field=models.CharField(blank=True, max_length=64, null=True, verbose_name='activation nonce'),
        ),
    ]
