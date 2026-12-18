"""Ground-robot battery and docking cycle.

Coordinates and charge never come from a language model. One step moves the
robot along a polyline and updates the battery from the metres just travelled.
Charging is refused until the robot is on the dock.
"""

from __future__ import annotations

import math

METERS_PER_PERCENT = 22.0
RESERVE_PERCENT = 20.0
RESTART_PERCENT = 90.0
CHARGE_PERCENT_PER_SECOND = 12.0
DOCK_RADIUS_M = 1.8


def meters(a, b) -> float:
    lat_scale = 111_320
    lon_scale = 111_320 * math.cos(math.radians((a[0] + b[0]) / 2))
    return math.hypot((b[0] - a[0]) * lat_scale, (b[1] - a[1]) * lon_scale)


def lerp(a, b, fraction: float):
    return (a[0] + (b[0] - a[0]) * fraction, a[1] + (b[1] - a[1]) * fraction)


class Travel:
    def __init__(self, points: list[tuple[float, float]]):
        self.points = points
        self.index = 0
        self.into = 0.0

    def position(self):
        if self.index >= len(self.points) - 1:
            return self.points[-1]
        start = self.points[self.index]
        end = self.points[self.index + 1]
        span = meters(start, end) or 1
        return lerp(start, end, min(1, self.into / span))

    def finished(self) -> bool:
        return self.index >= len(self.points) - 1

    def advance(self, distance: float):
        while distance > 0 and not self.finished():
            start = self.points[self.index]
            end = self.points[self.index + 1]
            span = meters(start, end)
            left = span - self.into
            if distance < left or span == 0:
                self.into += distance
                distance = 0
            else:
                distance -= left
                self.index += 1
                self.into = 0
        return self.position(), self.finished()


class Mission:
    def __init__(self, block: dict):
        self.route = [(point["lat"], point["lon"], point.get("row"), point["kind"]) for point in block["route"]]
        self.rows = block["rows"]
        self.headland = [(point["lat"], point["lon"]) for point in block["headland"]]
        self.dock = (block["dock"]["lat"], block["dock"]["lon"])
        self.segment_m = [meters(self.route[i][:2], self.route[i + 1][:2]) for i in range(len(self.route) - 1)]
        self.total_m = sum(self.segment_m)
        self.progress = 0.0
        self.battery = 100.0
        self.state = "READY"
        self.held = None
        self.pos = self.dock
        self.saved_progress = None
        self.saved_pos = None
        self.travel = None
        self.charges = 0
        self.rejected_charges = 0
        self.distance_m = 0.0
        self.row_id = None

    def start(self) -> None:
        self.state = "PATROLLING"
        self.progress = 0.0
        self.pos = self.dock
        self._sync_row()

    def pause(self) -> None:
        if self.state in {"PATROLLING", "SCANNING", "RETURNING_TO_DOCK", "RESUMING"}:
            self.held = self.state
            self.state = "PAUSED"

    def resume(self) -> None:
        if self.state == "PAUSED" and self.held:
            self.state = self.held
            self.held = None

    def return_home(self) -> None:
        if self.state in {"PATROLLING", "SCANNING", "PAUSED"}:
            self._begin_return()

    def step(self, distance: float) -> None:
        if self.state in {"READY", "PAUSED", "DOCKED", "CHARGING", "COMPLETED", "ERROR", "IDLE"}:
            return
        if self.state == "RETURNING_TO_DOCK":
            self._along_travel(distance)
            if self.travel and self.travel.finished() or meters(self.pos, self.dock) <= DOCK_RADIUS_M:
                self.pos = self.dock
                self.state = "DOCKED"
                self.travel = None
            return
        if self.state == "RESUMING":
            self._along_travel(distance)
            if self.travel and self.travel.finished():
                self.progress = self.saved_progress or self.progress
                self.pos = self.saved_pos or self.pos
                self.travel = None
                self.state = "SCANNING"
                self._sync_row()
            return
        if self.state in {"PATROLLING", "SCANNING"}:
            home_m = self._return_length(self.pos)
            if self.progress > 12 and (
                self.battery <= RESERVE_PERCENT or self.battery * METERS_PER_PERCENT < home_m + 8
            ):
                self._begin_return()
                return
            self.progress = min(self.total_m, self.progress + distance)
            self.distance_m += distance
            self.battery = max(0.0, self.battery - distance / METERS_PER_PERCENT)
            self.pos = self._point_at(self.progress)
            self._sync_row()
            self.state = "SCANNING" if self.row_id is not None else "PATROLLING"
            if self.progress >= self.total_m - 0.5:
                self.pos = self.dock
                self.state = "COMPLETED"

    def charge(self, seconds: float) -> bool:
        if self.state not in {"DOCKED", "CHARGING"} or meters(self.pos, self.dock) > DOCK_RADIUS_M:
            self.rejected_charges += 1
            return False
        self.state = "CHARGING"
        self.battery = min(100.0, self.battery + CHARGE_PERCENT_PER_SECOND * seconds)
        if self.battery >= RESTART_PERCENT:
            self.charges += 1
            self._begin_resume()
        return True

    def snapshot(self) -> dict:
        return {
            "state": self.state,
            "battery": round(self.battery, 2),
            "progress_m": round(self.progress, 1),
            "distance_m": round(self.distance_m, 1),
            "row": self.row_id,
            "charges": self.charges,
            "lat": self.pos[0],
            "lon": self.pos[1],
            "at_dock_m": round(meters(self.pos, self.dock), 2),
        }

    def _begin_return(self) -> None:
        self.saved_progress = self.progress
        self.saved_pos = self.pos
        points = self._home_path(self.pos)
        self.travel = Travel(points)
        self.state = "RETURNING_TO_DOCK"

    def _begin_resume(self) -> None:
        if self.saved_pos is None:
            self.progress = 0.0
            self.pos = self.dock
            self.state = "PATROLLING"
            self._sync_row()
            return
        path = list(reversed(self._home_path(self.saved_pos)))
        self.travel = Travel(path)
        self.state = "RESUMING"

    def _along_travel(self, distance: float) -> None:
        if self.travel is None:
            return
        pos, _done = self.travel.advance(distance)
        moved = meters(self.pos, pos)
        self.pos = pos
        self.distance_m += moved
        self.battery = max(0.0, self.battery - moved / METERS_PER_PERCENT)

    def _home_path(self, origin):
        row_index = self._row_near(origin)
        points = [origin]
        if row_index is not None:
            home = self.rows[row_index]["home"]
            points.append((home["lat"], home["lon"]))
            last = min(row_index, len(self.headland) - 1)
            for index in range(last, -1, -1):
                points.append(self.headland[index])
        points.append(self.dock)
        return _dedupe(points)

    def _return_length(self, origin) -> float:
        path = self._home_path(origin)
        return sum(meters(path[i], path[i + 1]) for i in range(len(path) - 1))

    def _row_near(self, origin):
        best = None
        best_d = 1e9
        for row in self.rows:
            for end in (row["home"], row["far"]):
                distance = meters(origin, (end["lat"], end["lon"]))
                if distance < best_d:
                    best_d = distance
                    best = row["index"]
        if best is None or best_d > 80:
            return self._row_from_progress()
        return best

    def _row_from_progress(self):
        walked = 0.0
        for index, span in enumerate(self.segment_m):
            if walked + span >= self.progress:
                row = self.route[index][2]
                if row is None:
                    row = self.route[index + 1][2]
                return row
            walked += span
        return None

    def _point_at(self, progress: float):
        walked = 0.0
        for index, span in enumerate(self.segment_m):
            if walked + span >= progress or span == 0:
                fraction = 0 if span == 0 else (progress - walked) / span
                return lerp(self.route[index][:2], self.route[index + 1][:2], min(1, max(0, fraction)))
            walked += span
        return self.route[-1][:2]

    def _sync_row(self) -> None:
        row = self._row_from_progress()
        self.row_id = None if row is None else self.rows[row]["id"]


def _dedupe(points):
    cleaned = []
    for point in points:
        if not cleaned or meters(cleaned[-1], point) > 0.4:
            cleaned.append(point)
    return cleaned if len(cleaned) >= 2 else [points[0], points[-1]]
