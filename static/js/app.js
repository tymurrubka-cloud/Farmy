import { areaM2, footprint, fromXY, inVienna, meters } from "./geo.js";
import { Mission } from "./mission.js";

const WHITES = ["Grüner Veltliner", "Riesling", "Chardonnay", "Sauvignon Blanc", "Muscat", "Pinot Blanc", "Pinot Gris", "Gewürztraminer"];
const REDS = ["Zweigelt", "Blaufränkisch", "Pinot Noir", "Cabernet Sauvignon", "Merlot", "Syrah"];
const STEPS = [
  ["parcel", "Parcel"],
  ["planting", "Planting"],
  ["survey", "Survey"],
  ["sensors", "Sensors"],
  ["plan", "Plan"],
  ["live", "Live"],
];
const LAND_COLOR = { vineyard: "#6b2d5b", farmland: "#c4a35a", orchard: "#2f6b4f", meadow: "#8fbf7a", grass: "#b7d3a8" };

const state = {
  step: "parcel",
  draft: [],
  selectedPoint: null,
  parcel: null,
  variety: "Grüner Veltliner",
  training: "Vertical Shoot Positioning (VSP)",
  block: null,
  climate: null,
  surveyDone: false,
  confirmed: false,
  sensors: [],
  selectedSensor: null,
  addingSensor: false,
  dock: null,
  observations: [],
  anomaly: null,
};

const mapEl = document.querySelector("#map");
if (mapEl._leaflet_id) throw new Error("Map was initialized twice.");
const map = L.map(mapEl, { preferCanvas: true, doubleClickZoom: false });
L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution: "&copy; OpenStreetMap",
}).addTo(map);
const vienna = L.latLngBounds([48.118, 16.182], [48.323, 16.577]);
map.setMaxBounds(vienna.pad(0.08));
map.setMinZoom(11);
map.setView([48.275, 16.36], 13);
L.rectangle(vienna, { color: "#1f4d38", weight: 1, dashArray: "4 6", fill: false, interactive: false }).addTo(map);
map.zoomControl.setPosition("topright");

const layers = {
  landuse: L.layerGroup().addTo(map),
  parcel: L.layerGroup().addTo(map),
  rows: L.layerGroup().addTo(map),
  vines: L.layerGroup().addTo(map),
  route: L.layerGroup().addTo(map),
  footprint: L.layerGroup().addTo(map),
  dock: L.layerGroup().addTo(map),
  sensors: L.layerGroup().addTo(map),
  anomalies: L.layerGroup().addTo(map),
  robot: L.layerGroup().addTo(map),
  drone: L.layerGroup().addTo(map),
};
new ResizeObserver(() => map.invalidateSize()).observe(mapEl);

const robotIcon = L.divIcon({ className: "robot-dot", iconSize: [16, 16] });
const droneIcon = L.divIcon({ className: "drone-dot", iconSize: [14, 14] });
let robotMarker = null;
let droneMarker = null;
let mission = null;
let running = false;
let mode = null;
let droneRun = null;
let lastObsM = 0;
window.addEventListener("error", (event) => say(event.message));
const errorEl = document.querySelector("#error");

function say(text) {
  errorEl.textContent = text || "";
}

function note(text) {
  document.querySelector("#notice").textContent = text || "";
}

function stepReady(step) {
  if (step === "parcel") return "";
  if (!state.parcel) return "Save a parcel first.";
  if (step === "planting") return "";
  if (!state.block) return "Generate vineyard rows first.";
  if (step === "survey") return "";
  if (!state.surveyDone) return "Finish the ground survey first.";
  if (step === "sensors" || step === "plan") return "";
  if (step === "live" && !state.confirmed) return "Confirm the vineyard plan first.";
  return "";
}

function showStep(step) {
  const blocked = stepReady(step);
  if (blocked) {
    say(blocked);
    return;
  }
  state.step = step;
  document.querySelectorAll("[data-step]").forEach((node) => {
    node.hidden = node.dataset.step !== step;
  });
  document.querySelectorAll("#steps button").forEach((button) => {
    button.classList.toggle("active", button.dataset.step === step);
  });
  if (step === "plan") fillSummary();
  if (step === "sensors") renderSensorList();
  if ((step === "survey" || step === "sensors" || step === "plan" || step === "live") && state.block) {
    drawBlock();
  }
  if (step === "survey" || step === "live") prepareFieldView();
  map.invalidateSize();
}

document.querySelector("#steps").innerHTML = STEPS.map(
  ([step, label]) => `<button type="button" data-step="${step}">${label}</button>`,
).join("");
document.querySelector("#steps").addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (button) showStep(button.dataset.step);
});

const varietySelect = document.querySelector("#variety");
varietySelect.innerHTML = [
  `<optgroup label="White">${WHITES.map((name) => `<option>${name}</option>`).join("")}</optgroup>`,
  `<optgroup label="Red">${REDS.map((name) => `<option>${name}</option>`).join("")}</optgroup>`,
  "<option>Other variety</option><option>Custom variety</option>",
].join("");
varietySelect.addEventListener("change", () => {
  state.variety = varietySelect.value;
  document.querySelector("#custom-variety").hidden = !varietySelect.value.startsWith("Custom") && varietySelect.value !== "Other variety";
});
document.querySelector("#custom-variety").addEventListener("input", (event) => {
  state.variety = event.target.value || varietySelect.value;
});
document.querySelector("#training").addEventListener("change", (event) => {
  state.training = event.target.value;
});

map.on("mousemove", (event) => {
  document.querySelector("#cursor").textContent = `${event.latlng.lat.toFixed(5)}, ${event.latlng.lng.toFixed(5)}`;
});

map.on("click", (event) => {
  const lat = event.latlng.lat;
  const lon = event.latlng.lng;
  if (state.addingSensor && state.surveyDone && !state.confirmed) {
    state.sensors.push(sensor("custom", "Extra sensor", { lat, lon }, "set on site", "Added by the operator.", "operator"));
    state.addingSensor = false;
    drawSensors();
    renderSensorList();
    return;
  }
  if (state.step !== "parcel" || state.confirmed) return;
  if (!inVienna(lat, lon)) {
    say("That point is outside Vienna.");
    return;
  }
  state.draft.push([lat, lon]);
  state.selectedPoint = state.draft.length - 1;
  drawParcel();
});

document.querySelector("#undo-point").addEventListener("click", () => {
  state.draft.pop();
  drawParcel();
});
document.querySelector("#delete-point").addEventListener("click", () => {
  if (state.selectedPoint === null) return;
  state.draft.splice(state.selectedPoint, 1);
  state.selectedPoint = null;
  drawParcel();
});
document.querySelector("#clear-parcel").addEventListener("click", () => {
  if (state.confirmed) return;
  state.draft = [];
  state.parcel = null;
  state.block = null;
  state.surveyDone = false;
  clearField();
  drawParcel();
});
document.querySelector("#save-parcel").addEventListener("click", () => {
  if (state.draft.length < 3) return;
  if (state.draft.some(([lat, lon]) => !inVienna(lat, lon))) {
    say("Keep every corner inside Vienna.");
    return;
  }
  state.parcel = state.draft.map((point) => point.slice());
  say("");
  showStep("planting");
});
document.querySelector("#sample").addEventListener("click", async () => {
  const sample = await fetch("/api/sample").then((response) => response.json());
  state.draft = sample.polygon.map((point) => point.slice());
  state.parcel = state.draft.map((point) => point.slice());
  drawParcel();
  map.fitBounds(L.polygon(state.draft).getBounds().pad(0.4), { maxZoom: 18 });
  say("");
  showStep("planting");
});

function drawParcel() {
  layers.parcel.clearLayers();
  const ring = state.draft;
  document.querySelector("#save-parcel").disabled = ring.length < 3;
  if (ring.length >= 2) {
    const draw = ring.length >= 3 ? L.polygon(ring, styleParcel()) : L.polyline(ring, { color: "#1f4d38" });
    draw.addTo(layers.parcel);
  }
  ring.forEach((point, index) => {
    const marker = L.marker(point, {
      draggable: !state.confirmed,
      icon: L.divIcon({ className: "vertex", iconSize: [12, 12] }),
    });
    marker.on("click", (event) => {
      L.DomEvent.stopPropagation(event);
      state.selectedPoint = index;
    });
    marker.on("drag", (event) => {
      const ll = event.target.getLatLng();
      state.draft[index] = [ll.lat, ll.lng];
      if (state.parcel) state.parcel[index] = [ll.lat, ll.lng];
      layers.parcel.eachLayer((layer) => {
        if (layer.setLatLngs) layer.setLatLngs(state.draft);
      });
      writeArea();
    });
    marker.addTo(layers.parcel);
  });
  writeArea();
}

function styleParcel() {
  return { color: "#1f4d38", weight: 3, fillColor: "#2f6b4f", fillOpacity: 0.12 };
}

function writeArea() {
  const metres = areaM2(state.draft);
  document.querySelector("#area").textContent = state.draft.length < 3
    ? `${state.draft.length} points.`
    : `${Math.round(metres)} m² · ${(metres / 10000).toFixed(3)} ha. Saved copies stay on the map when you change steps.`;
}

document.querySelector("#landuse").addEventListener("click", async () => {
  const bounds = map.getBounds();
  const url = `/api/landuse?s=${bounds.getSouth()}&w=${bounds.getWest()}&n=${bounds.getNorth()}&e=${bounds.getEast()}`;
  const response = await fetch(url);
  const payload = await response.json();
  if (!response.ok) {
    say(payload.error || "Land use did not load. Draw the parcel by hand.");
    return;
  }
  layers.landuse.clearLayers();
  payload.features.forEach((feature) => {
    const polygon = L.polygon(feature.ring, {
      color: LAND_COLOR[feature.landuse] || "#8a5a12",
      weight: 1,
      fillOpacity: 0.28,
    });
    polygon.bindTooltip(`${feature.landuse}${feature.name ? ` · ${feature.name}` : ""}. OSM tag, not planting permission.`);
    polygon.on("click", (event) => {
      L.DomEvent.stopPropagation(event);
      adoptRing(feature.ring);
    });
    polygon.addTo(layers.landuse);
  });
  document.querySelector("#map-note").textContent = payload.features.length
    ? `${payload.features.length} OSM land-use patches. Click one to use its outline. ${payload.permission}.`
    : "No farmland, vineyard, orchard, meadow or grass in this view. Draw the parcel yourself.";
});

function adoptRing(ring) {
  let points = ring.map((point) => [point[0], point[1]]);
  if (points.length > 40) {
    const step = Math.ceil(points.length / 40);
    points = points.filter((_, index) => index % step === 0);
  }
  state.draft = points.filter(([lat, lon]) => inVienna(lat, lon));
  if (state.draft.length < 3) {
    say("That patch is outside Vienna or too small after clipping.");
    return;
  }
  drawParcel();
  note("Outline copied from OSM. Check the corners, then save. This is not a right to plant.");
}

let searchTimer = 0;
document.querySelector("#search").addEventListener("input", (event) => {
  clearTimeout(searchTimer);
  const q = event.target.value.trim();
  searchTimer = setTimeout(() => searchPlace(q), 350);
});

async function searchPlace(q) {
  const list = document.querySelector("#search-results");
  if (q.length < 2) {
    list.hidden = true;
    return;
  }
  const response = await fetch("/api/geocode", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ q }),
  });
  const payload = await response.json();
  if (!response.ok) {
    say(payload.error || "Search failed.");
    return;
  }
  list.innerHTML = payload.results.map((item, index) => `<li data-i="${index}">${item.label}</li>`).join("");
  list.hidden = payload.results.length === 0;
  list.onclick = (event) => {
    const item = payload.results[event.target.dataset.i];
    if (!item) return;
    map.setView([item.lat, item.lon], 16);
    list.hidden = true;
  };
}

document.querySelector("#climate").addEventListener("click", async () => {
  if (!state.parcel) {
    say("Save a parcel first.");
    return;
  }
  note("Loading NASA POWER…");
  const [lat, lon] = centroid(state.parcel);
  const response = await fetch("/api/climate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ lat, lon }),
  });
  const payload = await response.json();
  if (!response.ok) {
    say(payload.error || "NASA POWER failed.");
    return;
  }
  state.climate = payload;
  note("");
  const summer = payload.summer.stats;
  const recent = payload.recent.stats;
  document.querySelector("#suitability").innerHTML = `
    <div class="signal info"><strong>Summer ${payload.summer.period.label}</strong>
    Average ${summer.avg_temp_c} °C, nights ${summer.min_temp_c} °C, rain ${summer.rain_mm} mm, humidity ${Math.round(summer.avg_humidity_pct)}%.
    ${band(summer.avg_temp_c)} Not scored, and not a recommendation: ${payload.missing.join(", ")}.</div>
    <div class="signal"><strong>Recent ${payload.recent.period.label}</strong>
    Average ${recent.avg_temp_c} °C. This fortnight is context only.</div>
    <p class="fine">${payload.note}</p>`;
});

function band(avg) {
  if (avg >= 16 && avg <= 22) return "Cool-to-moderate summer on this grid. Grüner Veltliner, Riesling, Zweigelt and Pinot Noir are grown in similar Austrian climates.";
  if (avg > 22) return "Warmer summer on this grid. Later reds are more plausible here. Still not a site verdict.";
  return "Cool summer on this grid for many wine grapes.";
}

document.querySelector("#make-rows").addEventListener("click", () => {
  const method = document.querySelector("input[name='layout-method']:checked")?.value || "manual";
  if (method === "aerial") flyDrone();
  else generateRows(false);
});
document.querySelector("#confirm-layout").addEventListener("click", () => {
  if (!state.block) {
    say("Generate vineyard rows first.");
    return;
  }
  showStep("survey");
});
document.querySelector("#to-plan").addEventListener("click", () => {
  if (!state.surveyDone || !state.sensors.length || !state.dock) {
    say("Finish the survey and keep at least one sensor and the dock.");
    return;
  }
  showStep("plan");
});

async function generateRows(fromDrone) {
  if (!state.parcel) {
    say("Save a parcel first.");
    return;
  }
  if (state.confirmed) {
    say("The plan is confirmed. Choose Edit again before changing rows.");
    return;
  }
  const bearing = document.querySelector("#bearing").value;
  const body = {
    polygon: state.parcel,
    row_spacing: Number(document.querySelector("#row-spacing").value),
    vine_spacing: Number(document.querySelector("#vine-spacing").value),
    bearing: bearing === "" ? null : Number(bearing),
    include_vines: true,
  };
  note("Building rows inside the parcel…");
  const response = await fetch("/api/geometry", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const block = await response.json();
  if (!response.ok) {
    say(block.error || "Rows failed.");
    return;
  }
  state.block = block;
  state.dock = { ...block.dock };
  state.surveyDone = false;
  state.confirmed = false;
  state.sensors = [];
  state.observations = [];
  mission = null;
  running = false;
  drawBlock();
  note("");
  document.querySelector("#row-stats").textContent = rowSentence(block, fromDrone);
  document.querySelector("#confirm-layout").hidden = false;
  document.querySelector("#sensor-gate").textContent = "Finish the ground survey before placing hardware.";
  document.querySelector("#survey-status").textContent = "Route ready. Robot waiting at the dock.";
}

function rowSentence(block, fromDrone) {
  const prefix = fromDrone ? "Simulated aerial pass estimated the bearing. No images were processed. " : "";
  return `${prefix}${block.row_count} rows, ${block.vine_count} vines, bearing ${block.bearing_deg}°. Row length ${block.total_row_m} m. Density about ${block.density_per_ha}/ha. Planted area estimate ${block.planted_area_m2} m². ${block.vines_drawn < block.vine_count ? `Map shows ${block.vines_drawn} of ${block.vine_count} vines.` : ""} ${block.geometry_note}`;
}

async function flyDrone() {
  if (!state.parcel) {
    say("Save a parcel first.");
    return;
  }
  if (droneRun) {
    say("The simulated drone is already flying.");
    return;
  }
  document.querySelector("#confirm-layout").hidden = true;
  const response = await fetch("/api/geometry", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      polygon: state.parcel,
      row_spacing: 4.5,
      vine_spacing: 2,
      bearing: null,
      include_vines: false,
    }),
  });
  const flight = await response.json();
  if (!response.ok) {
    say(flight.error || "Drone path failed.");
    return;
  }
  document.querySelector("#bearing").value = String(Math.round(flight.bearing_deg));
  droneRun = { route: flight.route.map((point) => [point.lat, point.lon]), progress: 0, bearing: flight.bearing_deg };
  if (!droneMarker) droneMarker = L.marker(droneRun.route[0], { icon: droneIcon }).addTo(layers.drone);
  layers.route.clearLayers();
  L.polyline(droneRun.route, { color: "#2458a0", weight: 2, dashArray: "6 6" }).addTo(layers.route);
  note("Simulated drone. The blue path is a lawnmower flight, not a photo analysis.");
}

function clearField() {
  ["rows", "vines", "route", "footprint", "dock", "sensors", "anomalies", "robot", "drone"].forEach((name) => layers[name].clearLayers());
  robotMarker = null;
  droneMarker = null;
}

function drawBlock() {
  layers.rows.clearLayers();
  layers.vines.clearLayers();
  layers.route.clearLayers();
  layers.anomalies.clearLayers();
  const block = state.block;
  block.rows.forEach((row) => {
    L.polyline([[row.home.lat, row.home.lon], [row.far.lat, row.far.lon]], { color: "#1f4d38", weight: 2 })
      .bindTooltip(`${row.id} · trellis line · ${row.vine_count} vines`)
      .addTo(layers.rows);
    row.vines.forEach((vine) => {
      L.circleMarker([vine.lat, vine.lon], {
        radius: 2,
        color: "#1f4d38",
        weight: 1,
        fillOpacity: 0.8,
      }).bindTooltip(vine.id).addTo(layers.vines);
    });
  });
  L.polyline(block.route.map((point) => [point.lat, point.lon]), { color: "#8a5a12", weight: 4 }).addTo(layers.route);
  if (state.surveyDone || state.step === "live") {
    block.anomalies.forEach((item) => {
      L.circleMarker([item.lat, item.lon], { radius: 7, color: "#8d341f", fillOpacity: 0.85 })
        .bindTooltip(item.title)
        .on("click", () => selectAnomaly(item))
        .addTo(layers.anomalies);
    });
  }
  drawDock();
  if (state.step === "survey" || state.step === "live") prepareFieldView();
  map.fitBounds(L.polygon(state.parcel).getBounds().pad(0.3), { maxZoom: 18 });
}

function prepareFieldView() {
  if (!state.block || !state.dock) return;
  if (!mission) {
    mission = new Mission(state.block);
    mission.dock = [state.dock.lat, state.dock.lon];
    mission.pos = mission.dock.slice();
  }
  ensureRobot();
}

function drawDock() {
  layers.dock.clearLayers();
  layers.footprint.clearLayers();
  if (!state.dock) return;
  const length = Number(document.querySelector("#dock-length").value) || 8;
  const width = Number(document.querySelector("#dock-width").value) || 5;
  const bearing = state.block ? state.block.bearing_deg : 0;
  L.polygon(footprint(state.dock.lat, state.dock.lon, length, width, bearing), {
    color: "#8a5a12",
    weight: 1,
    dashArray: "4 4",
    fillOpacity: 0.15,
  }).bindTooltip(`Illustrative pad ${length}×${width} m. Not an engineered design.`).addTo(layers.footprint);
  const footprintNote = document.querySelector("#dock-footprint");
  if (footprintNote) {
    footprintNote.textContent = `Preliminary pad ${length} m × ${width} m = ${length * width} m². Includes charging bay, parking, maintenance space, equipment storage and clearance. Illustrative, not an engineered design.`;
  }
  const marker = L.marker([state.dock.lat, state.dock.lon], { draggable: state.surveyDone && !state.confirmed });
  marker.bindTooltip("Dock");
  marker.on("drag", (event) => {
    const ll = event.target.getLatLng();
    state.dock.lat = ll.lat;
    state.dock.lon = ll.lng;
    const pad = footprint(ll.lat, ll.lng, length, width, bearing);
    layers.footprint.eachLayer((layer) => layer.setLatLngs && layer.setLatLngs(pad));
  });
  marker.addTo(layers.dock);
}

document.querySelector("#dock-length").addEventListener("change", drawDock);
document.querySelector("#dock-width").addEventListener("change", drawDock);

function sensor(type, name, point, install, purpose, reason) {
  return {
    id: `${type}-${Math.random().toString(16).slice(2, 6)}`,
    type,
    name,
    lat: point.lat,
    lon: point.lon,
    install,
    purpose,
    reason,
    quality: "illustrative — simulated survey, not a certified layout",
  };
}

function placeSensors() {
  const block = state.block;
  const mid = block.rows[Math.floor(block.rows.length / 2)];
  const west = block.rows.slice().sort((a, b) => a.home.lon - b.home.lon)[0];
  const at = (row, fraction) => {
    if (!row.vines.length) return row.home;
    return row.vines[Math.min(row.vines.length - 1, Math.floor(row.vines.length * fraction))];
  };
  const station = fromXY([state.dock.lat, state.dock.lon], 0, 8);
  state.sensors = [
    sensor("soil-moisture", "Soil moisture", at(mid, 0.5), "25 cm in the row, not in the wheel track", "One middle-of-block soil point from the pass.", "The survey is simulated, so this is a representative spot, not a proven wet zone."),
    sensor("soil-temp", "Soil temperature", at(mid, 0.62), "10 cm, a few metres from the moisture probe", "Pair it with moisture without sharing a hole.", "Offset along the same row."),
    sensor("canopy", "Air temperature and humidity", at(mid, 0.4), "About 1.2 m on the fruiting wire", "Canopy air, not the air above the trellis.", "Middle third of the block."),
    sensor("leaf", "Leaf wetness", at(west, 0.5), "Horizontal plate at leaf height", "West side keeps dew longer in this layout.", "Edge row, still inside the parcel."),
    sensor("wind", "Wind", { lat: station[0], lon: station[1] }, "2 m above the canopy, on the headland", "Wind inside a row is blocked by leaves.", "Headland beside the dock. Electricity supply is unknown."),
    sensor("rain", "Rain gauge", { lat: station[0] + 0.00003, lon: station[1] }, "Open headland, 1 m off the ground", "Rain for the block, not under a vine.", "Same service area as the dock."),
    sensor("weather", "Weather station", { lat: station[0], lon: station[1] + 0.00004 }, "Mast in the service pad", "Shared air reading for the block.", "Illustrative. Confirm power and access before building."),
  ];
  document.querySelector("#sensor-gate").textContent = "Drag a sensor or the dock. Dimensions are a starting sketch, not a certified foundation. Power supply is not known.";
  drawSensors();
  drawDock();
  renderSensorList();
}

function drawSensors() {
  layers.sensors.clearLayers();
  state.sensors.forEach((item) => {
    const marker = L.marker([item.lat, item.lon], {
      draggable: !state.confirmed,
      icon: L.divIcon({ className: "vertex sensor-dot", iconSize: [14, 14] }),
    });
    marker.bindTooltip(item.name);
    marker.on("click", () => {
      state.selectedSensor = item.id;
      renderSensorList();
    });
    marker.on("drag", (event) => {
      const ll = event.target.getLatLng();
      item.lat = ll.lat;
      item.lon = ll.lng;
    });
    marker.addTo(layers.sensors);
  });
}

function renderSensorList() {
  document.querySelector("#sensor-list").innerHTML = state.sensors.map((item) => `
    <div class="place ${item.id === state.selectedSensor ? "signal watch" : ""}">
      <strong>${item.name}</strong>
      <p>${item.install}. ${item.purpose} ${item.reason} ${item.quality}. ${item.lat.toFixed(5)}, ${item.lon.toFixed(5)}</p>
    </div>`).join("");
}

document.querySelector("#add-sensor").addEventListener("click", () => {
  if (!state.surveyDone || state.confirmed) return;
  state.addingSensor = true;
  note("Click the map to drop a sensor.");
});
document.querySelector("#remove-sensor").addEventListener("click", () => {
  if (state.confirmed || !state.selectedSensor) return;
  state.sensors = state.sensors.filter((item) => item.id !== state.selectedSensor);
  state.selectedSensor = null;
  drawSensors();
  renderSensorList();
});

document.querySelector("#survey-start").addEventListener("click", () => {
  if (!state.block) {
    say("Generate rows first.");
    return;
  }
  if (state.surveyDone) {
    say("This survey is already finished.");
    return;
  }
  mission = new Mission(state.block);
  if (state.dock) mission.dock = [state.dock.lat, state.dock.lon];
  mission.start();
  mode = "survey";
  running = true;
  lastObsM = 0;
  state.observations = [];
  state.surveyDone = false;
  drawBlock();
  ensureRobot();
  note("");
});

document.querySelector("#robot-pause").addEventListener("click", () => mission && mission.pause());
document.querySelector("#robot-resume").addEventListener("click", () => mission && mission.resume());
document.querySelector("#robot-home").addEventListener("click", () => mission && mission.returnHome());
document.querySelector("#robot-stop").addEventListener("click", () => {
  running = false;
  if (mission) mission.pause();
});
document.querySelector("#robot-pause-2").addEventListener("click", () => mission && mission.pause());
document.querySelector("#robot-resume-2").addEventListener("click", () => mission && mission.resume());
document.querySelector("#robot-home-2").addEventListener("click", () => mission && mission.returnHome());
document.querySelector("#live-start").addEventListener("click", () => startLive());

function ensureRobot() {
  const at = mission ? mission.pos : state.dock ? [state.dock.lat, state.dock.lon] : null;
  if (!at) return;
  if (!robotMarker) robotMarker = L.marker(at, { icon: robotIcon, zIndexOffset: 800 }).addTo(layers.robot);
  else robotMarker.setLatLng(at);
}

function selectAnomaly(item) {
  state.anomaly = item;
  document.querySelector("#anomaly").innerHTML = `
    <div class="signal watch">
      <strong>${item.title}</strong>
      <p>${item.detail}</p>
      <p>${item.lat.toFixed(5)}, ${item.lon.toFixed(5)} · ${item.severity} · confidence ${item.confidence} · ${item.source}</p>
      <p>${item.causes}</p>
      <p>${item.action}</p>
      <button type="button" id="ask-treat">Ask approval for a simulated treatment</button>
    </div>`;
  document.querySelector("#ask-treat").addEventListener("click", async () => {
    await fetch("/api/approvals", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        issue: item.title,
        product: "unspecified — simulation only",
        where: `${item.lat.toFixed(5)}, ${item.lon.toFixed(5)}`,
      }),
    });
    refreshAsks();
  });
  showStep("live");
}

function fillSummary() {
  const block = state.block;
  const parcelM = state.parcel ? areaM2(state.parcel) : 0;
  const lines = [
    ["Parcel", `${Math.round(parcelM)} m² · ${(parcelM / 10000).toFixed(3)} ha`],
    ["Variety", state.variety],
    ["Training", state.training],
    ["Bearing", block ? `${block.bearing_deg}°` : "—"],
    ["Row spacing", block ? `${block.row_spacing_m} m` : "—"],
    ["Vine spacing", block ? `${block.vine_spacing_m} m` : "—"],
    ["Rows", block ? String(block.row_count) : "—"],
    ["Vines", block ? String(block.vine_count) : "—"],
    ["Survey", state.surveyDone ? `done, ${state.observations.length} simulated observations` : "not finished"],
    ["Sensors", String(state.sensors.length)],
    ["Dock", state.dock ? `${state.dock.lat.toFixed(5)}, ${state.dock.lon.toFixed(5)}` : "—"],
    ["Pad", `${document.querySelector("#dock-length").value} × ${document.querySelector("#dock-width").value} m illustrative`],
  ];
  document.querySelector("#summary").innerHTML = lines.map(([name, value]) => `<div class="place"><strong>${name}</strong><p>${value}</p></div>`).join("");
  document.querySelector("#confirm").disabled = !(state.surveyDone && state.sensors.length && state.dock);
}

document.querySelector("#confirm").addEventListener("click", () => {
  if (!state.surveyDone || !state.sensors.length || !state.dock) {
    say("Survey, sensors and a dock are required.");
    return;
  }
  state.confirmed = true;
  note("Plan locked for this mission. Edit again unlocks it.");
  drawParcel();
  drawDock();
  showStep("live");
  startLive();
});
document.querySelector("#reconfigure").addEventListener("click", () => {
  state.confirmed = false;
  running = false;
  note("Unlocked. Changing rows clears the survey.");
  showStep("planting");
});

function startLive() {
  if (!state.confirmed || !state.block) {
    say("Confirm the plan before live operations.");
    return;
  }
  if (!mission) mission = new Mission(state.block);
  if (state.dock) mission.dock = [state.dock.lat, state.dock.lon];
  if (mission.state === "COMPLETED" || mission.state === "READY" || mission.state === "IDLE") {
    mission.savedPos = null;
    mission.savedProgress = 0;
    mission.progress = 0;
    mission.pos = mission.dock.slice();
    mission.state = mission.battery < 90 ? "DOCKED" : "PATROLLING";
  }
  mode = "live";
  running = true;
  drawBlock();
  ensureRobot();
}

function centroid(ring) {
  const lat = ring.reduce((sum, point) => sum + point[0], 0) / ring.length;
  const lon = ring.reduce((sum, point) => sum + point[1], 0) / ring.length;
  return [lat, lon];
}

let previous = performance.now();
function frame(now) {
  const dt = Math.min(0.05, (now - previous) / 1000);
  previous = now;
  if (droneRun) stepDrone(dt);
  if (mission && running) stepMission(dt);
  updateHud();
  requestAnimationFrame(frame);
}
requestAnimationFrame(frame);

function stepDrone(dt) {
  const speed = 35;
  let left = speed * dt;
  const route = droneRun.route;
  while (left > 0 && droneRun.progress < route.length - 1) {
    const index = Math.floor(droneRun.progress);
    const frac = droneRun.progress - index;
    const span = meters(route[index], route[Math.min(route.length - 1, index + 1)]) || 1;
    const remain = (1 - frac) * span;
    if (left < remain) {
      droneRun.progress += left / span;
      left = 0;
    } else {
      left -= remain;
      droneRun.progress = index + 1;
    }
  }
  const index = Math.min(route.length - 2, Math.floor(droneRun.progress));
  const frac = droneRun.progress - index;
  const lat = route[index][0] + (route[index + 1][0] - route[index][0]) * frac;
  const lon = route[index][1] + (route[index + 1][1] - route[index][1]) * frac;
  if (!droneMarker) droneMarker = L.marker([lat, lon], { icon: droneIcon }).addTo(layers.drone);
  droneMarker.setLatLng([lat, lon]);
  const done = droneRun.progress >= route.length - 1.05;
  document.querySelector("#row-stats").textContent = `Drone ${Math.min(100, Math.round((droneRun.progress / (route.length - 1)) * 100))}% of the simulated flight.`;
  if (done) {
    droneRun = null;
    generateRows(true);
  }
}

function stepMission(dt) {
  const speed = Number(document.querySelector("#speed").value) || 24;
  if (mode === "live" && mission.state === "COMPLETED") {
    mission.savedPos = null;
    mission.savedProgress = 0;
    mission.progress = 0;
    mission.pos = mission.dock.slice();
    mission.state = mission.battery < 90 ? "DOCKED" : "PATROLLING";
  }
  if (mission.state === "DOCKED" || mission.state === "CHARGING") mission.charge(dt);
  else mission.step(speed * dt);
  if (mission.distanceM - lastObsM >= 25 && (mission.state === "SCANNING" || mission.state === "PATROLLING")) {
    lastObsM = mission.distanceM;
    state.observations.push({
      lat: mission.pos[0],
      lon: mission.pos[1],
      source: "simulated",
      soil: Math.round((0.35 + 0.3 * Math.abs(Math.sin(mission.pos[0] * 9000))) * 100) / 100,
    });
  }
  if (mode === "survey" && mission.state === "COMPLETED" && !state.surveyDone) {
    state.surveyDone = true;
    running = false;
    placeSensors();
    document.querySelector("#survey-note").textContent = `Survey finished. ${state.observations.length} simulated points. Sensors are a sketch from that pass.`;
    showStep("sensors");
  }
  ensureRobot();
  const near = (state.block?.anomalies || []).find((item) => meters(mission.pos, [item.lat, item.lon]) < 12);
  if (near && mode === "live" && state.anomaly?.id !== near.id) selectAnomaly(near);
}

function updateHud() {
  const snap = mission ? mission.snapshot() : null;
  const battery = snap ? snap.battery : 0;
  document.querySelector("#battery-fill").style.width = `${battery}%`;
  if (!snap) {
    document.querySelector("#hud-text").textContent = "Idle. No mission yet.";
    return;
  }
  const task = {
    READY: "Ready at the dock",
    PATROLLING: "On the headland",
    SCANNING: `Scanning ${snap.row || "a row"}`,
    RETURNING_TO_DOCK: "Returning to dock",
    DOCKED: "At the dock, charge has not started",
    CHARGING: "Charging at the dock",
    RESUMING: "Leaving the dock for the saved point",
    PAUSED: "Paused",
    COMPLETED: "Route finished",
    IDLE: "Idle",
    ERROR: "Error",
  }[snap.state] || snap.state;
  const progress = snap.totalM ? Math.round((snap.progressM / snap.totalM) * 100) : 0;
  const line = `${snap.state}. ${task}. Battery ${snap.battery}%. Row ${snap.row || "—"}. Travelled ${snap.distanceM} m. Progress ${progress}%. Charges ${snap.charges}. Dock distance ${snap.atDockM} m.`;
  document.querySelector("#hud-text").textContent = `${line} About ${snap.runtimeMin} min left at 0.8 m/s. Observations ${state.observations.length}, all simulated.`;
  const surveyStatus = document.querySelector("#survey-status");
  const liveStatus = document.querySelector("#live-status");
  if (surveyStatus) surveyStatus.textContent = line;
  if (liveStatus) liveStatus.textContent = line;
  document.querySelector("#survey-note").textContent = state.surveyDone
    ? `Survey finished. ${state.observations.length} simulated points.`
    : document.querySelector("#survey-note").textContent;
}

async function refreshAsks() {
  const payload = await fetch("/api/approvals").then((response) => response.json());
  const pending = (payload.approvals || []).filter((item) => item.status === "pending");
  const box = document.querySelector("#asks");
  box.innerHTML = pending.map((item) => `
    <div class="ask" data-id="${item.id}">
      <strong>Simulated treatment — not applied</strong>
      <p>${item.issue}. ${item.product}. ${item.where}</p>
      <div class="row">
        <button class="yes" type="button" data-status="approved">Approve</button>
        <button class="no" type="button" data-status="denied">Deny</button>
      </div>
    </div>`).join("");
  box.querySelectorAll("button").forEach((button) => {
    button.addEventListener("click", async () => {
      const card = button.closest(".ask");
      await fetch(`/api/approvals/${card.dataset.id}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: button.dataset.status }),
      });
      if (button.dataset.status === "approved") {
        note("Approved as a simulation only. No product was applied.");
      }
      refreshAsks();
    });
  });
}

fetch("/api/percept").then((response) => response.json()).then((status) => {
  document.querySelector("#percept-tag").textContent = status.online ? "Percept-1 online" : "Percept-1 offline";
}).catch(() => {});
refreshAsks();
setInterval(refreshAsks, 3000);
window.agroDebug = () => ({
  step: state.step,
  parcel: Boolean(state.parcel),
  variety: state.variety,
  rows: state.block ? state.block.row_count : 0,
  vines: state.block ? state.block.vine_count : 0,
  surveyDone: state.surveyDone,
  confirmed: state.confirmed,
  sensors: state.sensors.length,
  dock: state.dock,
  mission: mission ? mission.snapshot() : null,
  robot: robotMarker ? robotMarker.getLatLng() : null,
  rowLines: layers.rows.getLayers().length,
  vineDots: layers.vines.getLayers().length,
  routeLines: layers.route.getLayers().length,
  running,
  mode,
});
showStep("parcel");
drawParcel();
