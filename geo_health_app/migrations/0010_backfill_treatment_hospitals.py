from django.db import migrations


def backfill_treatment_hospitals(apps, schema_editor):
    hospital_model = apps.get_model('accounts', 'Hospital')
    treatment_model = apps.get_model('geo_health_app', 'TreatPatient')
    database = schema_editor.connection.alias
    hospitals = {}
    for hospital_id, hospital_name in hospital_model.objects.using(database).values_list(
        'pk', 'hospital_name',
    ):
        normalized_name = ' '.join(hospital_name.split()).casefold()
        hospitals.setdefault(normalized_name, []).append(hospital_id)

    occupied_numbers = set(
        treatment_model.objects.using(database)
        .filter(hospital__isnull=False)
        .values_list('hospital_id', 'ip_op_number')
    )
    treatments = (
        treatment_model.objects.using(database)
        .filter(hospital__isnull=True)
        .values_list(
            'pk',
            'disease_ptr__reported_to_hospital_id',
            'disease_ptr__reported_to',
            'ip_op_number',
        )
    )
    unresolved_ids = []
    conflicting_ids = []
    for treatment_id, hospital_id, hospital_name, op_number in treatments.iterator():
        if hospital_id is None and hospital_name:
            normalized_name = ' '.join(hospital_name.split()).casefold()
            matches = hospitals.get(normalized_name, [])
            if len(matches) == 1:
                hospital_id = matches[0]
        if hospital_id is None:
            unresolved_ids.append(treatment_id)
            continue
        number_key = (hospital_id, op_number)
        # Preserve legacy duplicates for manual review instead of violating the scoped uniqueness rule.
        if number_key in occupied_numbers:
            conflicting_ids.append(treatment_id)
            continue
        treatment_model.objects.using(database).filter(pk=treatment_id).update(
            hospital_id=hospital_id,
        )
        occupied_numbers.add(number_key)

    if unresolved_ids:
        print(f'Treatments left without a hospital: {unresolved_ids}')
    if conflicting_ids:
        print(f'Treatments skipped for OP / IP number conflicts: {conflicting_ids}')


class Migration(migrations.Migration):
    dependencies = [
        ('geo_health_app', '0009_hospital_scoped_op_ip_number'),
    ]

    operations = [
        migrations.RunPython(backfill_treatment_hospitals, migrations.RunPython.noop),
    ]
