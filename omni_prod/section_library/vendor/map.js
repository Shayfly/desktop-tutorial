/* 148AI section library map (written by 148AI). The map loads only when the visitor presses the button: Leaflet
   (leaflet.js, leaflet.css beside this file) and the OpenStreetMap tiles are requested then, not on page load.
   Tiles: https://tile.openstreetmap.org/{z}/{x}/{y}.png, the one URL the OSM tile usage policy names; the browser sends
   its normal Referer; attribution is Leaflet's attribution control plus the page's own visible line. */
(function () {
  document.querySelectorAll(".map-load").forEach(function (btn) {
    btn.hidden = false;
    btn.addEventListener("click", function () {
      var box = btn.closest(".map"), canvas = box.querySelector(".map-canvas"), base = box.dataset.assets;
      btn.disabled = true;
      var css = document.createElement("link");
      css.rel = "stylesheet";
      css.href = base + "leaflet.css";
      document.head.appendChild(css);
      var js = document.createElement("script");
      js.src = base + "leaflet.js";
      js.onload = function () {
        var at = [parseFloat(box.dataset.lat), parseFloat(box.dataset.lng)];
        canvas.hidden = false;
        var map = window.L.map(canvas, { scrollWheelZoom: false }).setView(at, parseInt(box.dataset.zoom, 10));
        window.L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19,
          attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>' }).addTo(map);
        window.L.marker(at, { keyboard: false, icon: window.L.divIcon({ className: "map-pin", iconSize: [24, 24] }) }).addTo(map);
        btn.hidden = true;
      };
      js.onerror = function () { btn.disabled = false; };
      document.head.appendChild(js);
    });
  });
})();
