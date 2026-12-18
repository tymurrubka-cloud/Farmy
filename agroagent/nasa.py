"""NASA POWER daily point client for a vineyard block.

The meteorology grid is about 0.5 degrees. A reading describes the cell
around the plot, not a sensor in the canopy.
"""

from __future__ import annotations

import json
import math
from datetime import date, timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

POWER_URL = "https://power.larc.nasa.gov/api/temporal/daily/point"
PARAMETERS = (
    "T2M",
    "T2M_MAX",
    "T2M_MIN",
    "T2MDEW",
    "PRECTOTCORR",
    "RH2M",
    "WS2M",
    "WD2M",
    "ALLSKY_SFC_SW_DWN",
    "GWETTOP",
)
FILL = -999.0
UNITS = {
    "T2M": "C",
    "T2M_MAX": "C",
    "T2M_MIN": "C",
    "T2MDEW": "C",
    "PRECTOTCORR": "mm",
    "RH2M": "%",
    "WS2M": "m/s",
    "WD2M": "degrees",
    "ALLSKY_SFC_SW_DWN": "kWh/m^2/day",
    "GWETTOP": "fraction",
}

_cache: dict[tuple, dict] = {}


class NasaError(RuntimeError):
    pass


def fetch_summer(latitude: float, longitude: float) -> dict:
    """June–August of the latest finished summer. Winter days cannot score a variety."""
    today = date.today()
    year = today.year if today.month >= 9 else today.year - 1
    return fetch_daily(latitude, longitude, start=date(year, 6, 1), end=date(year, 8, 31))


def fetch_daily(
    latitude: float,
    longitude: float,
    days: int = 14,
    start: date | None = None,
    end: date | None = None,
) -> dict:
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise NasaError("Latitude or longitude is out of range.")
    if start is None or end is None:
        days = max(7, min(int(days), 30))
        # POWER trails the calendar by a few days. Ask for a window that has landed.
        end = date.today() - timedelta(days=6)
        start = end - timedelta(days=days - 1)
    key = (round(latitude, 1), round(longitude, 1), start.isoformat(), end.isoformat())
    cached = _cache.get(key)
    if cached is not None:
        return cached

    query = urlencode(
        {
            "parameters": ",".join(PARAMETERS),
            "community": "AG",
            "longitude": f"{longitude:.4f}",
            "latitude": f"{latitude:.4f}",
            "start": start.strftime("%Y%m%d"),
            "end": end.strftime("%Y%m%d"),
            "format": "JSON",
            "time-standard": "LST",
        }
    )
    request = Request(
        f"{POWER_URL}?{query}",
        headers={"User-Agent": "AgroAgent-hackathon/0.1", "Accept": "application/json"},
    )
    try:
        with urlopen(request, timeout=60) as response:
            payload = json.load(response)
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise NasaError(f"NASA POWER returned {exc.code}: {detail}") from exc
    except URLError as exc:
        raise NasaError(f"Could not reach NASA POWER: {exc.reason}") from exc
    except TimeoutError as exc:
        raise NasaError("NASA POWER timed out.") from exc

    climate = summarize(payload, latitude, longitude)
    _cache[key] = climate
    return climate


def summarize(payload: dict, latitude: float, longitude: float) -> dict:
    parameter = (payload.get("properties") or {}).get("parameter") or {}
    missing = [name for name in PARAMETERS if name not in parameter]
    if missing:
        raise NasaError(f"NASA POWER omitted {', '.join(missing)}.")

    dates = sorted({day for series in parameter.values() for day in series})
    rows = []
    for day in dates:
        values = {name: _number(parameter[name].get(day)) for name in PARAMETERS}
        if values["T2M"] is None:
            continue
        rows.append({"date": day, **values})
    if not rows:
        raise NasaError("NASA POWER returned no usable days for this point.")

    def col(name: str) -> list[float]:
        return [row[name] for row in rows if row[name] is not None]

    temps = col("T2M")
    minima = col("T2M_MIN")
    maxima = col("T2M_MAX")
    rain = col("PRECTOTCORR")
    humidity = col("RH2M")
    wind = col("WS2M")
    directions = col("WD2M")
    solar = col("ALLSKY_SFC_SW_DWN")
    soil = col("GWETTOP")

    frost_days = sum(1 for value in minima if value < 0)
    humid_days = sum(1 for value in humidity if value >= 90)
    wettest = max(rows, key=lambda row: row["PRECTOTCORR"] if row["PRECTOTCORR"] is not None else -1)
    coldest = min(rows, key=lambda row: row["T2M_MIN"] if row["T2M_MIN"] is not None else 999)
    wind_from = _compass(_circular_mean(directions)) if directions else None

    stats = {
        "days": len(rows),
        "avg_temp_c": _round(mean(temps), 1),
        "min_temp_c": _round(min(minima), 1) if minima else None,
        "max_temp_c": _round(max(maxima), 1) if maxima else None,
        "rain_mm": _round(sum(rain), 1),
        "avg_humidity_pct": _round(mean(humidity), 0),
        "avg_wind_ms": _round(mean(wind), 1),
        "wind_from": wind_from,
        "avg_solar_kwh_m2": _round(mean(solar), 1),
        "avg_topsoil_wetness": _round(mean(soil), 2),
        "frost_days": frost_days,
        "humid_days": humid_days,
        "wettest_date": _pretty(wettest["date"]),
        "wettest_mm": _round(wettest["PRECTOTCORR"], 1),
        "coldest_date": _pretty(coldest["date"]),
        "coldest_c": _round(coldest["T2M_MIN"], 1),
    }
    header = payload.get("header") or {}
    return {
        "location": {"latitude": round(latitude, 4), "longitude": round(longitude, 4)},
        "period": {
            "start": rows[0]["date"],
            "end": rows[-1]["date"],
            "label": f"{_pretty(rows[0]['date'])} – {_pretty(rows[-1]['date'])}",
        },
        "source": {
            "name": "NASA POWER",
            "api": (header.get("api") or {}).get("version"),
            "community": "AG",
            "time_standard": header.get("time_standard", "LST"),
            "inputs": header.get("sources") or [],
            "note": (
                "Daily satellite and model data on a grid of about 50 km. "
                "It is the weather around the block, not a leaf or a soil probe."
            ),
        },
        "units": UNITS,
        "stats": stats,
        "signals": _signals(stats),
        "series": {
            "dates": [_pretty(row["date"]) for row in rows],
            "tmin": [row["T2M_MIN"] for row in rows],
            "tmax": [row["T2M_MAX"] for row in rows],
            "rain": [row["PRECTOTCORR"] for row in rows],
        },
    }


def _signals(stats: dict) -> list[dict]:
    notes = []
    growing = (stats["avg_temp_c"] or 0) >= 12
    if stats["frost_days"]:
        notes.append(
            {
                "level": "watch",
                "title": "Night frost",
                "text": (
                    f"{stats['frost_days']} of {stats['days']} nights were below 0 °C. "
                    f"The coldest was {stats['coldest_c']} °C on {stats['coldest_date']}. "
                    "Dormant vines can take this. Young grafts and saturated soil are the risk."
                ),
            }
        )
    if stats["avg_humidity_pct"] is not None and stats["avg_humidity_pct"] >= 85:
        if growing:
            text = (
                f"Average humidity was {int(stats['avg_humidity_pct'])}%, "
                f"and {stats['humid_days']} days stayed at or above 90%. "
                "That is downy-mildew weather if leaves are out and nights stay mild."
            )
        else:
            text = (
                f"Average humidity was {int(stats['avg_humidity_pct'])}%, "
                f"with {stats['humid_days']} days at or above 90%. "
                "In winter that means wet wood and slow drying, not a spray call."
            )
        notes.append({"level": "watch" if growing else "info", "title": "Humid air", "text": text})
    if stats["rain_mm"] is not None:
        notes.append(
            {
                "level": "info",
                "title": "Rain",
                "text": (
                    f"{stats['rain_mm']} mm over {stats['days']} days. "
                    f"The wettest day was {stats['wettest_date']} with {stats['wettest_mm']} mm."
                ),
            }
        )
    wetness = stats["avg_topsoil_wetness"]
    if wetness is not None:
        if wetness >= 0.55:
            soil_text = f"Top-soil wetness averaged {wetness} (0 dry, 1 saturated). The cell is wet."
        elif wetness <= 0.25:
            soil_text = f"Top-soil wetness averaged {wetness}. The cell is dry for this season."
        else:
            soil_text = f"Top-soil wetness averaged {wetness} (0 dry, 1 saturated). Moist, not waterlogged."
        notes.append({"level": "info", "title": "Top soil", "text": soil_text})
    if growing and (stats["avg_wind_ms"] or 99) < 4:
        notes.append(
            {
                "level": "ok",
                "title": "Spray wind",
                "text": (
                    f"Average wind was {stats['avg_wind_ms']} m/s"
                    + (f" from the {stats['wind_from']}" if stats["wind_from"] else "")
                    + ". Several hours in this pattern are calm enough for a spot spray."
                ),
            }
        )
    elif not growing:
        notes.append(
            {
                "level": "info",
                "title": "No spray",
                "text": (
                    f"Average temperature was {stats['avg_temp_c']} °C"
                    + (f", wind {stats['avg_wind_ms']} m/s from the {stats['wind_from']}" if stats["wind_from"] else "")
                    + ". Too cold for a treatment. The same feed is what the agent checks again in the growing season."
                ),
            }
        )
    return notes[:5]


def _number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or number <= FILL + 1:
        return None
    return number


def mean(values: list[float]) -> float | None:
    if not values:
        return None
    return sum(values) / len(values)


def _round(value: float | None, digits: int):
    if value is None:
        return None
    return round(value, digits)


def _circular_mean(degrees: list[float]) -> float:
    sin_sum = sum(math.sin(math.radians(item)) for item in degrees)
    cos_sum = sum(math.cos(math.radians(item)) for item in degrees)
    return math.degrees(math.atan2(sin_sum, cos_sum)) % 360


def _compass(degrees: float) -> str:
    names = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
    return names[int((degrees % 360) / 45 + 0.5) % 8]


def _pretty(compact: str) -> str:
    months = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
    return f"{int(compact[6:8])} {months[int(compact[4:6]) - 1]}"
