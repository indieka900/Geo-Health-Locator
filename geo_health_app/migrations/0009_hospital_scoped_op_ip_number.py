from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('geo_health_app', '0008_link_community_submissions_to_hospitals'),
    ]

    operations = [
        migrations.AlterField(
            model_name='treatpatient',
            name='ip_op_number',
            field=models.IntegerField(verbose_name='OP Number'),
        ),
        migrations.AddConstraint(
            model_name='treatpatient',
            constraint=models.UniqueConstraint(
                fields=('hospital', 'ip_op_number'),
                name='unique_hospital_ip_op_number',
            ),
        ),
    ]
