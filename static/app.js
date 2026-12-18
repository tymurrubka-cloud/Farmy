const statusEl = document.querySelector("#plot-status");
const useButton = document.querySelector("#use");
const undoButton = document.querySelector("#undo");
const flipButton = document.querySelector("#flip");
const vienna = {
  south: 48.118,
  west: 16.182,
  north: 48.323,
  east: 16.577,
};
const colors = {
  "soil-moisture": "#1f4d38",
  wind: "#2458a0",
  leaf: "#2f6b4f",
  "soil-temp": "#8a5a12",
  canopy: "#6b3f55",
};

const map = L.map("map", { scrollWheelZoom: true, preferCanvas: true, doubleClickZoom: false });
L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution: "&copy; OpenStreetMap",
}).addTo(map);
const viennaBounds = L.latLngBounds([vienna.south, vienna.west], [vienna.north, vienna.east]);
map.setMaxBounds(viennaBounds.pad(0.08));
map.setMinZoom(11);
map.setView([48.275, 16.36], 13);
L.rectangle(viennaBounds, {
  color: "#1f4d38",
  weight: 1,
  dashArray: "4 6",
  fill: false,
  interactive: false,
}).addTo(map);

let polygonLayer = null;
let routeLayer = null;
const markers = L.layerGroup().addTo(map);
let draft = [];
let draftLayer = null;
let drawing = true;
let rowMode = "long";
let activePolygon = null;

useButton.addEventListener("click", finishDraft);
undoButton.addEventListener("click", undoPoint);
document.querySelector("#redraw").addEventListener("click", startOver);
document.querySelector("#sample").addEventListener("click", loadSample);
flipButton.addEventListener("click", () => {
  if (!activePolygon) return;
  rowMode = rowMode === "long" ? "across" : "long";
  analyze(activePolygon, true);
});

map.on("click", (event) => {
  if (!drawing) return;
  const lat = event.latlng.lat;
  const lon = event.latlng.lng;
  if (!insideVienna(lat, lon)) {
    statusEl.textContent = "Это уже за Веной. Поставьте угол внутри пунктирной рамки.";
    return;
  }
  if (tooClose(lat, lon)) return;
  draft.push([lat, lon]);
  drawDraft();
  refreshDrawButtons();
  statusEl.textContent = `${draft.length} ${cornersWord(draft.length)}. От трёх углов можно замыкать, двойной клик тоже подходит.`;
});

map.on("dblclick", () => {
  if (drawing && draft.length >= 3) finishDraft();
});

function insideVienna(lat, lon) {
  return lat >= vienna.south && lat <= vienna.north && lon >= vienna.west && lon <= vienna.east;
}

function tooClose(lat, lon) {
  if (!draft.length) return false;
  const last = draft[draft.length - 1];
  const north = (lat - last[0]) * 111320;
  const east = (lon - last[1]) * 111320 * Math.cos((lat * Math.PI) / 180);
  return Math.hypot(north, east) < 4;
}

function cornersWord(count) {
  const mod = count % 10;
  if (count % 100 >= 11 && count % 100 <= 14) return "углов";
  if (mod === 1) return "угол";
  if (mod >= 2 && mod <= 4) return "угла";
  return "углов";
}

function refreshDrawButtons() {
  useButton.disabled = draft.length < 3;
  undoButton.disabled = draft.length === 0;
}

function finishDraft() {
  if (draft.length < 3) return;
  analyze(draft.slice());
}

function undoPoint() {
  draft.pop();
  drawDraft();
  refreshDrawButtons();
  statusEl.textContent = draft.length
    ? `${draft.length} ${cornersWord(draft.length)}.`
    : "Приблизьте свой холм и кликните углы блока.";
}

function startOver() {
  drawing = true;
  draft = [];
  activePolygon = null;
  rowMode = "long";
  flipButton.disabled = true;
  refreshDrawButtons();
  clearDraft();
  markers.clearLayers();
  if (polygonLayer) map.removeLayer(polygonLayer);
  if (routeLayer) map.removeLayer(routeLayer);
  polygonLayer = null;
  routeLayer = null;
  document.querySelector("#patrol").textContent = "Сначала обведите участок. Ряды пойдут вдоль длинной стороны, разворот только на краю.";
  document.querySelector("#area").textContent = "";
  document.querySelector("#places").innerHTML = "";
  statusEl.textContent = "Приблизьте свой холм и кликните углы блока. Пока только Вена.";
}

async function loadSample() {
  drawing = false;
  draft = [];
  refreshDrawButtons();
  clearDraft();
  statusEl.textContent = "Загружаю пример на Nussberg.";
  const sample = await fetch("/api/sample").then((response) => response.json());
  analyze(sample.polygon);
}

function drawDraft() {
  clearDraft();
  if (draft.length < 2) return;
  const style = { color: "#1f4d38", weight: 2, dashArray: "6 6" };
  draftLayer = (draft.length >= 3 ? L.polygon(draft, { ...style, fillOpacity: 0.08 }) : L.polyline(draft, style)).addTo(map);
}

function clearDraft() {
  if (draftLayer) {
    map.removeLayer(draftLayer);
    draftLayer = null;
  }
}

async function analyze(polygon, keepRows) {
  if (!keepRows) rowMode = "long";
  drawing = false;
  statusEl.textContent = "Считаю ряды и запрашиваю NASA POWER…";
  const response = await fetch("/api/plan", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ polygon, rows: rowMode }),
  });
  const plan = await response.json();
  if (!response.ok) {
    drawing = true;
    statusEl.textContent = plan.error || "Не получилось построить план.";
    return;
  }
  activePolygon = polygon;
  flipButton.disabled = false;
  drawPlan(plan);
  renderPlan(plan);
}

function drawPlan(plan) {
  markers.clearLayers();
  if (polygonLayer) map.removeLayer(polygonLayer);
  if (routeLayer) map.removeLayer(routeLayer);
  clearDraft();
  polygonLayer = L.polygon(plan.polygon, {
    color: "#1f4d38",
    weight: 2,
    fillColor: "#2f6b4f",
    fillOpacity: 0.08,
  }).addTo(map);
  const route = plan.layout.route.map((point) => [point.lat, point.lon]);
  routeLayer = L.polyline(route, { color: "#8a5a12", weight: 1.6, opacity: 0.9 }).addTo(map);
  plan.layout.sensors.forEach((sensor) => {
    L.circleMarker([sensor.lat, sensor.lon], {
      radius: 7,
      color: "#fffdf8",
      weight: 2,
      fillColor: colors[sensor.id] || "#1f4d38",
      fillOpacity: 1,
    }).bindTooltip(sensor.label).addTo(markers);
  });
  const dock = plan.layout.dock;
  L.circleMarker([dock.lat, dock.lon], {
    radius: 8,
    color: "#1c1915",
    weight: 2,
    fillColor: "#c4a35a",
    fillOpacity: 1,
  }).bindTooltip(dock.label).addTo(markers);
  map.fitBounds(polygonLayer.getBounds().pad(0.35), { maxZoom: 18 });
}

function renderPlan(plan) {
  const stats = plan.stats;
  const patrol = plan.layout.patrol;
  statusEl.textContent = `${patrol.row_count} рядов на карте. Приблизьте, чтобы увидеть проход по каждому ряду.`;
  document.querySelector("#period").textContent = plan.period.label;
  document.querySelector("#stats").innerHTML = [
    [stats.avg_temp_c + "°", "средняя"],
    [stats.min_temp_c + "°", "ночь"],
    [stats.max_temp_c + "°", "день"],
    [stats.rain_mm + " мм", "дождь"],
    [Math.round(stats.avg_humidity_pct) + "%", "влажность"],
    [stats.avg_wind_ms + " м/с", "ветер " + (stats.wind_from || "")],
  ].map(([value, label]) => `<div class="stat"><b>${value}</b><span>${label}</span></div>`).join("");
  document.querySelector("#signals").innerHTML = plan.signals
    .map((signal) => `<div class="signal ${signal.level}"><strong>${signal.title}</strong>${signal.text}</div>`)
    .join("");
  document.querySelector("#source").textContent = plan.source.note;
  document.querySelector("#area").textContent = `Около ${plan.layout.area_ha} га. Если ряды на деле смотрят иначе, нажмите «Повернуть ряды».`;
  document.querySelector("#patrol").textContent = patrol.summary;
  const dock = plan.layout.dock;
  const places = [`<div class="place"><strong>${dock.label}</strong><p>${dock.why}</p></div>`]
    .concat(plan.layout.sensors.map((sensor) => `<div class="place"><strong>${sensor.label}</strong><p>${sensor.why}</p></div>`));
  document.querySelector("#places").innerHTML = places.join("");
  drawChart(plan.series);
}

function drawChart(series) {
  const canvas = document.querySelector("#chart");
  const ctx = canvas.getContext("2d");
  const width = canvas.width;
  const height = canvas.height;
  ctx.clearRect(0, 0, width, height);
  const temps = series.tmin.concat(series.tmax).filter((value) => value != null);
  if (!temps.length) return;
  const min = Math.min(...temps, 0) - 1;
  const max = Math.max(...temps, 0) + 1;
  const step = width / Math.max(series.dates.length - 1, 1);
  const y = (value) => height - 16 - ((value - min) / (max - min)) * (height - 28);
  ctx.strokeStyle = "#e2d9c8";
  ctx.beginPath();
  ctx.moveTo(0, y(0));
  ctx.lineTo(width, y(0));
  ctx.stroke();
  stroke(ctx, series.tmin, step, y, "#2458a0");
  stroke(ctx, series.tmax, step, y, "#8d341f");
  ctx.fillStyle = "#5e584e";
  ctx.font = "12px Segoe UI";
  ctx.fillText(series.dates[0], 4, height - 2);
  ctx.fillText("ночь", 4, 12);
  ctx.fillStyle = "#8d341f";
  ctx.fillText("день", 48, 12);
}

function stroke(ctx, values, step, y, color) {
  ctx.beginPath();
  ctx.strokeStyle = color;
  ctx.lineWidth = 2;
  values.forEach((value, index) => {
    if (value == null) return;
    const x = index * step;
    if (index === 0) ctx.moveTo(x, y(value));
    else ctx.lineTo(x, y(value));
  });
  ctx.stroke();
}

async function refreshPercept() {
  const status = await fetch("/api/percept").then((response) => response.json());
  const tag = document.querySelector("#percept-tag");
  tag.textContent = status.online ? "Percept-1 online" : "Percept-1 offline";
  document.querySelector("#percept-note").textContent = status.note;
}

async function refreshAsks() {
  const payload = await fetch("/api/approvals").then((response) => response.json());
  const box = document.querySelector("#asks");
  const pending = (payload.approvals || []).filter((item) => item.status === "pending");
  if (!pending.length) {
    box.innerHTML = "";
    return;
  }
  box.innerHTML = pending.map((item) => `
    <div class="ask" data-id="${item.id}">
      <strong>Обработать эту точку?</strong>
      <p>${item.issue}</p>
      <p>${item.product} · ${item.where}</p>
      <div class="row">
        <button class="yes" type="button" data-status="approved">Разрешить</button>
        <button class="no" type="button" data-status="denied">Отказать</button>
      </div>
    </div>
  `).join("");
  box.querySelectorAll("button").forEach((button) => {
    button.addEventListener("click", async () => {
      const card = button.closest(".ask");
      await fetch(`/api/approvals/${card.dataset.id}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: button.dataset.status }),
      });
      refreshAsks();
    });
  });
}

refreshDrawButtons();
refreshPercept();
refreshAsks();
setInterval(refreshAsks, 2000);
