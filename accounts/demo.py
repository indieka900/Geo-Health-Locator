"""Demo-account shortcuts for the sign-in pages. Development only: returns nothing unless DEBUG is on."""
import os

from django.conf import settings

from accounts.models import MedicalPersonel, User

DEMO_DOMAIN = 'demo.geohealth.test'
DEFAULT_PASSWORD = 'GeoHealthDemo#2026'  # same default as `manage.py seed_demo`

DESCRIPTIONS = {
    'demo.medic.voi': 'Voi hospital · dispatch ambulances, insights',
    'demo.medic.wundanyi': 'Wundanyi hospital · second hospital',
    'demo.medic.pending': 'Awaiting approval · sign-in is refused',
    'demo.member': 'Ambulance waiting + one almost there',
    'demo.member2': 'Ambulance on the way · live tracking',
}


def demo_accounts(kind):
    """kind: 'medical' or 'community'. Only demo users that exist in this database are returned."""
    if not settings.DEBUG:
        return []
    role = 'Medical Personel' if kind == 'medical' else 'Community Member'
    password = os.environ.get('GEOHEALTH_DEMO_PASSWORD', DEFAULT_PASSWORD)
    users = User.objects.filter(email__endswith='@' + DEMO_DOMAIN, role=role, is_active=True).order_by('email')
    medics = {m['user_id']: m for m in MedicalPersonel.objects.filter(user__in=users).values('user_id', 'kmdb_number', 'is_approved')}
    kmdb = {uid: m['kmdb_number'] for uid, m in medics.items()}
    pending = {uid for uid, m in medics.items() if not m['is_approved']}
    users = sorted(users, key=lambda u: (u.pk in pending, u.email))  # approved first
    return [{
        'name': f'{u.first_name} {u.last_name}'.strip() or u.username,
        'email': u.email,
        'kmdb': kmdb.get(u.pk, ''),
        'password': password,
        'note': DESCRIPTIONS.get(u.username, ''),
        'pending': u.pk in pending,
    } for u in users]
