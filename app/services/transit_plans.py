"""把高德与 Transitous 的行程统一成可在同一张地图上切换的候选方案。"""
from __future__ import annotations

import re

from app.services.coordinate import gcj02_to_wgs84
from app.services.route_geometry import (
    _polyline_length_meters,
    _safe_float,
    _simplify_polyline,
    _validate_coordinate,
)

MAX_TRANSIT_PLANS = 3
_OPAQUE_TRANSIT_ID_RE = re.compile(r"^\d{5,}$")
_KIND_NAMES = {
    "walk": "步行", "bus": "公交", "subway": "地铁", "rail": "铁路",
    "tram": "电车", "ferry": "轮渡",
}
_MODES = {
    "WALK": "walk", "BUS": "bus", "COACH": "bus", "TROLLEYBUS": "bus",
    "SUBWAY": "subway", "METRO": "subway", "TRAM": "tram", "LIGHT_RAIL": "tram",
    "FERRY": "ferry", "SHIP": "ferry", "RAIL": "rail", "TRAIN": "rail",
    "REGIONAL_RAIL": "rail", "REGIONAL_FAST_RAIL": "rail", "LONG_DISTANCE": "rail",
    "HIGHSPEED_RAIL": "rail", "NIGHT_RAIL": "rail", "FUNICULAR": "rail",
    "MONORAIL": "rail", "REGIONAL": "rail", "SUBURBAN": "rail",
}
_GOOGLE_VEHICLES = {
    "SUBWAY": "subway", "METRO_RAIL": "subway",
    "TRAM": "tram", "LIGHT_RAIL": "tram",
    "FERRY": "ferry",
    "RAIL": "rail", "HEAVY_RAIL": "rail", "COMMUTER_TRAIN": "rail",
    "HIGH_SPEED_TRAIN": "rail", "LONG_DISTANCE_TRAIN": "rail",
    "MONORAIL": "rail", "FUNICULAR": "rail", "CABLE_CAR": "rail",
    "GONDOLA_LIFT": "rail",
    "BUS": "bus", "INTERCITY_BUS": "bus", "TROLLEYBUS": "bus",
    "SHARE_TAXI": "bus",
}


def _text(value) -> str:
    # 高德在缺值时可能返回 []，不能把它当成实际的站名。
    return value.strip() if isinstance(value, str) else ""


def _metric(value, default=None):
    number = _safe_float(value)
    return round(number, 1) if number is not None and number >= 0 else default


def _pair(lat, lng):
    lat, lng = _validate_coordinate(lat, lng)
    return [round(lat, 6), round(lng, 6)]


def decode_polyline(encoded: str, precision: int = 6) -> list[list[float]]:
    """Decode signed latitude/longitude deltas at the precision of this leg."""
    if not isinstance(encoded, str) or type(precision) is not int or not 0 <= precision <= 8:
        raise ValueError("无效的公交折线格式")
    scale = 10 ** precision
    coords = [0, 0]
    axis = shift = value = 0
    points = []
    for ch in encoded:
        part = ord(ch) - 63
        if not 0 <= part <= 63 or shift > 35:
            raise ValueError("公交折线编码异常")
        value |= (part & 31) << shift
        if part & 32:
            shift += 5
            continue
        coords[axis] += ~(value >> 1) if value & 1 else value >> 1
        shift = value = 0
        axis = 1 - axis
        if axis == 0:
            points.append(_pair(coords[0] / scale, coords[1] / scale))
    if axis or shift:
        raise ValueError("公交折线不完整")
    return points


def _amap_point(location):
    lng, lat = _text(location).split(",")
    return _pair(*gcj02_to_wgs84(*_validate_coordinate(lat, lng)))


def _amap_path(value):
    return [_amap_point(token) for token in _text(value).split(";") if token.strip()]


def _stop_coord(stop, *, amap=False):
    if not isinstance(stop, dict):
        return None
    if amap and _text(stop.get("location")):
        return _amap_point(stop["location"])
    if not amap and stop.get("lat") is not None and stop.get("lon") is not None:
        return _pair(stop["lat"], stop["lon"])
    return None


def _leg(kind, line, start, end, points, via, source, *, amap=False):
    origin = _stop_coord(start, amap=amap) or (points[0] if points else None)
    target = _stop_coord(end, amap=amap) or (points[-1] if points else None)
    if not origin or not target or (kind != "walk" and len(points) < 2):
        raise ValueError("缺少公交线路轨迹")
    path = []
    for pair in [origin, *points, target]:
        if not path or pair != path[-1]:
            path.append(pair)
    if len(path) < 2:
        if kind == "walk":
            return None
        raise ValueError("公交轨迹没有长度")
    distance = _metric(source.get("distance"))
    if not distance:
        distance = round(_polyline_length_meters(path), 1)
    return {
        "kind": kind, "line": line or _KIND_NAMES[kind],
        "from_stop": _text(start.get("name")), "to_stop": _text(end.get("name")),
        "from_coord": origin, "to_coord": target,
        "via_stops": [
            {"name": _text(s.get("name")), "coord": _stop_coord(s, amap=amap)}
            for s in via if isinstance(s, dict) and _text(s.get("name"))
        ],
        "points": _simplify_polyline(path), "distance_m": distance,
        "duration_s": _metric(source.get("duration")),
    }


def _transitous_line_name(raw) -> str:
    short = _text(raw.get("routeShortName"))
    long_name = _text(raw.get("routeLongName"))
    route = _text(raw.get("route"))
    agency = _text(raw.get("agencyName"))
    for candidate in (short, long_name, route):
        if candidate and not _OPAQUE_TRANSIT_ID_RE.fullmatch(candidate):
            return candidate
    return agency or short or long_name or route


def _transitous_legs(itinerary):
    for raw in itinerary.get("legs") or []:
        kind = _MODES.get(_text(raw.get("mode")).upper())
        if not kind:
            raise ValueError("不可用的公交区段")
        geom = raw.get("legGeometry") or {}
        encoded = _text(geom.get("points"))
        # MOTIS/Transitous 在跨运营商站内换乘时可能返回 cancelled=True 且无几何的 WALK 占位段；
        # 跳过该步行占位由 _connect_walks 平滑衔接两站台，避免误丢整条有效联程铁路。
        if kind == "walk" and (raw.get("cancelled") or not encoded):
            continue
        if raw.get("cancelled"):
            raise ValueError("不可用的公交区段")
        points = decode_polyline(encoded, geom.get("precision", 6))
        line = _transitous_line_name(raw)
        yield _leg(
            kind, line, raw.get("from") or {}, raw.get("to") or {}, points,
            raw.get("intermediateStops") or [], raw,
        )


def _amap_kind(line, category):
    label = _text(category) + line
    if re.search(r"有轨电车|轻轨|路面电车", label):
        return "tram"
    if re.search(r"地铁|港铁|轨道交通|磁悬浮", label):
        return "subway"
    if re.search(r"轮渡|渡轮|渡船|水上巴士|航线", label):
        return "ferry"
    if re.search(r"铁路|城际|市郊列车|高铁|火车", label):
        return "rail"
    return "bus"


def _amap_legs(itinerary):
    for segment in itinerary.get("segments") or []:
        walk = segment.get("walking")
        if isinstance(walk, dict) and walk:
            points = [
                pair for step in walk.get("steps") or []
                for pair in _amap_path(step.get("polyline"))
            ] or _amap_path(walk.get("polyline"))
            start = {"location": walk.get("origin")}
            end = {"location": walk.get("destination")}
            if points or (_stop_coord(start, amap=True) and _stop_coord(end, amap=True)):
                yield _leg("walk", "", start, end, points, [], walk, amap=True)
        bus = segment.get("bus") or {}
        lines = bus.get("buslines") or []
        if not lines:
            if segment.get("railway") or segment.get("taxi"):
                raise ValueError("此方案缺少可用的线路轨迹")
            continue
        # 同一区段中列出的平行线路是备选车次，不能把它们串成多次换乘。
        raw = lines[0]
        name = re.sub(r"\s*[(（][^()（）]*(?:--|→|开往|方向)[^()（）]*[)）]\s*$", "", _text(raw.get("name")))
        yield _leg(
            _amap_kind(name, raw.get("type")), name, raw.get("departure_stop") or {},
            raw.get("arrival_stop") or {}, _amap_path(raw.get("polyline")),
            raw.get("via_stops") or [], raw, amap=True,
        )


def _google_duration_s(value):
    if isinstance(value, (int, float)):
        return _metric(value)
    text = _text(value)
    if text.endswith("s"):
        return _metric(text[:-1])
    return _metric(text)


def _google_stop(stop):
    if not isinstance(stop, dict):
        return {}
    loc = stop.get("location") if isinstance(stop.get("location"), dict) else stop
    latlng = loc.get("latLng") if isinstance(loc, dict) else None
    out = {"name": _text(stop.get("name"))}
    if isinstance(latlng, dict) and latlng.get("latitude") is not None and latlng.get("longitude") is not None:
        out["lat"] = latlng.get("latitude")
        out["lon"] = latlng.get("longitude")
    return out


def _google_line_name(line_obj) -> str:
    if not isinstance(line_obj, dict):
        return ""
    short = _text(line_obj.get("nameShort"))
    full = _text(line_obj.get("name"))
    agencies = line_obj.get("agencies") or []
    agency = _text(agencies[0].get("name")) if agencies and isinstance(agencies[0], dict) else ""
    for candidate in (short, full):
        if candidate and not _OPAQUE_TRANSIT_ID_RE.fullmatch(candidate):
            return candidate
    return agency or short or full


def _google_legs(route):
    for route_leg in route.get("legs") or []:
        if not isinstance(route_leg, dict):
            continue
        for step in route_leg.get("steps") or []:
            if not isinstance(step, dict):
                continue
            mode = _text(step.get("travelMode")).upper()
            if mode not in {"WALK", "TRANSIT"}:
                continue
            encoded = _text((step.get("polyline") or {}).get("encodedPolyline"))
            points = decode_polyline(encoded, 5) if encoded else []
            meta = {
                "distance": step.get("distanceMeters"),
                "duration": _google_duration_s(step.get("staticDuration")),
            }
            if mode == "WALK":
                start = _google_stop({"location": step.get("startLocation")})
                end = _google_stop({"location": step.get("endLocation")})
                if not points and start.get("lat") is not None and end.get("lat") is not None:
                    points = [_pair(start["lat"], start["lon"]), _pair(end["lat"], end["lon"])]
                yield _leg("walk", "", start, end, points, [], meta)
                continue
            details = step.get("transitDetails") or {}
            stops = details.get("stopDetails") or {}
            line_obj = details.get("transitLine") or {}
            vehicle = line_obj.get("vehicle") if isinstance(line_obj.get("vehicle"), dict) else {}
            kind = _GOOGLE_VEHICLES.get(_text(vehicle.get("type")).upper(), "bus")
            dep = _google_stop(stops.get("departureStop") or {"location": step.get("startLocation")})
            arr = _google_stop(stops.get("arrivalStop") or {"location": step.get("endLocation")})
            yield _leg(kind, _google_line_name(line_obj), dep, arr, points, [], meta)


def _connect_walks(legs, start, end):
    """Fill only gaps between real legs, keeping station coordinates on the route."""
    connected = []
    last = _pair(*start)
    for leg in [*legs, None]:
        target = leg["from_coord"] if leg else _pair(*end)
        if last != target:
            connected.append(_leg("walk", "", {}, {}, [last, target], [], {}))
        if leg:
            connected.append(leg)
            last = leg["to_coord"]
    return connected


def _plan(raw, legs, start, end):
    rides = [leg for leg in legs if leg["kind"] != "walk"]
    if not rides:
        return None
    legs = _connect_walks(legs, start, end)
    lines = [leg["line"] for leg in rides]
    points = [legs[0]["points"][0]]
    for leg in legs:
        points.extend(leg["points"][1:])
    walking = sum(leg["distance_m"] for leg in legs if leg["kind"] == "walk")
    duration = _metric(raw.get("duration"))
    if duration is None and all(leg["duration_s"] is not None for leg in legs):
        duration = sum(leg["duration_s"] for leg in legs)
    return {
        "summary": " → ".join(lines), "lines": lines,
        "primary_kind": max(rides, key=lambda leg: leg["distance_m"])["kind"],
        "distance_m": _metric(raw.get("distance")) or round(sum(leg["distance_m"] for leg in legs), 1),
        "duration_s": duration, "walking_distance_m": _metric(raw.get("walking_distance"), round(walking, 1)),
        "transfers": int(_metric(raw.get("transfers"), len(rides) - 1)),
        "points": points, "sub_legs": legs,
    }


def normalise_plans(itineraries, provider, start, end):
    plans = []
    seen = set()
    if provider == "amap":
        parse = _amap_legs
    elif provider == "google":
        parse = _google_legs
    else:
        parse = _transitous_legs
    for raw in itineraries:
        try:
            legs = [leg for leg in parse(raw) if leg]
            raw_meta = (
                {
                    "distance": raw.get("distanceMeters"),
                    "duration": _google_duration_s(raw.get("duration")),
                }
                if provider == "google"
                else raw
            )
            plan = _plan(raw_meta, legs, start, end)
        except (ValueError, TypeError, AttributeError, IndexError, KeyError, OverflowError):
            # A broken alternative must not discard good journeys in the same response.
            continue
        if not plan:
            continue
        rides = [leg for leg in legs if leg["kind"] != "walk"]
        signature = (tuple(plan["lines"]), rides[0]["from_stop"], rides[-1]["to_stop"])
        if signature in seen:
            continue
        seen.add(signature)
        plan["index"] = len(plans)
        plans.append(plan)
        if len(plans) == MAX_TRANSIT_PLANS:
            break
    return plans
