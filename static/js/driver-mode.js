// Driver mode: the ambulance crew's phone shares GPS fixes for one dispatched request.
(() => {
  const root = document.querySelector('[data-driver]');
  if (!root) return;
  const $ = (s) => root.querySelector(s);
  const assets = window.GH_TRACK_ASSETS || {};
  const data = JSON.parse(document.getElementById('driver-data').textContent);
  const csrf = (document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/) || [])[1] || document.querySelector('[name=csrfmiddlewaretoken]')?.value;
  const SEND_EVERY_MS = 4000;

  const pickup = data.pickup;
  const hospital = data.hospital && data.hospital.lat !== undefined ? data.hospital : null;
  const start = hospital || pickup;
  const map = L.map('driver-map', { zoomControl: false }).setView([start.lat, start.lng], 14);
  L.control.zoom({ position: 'topright' }).addTo(map);
  window.GHMap.tiles(map);
  const casing = L.polyline([], { color: '#fff', weight: 13, lineCap: 'round', lineJoin: 'round' }).addTo(map);
  const line = L.polyline([], { className: 'route-line', weight: 7, lineCap: 'round', lineJoin: 'round' }).addTo(map);
  if (pickup) L.marker([pickup.lat, pickup.lng], { icon: L.icon({ iconUrl: assets.pickup, iconSize: [40, 50], iconAnchor: [20, 48] }), title: 'Pickup' }).addTo(map);
  if (hospital) L.marker([hospital.lat, hospital.lng], { icon: L.icon({ iconUrl: assets.hospital, iconSize: [32, 40], iconAnchor: [16, 38] }), title: hospital.name }).addTo(map);
  const van = L.marker([start.lat, start.lng], {
    icon: L.divIcon({ className: 'ambulance-icon', iconSize: [64, 64], iconAnchor: [32, 32], html: `<img src="${assets.ambulance}" width="50" height="50" alt="">` }),
    title: 'You', zIndexOffset: 1000,
  }).addTo(map);
  const accuracyCircle = L.circle([start.lat, start.lng], { radius: 0, stroke: false, fillColor: '#0fa3a8', fillOpacity: .12 }).addTo(map);

  const chip = $('[data-gps-chip]'), chipText = $('[data-gps-text]'), status = $('[data-gps-status]');
  const setChip = (mode, text) => { chip.dataset.mode = mode; chipText.textContent = text; };
  const fmtDist = (m) => (m < 1000 ? `${Math.round(m / 10) * 10} m` : `${(m / 1000).toFixed(1)} km`);

  const drawRoute = async () => {
    try {
      const r = await fetch(root.dataset.routeUrl, { credentials: 'same-origin' });
      const route = await r.json();
      const best = route.remaining || route.full;
      if (best) {
        const latlngs = best.coordinates;
        casing.setLatLngs(latlngs); line.setLatLngs(latlngs);
        $('[data-driver-eta]').textContent = String(Math.max(1, Math.round(best.duration_s / 60)));
        $('[data-driver-dist]').textContent = fmtDist(best.distance_m);
        return latlngs;
      }
    } catch (e) { /* keep last route */ }
    return null;
  };
  drawRoute().then((latlngs) => { if (latlngs) map.fitBounds(L.latLngBounds(latlngs).pad(0.15)); });

  let watchId = null, lastSent = 0, wakeLock = null, lastRouteAt = 0;
  const send = async (pos) => {
    const c = pos.coords;
    van.setLatLng([c.latitude, c.longitude]);
    accuracyCircle.setLatLng([c.latitude, c.longitude]).setRadius(c.accuracy || 0);
    if (Number.isFinite(c.heading)) van.getElement().querySelector('img').style.transform = `rotate(${c.heading}deg)`;
    if (Date.now() - lastSent < SEND_EVERY_MS) return;
    lastSent = Date.now();
    try {
      const r = await fetch(root.dataset.locationUrl, {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf },
        body: JSON.stringify({ lat: c.latitude, lng: c.longitude, accuracy: c.accuracy, heading: Number.isFinite(c.heading) ? c.heading : null, speed: Number.isFinite(c.speed) ? c.speed : null }),
      });
      if (r.ok) {
        setChip('live', `Live · ±${Math.round(c.accuracy || 0)} m`);
        status.textContent = `Last shared ${new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })}. The requester sees you moving.`;
        if (Date.now() - lastRouteAt > 20000) { lastRouteAt = Date.now(); drawRoute(); }
      } else if (r.status === 409) {
        stop(); status.textContent = 'This request is no longer active. Sharing stopped.';
      }
    } catch (e) { setChip('estimate', 'Offline, retrying'); }
  };
  const fail = (err) => {
    setChip('estimate', 'Location unavailable');
    status.textContent = err.code === 1 ? 'Location permission was denied. Allow location for this site to share.' : 'Could not read GPS. Move to open sky and keep the page open.';
  };
  const button = $('[data-share]'), label = $('[data-share-label]');
  const stop = () => {
    if (watchId !== null) navigator.geolocation.clearWatch(watchId);
    watchId = null;
    if (wakeLock) { wakeLock.release().catch(() => {}); wakeLock = null; }
    button.setAttribute('aria-pressed', 'false'); label.textContent = 'Start sharing live location';
    setChip('', 'Not sharing');
  };
  button.addEventListener('click', async () => {
    if (watchId !== null) { stop(); return; }
    if (!navigator.geolocation) { status.textContent = 'This browser cannot share location.'; return; }
    watchId = navigator.geolocation.watchPosition(send, fail, { enableHighAccuracy: true, maximumAge: 2000, timeout: 15000 });
    button.setAttribute('aria-pressed', 'true'); label.textContent = 'Stop sharing';
    setChip('estimate', 'Waiting for GPS…');
    try { wakeLock = await navigator.wakeLock?.request('screen'); } catch (e) { /* not supported */ }
  });
  document.addEventListener('visibilitychange', async () => {
    if (!document.hidden && watchId !== null && !wakeLock) { try { wakeLock = await navigator.wakeLock?.request('screen'); } catch (e) { /* ignore */ } }
  });
})();
