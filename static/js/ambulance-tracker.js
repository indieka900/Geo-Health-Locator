// Live ambulance tracker, ride-hailing style.
//   LIVE mode      : the crew's phone shares GPS (driver mode). The van glides between fixes,
//                    snapped to the road, and the ETA comes from OSRM for the remaining road.
//   ESTIMATED mode : no fresh GPS. Progress = (now - dispatched_at) / hospital ETA, along the
//                    real road route from OSRM (or a drawn curve if routing is unavailable).
// Motion: linear between fixes (constant-speed travel); clock-driven so dropped frames never drift.
(() => {
  const root = document.querySelector('[data-tracker]');
  if (!root) return;
  const $ = (sel) => root.querySelector(sel);
  const assets = window.GH_TRACK_ASSETS || {};
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  const NEARBY_MS = 2 * 60 * 1000;
  const POLL_MS = 5000;
  const SNAP_M = 60;

  let data = JSON.parse(document.getElementById('track-data').textContent);
  let clockOffset = 0;
  const syncClock = (p) => { clockOffset = Date.parse(p.server_now) - Date.now(); };
  const now = () => Date.now() + clockOffset;
  syncClock(data);

  // ---------- Geometry ----------
  const toRad = (d) => d * Math.PI / 180;
  const haversine = (a, b) => {
    const dLat = toRad(b.lat - a.lat), dLng = toRad(b.lng - a.lng);
    const h = Math.sin(dLat / 2) ** 2 + Math.cos(toRad(a.lat)) * Math.cos(toRad(b.lat)) * Math.sin(dLng / 2) ** 2;
    return 6371000 * 2 * Math.atan2(Math.sqrt(h), Math.sqrt(1 - h));
  };
  const makePath = (pts) => {
    const cumulative = [0];
    for (let i = 1; i < pts.length; i++) cumulative.push(cumulative[i - 1] + haversine(pts[i - 1], pts[i]));
    return { pts, cumulative, length: cumulative[cumulative.length - 1] || 1 };
  };
  const curve = (a, b, samples = 64) => {
    const ctrl = { lat: (a.lat + b.lat) / 2 - (b.lng - a.lng) * 0.18, lng: (a.lng + b.lng) / 2 + (b.lat - a.lat) * 0.18 };
    return Array.from({ length: samples + 1 }, (_, i) => {
      const t = i / samples, u = 1 - t;
      return { lat: u * u * a.lat + 2 * u * t * ctrl.lat + t * t * b.lat, lng: u * u * a.lng + 2 * u * t * ctrl.lng + t * t * b.lng };
    });
  };
  const at = (path, distance) => {
    const d = Math.min(Math.max(distance, 0), path.length);
    let i = path.cumulative.findIndex((c) => c >= d);
    if (i <= 0) return { pos: path.pts[0], index: 1 };
    const span = path.cumulative[i] - path.cumulative[i - 1] || 1;
    const t = (d - path.cumulative[i - 1]) / span, a = path.pts[i - 1], b = path.pts[i];
    return { pos: { lat: a.lat + (b.lat - a.lat) * t, lng: a.lng + (b.lng - a.lng) * t }, index: i };
  };
  // Nearest point on the path (equirectangular is accurate enough at city scale).
  const project = (path, p) => {
    let best = { dist: Infinity, along: 0, pos: path.pts[0] };
    const kx = Math.cos(toRad(p.lat)) * 111320, ky = 110540;
    for (let i = 1; i < path.pts.length; i++) {
      const a = path.pts[i - 1], b = path.pts[i];
      const ax = a.lng * kx, ay = a.lat * ky, bx = b.lng * kx, by = b.lat * ky, px = p.lng * kx, py = p.lat * ky;
      const dx = bx - ax, dy = by - ay, len2 = dx * dx + dy * dy || 1;
      const t = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / len2));
      const qx = ax + t * dx, qy = ay + t * dy, dist = Math.hypot(px - qx, py - qy);
      if (dist < best.dist) best = { dist, along: path.cumulative[i - 1] + t * (path.cumulative[i] - path.cumulative[i - 1]), pos: { lat: qy / ky, lng: qx / kx } };
    }
    return best;
  };

  // ---------- Map ----------
  const hospital = data.hospital && data.hospital.lat !== undefined ? { lat: data.hospital.lat, lng: data.hospital.lng } : null;
  const hasMap = window.L && hospital && data.pickup;
  let map, path, casing, roadLine, travelled, ambulanceMarker, ambulanceEl, routeSource = 'estimate';
  const modeChip = $('[data-mode-chip]');
  if (hasMap) {
    map = L.map('track-map', { zoomControl: false, attributionControl: true }).setView([hospital.lat, hospital.lng], 14);
    L.control.zoom({ position: 'topright' }).addTo(map);
    window.GHMap.tiles(map);
    path = makePath(curve(hospital, data.pickup));
    casing = L.polyline([], { color: '#ffffff', weight: 13, opacity: 1, lineCap: 'round', lineJoin: 'round' }).addTo(map);
    roadLine = L.polyline([], { className: 'route-line', weight: 7, lineCap: 'round', lineJoin: 'round' }).addTo(map);
    travelled = L.polyline([], { className: 'route-travelled', weight: 7, lineCap: 'round', lineJoin: 'round' }).addTo(map);
    const drawPath = () => {
      const latlngs = path.pts.map((p) => [p.lat, p.lng]);
      casing.setLatLngs(latlngs); roadLine.setLatLngs(latlngs);
      roadLine.getElement()?.classList.toggle('is-estimate', routeSource !== 'osrm');
    };
    drawPath();

    L.marker([hospital.lat, hospital.lng], { icon: L.icon({ iconUrl: assets.hospital, iconSize: [36, 45], iconAnchor: [18, 43] }), title: data.hospital.name, keyboard: false }).addTo(map);
    L.marker([data.pickup.lat, data.pickup.lng], {
      icon: L.divIcon({ className: 'pickup-icon', iconSize: [120, 120], iconAnchor: [60, 60],
        html: `<span class="radar"></span><span class="radar r2"></span><span class="radar r3"></span><img src="${assets.pickup}" width="40" height="50" alt="">` }),
      title: 'Pickup point', keyboard: false, zIndexOffset: 500,
    }).addTo(map);
    ambulanceMarker = L.marker([hospital.lat, hospital.lng], {
      icon: L.divIcon({ className: 'ambulance-icon', iconSize: [64, 64], iconAnchor: [32, 32],
        html: `<span class="siren" aria-hidden="true"></span><img src="${assets.ambulance}" width="50" height="50" alt="">` }),
      title: 'Ambulance', keyboard: false, zIndexOffset: 1000,
    }).addTo(map);
    ambulanceEl = ambulanceMarker.getElement().querySelector('img');

    let following = true;
    const fit = () => {
      following = true;
      const pts = [[data.pickup.lat, data.pickup.lng], ambulanceMarker.getLatLng()];
      if (data.status !== 'Dispatched' || !lastLive) path.pts.forEach((p) => pts.push([p.lat, p.lng]));
      map.fitBounds(L.latLngBounds(pts).pad(0.2), { animate: !reduceMotion.matches, maxZoom: 16 });
    };
    map.on('dragstart', () => { following = false; });
    window.GHTrackFit = fit;
    window.GHTrackFollow = () => following;
    const recenter = $('[data-recenter]');
    recenter.hidden = false;
    recenter.addEventListener('click', fit);

    // Real road geometry from OSRM (through our server).
    window.GHTrackLoadRoute = async () => {
      try {
        const r = await fetch(root.dataset.routeUrl, { credentials: 'same-origin', headers: { Accept: 'application/json' } });
        if (!r.ok) return null;
        const route = await r.json();
        if (route.full && route.full.coordinates.length > 1) {
          path = makePath(route.full.coordinates.map(([lat, lng]) => ({ lat, lng })));
          routeSource = 'osrm';
          drawPath();
        }
        return route;
      } catch (e) { return null; }
    };
  } else {
    $('#track-map').hidden = true;
    $('[data-map-fallback]').hidden = false;
  }

  // ---------- Live GPS state ----------
  let lastLive = null;          // last fresh fix we animated to
  let remaining = null;         // {distance_m, duration_s, at} from OSRM for crew -> pickup
  let glide = null;             // {from:{along|pos}, to, start, duration}
  let displayAlong = 0;         // where the van is drawn along the path (metres)
  let displayPos = hospital;

  const setMode = (mode, text) => {
    if (!modeChip) return;
    modeChip.dataset.mode = mode;
    modeChip.querySelector('[data-mode-text]').textContent = text;
    modeChip.hidden = false;
  };

  // ---------- Panel ----------
  const fmtTime = (ms) => new Date(ms - clockOffset).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  const fmtDist = (m) => (m < 1000 ? `${Math.round(m / 10) * 10} m` : `${(m / 1000).toFixed(1)} km`);
  const steps = ['requested', 'dispatched', 'nearby', 'arrived'];
  const setStep = (current) => {
    const idx = steps.indexOf(current);
    steps.forEach((name, i) => {
      const li = root.querySelector(`[data-step="${name}"]`);
      li.classList.toggle('done', i < idx || (i === idx && name === 'arrived'));
      li.classList.toggle('current', i === idx && name !== 'arrived');
    });
  };

  // Returns where the van should be drawn: {along, pos} or null.
  const render = () => {
    const status = data.status;
    $('.track-eta').dataset.state = status.toLowerCase();
    $('[data-note]').textContent = data.note || '';
    $('[data-note-wrap]').hidden = !data.note;
    const badge = $('[data-eta-badge]'), progressEl = $('[data-progress]'), distEl = $('[data-distance]');
    root.classList.toggle('is-waiting', status === 'Requested');
    root.classList.toggle('no-vehicle', status === 'Requested' || status === 'Cancelled');

    if (status === 'Requested' || status === 'Cancelled') {
      $('[data-headline]').textContent = status === 'Requested' ? 'Waiting for the hospital' : 'Request closed';
      $('[data-sub]').textContent = status === 'Requested'
        ? `${data.hospital ? data.hospital.name : 'The hospital'} has your request. The map goes live when they confirm dispatch.`
        : 'The hospital closed this request without dispatching. If you still need help, call 999 or 112.';
      badge.hidden = true; progressEl.hidden = true; distEl.hidden = true; setStep('requested');
      if (modeChip) modeChip.hidden = true;
      return null;
    }
    const departed = Date.parse(data.dispatched_at);
    $('[data-time="dispatched"]').textContent = fmtTime(departed);
    if (status === 'Arrived') {
      $('[data-headline]').textContent = 'Ambulance arrived';
      $('[data-sub]').textContent = data.arrived_at ? `Arrived at ${fmtTime(Date.parse(data.arrived_at))}.` : 'The crew is at the pickup point.';
      badge.hidden = true; progressEl.hidden = true; distEl.hidden = true;
      $('[data-arrived]').hidden = false;
      setStep('arrived');
      setMode('arrived', 'Arrived');
      return path ? { along: path.length, pos: path.pts[path.pts.length - 1] } : null;
    }

    const t = now();
    let msLeft, progress, metresLeft, where;
    const live = data.live && data.live.fresh ? data.live : null;
    if (live && path) {
      // LIVE: ETA from OSRM for the remaining road, counted down between refreshes.
      const g = glide;
      if (g && !reduceMotion.matches) {
        const k = Math.min(1, (performance.now() - g.start) / g.duration);
        where = g.snapped
          ? { along: g.fromAlong + (g.toAlong - g.fromAlong) * k }
          : { pos: { lat: g.fromPos.lat + (g.toPos.lat - g.fromPos.lat) * k, lng: g.fromPos.lng + (g.toPos.lng - g.fromPos.lng) * k } };
      } else if (g) {
        where = g.snapped ? { along: g.toAlong } : { pos: g.toPos };
      }
      where = where || { along: displayAlong };
      // Distance from the van's drawn position on the road; ETA scales OSRM's duration by
      // the share of road left, so both tick down smoothly between route refreshes.
      const alongNow = where.along !== undefined ? where.along : project(path, where.pos).along;
      metresLeft = Math.max(0, path.length - alongNow);
      msLeft = remaining && remaining.distance_m > 0
        ? Math.max(0, remaining.duration_s * 1000 * Math.min(1.5, metresLeft / remaining.distance_m))
        : null;
      progress = 1 - metresLeft / path.length;
      setMode('live', live.age_s > 15 ? `Live GPS · ${live.age_s}s ago` : 'Live GPS');
    } else {
      // ESTIMATED: time-based progress along the road route.
      const end = departed + data.eta_minutes * 60000;
      msLeft = Math.max(0, end - t);
      progress = Math.min(1, Math.max(0, (t - departed) / (end - departed)));
      if (path) { where = { along: progress * path.length }; metresLeft = path.length * (1 - progress); }
      const stale = data.live && !data.live.fresh && data.live.age_s < 3600;
      setMode('estimate', stale ? `GPS lost · last seen ${Math.round(data.live.age_s / 60)} min ago · estimated` : (routeSource === 'osrm' ? 'Estimated on road route' : 'Estimated position'));
    }

    badge.hidden = msLeft === null;
    if (msLeft !== null) $('[data-eta-minutes]').textContent = String(Math.ceil(msLeft / 60000));
    const arrivingSoon = msLeft !== null && msLeft <= NEARBY_MS;
    $('[data-headline]').textContent = msLeft === 0 ? 'Arriving now' : 'Ambulance on the way';
    $('[data-sub]').textContent = msLeft === null ? 'Calculating arrival time…'
      : msLeft > 0 ? `Arrives around ${fmtTime(t + msLeft)}` : 'The crew should be with you any moment.';
    distEl.hidden = metresLeft === undefined;
    if (metresLeft !== undefined) distEl.textContent = `${fmtDist(metresLeft)} away by road`;
    progressEl.hidden = false;
    progressEl.setAttribute('aria-valuenow', String(Math.round(progress * 100)));
    $('[data-progress-bar]').style.transform = `scaleX(${Math.max(0, Math.min(1, progress))})`;
    $('[data-time="nearby"]').textContent = arrivingSoon ? 'Under 2 minutes away' : (msLeft !== null ? `Around ${fmtTime(t + msLeft - NEARBY_MS)}` : '');
    setStep(arrivingSoon ? 'nearby' : 'dispatched');
    return where || null;
  };

  let lastHeading = null;
  const place = (where) => {
    if (!hasMap || !where) return;
    let pos, index;
    if (where.along !== undefined) {
      ({ pos, index } = at(path, where.along));
      displayAlong = where.along;
      travelled.setLatLngs([...path.pts.slice(0, index).map((p) => [p.lat, p.lng]), [pos.lat, pos.lng]]);
    } else {
      pos = where.pos;
      const proj = project(path, pos);
      index = at(path, proj.along).index;
      travelled.setLatLngs([...path.pts.slice(0, index).map((p) => [p.lat, p.lng]), [proj.pos.lat, proj.pos.lng]]);
    }
    const prev = displayPos || pos;
    displayPos = pos;
    ambulanceMarker.setLatLng([pos.lat, pos.lng]);
    // Heading: along the road ahead, in screen space so it matches the drawn line at any zoom.
    const ahead = path.pts[Math.min(index, path.pts.length - 1)];
    const p1 = map.latLngToLayerPoint([pos.lat, pos.lng]);
    let p2 = map.latLngToLayerPoint([ahead.lat, ahead.lng]);
    if (p1.distanceTo(p2) < 0.5) p2 = map.latLngToLayerPoint([pos.lat + (pos.lat - prev.lat), pos.lng + (pos.lng - prev.lng)]);
    if (p1.distanceTo(p2) > 0.5) {
      const heading = Math.atan2(p2.x - p1.x, p1.y - p2.y) * 180 / Math.PI;
      if (lastHeading === null || Math.abs(heading - lastHeading) > 0.3) { ambulanceEl.style.transform = `rotate(${heading}deg)`; lastHeading = heading; }
    }
    ambulanceMarker.getElement().classList.toggle('is-moving', data.status === 'Dispatched');
    // Follow camera: keep van and pickup in frame unless the user is exploring the map.
    if (window.GHTrackFollow && window.GHTrackFollow() && !map.getBounds().pad(-0.12).contains(ambulanceMarker.getLatLng())) window.GHTrackFit();
  };

  // A new GPS fix: glide from where the van is drawn now to the fix, snapped to the road.
  const acceptFix = (live) => {
    if (!path || !live || !live.fresh) return;
    if (lastLive && lastLive.recorded_at === live.recorded_at) return;
    const fix = { lat: live.lat, lng: live.lng };
    const proj = project(path, fix);
    const snapped = proj.dist <= SNAP_M;
    glide = {
      snapped,
      fromAlong: displayAlong, toAlong: snapped ? Math.max(proj.along, lastLive ? displayAlong : 0) : displayAlong,
      fromPos: displayPos || fix, toPos: fix,
      start: performance.now(), duration: lastLive ? POLL_MS - 300 : 600,
    };
    lastLive = live;
  };

  // ---------- Loop ----------
  let frame = null, lastTick = -Infinity;
  const tick = (ts) => {
    if (!reduceMotion.matches || ts - lastTick > 1000) { lastTick = ts; place(render()); }
    frame = data.status === 'Dispatched' ? requestAnimationFrame(tick) : null;
  };
  const run = () => { if (!frame) frame = requestAnimationFrame(tick); };

  const refreshRoute = async () => {
    if (!window.GHTrackLoadRoute) return;
    const route = await window.GHTrackLoadRoute();
    if (route && route.remaining) remaining = { ...route.remaining, at: Date.now() };
    else if (!(data.live && data.live.fresh)) remaining = null;
  };

  const start = async () => {
    acceptFix(data.live);
    place(render());
    if (hasMap) window.GHTrackFit();
    await refreshRoute();
    acceptFix(data.live);
    place(render());
    if (hasMap) window.GHTrackFit();
    run();
  };
  start();

  let lastRouteAt = Date.now();
  const poll = async () => {
    if (document.hidden) return;
    try {
      const r = await fetch(root.dataset.statusUrl, { headers: { Accept: 'application/json' }, credentials: 'same-origin' });
      if (!r.ok) return;
      const fresh = await r.json();
      const statusChanged = fresh.status !== data.status || fresh.dispatched_at !== data.dispatched_at || fresh.eta_minutes !== data.eta_minutes;
      const newFix = fresh.live && fresh.live.fresh && (!data.live || fresh.live.recorded_at !== data.live.recorded_at);
      data = fresh;
      syncClock(fresh);
      if (newFix) acceptFix(fresh.live);
      // Re-route from the crew's position at most every 20 s (cached server-side by ~11 m cells).
      if (statusChanged || (newFix && Date.now() - lastRouteAt > 20000)) { lastRouteAt = Date.now(); await refreshRoute(); }
      if (statusChanged) { lastHeading = null; place(render()); }
      run();
    } catch (e) { /* offline: keep estimating from the last known state */ }
  };
  const pollTimer = setInterval(poll, POLL_MS);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) poll(); });
  window.addEventListener('pagehide', () => clearInterval(pollTimer));
  if (hasMap) map.on('zoomend', () => { lastHeading = null; place(render()); });
})();
