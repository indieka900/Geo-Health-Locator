"""Demo accounts and data for trying every Geo Health feature locally.

    DJANGO_DEBUG=1 python manage.py seed_demo            # create or refresh
    DJANGO_DEBUG=1 python manage.py seed_demo --reset    # wipe demo rows first

Only touches rows it owns: hospitals named "... (Demo)" and users whose email ends in
@demo.geohealth.test. Real hospitals and accounts are never modified.
Re-running refreshes the live ambulance so the tracker always has one on the way.
Accounts and the shared password are listed in DEMO_ACCOUNTS.md at the project root.
"""
import os
import random
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import Administrator, CommunityMember, Hospital, MedicalPersonel, User
from geo_health_app.models import Disease, Patient, TreatPatient

DEMO_DOMAIN = 'demo.geohealth.test'
DEFAULT_PASSWORD = 'GeoHealthDemo#2026'

# Approximate real locations in Taita Taveta County (south of the equator).
HOSPITALS = [
    {'name': 'Voi Referral Hospital (Demo)', 'lat': -3.3961, 'lng': 38.5561,
     'villages': [(-3.3720, 38.5790), (-3.4250, 38.5310), (-3.3600, 38.5200)]},
    {'name': 'Wundanyi Health Centre (Demo)', 'lat': -3.3986, 'lng': 38.3644,
     'villages': [(-3.4210, 38.3480), (-3.3770, 38.3900), (-3.4400, 38.3920)]},
]

ACCOUNTS = [
    # key, username, first, last, role, extra
    ('admin', 'demo.admin', 'Amina', 'Admin', 'Administrator', {}),
    ('medic_voi', 'demo.medic.voi', 'Daniel', 'Mwakio', 'Medical Personel', {'hospital': 0, 'kmdb': 'DEMO-KMDB-001', 'approved': True}),
    ('medic_wundanyi', 'demo.medic.wundanyi', 'Grace', 'Wanjala', 'Medical Personel', {'hospital': 1, 'kmdb': 'DEMO-KMDB-002', 'approved': True}),
    ('medic_pending', 'demo.medic.pending', 'Peter', 'Mghanga', 'Medical Personel', {'hospital': 0, 'kmdb': 'DEMO-KMDB-003', 'approved': False}),
    ('member', 'demo.member', 'Mary', 'Mwasi', 'Community Member', {}),
    ('member2', 'demo.member2', 'Joseph', 'Kirigha', 'Community Member', {}),
]

SYMPTOMS = [
    'Fever and joint pain for three days', 'Persistent dry cough at night', 'Diarrhoea and vomiting since morning',
    'Headache, stiff neck and sensitivity to light', 'Child with high fever and rash', 'Chest pain when breathing',
    'Swollen leg after a fall', 'Dizziness and blurred vision', 'Painful urination and lower back pain',
]
NOTES = {
    Disease.STATUS_REVIEWING: ['Please come in for a malaria test.', 'A nurse will call you this afternoon.', 'Bring the child to the outpatient clinic tomorrow at 8am.'],
    Disease.STATUS_RESOLVED: ['Results normal. Rest and drink plenty of fluids.', 'Treated at the clinic. Follow up in one week.', ''],
}


def jitter(lat, lng, spread=0.012):
    return lat + random.uniform(-spread, spread), lng + random.uniform(-spread, spread)


class Command(BaseCommand):
    help = 'Create demo accounts and data (demo hospitals, reports, ambulances, treatments).'

    def add_arguments(self, parser):
        parser.add_argument('--reset', action='store_true', help='Delete existing demo rows before seeding.')

    def handle(self, *args, reset=False, **options):
        if not settings.DEBUG and not os.environ.get('GEOHEALTH_ALLOW_DEMO'):
            raise CommandError('Refusing to seed demo data with DEBUG off. Set GEOHEALTH_ALLOW_DEMO=1 to override.')
        random.seed(2026)
        password = os.environ.get('GEOHEALTH_DEMO_PASSWORD', DEFAULT_PASSWORD)
        with transaction.atomic():
            if reset:
                self.reset()
            hospitals = [self.hospital(h) for h in HOSPITALS]
            users = {key: self.account(key, username, first, last, role, extra, hospitals, password)
                     for key, username, first, last, role, extra in ACCOUNTS}
            if not Disease.objects.filter(reporter=users['member'], patient__isnull=True).exists():
                self.reports(hospitals, users)
                self.treatments(hospitals, users)
            self.ambulances(hospitals, users)
        self.stdout.write(self.style.SUCCESS('Demo data ready. Sign-in details are in DEMO_ACCOUNTS.md.'))
        for key, username, *_ in ACCOUNTS:
            self.stdout.write(f'  {key:<15} {username}@{DEMO_DOMAIN}')

    # ---------- helpers ----------
    def reset(self):
        demo_users = User.objects.filter(email__iendswith='@' + DEMO_DOMAIN)
        demo_hospitals = Hospital.objects.filter(hospital_name__endswith='(Demo)')
        TreatPatient.objects.filter(hospital__in=demo_hospitals).delete()
        Disease.objects.filter(reported_to_hospital__in=demo_hospitals).delete()
        Disease.objects.filter(reporter__in=demo_users).delete()
        demo_users.delete()
        demo_hospitals.delete()
        self.stdout.write('Removed previous demo rows.')

    def hospital(self, spec):
        hospital, _ = Hospital.objects.update_or_create(
            hospital_name=spec['name'], defaults={'latitude': spec['lat'], 'longitude': spec['lng']},
        )
        return hospital

    def account(self, key, username, first, last, role, extra, hospitals, password):
        email = f'{username}@{DEMO_DOMAIN}'
        user = User.objects.filter(email=email).first()
        if user is None:
            user = User.objects.create_user(
                email=email, username=username, password=password, role=role,
                first_name=first, last_name=last, identification=random.randint(20000000, 39999999),
                county='Taita Taveta', is_active=True,
            )
        user.first_name, user.last_name, user.role, user.is_active = first, last, role, True
        user.activation_nonce = None
        user.set_password(password)
        if key == 'admin':
            user.is_admin = user.is_staff = True
        user.save()
        if role == 'Administrator':
            Administrator.objects.get_or_create(user=user)
        elif role == 'Community Member':
            CommunityMember.objects.get_or_create(user=user)
        else:
            MedicalPersonel.objects.update_or_create(user=user, defaults={
                'kmdb_number': extra['kmdb'], 'hospital': hospitals[extra['hospital']], 'is_approved': extra['approved'],
            })
        return user

    def backdate(self, obj, when, **fields):
        Disease.objects.filter(pk=obj.pk).update(reported_at=when, **fields)

    def reports(self, hospitals, users):
        now = timezone.now()
        reporters = [users['member'], users['member2']]
        for h_index, (hospital, spec) in enumerate(zip(hospitals, HOSPITALS)):
            for i in range(16):
                village = spec['villages'][0 if i % 3 else random.randrange(len(spec['villages']))]
                lat, lng = jitter(*village)
                status = random.choices([Disease.STATUS_RECEIVED, Disease.STATUS_REVIEWING, Disease.STATUS_RESOLVED], [3, 3, 4])[0]
                report = Disease.objects.create(
                    reported_to=hospital.hospital_name, reported_to_hospital=hospital,
                    symptoms=random.choice(SYMPTOMS), latitude=lat, longitude=lng,
                )
                report.reporter.add(reporters[(i + h_index) % 2])
                when = now - timedelta(days=random.randint(0, 13), hours=random.randint(0, 20), minutes=random.randint(0, 59))
                self.backdate(report, when, status=status,
                              status_note=random.choice(NOTES.get(status, [''])),
                              status_updated_at=when + timedelta(hours=3) if status != Disease.STATUS_RECEIVED else None)

    def treatments(self, hospitals, users):
        now = timezone.now()
        names = ['Halima Mwakio', 'John Mwakesi', 'Esther Wakio', 'Samuel Kombo', 'Lucy Mshai', 'Kevin Mwandawiro', 'Ann Wawuda', 'Brian Mlughu']
        for h_index, hospital in enumerate(hospitals):
            medic = users['medic_voi' if h_index == 0 else 'medic_wundanyi']
            for i, name in enumerate(names):
                lab = random.choice(['Malaria rapid test', 'Full blood count', 'Urinalysis', '', 'Blood sugar'])
                treatment = TreatPatient.objects.create(
                    full_name=name, age=random.randint(3, 78), ip_op_number=5000 + h_index * 100 + i,
                    hospital=hospital, reported_to=hospital.hospital_name, reported_to_hospital=hospital, type_l='Disease',
                    height=random.randint(95, 185), bp_reading=random.randint(100, 150), glucose_level=round(random.uniform(4, 9), 1),
                    weight_reading=random.randint(15, 92), temperature_reading=round(random.uniform(36.2, 39.4), 1),
                    symptoms=random.choice(SYMPTOMS), prescribe_lab_test=lab,
                    lab_test_results=('Negative' if lab and i % 3 == 0 else None),
                    drug_prescription=('Paracetamol 500mg, 3 times a day for 3 days' if i % 2 == 0 else None),
                    treatment_status=random.choice(['Treated', 'Treated', 'In Progress', 'Not Treated']),
                )
                treatment.reporter.add(medic)
                self.backdate(treatment, now - timedelta(days=random.randint(0, 12), hours=random.randint(1, 20)))

    def ambulances(self, hospitals, users):
        """Five ambulance requests covering every tracker state. Refreshed on every run."""
        now = timezone.now()
        Patient.objects.filter(reported_to_hospital__in=hospitals, type_l='Ambulance', treatpatient__isnull=True).delete()
        voi, wundanyi = hospitals
        v_spec, w_spec = HOSPITALS
        scenarios = [
            # hospital, village, reporter, patient, situation, dispatch status, requested mins ago, dispatched mins ago, ETA
            (voi, v_spec['villages'][0], users['member2'], 'Joseph Kirigha', 'Father collapsed and is breathing slowly', Patient.DISPATCH_DISPATCHED, 6, 4, 14),
            (voi, v_spec['villages'][1], users['member'], 'Mary Mwasi', 'Pregnant, contractions every 5 minutes', Patient.DISPATCH_REQUESTED, 3, None, None),
            (wundanyi, w_spec['villages'][1], users['member'], 'Baraka Mwasi', 'Child with a deep cut on the leg', Patient.DISPATCH_DISPATCHED, 12, 9, 10),
            (wundanyi, w_spec['villages'][0], users['member2'], 'Rose Kirigha', 'Fell from a ladder, cannot stand', Patient.DISPATCH_ARRIVED, 180, 170, 18),
            (voi, v_spec['villages'][2], users['member2'], 'Ali Mwangeka', 'Severe stomach pain, now feeling better', Patient.DISPATCH_CANCELLED, 600, None, None),
        ]
        for hospital, village, reporter, name, situation, dispatch, req_ago, disp_ago, eta in scenarios:
            lat, lng = jitter(*village, spread=0.004)
            patient = Patient.objects.create(
                type_l='Ambulance', full_name=name, age=random.randint(6, 70), health_situation=situation,
                symptoms=situation, reported_to=hospital.hospital_name, reported_to_hospital=hospital, latitude=lat, longitude=lng,
            )
            patient.reporter.add(reporter)
            dispatched_at = now - timedelta(minutes=disp_ago) if disp_ago is not None else None
            status = {Patient.DISPATCH_REQUESTED: Disease.STATUS_RECEIVED, Patient.DISPATCH_DISPATCHED: Disease.STATUS_REVIEWING}.get(dispatch, Disease.STATUS_RESOLVED)
            note = f'Ambulance dispatched, estimated arrival in {eta} minutes.' if dispatched_at else ''
            Patient.objects.filter(pk=patient.pk).update(
                reported_at=now - timedelta(minutes=req_ago), dispatch_status=dispatch, dispatched_at=dispatched_at,
                eta_minutes=eta, arrived_at=(dispatched_at + timedelta(minutes=eta)) if dispatch == Patient.DISPATCH_ARRIVED else None,
                status=status, status_note=note, status_updated_at=dispatched_at,
            )
