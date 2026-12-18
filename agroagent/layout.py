"""Sensor spots and a daily row patrol for one Vienna vineyard block.

Row direction is the longest side of the outline. That is a guess: the map
does not see the actual trellis. The other direction is one switch away.
Rows are 2.2 m apart, which is a normal vine spacing, and the robot turns
on the headland instead of crossing the canopy.
"""

from __future__ import annotations

import math

SAMPLE_PLOT = {
    "name": "Nussberg sample",
    "polygon": [
        [48.26655, 16.3412],
        [48.26655, 16.3426],
        [48.26585, 16.3426],
        [48.26585, 16.3412],
    ],
}

# Administrative box around Vienna, padded a little so a block on the city edge still counts.
VIENNA = {"south": 48.118, "west": 16.182, "north": 48.323, "east": 16.577}

ROW_SPACING_M = 2.2
HEADLAND_M = 3.5
ROBOT_SPEED_MPS = 0.8
MAX_HA = 25
MAX_ROWS = 350


def recommend(polygon: list[list[float]], rows: str = "long") -> dict:
    if rows not in ("long", "across"):
        raise ValueError("Направление рядов задаётся как long или across.")
    points = _validate(polygon)
    _require_vienna(points)
    area = _area_ha(points)
    if area < 0.03:
        raise ValueError("Слишком маленький участок. Обведите хотя бы несколько рядов.")
    if area > MAX_HA:
        raise ValueError("Обведите один блок до 25 га, не весь холм.")

    origin = _centroid(points)
    ring = [_xy(origin, point) for point in points]
    angle = _longest_edge_angle(ring)
    if rows == "across":
        angle += math.pi / 2
    along = (math.cos(angle), math.sin(angle))
    across = (-along[1], along[0])

    row_lines = _row_lines(ring, along, across)
    if len(row_lines) > MAX_ROWS:
        raise ValueError("Блок слишком широкий для одного маршрута. Обведите компактный участок.")
    if len(row_lines) % 2 == 1 and len(row_lines) > 1:
        row_lines = row_lines[:-1]

    path_xy = _patrol(row_lines, ring, along, across)
    path = [_ll(origin, point) for point in path_xy]
    dock = path[0]
    sensors = _sensors(row_lines, ring)

    distance = _path_length(path_xy)
    minutes = int(round(distance / ROBOT_SPEED_MPS / 60))
    patrol = _patrol_copy(len(row_lines), distance, minutes, rows)

    return {
        "area_ha": round(area, 2),
        "centroid": {"lat": round(origin[0], 6), "lon": round(origin[1], 6)},
        "rows_mode": rows,
        "dock": {
            "lat": round(dock[0], 6),
            "lon": round(dock[1], 6),
            "label": "Док",
            "why": (
                "Поставьте станцию на разворотной полосе у начала первого ряда, снаружи кустов. "
                "Нужны зарядка, баки и около 4 м, чтобы робот развернулся. "
                "Каждый день он выезжает отсюда и сюда же возвращается."
            ),
        },
        "sensors": [_sensor_ll(origin, item) for item in sensors],
        "route": [{"lat": round(lat, 6), "lon": round(lon, 6)} for lat, lon in path],
        "patrol": patrol,
    }


def _patrol(row_lines, ring, along, across) -> list[tuple[float, float]]:
    """Drive each row and turn on the headland.

    The dock and the ride home sit on a line just outside the near end of
    every row. That line does not cross the canopy. An even row count
    finishes on this same end.
    """
    near = min(_dot(point, along) for point in ring) - 8

    def park(point):
        return _line_point(across, along, _dot(point, across), near)

    dock_xy = park(row_lines[0][0])
    path = [dock_xy]
    forward = True
    end = dock_xy
    for home, far in row_lines:
        start, finish = (home, far) if forward else (far, home)
        path.extend((start, finish))
        end = finish
        forward = not forward
    path.extend((park(end), dock_xy))
    return path


def _row_lines(ring, along, across, count: int | None = None, spacing: float | None = None):
    step = float(spacing or ROW_SPACING_M)
    projections = [_dot(point, across) for point in ring]
    low = min(projections) + 1.1
    high = max(projections) - 1.1
    width = high - low
    if width < step:
        count = 1
        offsets = [(low + high) / 2]
    else:
        if count is None:
            count = int(width / step) + 1
            if count % 2 == 1:
                count += 1
        count = max(2, count)
        pitch = min(step, width / (count - 1))
        start = (low + high) / 2 - (count - 1) * pitch / 2
        offsets = [start + index * pitch for index in range(count)]

    lines = []
    for offset in offsets:
        pieces = _clip_row(ring, across, along, offset)
        for begin, finish in pieces:
            if _hypot(begin, finish) >= HEADLAND_M * 2 + 2:
                lines.append(_shrink(begin, finish, HEADLAND_M))
            elif _hypot(begin, finish) >= 4:
                lines.append(_shrink(begin, finish, 1))
    if not lines:
        raise ValueError("В этом контуре не получается проложить ряды. Уточните углы.")
    return lines


def _clip_row(ring, across, along, offset: float):
    crossings = []
    for index, start in enumerate(ring):
        end = ring[(index + 1) % len(ring)]
        hit = _edge_hit(start, end, across, along, offset)
        if hit is not None:
            crossings.append(hit)
    if len(crossings) < 2:
        nudged = _clip_row_once(ring, across, along, offset + 0.04)
        return nudged
    return _inside_pieces(ring, across, along, offset, crossings)


def _clip_row_once(ring, across, along, offset: float):
    crossings = []
    for index, start in enumerate(ring):
        end = ring[(index + 1) % len(ring)]
        hit = _edge_hit(start, end, across, along, offset)
        if hit is not None:
            crossings.append(hit)
    if len(crossings) < 2:
        return []
    return _inside_pieces(ring, across, along, offset, crossings)


def _inside_pieces(ring, across, along, offset, crossings):
    unique = []
    for value in sorted(crossings):
        if not unique or abs(value - unique[-1]) > 0.05:
            unique.append(value)
    pieces = []
    for begin, finish in zip(unique, unique[1:]):
        if finish - begin < 1:
            continue
        mid_t = (begin + finish) / 2
        mid = _line_point(across, along, offset, mid_t)
        if _inside(mid, ring):
            pieces.append(
                (
                    _line_point(across, along, offset, begin),
                    _line_point(across, along, offset, finish),
                )
            )
    return pieces


def _edge_hit(start, end, across, along, offset):
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    rx = start[0] - offset * across[0]
    ry = start[1] - offset * across[1]
    det = along[0] * (-dy) - (-dx) * along[1]
    if abs(det) < 1e-8:
        return None
    along_t = ((-dy) * rx - (-dx) * ry) / det
    edge_u = (along[0] * ry - along[1] * rx) / det
    if -1e-6 <= edge_u <= 1 + 1e-6:
        return along_t
    return None


def _sensors(row_lines, ring) -> list[dict]:
    soil_row = row_lines[len(row_lines) // 2]
    canopy_row = row_lines[max(0, len(row_lines) // 3)]
    western = min(row_lines, key=lambda line: (_mid(line)[0], _mid(line)[1]))
    ranked = sorted(row_lines, key=lambda line: _mid(line)[0])
    leaf_row = ranked[max(0, int((len(ranked) - 1) * 0.2))]
    if leaf_row is soil_row and len(ranked) > 1:
        leaf_row = ranked[0]

    soil = _along_point(soil_row, 0.5)
    warm = _along_point(soil_row, 0.68)
    if _hypot(soil, warm) < 4:
        warm = _along_point(soil_row, 0.82)
    canopy = _along_point(canopy_row, 0.45)
    leaf = _along_point(leaf_row, 0.55)
    north = max(ring, key=lambda point: point[1])
    wind = _push_outside(north, (0, 1), ring, 8)

    return [
        {
            "id": "soil-moisture",
            "label": "Влажность почвы",
            "point": soil,
            "why": (
                "В среднем ряду, посередине длины. Штырь между лозами, на глубине 25 см, не в колее. "
                "Это опорная точка: робот потом мерит почву здесь же своим датчиком."
            ),
        },
        {
            "id": "soil-temp",
            "label": "Температура почвы",
            "point": warm,
            "why": (
                "В том же ряду, на несколько метров дальше по шпалере, глубина 10 см. "
                "Рядом с влажностью, но не в одной лунке, чтобы полив одной точки не путал оба показания."
            ),
        },
        {
            "id": "canopy",
            "label": "Климат в кроне",
            "point": canopy,
            "why": (
                "На проволоке плодовой зоны, около 1.2 м от земли, в средней трети блока. "
                "Датчик должен стоять среди листьев: ему нужны температура и влажность воздуха внутри кроны, не над ней."
            ),
        },
        {
            "id": "leaf",
            "label": "Смачивание листа",
            "point": leaf,
            "why": (
                "Пластина горизонтально на высоте листа, в западной части блока, где роса держится дольше. "
                "Не вешайте её на крайнем столбе у дороги: там лист обсыхает раньше, чем в ряду."
            ),
        },
        {
            "id": "wind",
            "label": "Ветер",
            "point": wind,
            "why": (
                "Мачта на северной разворотной полосе, на 2 м выше шпалеры. "
                "Внутри ряда листья занижают ветер, и по такому замеру нельзя решать, можно ли опрыскивать."
            ),
        },
    ]


def _patrol_copy(row_count: int, distance: float, minutes: int, rows: str) -> dict:
    kilometers = distance / 1000
    direction = "вдоль длинной стороны" if rows == "long" else "поперёк длинной стороны"
    hours = minutes / 60
    if hours <= 6:
        summary = (
            f"Каждый день робот выезжает с дока, проходит все {row_count} рядов и возвращается на зарядку. "
            f"Ряды примерно через {ROW_SPACING_M:.1f} м, разворот на краю, не поперёк лоз. "
            f"Направление {direction}. Длина около {kilometers:.1f} км, это около {minutes} мин при {ROBOT_SPEED_MPS:.1f} м/с."
        )
    else:
        summary = (
            f"Полный проход — {row_count} рядов, около {kilometers:.1f} км и {hours:.1f} ч при {ROBOT_SPEED_MPS:.1f} м/с. "
            f"За один световой день так целиком не пройти. Делите блок пополам: сегодня ряды с одной стороны, завтра с другой. "
            f"На карте весь маршрут, направление {direction}, шаг {ROW_SPACING_M:.1f} м, разворот только на краю."
        )
    return {
        "spacing_m": ROW_SPACING_M,
        "row_count": row_count,
        "direction": direction,
        "distance_m": round(distance),
        "minutes": minutes,
        "fits_one_day": hours <= 6,
        "summary": summary,
    }


def _sensor_ll(origin, item) -> dict:
    lat, lon = _ll(origin, item["point"])
    return {
        "id": item["id"],
        "label": item["label"],
        "lat": round(lat, 6),
        "lon": round(lon, 6),
        "why": item["why"],
    }


def _validate(polygon: list) -> list[tuple[float, float]]:
    if not isinstance(polygon, list) or len(polygon) < 3:
        raise ValueError("Нужно хотя бы три угла участка.")
    if len(polygon) > 40:
        raise ValueError("Сорока углов достаточно. Упростите контур.")
    points = []
    for corner in polygon:
        if not isinstance(corner, (list, tuple)) or len(corner) != 2:
            raise ValueError("Каждый угол — это широта и долгота.")
        lat, lon = float(corner[0]), float(corner[1])
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError("Угол лежит вне карты.")
        points.append((lat, lon))
    return points


def _require_vienna(points: list[tuple[float, float]]) -> None:
    for lat, lon in points:
        if not (VIENNA["south"] <= lat <= VIENNA["north"] and VIENNA["west"] <= lon <= VIENNA["east"]):
            raise ValueError("Пока только Вена. Поставьте все углы внутри города.")


def _push_outside(point, direction, ring, first_step: float):
    length = math.hypot(direction[0], direction[1]) or 1
    step = (direction[0] / length, direction[1] / length)
    current = point
    for index in range(1, 14):
        distance = first_step + (index - 1) * 3
        current = (point[0] + step[0] * distance, point[1] + step[1] * distance)
        if not _inside(current, ring):
            return current
    return current


def _shrink(begin, finish, margin: float):
    length = _hypot(begin, finish)
    if length <= margin * 2 + 0.5:
        return begin, finish
    scale = margin / length
    start = (
        begin[0] + (finish[0] - begin[0]) * scale,
        begin[1] + (finish[1] - begin[1]) * scale,
    )
    end = (
        finish[0] + (begin[0] - finish[0]) * scale,
        finish[1] + (begin[1] - finish[1]) * scale,
    )
    return start, end


def _along_point(segment, fraction: float):
    begin, finish = segment
    return (
        begin[0] + (finish[0] - begin[0]) * fraction,
        begin[1] + (finish[1] - begin[1]) * fraction,
    )


def _mid(segment):
    return _along_point(segment, 0.5)


def _line_point(across, along, offset, along_t):
    return (
        offset * across[0] + along_t * along[0],
        offset * across[1] + along_t * along[1],
    )


def _longest_edge_angle(ring) -> float:
    best = -1.0
    angle = 0.0
    for index, start in enumerate(ring):
        end = ring[(index + 1) % len(ring)]
        dx = end[0] - start[0]
        dy = end[1] - start[1]
        length = math.hypot(dx, dy)
        if length > best:
            best = length
            angle = math.atan2(dy, dx)
    return angle


def _inside(point, ring) -> bool:
    x, y = point
    odd = False
    previous = ring[-1]
    for current in ring:
        if (current[1] > y) != (previous[1] > y):
            cross = (previous[0] - current[0]) * (y - current[1]) / (previous[1] - current[1]) + current[0]
            if x < cross:
                odd = not odd
        previous = current
    return odd


def _dot(point, axis) -> float:
    return point[0] * axis[0] + point[1] * axis[1]


def _hypot(a, b) -> float:
    return math.hypot(b[0] - a[0], b[1] - a[1])


def _path_length(points) -> float:
    return sum(_hypot(a, b) for a, b in zip(points, points[1:]))


def _centroid(points: list[tuple[float, float]]) -> tuple[float, float]:
    return (
        sum(lat for lat, _ in points) / len(points),
        sum(lon for _, lon in points) / len(points),
    )


def _xy(origin, point) -> tuple[float, float]:
    north, east = _meters(origin, point)
    return (east, north)


def _ll(origin, point) -> tuple[float, float]:
    dlat, dlon = _degrees(origin[0], point[1], point[0])
    return (origin[0] + dlat, origin[1] + dlon)


def _meters(a, b) -> tuple[float, float]:
    lat_scale = 111_320
    lon_scale = 111_320 * math.cos(math.radians((a[0] + b[0]) / 2))
    return ((b[0] - a[0]) * lat_scale, (b[1] - a[1]) * lon_scale)


def _degrees(latitude: float, north_m: float, east_m: float) -> tuple[float, float]:
    lat_scale = 111_320
    lon_scale = 111_320 * math.cos(math.radians(latitude))
    return (north_m / lat_scale, east_m / lon_scale if lon_scale else 0)


def _area_ha(points: list[tuple[float, float]]) -> float:
    origin = _centroid(points)
    xy = [_xy(origin, point) for point in points]
    total = 0.0
    for index, (x1, y1) in enumerate(xy):
        x2, y2 = xy[(index + 1) % len(xy)]
        total += x1 * y2 - x2 * y1
    return abs(total) / 2 / 10_000


def build_block(
    polygon: list,
    row_spacing: float = ROW_SPACING_M,
    vine_spacing: float = 1.1,
    bearing: float | None = None,
    rows: str = "long",
    include_vines: bool = True,
) -> dict:
    """Rows, vines and the survey route inside one parcel.

    Bearing is degrees clockwise from north. Without it, rows follow the
    longest side. Vine and row positions are geometry, not a site survey.
    """
    if not (1.2 <= float(row_spacing) <= 4.5):
        raise ValueError("Row spacing must be between 1.2 m and 4.5 m.")
    if not (0.6 <= float(vine_spacing) <= 3.0):
        raise ValueError("Vine spacing must be between 0.6 m and 3.0 m.")
    points = _validate(polygon)
    _require_vienna(points)
    area = _area_ha(points)
    if area < 0.03:
        raise ValueError("Parcel is too small. Draw at least a few rows.")
    if area > MAX_HA:
        raise ValueError("Draw one block up to 25 ha, not a whole hillside.")

    origin = _centroid(points)
    ring = [_xy(origin, point) for point in points]
    if bearing is None:
        angle = _longest_edge_angle(ring)
        if rows == "across":
            angle += math.pi / 2
        along = (math.cos(angle), math.sin(angle))
    else:
        rad = math.radians(float(bearing) % 360)
        along = (math.sin(rad), math.cos(rad))
    across = (-along[1], along[0])
    bearing_deg = (math.degrees(math.atan2(along[0], along[1])) + 360) % 360

    row_lines = _row_lines(ring, along, across, spacing=float(row_spacing))
    if len(row_lines) > MAX_ROWS:
        raise ValueError("This block is too wide for one route. Draw a tighter parcel.")
    if len(row_lines) % 2 == 1 and len(row_lines) > 1:
        row_lines = row_lines[:-1]

    near = min(_dot(point, along) for point in ring) - 8

    def park(point):
        return _line_point(across, along, _dot(point, across), near)

    headland_xy = [park(home) for home, _far in row_lines]
    dock_xy = headland_xy[0]
    route_xy = _tagged_route(row_lines, dock_xy, park)
    rows_out = []
    vine_total = 0
    drawn = 0
    row_length = 0.0
    anomalies = []
    anomaly_at = []
    for index, (home, far) in enumerate(row_lines):
        length = _hypot(home, far)
        row_length += length
        vine_xy = _vines(home, far, float(vine_spacing)) if include_vines else []
        vine_total += len(vine_xy)
        keep = []
        for vine_index, vine in enumerate(vine_xy):
            if drawn >= 4000:
                break
            lat, lon = _ll(origin, vine)
            keep.append({"id": f"R{index + 1:02d}-V{vine_index + 1:03d}", "lat": round(lat, 6), "lon": round(lon, 6)})
            drawn += 1
            if vine_index == len(vine_xy) // 2 and len(anomaly_at) < 3 and index in (1, max(1, len(row_lines) // 2), len(row_lines) - 2):
                anomaly_at.append((lat, lon))
        home_ll = _ll(origin, home)
        far_ll = _ll(origin, far)
        rows_out.append(
            {
                "id": f"R{index + 1:02d}",
                "index": index,
                "home": {"lat": round(home_ll[0], 6), "lon": round(home_ll[1], 6)},
                "far": {"lat": round(far_ll[0], 6), "lon": round(far_ll[1], 6)},
                "length_m": round(length, 1),
                "vine_count": len(vine_xy),
                "vines": keep,
            }
        )

    kinds = (
        ("water-stress", "Possible water stress", "watch"),
        ("disease-symptom", "Possible disease symptom", "watch"),
        ("obstacle", "Obstacle in the route", "stop"),
    )
    for (lat, lon), kind in zip(anomaly_at, kinds):
        anomalies.append(
            {
                "id": f"A{len(anomalies) + 1}",
                "lat": round(lat, 6),
                "lon": round(lon, 6),
                "kind": kind[0],
                "title": kind[1],
                "severity": kind[2],
                "source": "simulated",
                "confidence": "low",
                "detail": "Generated for the simulation. No leaf photo, lab test or probe reading backs this point.",
                "causes": "The simulator does not separate drought, disease, damage and shade.",
                "action": "Inspect the vine in person. Nothing is applied without an explicit approval.",
            }
        )

    dock_ll = _ll(origin, dock_xy)
    return {
        "area_ha": round(area, 3),
        "area_m2": round(area * 10_000),
        "bearing_deg": round(bearing_deg, 1),
        "row_spacing_m": float(row_spacing),
        "vine_spacing_m": float(vine_spacing),
        "row_count": len(rows_out),
        "vine_count": vine_total,
        "vines_drawn": drawn,
        "total_row_m": round(row_length),
        "density_per_ha": round(vine_total / area, 1) if area else 0,
        "planted_area_m2": round(min(area * 10_000, row_length * float(row_spacing))),
        "dock": {
            "lat": round(dock_ll[0], 6),
            "lon": round(dock_ll[1], 6),
            "role": "temporary",
            "source": "estimated",
        },
        "headland": [_ll_round(origin, point) for point in headland_xy],
        "rows": rows_out,
        "route": [_route_point(origin, point) for point in route_xy],
        "anomalies": anomalies,
        "geometry_note": "Rows are clipped to the parcel. This is layout math, not a surveyed trellis.",
    }


def _tagged_route(row_lines, dock_xy, park):
    points = [{"xy": dock_xy, "kind": "dock", "row": None}]
    forward = True
    end = dock_xy
    for index, (home, far) in enumerate(row_lines):
        start, finish = (home, far) if forward else (far, home)
        start_end = "home" if forward else "far"
        finish_end = "far" if forward else "home"
        points.append({"xy": start, "kind": "row", "row": index, "end": start_end})
        points.append({"xy": finish, "kind": "row", "row": index, "end": finish_end})
        end = finish
        forward = not forward
    points.append({"xy": park(end), "kind": "headland", "row": None})
    points.append({"xy": dock_xy, "kind": "dock", "row": None})
    return points


def _vines(home, far, spacing: float):
    length = _hypot(home, far)
    if length < spacing:
        return [_along_point((home, far), 0.5)]
    vines = []
    distance = spacing / 2
    while distance < length - 0.15:
        vines.append(_along_point((home, far), distance / length))
        distance += spacing
    return vines


def _ll_round(origin, point) -> dict:
    lat, lon = _ll(origin, point)
    return {"lat": round(lat, 6), "lon": round(lon, 6)}


def _route_point(origin, point) -> dict:
    latlon = _ll_round(origin, point["xy"])
    latlon["kind"] = point["kind"]
    latlon["row"] = point["row"]
    if point.get("end"):
        latlon["end"] = point["end"]
    return latlon
