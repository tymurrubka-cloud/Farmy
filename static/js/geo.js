/** Local metres on the Vienna latitude. Layout math, not a survey. */

export function meters(a, b) {
  const latScale = 111320;
  const lonScale = 111320 * Math.cos((((a[0] + b[0]) / 2) * Math.PI) / 180);
  return Math.hypot((b[0] - a[0]) * latScale, (b[1] - a[1]) * lonScale);
}

export function areaM2(ring) {
  if (!ring || ring.length < 3) return 0;
  const origin = ring[0];
  const xy = ring.map((point) => toXY(origin, point));
  let sum = 0;
  for (let i = 0; i < xy.length; i += 1) {
    const [x1, y1] = xy[i];
    const [x2, y2] = xy[(i + 1) % xy.length];
    sum += x1 * y2 - x2 * y1;
  }
  return Math.abs(sum) / 2;
}

export function toXY(origin, point) {
  const latScale = 111320;
  const lonScale = 111320 * Math.cos((origin[0] * Math.PI) / 180);
  return [(point[1] - origin[1]) * lonScale, (point[0] - origin[0]) * latScale];
}

export function fromXY(origin, east, north) {
  const latScale = 111320;
  const lonScale = 111320 * Math.cos((origin[0] * Math.PI) / 180);
  return [origin[0] + north / latScale, origin[1] + east / lonScale];
}

export function footprint(lat, lon, lengthM, widthM, bearingDeg) {
  const rad = (bearingDeg * Math.PI) / 180;
  const along = [Math.sin(rad), Math.cos(rad)];
  const across = [-along[1], along[0]];
  const origin = [lat, lon];
  const corners = [
    [-lengthM / 2, -widthM / 2],
    [lengthM / 2, -widthM / 2],
    [lengthM / 2, widthM / 2],
    [-lengthM / 2, widthM / 2],
  ];
  return corners.map(([alongM, acrossM]) => {
    const east = along[0] * alongM + across[0] * acrossM;
    const north = along[1] * alongM + across[1] * acrossM;
    return fromXY(origin, east, north);
  });
}

export function inVienna(lat, lon) {
  return lat >= 48.118 && lat <= 48.323 && lon >= 16.182 && lon <= 16.577;
}
