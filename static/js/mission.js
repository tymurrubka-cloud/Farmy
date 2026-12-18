/**
 * Ground-robot state machine. Same rules as agroagent/mission.py:
 * battery falls with metres travelled, and charging is refused until the
 * marker is on the dock.
 */

export const METERS_PER_PERCENT = 22;
export const RESERVE_PERCENT = 20;
export const RESTART_PERCENT = 90;
export const CHARGE_PERCENT_PER_SECOND = 12;
const DOCK_RADIUS_M = 1.8;

function meters(a, b) {
  const latScale = 111320;
  const lonScale = 111320 * Math.cos((((a[0] + b[0]) / 2) * Math.PI) / 180);
  return Math.hypot((b[0] - a[0]) * latScale, (b[1] - a[1]) * lonScale);
}

function lerp(a, b, fraction) {
  return [a[0] + (b[0] - a[0]) * fraction, a[1] + (b[1] - a[1]) * fraction];
}

function dedupe(points) {
  const cleaned = [];
  points.forEach((point) => {
    if (!cleaned.length || meters(cleaned[cleaned.length - 1], point) > 0.4) cleaned.push(point);
  });
  return cleaned.length >= 2 ? cleaned : [points[0], points[points.length - 1]];
}

class Travel {
  constructor(points) {
    this.points = points;
    this.index = 0;
    this.into = 0;
  }

  position() {
    if (this.index >= this.points.length - 1) return this.points[this.points.length - 1];
    const start = this.points[this.index];
    const end = this.points[this.index + 1];
    const span = meters(start, end) || 1;
    return lerp(start, end, Math.min(1, this.into / span));
  }

  finished() {
    return this.index >= this.points.length - 1;
  }

  advance(distance) {
    while (distance > 0 && !this.finished()) {
      const start = this.points[this.index];
      const end = this.points[this.index + 1];
      const span = meters(start, end);
      const left = span - this.into;
      if (distance < left || span === 0) {
        this.into += distance;
        distance = 0;
      } else {
        distance -= left;
        this.index += 1;
        this.into = 0;
      }
    }
    return this.position();
  }
}

export class Mission {
  constructor(block) {
    this.route = block.route.map((point) => [point.lat, point.lon, point.row, point.kind]);
    this.rows = block.rows;
    this.headland = block.headland.map((point) => [point.lat, point.lon]);
    this.dock = [block.dock.lat, block.dock.lon];
    this.segmentM = this.route.slice(0, -1).map((point, index) => meters(point, this.route[index + 1]));
    this.totalM = this.segmentM.reduce((sum, value) => sum + value, 0);
    this.progress = 0;
    this.battery = 100;
    this.state = "READY";
    this.held = null;
    this.pos = this.dock.slice();
    this.savedProgress = null;
    this.savedPos = null;
    this.travel = null;
    this.charges = 0;
    this.rejectedCharges = 0;
    this.distanceM = 0;
    this.rowId = null;
  }

  start() {
    this.state = "PATROLLING";
    this.progress = 0;
    this.pos = this.dock.slice();
    this.syncRow();
  }

  pause() {
    if (["PATROLLING", "SCANNING", "RETURNING_TO_DOCK", "RESUMING"].includes(this.state)) {
      this.held = this.state;
      this.state = "PAUSED";
    }
  }

  resume() {
    if (this.state === "PAUSED" && this.held) {
      this.state = this.held;
      this.held = null;
    }
  }

  returnHome() {
    if (["PATROLLING", "SCANNING", "PAUSED"].includes(this.state)) this.beginReturn();
  }

  step(distance) {
    if (["READY", "PAUSED", "DOCKED", "CHARGING", "COMPLETED", "ERROR", "IDLE"].includes(this.state)) return;
    if (this.state === "RETURNING_TO_DOCK") {
      this.alongTravel(distance);
      if ((this.travel && this.travel.finished()) || meters(this.pos, this.dock) <= DOCK_RADIUS_M) {
        this.pos = this.dock.slice();
        this.state = "DOCKED";
        this.travel = null;
      }
      return;
    }
    if (this.state === "RESUMING") {
      this.alongTravel(distance);
      if (this.travel && this.travel.finished()) {
        this.progress = this.savedProgress || this.progress;
        this.pos = (this.savedPos || this.pos).slice();
        this.travel = null;
        this.state = "SCANNING";
        this.syncRow();
      }
      return;
    }
    if (this.state === "PATROLLING" || this.state === "SCANNING") {
      const homeM = this.returnLength(this.pos);
      if (this.progress > 12 && (this.battery <= RESERVE_PERCENT || this.battery * METERS_PER_PERCENT < homeM + 8)) {
        this.beginReturn();
        return;
      }
      this.progress = Math.min(this.totalM, this.progress + distance);
      this.distanceM += distance;
      this.battery = Math.max(0, this.battery - distance / METERS_PER_PERCENT);
      this.pos = this.pointAt(this.progress);
      this.syncRow();
      this.state = this.rowId ? "SCANNING" : "PATROLLING";
      if (this.progress >= this.totalM - 0.5) {
        this.pos = this.dock.slice();
        this.state = "COMPLETED";
      }
    }
  }

  charge(seconds) {
    if (!["DOCKED", "CHARGING"].includes(this.state) || meters(this.pos, this.dock) > DOCK_RADIUS_M) {
      this.rejectedCharges += 1;
      return false;
    }
    this.state = "CHARGING";
    this.battery = Math.min(100, this.battery + CHARGE_PERCENT_PER_SECOND * seconds);
    if (this.battery >= RESTART_PERCENT) {
      this.charges += 1;
      this.beginResume();
    }
    return true;
  }

  snapshot() {
    const runtimeM = (this.battery * METERS_PER_PERCENT) / 0.8 / 60;
    return {
      state: this.state,
      battery: Math.round(this.battery * 10) / 10,
      progressM: Math.round(this.progress),
      distanceM: Math.round(this.distanceM),
      totalM: Math.round(this.totalM),
      row: this.rowId,
      charges: this.charges,
      lat: this.pos[0],
      lon: this.pos[1],
      atDockM: Math.round(meters(this.pos, this.dock) * 10) / 10,
      runtimeMin: Math.max(0, Math.round(runtimeM)),
    };
  }

  beginReturn() {
    this.savedProgress = this.progress;
    this.savedPos = this.pos.slice();
    this.travel = new Travel(this.homePath(this.pos));
    this.state = "RETURNING_TO_DOCK";
  }

  beginResume() {
    if (!this.savedPos) {
      this.progress = 0;
      this.pos = this.dock.slice();
      this.state = "PATROLLING";
      this.syncRow();
      return;
    }
    this.travel = new Travel(this.homePath(this.savedPos).slice().reverse());
    this.state = "RESUMING";
  }

  alongTravel(distance) {
    if (!this.travel) return;
    const next = this.travel.advance(distance);
    const moved = meters(this.pos, next);
    this.pos = next;
    this.distanceM += moved;
    this.battery = Math.max(0, this.battery - moved / METERS_PER_PERCENT);
  }

  homePath(origin) {
    const rowIndex = this.rowNear(origin);
    const points = [origin.slice()];
    if (rowIndex !== null && rowIndex !== undefined) {
      const home = this.rows[rowIndex].home;
      points.push([home.lat, home.lon]);
      const last = Math.min(rowIndex, this.headland.length - 1);
      for (let index = last; index >= 0; index -= 1) points.push(this.headland[index]);
    }
    points.push(this.dock);
    return dedupe(points);
  }

  returnLength(origin) {
    const path = this.homePath(origin);
    let total = 0;
    for (let i = 0; i < path.length - 1; i += 1) total += meters(path[i], path[i + 1]);
    return total;
  }

  rowNear(origin) {
    let best = null;
    let bestD = 1e9;
    this.rows.forEach((row) => {
      [row.home, row.far].forEach((end) => {
        const distance = meters(origin, [end.lat, end.lon]);
        if (distance < bestD) {
          bestD = distance;
          best = row.index;
        }
      });
    });
    if (best === null || bestD > 80) return this.rowFromProgress();
    return best;
  }

  rowFromProgress() {
    let walked = 0;
    for (let index = 0; index < this.segmentM.length; index += 1) {
      const span = this.segmentM[index];
      if (walked + span >= this.progress) {
        const row = this.route[index][2] ?? this.route[index + 1][2];
        return row;
      }
      walked += span;
    }
    return null;
  }

  pointAt(progress) {
    let walked = 0;
    for (let index = 0; index < this.segmentM.length; index += 1) {
      const span = this.segmentM[index];
      if (walked + span >= progress || span === 0) {
        const fraction = span === 0 ? 0 : (progress - walked) / span;
        return lerp(this.route[index], this.route[index + 1], Math.min(1, Math.max(0, fraction)));
      }
      walked += span;
    }
    return this.route[this.route.length - 1];
  }

  syncRow() {
    const row = this.rowFromProgress();
    this.rowId = row === null || row === undefined ? null : this.rows[row].id;
  }
}
