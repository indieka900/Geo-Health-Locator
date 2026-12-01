"""Replay an ambulance drive as live crew GPS, for demos and testing without a phone.

    DJANGO_DEBUG=1 python manage.py simulate_ambulance 85              # drive request #85
    DJANGO_DEBUG=1 python manage.py simulate_ambulance --demo          # newest dispatched demo ambulance
    options: --speed-kmh 40  --interval 4  --arrive (mark arrived at the end)

Drives the real road route from the hospital to the pickup (OSRM), writing one
AmbulanceLocation every --interval seconds exactly as driver mode would.
"""
import math
import os
import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from accounts.models import MedicalPersonel
from geo_health_app.models import AmbulanceLocation, Patient
from geo_health_app.routing import road_route


def haversine(a, b):
    r = math.radians
    dlat, dlng = r(b[0] - a[0]), r(b[1] - a[1])
    h = math.sin(dlat / 2) ** 2 + math.cos(r(a[0])) * math.cos(r(b[0])) * math.sin(dlng / 2) ** 2
    return 6371000 * 2 * math.atan2(math.sqrt(h), math.sqrt(1 - h))


def bearing(a, b):
    r = math.radians
    y = math.sin(r(b[1] - a[1])) * math.cos(r(b[0]))
    x = math.cos(r(a[0])) * math.sin(r(b[0])) - math.sin(r(a[0])) * math.cos(r(b[0])) * math.cos(r(b[1] - a[1]))
    return (math.degrees(math.atan2(y, x)) + 360) % 360


class Command(BaseCommand):
    help = 'Simulate live GPS for a dispatched ambulance along the real road route.'

    def add_arguments(self, parser):
        parser.add_argument('request_id', nargs='?', type=int)
        parser.add_argument('--demo', action='store_true', help='Use the most recently dispatched demo ambulance.')
        parser.add_argument('--speed-kmh', type=float, default=40)
        parser.add_argument('--interval', type=float, default=4)
        parser.add_argument('--arrive', action='store_true', help='Mark the request arrived when the drive ends.')

    def handle(self, *args, request_id=None, demo=False, speed_kmh=40, interval=4, arrive=False, **options):
        if not settings.DEBUG and not os.environ.get('GEOHEALTH_ALLOW_DEMO'):
            raise CommandError('Simulation is for development only (DEBUG off).')
        qs = Patient.objects.select_related('reported_to_hospital').filter(type_l='Ambulance', treatpatient__isnull=True)
        if demo:
            item = qs.filter(dispatch_status=Patient.DISPATCH_DISPATCHED, reported_to_hospital__hospital_name__endswith='(Demo)').order_by('-dispatched_at').first()
        else:
            item = qs.filter(pk=request_id).first()
        if item is None:
            raise CommandError('No matching ambulance request.')
        hospital = item.reported_to_hospital
        if not hospital or hospital.latitude is None or item.latitude is None:
            raise CommandError('The hospital and pickup both need coordinates.')
        if item.dispatch_status != Patient.DISPATCH_DISPATCHED:
            raise CommandError(f'Request #{item.pk} is "{item.dispatch_status}". Dispatch it first (clinic > Ambulance requests).')

        route = road_route({'lat': hospital.latitude, 'lng': hospital.longitude}, {'lat': item.latitude, 'lng': item.longitude})
        if route is None:
            raise CommandError('Road routing is unavailable right now; cannot simulate a road drive.')
        pts = route['coordinates']
        cumulative = [0.0]
        for a, b in zip(pts, pts[1:]):
            cumulative.append(cumulative[-1] + haversine(a, b))
        total, speed = cumulative[-1], speed_kmh / 3.6
        crew = MedicalPersonel.objects.filter(hospital=hospital, is_approved=True).select_related('user').first()
        Patient.objects.filter(pk=item.pk).update(driver=crew.user if crew else None)
        self.stdout.write(f'Driving request #{item.pk}: {total / 1000:.1f} km by road at {speed_kmh:.0f} km/h '
                          f'(~{total / speed / 60:.1f} min). Ctrl+C to stop.')

        travelled = 0.0
        try:
            while True:
                i = next((k for k, c in enumerate(cumulative) if c >= travelled), len(cumulative) - 1)
                i = max(i, 1)
                seg = cumulative[i] - cumulative[i - 1] or 1
                t = min(1.0, (travelled - cumulative[i - 1]) / seg)
                a, b = pts[i - 1], pts[i]
                lat, lng = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
                AmbulanceLocation.objects.create(
                    request=item, latitude=lat, longitude=lng, accuracy_m=8, heading=bearing(a, b),
                    speed_mps=speed, recorded_at=timezone.now(), shared_by=crew.user if crew else None,
                )
                self.stdout.write(f'  {travelled / 1000:5.2f} / {total / 1000:.2f} km')
                if travelled >= total:
                    break
                time.sleep(interval)
                item.refresh_from_db(fields=['dispatch_status'])
                if item.dispatch_status != Patient.DISPATCH_DISPATCHED:
                    self.stdout.write('Request is no longer dispatched; stopping.')
                    return
                travelled = min(total, travelled + speed * interval)
        except KeyboardInterrupt:
            self.stdout.write('Stopped.')
            return
        self.stdout.write(self.style.SUCCESS('Reached the pickup point.'))
        if arrive:
            Patient.objects.filter(pk=item.pk).update(dispatch_status=Patient.DISPATCH_ARRIVED, arrived_at=timezone.now(), status='Resolved')
            self.stdout.write('Marked arrived.')
