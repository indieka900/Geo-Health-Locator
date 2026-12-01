"""Road routing through an OSRM server (public demo by default, self-hosted later).

Point ROUTING_BASE_URL at your own OSRM (e.g. http://localhost:5000) to keep patient
locations on your own infrastructure. Results are cached so repeated polls from the
tracker don't hit the router. Any failure returns None and callers fall back to an
estimated line, so a routing outage never breaks the tracker.
"""
import json
import logging
import urllib.error
import urllib.request

from django.conf import settings
from django.core.cache import cache

log = logging.getLogger(__name__)

DEFAULT_BASE_URL = 'https://router.project-osrm.org'
USER_AGENT = 'GeoHealthLocator/1.0 (+ambulance-routing)'


def _round(value, places=4):
    # ~11 m: GPS jitter inside this box reuses the cached route.
    return round(float(value), places)


def road_route(origin, destination):
    """Fastest driving route on real roads.

    origin/destination: {'lat': float, 'lng': float}
    returns {'coordinates': [[lat, lng], ...], 'distance_m': float, 'duration_s': float, 'source': 'osrm'} or None
    """
    if not getattr(settings, 'ROUTING_ENABLED', True):
        return None
    try:
        o = (_round(origin['lat']), _round(origin['lng']))
        d = (_round(destination['lat']), _round(destination['lng']))
    except (KeyError, TypeError, ValueError):
        return None
    key = f'route:v1:{o[0]},{o[1]}:{d[0]},{d[1]}'
    cached = cache.get(key)
    if cached is not None:
        return cached or None  # {} marks a recent failure

    base = getattr(settings, 'ROUTING_BASE_URL', DEFAULT_BASE_URL).rstrip('/')
    url = f'{base}/route/v1/driving/{o[1]},{o[0]};{d[1]},{d[0]}?overview=full&geometries=geojson&alternatives=false&steps=false'
    try:
        request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT, 'Accept': 'application/json'})
        with urllib.request.urlopen(request, timeout=getattr(settings, 'ROUTING_TIMEOUT', 6)) as response:
            payload = json.load(response)
        if payload.get('code') != 'Ok' or not payload.get('routes'):
            raise ValueError(payload.get('code', 'no route'))
        best = payload['routes'][0]
        result = {
            'coordinates': [[lat, lng] for lng, lat in best['geometry']['coordinates']],
            'distance_m': best['distance'],
            'duration_s': best['duration'],
            'source': 'osrm',
        }
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError, OSError) as error:
        log.warning('Road routing failed (%s); using estimated line.', error)
        cache.set(key, {}, 60)  # back off for a minute
        return None
    cache.set(key, result, 60 * 60 * 6)
    return result
