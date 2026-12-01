from django.db import migrations, models
import django.db.models.deletion


def backfill_hospital_links(apps, schema_editor):
    hospital_model = apps.get_model('accounts', 'Hospital')
    disease_model = apps.get_model('geo_health_app', 'Disease')
    database = schema_editor.connection.alias
    hospitals = {}
    for hospital_id, hospital_name in hospital_model.objects.using(database).values_list(
        'pk', 'hospital_name',
    ):
        normalized_name = ' '.join(hospital_name.split()).casefold()
        hospitals.setdefault(normalized_name, []).append(hospital_id)

    diseases = (
        disease_model.objects.using(database)
        .filter(reported_to_hospital__isnull=True)
        .exclude(reported_to='')
        .values_list('pk', 'reported_to')
    )
    for disease_id, hospital_name in diseases.iterator():
        normalized_name = ' '.join(hospital_name.split()).casefold()
        matching_hospitals = hospitals.get(normalized_name, [])
        if len(matching_hospitals) == 1:
            disease_model.objects.using(database).filter(pk=disease_id).update(
                reported_to_hospital_id=matching_hospitals[0],
            )


class Migration(migrations.Migration):
    dependencies = [
        ('accounts', '0008_medicalpersonel_hospital'),
        ('geo_health_app', '0007_safe_patient_and_hospital_records'),
    ]

    operations = [
        migrations.AddField(
            model_name='disease',
            name='reported_to_hospital',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='community_submissions',
                to='accounts.hospital',
            ),
        ),
        migrations.RunPython(backfill_hospital_links, migrations.RunPython.noop),
    ]
