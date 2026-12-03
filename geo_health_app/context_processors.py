"""Cache-busting version for our own CSS/JS: templates use `{% static 'css/x.css' %}?v={{ ASSET_V }}`.

The value is the newest modification time of the site's CSS and JS, so editing any of them
changes the URL and browsers fetch the new file instead of serving a stale cached copy.
Recomputed on every request in DEBUG (a few stat calls); computed once in production.
"""
from pathlib import Path

from django.conf import settings

_ASSET_DIRS = ('css', 'js')
_cached = None


def _newest_mtime():
    root = Path(settings.BASE_DIR) / 'static'
    newest = 0
    for folder in _ASSET_DIRS:
        for path in (root / folder).glob('*.*'):
            if path.suffix in ('.css', '.js'):
                newest = max(newest, int(path.stat().st_mtime))
    return newest or 1


def asset_version(request):
    global _cached
    if settings.DEBUG or _cached is None:
        _cached = _newest_mtime()
    return {'ASSET_V': _cached}
