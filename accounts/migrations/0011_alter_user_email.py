from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('accounts', '0010_user_activation_nonce'),
    ]

    operations = [
        migrations.AlterField(
            model_name='user',
            name='email',
            field=models.EmailField(
                error_messages={'unique': 'We could not create an account with those details.'},
                max_length=254,
                unique=True,
                verbose_name='email',
            ),
        ),
    ]
