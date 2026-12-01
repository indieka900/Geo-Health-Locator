// Shared basemap: Esri Light Gray / Dark Gray Canvas, a muted ride-hailing style base so the
// route, ambulance and pins carry the colour. Base + labels are separate layers for crisp text.
// Swaps live when the site theme changes. Load after leaflet.js, before any map script.
// (CARTO's free basemaps now require an API key, so they are not used.)
(() => {
  const ESRI = 'https://server.arcgisonline.com/ArcGIS/rest/services/Canvas';
  const STYLES = {
    light: { base: `${ESRI}/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}`, labels: `${ESRI}/World_Light_Gray_Reference/MapServer/tile/{z}/{y}/{x}` },
    dark: { base: `${ESRI}/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}`, labels: `${ESRI}/World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}` },
  };
  const ATTRIBUTION = 'Tiles &copy; Esri &mdash; Esri, HERE, Garmin, &copy; OpenStreetMap contributors, and the GIS User Community';
  const theme = () => (document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light');

  window.GHMap = {
    tiles(map, options = {}) {
      let current = theme();
      const common = { maxNativeZoom: 16, maxZoom: 19, ...options };
      const base = L.tileLayer(STYLES[current].base, { ...common, attribution: ATTRIBUTION }).addTo(map);
      const labels = L.tileLayer(STYLES[current].labels, { ...common, pane: 'overlayPane', className: 'gh-map-labels' }).addTo(map);
      document.addEventListener('gh:themechange', () => {
        const next = theme();
        if (next === current) return;
        current = next;
        base.setUrl(STYLES[next].base);
        labels.setUrl(STYLES[next].labels);
      });
      return base; // callers listen to tile load/error on the base layer
    },
  };
})();
