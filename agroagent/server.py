"""Local map for the hackathon demo. Standard library only."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen
from xml.etree import ElementTree

from agroagent.approvals import create, list_recent, set_status
from agroagent.env import ROOT, load_env
from agroagent.layout import SAMPLE_PLOT, VIENNA, build_block
from agroagent.nasa import NasaError, fetch_daily, fetch_summer
from agroagent.plan import build_plan

MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
}
UA = "AgroAgent-hackathon/0.2 (vineyard demo; local)"
LANDUSE_KINDS = ("vineyard", "farmland", "orchard", "meadow", "grass")
LANDUSE_NOTE = "OSM land-use tag. Not proof the land is for sale or legal to plant."

STATIC = ROOT / "static"


def _get_json(url: str):
    request = Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urlopen(request, timeout=25) as response:
        return json.load(response)


def _post_form(url: str, fields: dict, timeout: int = 12):
    request = Request(
        url,
        data=urlencode(fields).encode(),
        headers={"User-Agent": UA, "Content-Type": "application/x-www-form-urlencoded"},
    )
    with urlopen(request, timeout=timeout) as response:
        return json.load(response)


def _landuse_feature(kind: str, name, ring: list) -> dict:
    return {"landuse": kind, "name": name, "ring": ring, "note": LANDUSE_NOTE}


def _closed_ring(refs: list, nodes: dict):
    points = []
    for ref in refs:
        point = nodes.get(ref)
        if point is None:
            return None
        points.append([point[0], point[1]])
    if len(points) < 4 or points[0] != points[-1]:
        return None
    return points


def _overpass_landuse(south: float, west: float, north: float, east: float):
    query = (
        "[out:json][timeout:12];"
        f'way["landuse"~"{"|".join(LANDUSE_KINDS)}"]({south},{west},{north},{east});'
        "out geom;"
    )
    last_error = "no response"
    for host in (
        "https://overpass.kumi.systems/api/interpreter",
        "https://overpass-api.de/api/interpreter",
    ):
        try:
            payload = _post_form(host, {"data": query})
        except (OSError, HTTPError, URLError, TimeoutError, json.JSONDecodeError, ValueError) as exc:
            last_error = str(exc)
            continue
        if not isinstance(payload, dict) or "elements" not in payload:
            last_error = "unexpected response"
            continue
        features = []
        for element in payload.get("elements") or []:
            tags = element.get("tags") or {}
            kind = tags.get("landuse")
            if kind not in LANDUSE_KINDS:
                continue
            ring = [
                [point["lat"], point["lon"]]
                for point in (element.get("geometry") or [])
                if "lat" in point and "lon" in point
            ]
            if len(ring) >= 3:
                features.append(_landuse_feature(kind, tags.get("name"), ring))
        if features:
            return features, None
    return None, last_error


def _osm_map_landuse(south: float, west: float, north: float, east: float):
    """Small map extract. The public API refuses boxes that contain too many nodes."""
    if north - south > 0.02 or east - west > 0.03:
        raise ValueError("zoom")
    url = f"https://api.openstreetmap.org/api/0.6/map?bbox={west},{south},{east},{north}"
    request = Request(url, headers={"User-Agent": UA, "Accept": "application/xml"})
    try:
        with urlopen(request, timeout=40) as response:
            root = ElementTree.fromstring(response.read())
    except HTTPError as exc:
        detail = exc.read(240).decode("utf-8", "replace").lower()
        if exc.code == 400 and "too many nodes" in detail:
            raise ValueError("zoom") from exc
        raise
    nodes = {}
    ways = {}
    for node in root.findall("node"):
        nodes[node.get("id")] = (float(node.get("lat")), float(node.get("lon")))
    for way in root.findall("way"):
        tags = {tag.get("k"): tag.get("v") for tag in way.findall("tag")}
        ways[way.get("id")] = (tags, [nd.get("ref") for nd in way.findall("nd")])
    features = []
    for tags, refs in ways.values():
        kind = tags.get("landuse")
        if kind not in LANDUSE_KINDS:
            continue
        ring = _closed_ring(refs, nodes)
        if ring:
            features.append(_landuse_feature(kind, tags.get("name"), ring))
    for relation in root.findall("relation"):
        tags = {tag.get("k"): tag.get("v") for tag in relation.findall("tag")}
        kind = tags.get("landuse")
        if kind not in LANDUSE_KINDS:
            continue
        for member in relation.findall("member"):
            if member.get("type") != "way" or member.get("role") not in {"outer", ""}:
                continue
            way = ways.get(member.get("ref"))
            if way is None:
                continue
            ring = _closed_ring(way[1], nodes)
            if ring:
                features.append(_landuse_feature(kind, tags.get("name"), ring))
    return features


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        if path == "/api/sample":
            self._send(200, SAMPLE_PLOT)
            return
        if path == "/api/percept":
            self._send(200, percept_status())
            return
        if path == "/api/approvals":
            self._send(200, {"approvals": list_recent()})
            return
        if path == "/api/landuse":
            self._landuse(query)
            return
        self._file(path)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            payload = self._body()
        except ValueError as exc:
            self._send(400, {"error": str(exc)})
            return
        if path == "/api/plan":
            self._plan(payload)
            return
        if path == "/api/geometry":
            self._geometry(payload)
            return
        if path == "/api/climate":
            self._climate(payload)
            return
        if path == "/api/geocode":
            self._geocode(payload)
            return
        if path == "/api/approvals":
            self._send(200, create(str(payload.get("issue", "")), str(payload.get("product", "")), str(payload.get("where", ""))))
            return
        if path.startswith("/api/approvals/"):
            self._answer(path.rsplit("/", 1)[-1], payload)
            return
        self._send(404, {"error": "Not found."})

    def _geometry(self, payload: dict) -> None:
        try:
            bearing = payload.get("bearing")
            block = build_block(
                payload.get("polygon"),
                row_spacing=float(payload.get("row_spacing") or 2.2),
                vine_spacing=float(payload.get("vine_spacing") or 1.1),
                bearing=None if bearing in (None, "") else float(bearing),
                rows=payload.get("rows") or "long",
                include_vines=payload.get("include_vines", True) is not False,
            )
        except (TypeError, ValueError) as exc:
            self._send(400, {"error": str(exc)})
            return
        self._send(200, block)

    def _climate(self, payload: dict) -> None:
        try:
            lat = float(payload["lat"])
            lon = float(payload["lon"])
            recent = fetch_daily(lat, lon)
            summer = fetch_summer(lat, lon)
        except (KeyError, TypeError, ValueError) as exc:
            self._send(400, {"error": "lat and lon are required."})
            return
        except NasaError as exc:
            self._send(502, {"error": str(exc)})
            return
        self._send(
            200,
            {
                "recent": recent,
                "summer": summer,
                "missing": [
                    "soil pH",
                    "soil texture",
                    "drainage",
                    "slope",
                    "aspect",
                    "legal permission to plant",
                ],
                "note": (
                    "NASA POWER is a roughly 50 km grid. Summer figures are an estimate of the climate band, "
                    "not a variety recommendation and not a soil test."
                ),
            },
        )

    def _geocode(self, payload: dict) -> None:
        query = " ".join(str(payload.get("q", "")).split())
        if len(query) < 2:
            self._send(400, {"error": "Type a place name."})
            return
        url = "https://nominatim.openstreetmap.org/search?" + urlencode(
            {
                "q": query,
                "format": "jsonv2",
                "limit": 5,
                "viewbox": f"{VIENNA['west']},{VIENNA['north']},{VIENNA['east']},{VIENNA['south']}",
                "bounded": 1,
            }
        )
        try:
            rows = _get_json(url)
        except Exception as exc:
            self._send(502, {"error": f"Search failed: {exc}"})
            return
        self._send(
            200,
            {
                "results": [
                    {
                        "label": row.get("display_name"),
                        "lat": float(row["lat"]),
                        "lon": float(row["lon"]),
                    }
                    for row in rows[:5]
                ]
            },
        )

    def _landuse(self, query: dict) -> None:
        try:
            south = float(query["s"][0])
            west = float(query["w"][0])
            north = float(query["n"][0])
            east = float(query["e"][0])
        except (KeyError, IndexError, TypeError, ValueError):
            self._send(400, {"error": "Need a map box: s, w, n, e."})
            return
        south = max(south, VIENNA["south"])
        north = min(north, VIENNA["north"])
        west = max(west, VIENNA["west"])
        east = min(east, VIENNA["east"])
        if north <= south or east <= west:
            self._send(400, {"error": "Need a map box: s, w, n, e."})
            return
        if north - south > 0.08 or east - west > 0.12:
            self._send(400, {"error": "Zoom in, then load land use. The box is too large."})
            return
        features, overpass_error = _overpass_landuse(south, west, north, east)
        source = "OpenStreetMap via Overpass"
        if not features:
            try:
                features = _osm_map_landuse(south, west, north, east)
                source = "OpenStreetMap map extract"
            except ValueError:
                self._send(
                    400,
                    {
                        "error": (
                            "Zoom in closer, then load land use. This view is too large for the map extract. "
                            "You can still draw the parcel by hand."
                        )
                    },
                )
                return
            except (OSError, HTTPError, URLError, TimeoutError, ElementTree.ParseError) as exc:
                detail = overpass_error or str(exc)
                self._send(
                    502,
                    {"error": f"OpenStreetMap land use did not load: {detail}. Draw the parcel by hand."},
                )
                return
        seen = set()
        unique = []
        for feature in features:
            ring = feature["ring"]
            key = (feature["landuse"], round(ring[0][0], 5), round(ring[0][1], 5), len(ring))
            if key in seen:
                continue
            seen.add(key)
            unique.append(feature)
        features = unique
        features.sort(key=lambda item: LANDUSE_KINDS.index(item["landuse"]))
        self._send(
            200,
            {
                "features": features[:80],
                "source": source,
                "permission": "not verified",
            },
        )

    def _file(self, path: str) -> None:
        rel = "index.html" if path in {"", "/"} else path.lstrip("/")
        target = (STATIC / rel).resolve()
        root = STATIC.resolve()
        if target != root and root not in target.parents or not target.is_file():
            self._send(404, {"error": "Not found."})
            return
        body = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(target.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _plan(self, payload: dict) -> None:
        polygon = payload.get("polygon")
        try:
            rows = payload.get("rows") or "long"
            plan = build_plan(polygon, rows=rows)
        except (TypeError, ValueError) as exc:
            self._send(400, {"error": str(exc)})
            return
        except NasaError as exc:
            self._send(502, {"error": str(exc)})
            return
        self._send(200, plan)

    def _answer(self, approval_id: str, payload: dict) -> None:
        try:
            record = set_status(approval_id, str(payload.get("status", "")))
        except ValueError as exc:
            self._send(400, {"error": str(exc)})
            return
        if record is None:
            self._send(404, {"error": "No request with that id."})
            return
        self._send(200, record)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length > 100_000:
            raise ValueError("Request is too large.")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError("Body must be JSON.") from exc
        if not isinstance(payload, dict):
            raise ValueError("Body must be a JSON object.")
        return payload

    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args) -> None:
        print(f"[agroagent] {self.address_string()} {fmt % args}")


def percept_status() -> dict:
    import os
    from urllib.error import HTTPError, URLError
    from urllib.request import Request, urlopen

    load_env()
    online = False
    try:
        request = Request("https://percept.mazed.ai/v1/health", headers={"User-Agent": "AgroAgent"})
        with urlopen(request, timeout=8) as response:
            body = json.load(response)
            online = bool(body.get("ok"))
    except (OSError, HTTPError, URLError, TimeoutError, json.JSONDecodeError):
        online = False
    key = os.environ.get("MAZED_API_KEY", "")
    livekit = all(os.environ.get(name) for name in ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET"))
    return {
        "online": online,
        "model": "percept-1",
        "key_present": key.startswith("mzd_"),
        "livekit_configured": livekit,
        "vision": "camera-or-screen-share",
        "note": (
            "Percept-1 смотрит в камеру во время разговора и говорит по-английски. "
            "Отдельной загрузки фото нет. Если он предложит обработку, запрос появится здесь."
        ),
    }


def main() -> None:
    load_env()
    server = None
    port = 8765
    for candidate in range(8765, 8775):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", candidate), Handler)
            port = candidate
            break
        except OSError:
            continue
    if server is None:
        raise SystemExit("Ports 8765–8774 are all in use.")
    print(f"AgroAgent map: http://127.0.0.1:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
