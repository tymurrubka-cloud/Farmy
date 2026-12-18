"""One plan: NASA weather for the plot plus where to put hardware."""

from __future__ import annotations

from agroagent.layout import recommend
from agroagent.nasa import fetch_daily


def build_plan(polygon: list, days: int = 14, rows: str = "long") -> dict:
    placement = recommend(polygon, rows=rows)
    center = placement["centroid"]
    climate = {**fetch_daily(center["lat"], center["lon"], days=days)}
    climate["layout"] = placement
    climate["polygon"] = [[round(float(lat), 6), round(float(lon), 6)] for lat, lon in polygon]
    return climate
