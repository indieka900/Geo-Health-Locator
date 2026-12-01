// Hospital finder: live search, filters, nearest hospital, and list <-> map sync.
(() => {
  const list = document.getElementById('hospital-list');
  if (!list) return;
  const cards = [...list.querySelectorAll('[data-hospital]')];
  const search = document.getElementById('hospital-search');
  const chips = [...document.querySelectorAll('[data-filter]')];
  const visibleCount = document.getElementById('visible-count');
  const empty = document.getElementById('finder-empty');
  const status = document.getElementById('location-status');
  const pins = window.GH_PINS || {};
  const markers = new Map();
  let map = null, userMarker = null, activeId = null, nearestId = null;

  const coordinates = (lat, lng) => {
    if (lat === null || lng === null || lat === '' || lng === '' || lat === undefined) return null;
    const latitude = Number(lat), longitude = Number(lng);
    if (!Number.isFinite(latitude) || !Number.isFinite(longitude)) return null;
    if (latitude < -90 || latitude > 90 || longitude < -180 || longitude > 180) return null;
    return { lat: latitude, lng: longitude };
  };
  const toRad = (n) => n * Math.PI / 180;
  const distanceKm = (a, b) => {
    const dLat = toRad(b.lat - a.lat), dLng = toRad(b.lng - a.lng);
    const h = Math.sin(dLat / 2) ** 2 + Math.cos(toRad(a.lat)) * Math.cos(toRad(b.lat)) * Math.sin(dLng / 2) ** 2;
    return 6371 * 2 * Math.atan2(Math.sqrt(h), Math.sqrt(1 - h));
  };
  const formatDistance = (km) => km < 1 ? `${Math.round(km * 1000)} m away (approx.)` : `${km.toFixed(1)} km away (approx.)`;

  const state = { query: '', filter: 'all', origin: null };
  cards.forEach((card) => { card.position = coordinates(card.dataset.lat, card.dataset.lng); card.km = null; });

  const applyFilters = () => {
    let shown = 0;
    cards.forEach((card) => {
      const matchesQuery = !state.query || card.dataset.name.includes(state.query);
      let matchesFilter = true;
      if (state.filter === 'mapped') matchesFilter = !!card.position;
      else if (state.filter !== 'all') matchesFilter = card.km !== null && card.km <= Number(state.filter);
      const visible = matchesQuery && matchesFilter;
      card.hidden = !visible;
      if (visible) shown += 1;
      const marker = markers.get(card.dataset.id);
      if (marker && map) {
        if (visible && !map.hasLayer(marker)) marker.addTo(map);
        if (!visible && map.hasLayer(marker)) marker.remove();
      }
    });
    if (visibleCount) visibleCount.textContent = String(shown);
    if (empty) empty.hidden = shown !== 0 || !cards.length;
  };

  if (search) search.addEventListener('input', () => { state.query = search.value.trim().toLowerCase(); applyFilters(); });
  chips.forEach((chip) => chip.addEventListener('click', () => {
    state.filter = chip.dataset.filter;
    chips.forEach((c) => c.setAttribute('aria-pressed', String(c === chip)));
    applyFilters();
  }));

  // ---------- Map ----------
  const mapEl = document.getElementById('leaflet-map');
  const icon = (url, size = [38, 48]) => window.L && L.icon({ iconUrl: url, iconSize: size, iconAnchor: [size[0] / 2, size[1] - 2], popupAnchor: [0, -size[1] + 6] });

  const refreshIcons = () => {
    markers.forEach((marker, id) => {
      const url = id === activeId ? pins.active : id === nearestId ? pins.nearest : pins.hospital;
      marker.setIcon(icon(url, id === activeId ? [44, 55] : [38, 48]));
      const el = marker.getElement();
      if (el) el.classList.toggle('pin-active', id === activeId);
    });
  };
  const setActive = (id, { pan = true, openPopup = false } = {}) => {
    activeId = id;
    cards.forEach((card) => card.classList.toggle('is-active', card.dataset.id === id));
    refreshIcons();
    const marker = markers.get(id);
    if (marker && map && pan) {
      map.flyTo(marker.getLatLng(), Math.max(map.getZoom(), 12), { duration: .6 });
      if (openPopup) marker.openPopup();
    }
  };

  if (window.L && mapEl) {
    const data = JSON.parse(document.getElementById('hospital-data').textContent);
    const valid = data.map((h) => ({ ...h, position: coordinates(h.latitude, h.longitude) })).filter((h) => h.position);
    map = L.map(mapEl, { scrollWheelZoom: false }).setView([-3.45, 38.6], 9);
    if (pins.basemap) {
      L.imageOverlay(pins.basemap, [[-5.2, 33.5], [5.2, 42.2]], { opacity: 1, interactive: false, alt: 'Offline overview of Kenya with Taita Taveta highlighted' }).addTo(map);
    }
    const tiles = window.GHMap.tiles(map);
    const tileStatus = document.getElementById('map-tile-status');
    let tileErrors = 0;
    const updateTileStatus = () => {
      if (!tileStatus) return;
      if (tileErrors >= 3) { tileStatus.hidden = false; mapEl.classList.add('tiles-unavailable'); }
      else if (tileErrors === 0) { tileStatus.hidden = true; mapEl.classList.remove('tiles-unavailable'); }
    };
    tiles.on('tileerror', () => { tileErrors += 1; updateTileStatus(); });
    tiles.on('tileload', (event) => {
      const invalidImage = event.tile instanceof HTMLImageElement && event.tile.naturalWidth === 0;
      tileErrors = invalidImage ? tileErrors + 1 : Math.max(0, tileErrors - 1);
      updateTileStatus();
    });

    const bounds = [];
    valid.forEach((h) => {
      const id = String(h.id);
      const marker = L.marker([h.position.lat, h.position.lng], { icon: icon(pins.hospital), title: h.hospital_name, riseOnHover: true }).addTo(map);
      const content = document.createElement('div');
      const title = document.createElement('strong'); title.textContent = h.hospital_name;
      const actions = document.createElement('div'); actions.className = 'popup-actions';
      const report = document.createElement('a'); report.className = 'btn btn-primary btn-sm'; report.href = `/report-disease/${h.id}/`; report.textContent = 'Report symptoms';
      const ambulance = document.createElement('a'); ambulance.className = 'btn btn-outline btn-sm'; ambulance.href = `/order-ambulance/${h.id}/`; ambulance.textContent = 'Request ambulance';
      const directions = document.createElement('a'); directions.className = 'btn btn-outline btn-sm'; directions.target = '_blank'; directions.rel = 'noopener noreferrer';
      directions.href = `https://www.google.com/maps/dir/?api=1&destination=${h.position.lat},${h.position.lng}`; directions.textContent = 'Directions';
      actions.append(report, ambulance, directions);
      content.append(title, actions);
      marker.bindPopup(content);
      marker.on('click', () => {
        setActive(id, { pan: false });
        const card = document.getElementById(`hospital-${id}`);
        if (card && !card.hidden) card.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      });
      markers.set(id, marker);
      bounds.push([h.position.lat, h.position.lng]);
    });
    if (bounds.length === 1) map.setView(bounds[0], 13); else if (bounds.length) map.fitBounds(bounds, { padding: [30, 30], maxZoom: 13 });
    requestAnimationFrame(() => map.invalidateSize());
  }

  cards.forEach((card) => {
    const button = card.querySelector('[data-show-on-map]');
    if (button) button.addEventListener('click', () => {
      setActive(card.dataset.id, { openPopup: true });
      const mapBox = document.getElementById('hospital-map');
      if (mapBox && window.matchMedia('(max-width: 1100px)').matches) mapBox.scrollIntoView({ behavior: 'smooth', block: 'center' });
    });
  });

  // ---------- Location ----------
  const locate = (onDone) => {
    if (!navigator.geolocation) { status.textContent = 'Location is not supported by this browser.'; return; }
    status.textContent = 'Finding your location…';
    navigator.geolocation.getCurrentPosition((pos) => {
      state.origin = { lat: pos.coords.latitude, lng: pos.coords.longitude };
      cards.forEach((card) => {
        card.km = card.position ? distanceKm(state.origin, card.position) : null;
        const label = card.querySelector('[data-distance]');
        label.hidden = card.km === null;
        label.textContent = card.km === null ? '' : formatDistance(card.km);
      });
      chips.forEach((chip) => { if (/^\d+$/.test(chip.dataset.filter)) { chip.disabled = false; chip.removeAttribute('title'); } });
      if (map) {
        if (userMarker) userMarker.setLatLng(state.origin);
        else userMarker = L.marker(state.origin, { icon: icon(pins.user, [36, 36]), title: 'Your location', keyboard: false, zIndexOffset: -100 }).addTo(map);
      }
      onDone();
    }, () => { status.textContent = 'We could not access your location. Check your browser permission and try again.'; }, { timeout: 10000, maximumAge: 300000 });
  };
  const sortByDistance = () => {
    [...cards].sort((a, b) => (a.km ?? Infinity) - (b.km ?? Infinity)).forEach((card) => list.insertBefore(card, empty));
  };

  const sortButton = document.getElementById('sort-hospitals');
  if (sortButton) sortButton.addEventListener('click', () => locate(() => {
    sortByDistance();
    applyFilters();
    status.textContent = 'Hospitals sorted by approximate straight-line distance. Travel time may differ.';
  }));

  const nearestButton = document.getElementById('nearest-hospital');
  if (nearestButton) nearestButton.addEventListener('click', () => locate(() => {
    sortByDistance();
    const nearest = cards.filter((c) => c.km !== null).sort((a, b) => a.km - b.km)[0];
    cards.forEach((c) => { c.classList.remove('is-nearest'); c.querySelector('[data-nearest-tag]').hidden = true; });
    if (!nearest) { status.textContent = 'None of the listed hospitals have map coordinates yet.'; return; }
    nearestId = nearest.dataset.id;
    nearest.classList.add('is-nearest');
    nearest.querySelector('[data-nearest-tag]').hidden = false;
    state.query = ''; if (search) search.value = '';
    state.filter = 'all'; chips.forEach((c) => c.setAttribute('aria-pressed', String(c.dataset.filter === 'all')));
    applyFilters();
    setActive(nearestId, { pan: false });
    if (map && userMarker) map.flyToBounds(L.latLngBounds([userMarker.getLatLng(), markers.get(nearestId).getLatLng()]).pad(.35), { maxZoom: 14, duration: .8 });
    nearest.scrollIntoView({ behavior: 'smooth', block: 'center' });
    const name = nearest.querySelector('h3').firstChild.textContent.trim();
    status.textContent = `Nearest participating hospital: ${name}, ${formatDistance(nearest.km)}. If this is an emergency, call 999 or 112 now.`;
  }));

  applyFilters();
})();
