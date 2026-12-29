"""Offline subdivision matching and illustrated plates for the journey header.

The generated Natural Earth index contains only public boundaries. Only tiles
are cached, never a visitor's coordinates. A three-degree tile includes a margin
so that a photo just offshore can still be matched to the nearest shore.
"""
from __future__ import annotations

import json
import logging
import math
from collections import Counter
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile, ZipFile

logger = logging.getLogger(__name__)
_APP = Path(__file__).resolve().parents[1]
_ARCHIVE = _APP / "data/region-atlas.zip"
_ART = _APP / "static/img/regions/detail"
_NEAR_SHORE_KM = 2.5


@lru_cache(maxsize=1)
def _atlas():
    # Keep the compressed data in memory so a running Windows server doesn't lock the file.
    archive = ZipFile(BytesIO(_ARCHIVE.read_bytes()))
    return archive, json.loads(archive.read("catalog.json"))


@lru_cache(maxsize=48)
def _tile(tile_x, tile_y):
    archive, _ = _atlas()
    try:
        return json.loads(archive.read(f"{tile_x}_{tile_y}.json"))
    except KeyError:
        return []


def _contains(rings, x, y):
    # Even/odd crossings also subtract the holes of enclaves and inland lakes.
    inside = False
    for ring in rings:
        ax, ay = ring[-1]
        for bx, by in ring:
            if (ay > y) != (by > y) and x < ax + (bx - ax) * (y - ay) / (by - ay):
                inside = not inside
            ax, ay = bx, by
    return inside


def _distance_squared(rings, x, y, cosine):
    best = math.inf
    for ring in rings:
        ax, ay = (ring[-1][0] - x) * cosine, ring[-1][1] - y
        for px, py in ring:
            bx, by = (px - x) * cosine, py - y
            dx, dy = bx - ax, by - ay
            length = dx * dx + dy * dy
            t = max(0, min(1, -(ax * dx + ay * dy) / length)) if length else 0
            best = min(best, (ax + t * dx) ** 2 + (ay + t * dy) ** 2)
            ax, ay = bx, by
    return best


def subdivision_at(lat: float, lng: float) -> str | None:
    """Return an area key for a validated WGS-84 coordinate, or None at sea."""
    _, catalog = _atlas()
    step, scale = catalog["step"], catalog["scale"]
    areas = _tile(math.floor(lng / step), math.floor(lat / step))
    if not areas:
        return None
    x, y = lng * scale, lat * scale
    cosine = max(.14, math.cos(math.radians(lat)))
    padding = _NEAR_SHORE_KM * scale / 111.2
    nearby = []
    for code, (west, south, east, north), rings in areas:
        if not (south - padding <= y <= north + padding and west - padding / cosine <= x <= east + padding / cosine):
            continue
        if west <= x <= east and south <= y <= north and _contains(rings, x, y):
            return code
        nearby.append((code, rings))
    best_distance = padding * padding
    best_code = None
    for code, rings in nearby:
        distance = _distance_squared(rings, x, y, cosine)
        if distance < best_distance:
            best_distance, best_code = distance, code
    return best_code


@lru_cache(maxsize=1)
def _prints():
    prints = {}
    for path in sorted(_ART.glob("*/manifest.json")):
        for key, image in json.loads(path.read_text(encoding="utf-8")).items():
            left, top, width, height = image["crop"]
            full_w, full_h = image["size"]
            # Intrinsic dimensions and offsets are computed once for the entire atlas.
            prints[key] = {
                "file": f"img/regions/detail/{path.parent.name}/{image['file']}",
                "alt": image["alt"],
                "aspect": round(width / height, 5),
                "width": round(100 * full_w / width, 5),
                "height": round(100 * full_h / height, 5),
                "left": round(-100 * left / width, 5),
                "top": round(-100 * top / height, 5),
            }
    return prints


def _plate(code):
    _, catalog = _atlas()
    entry = catalog["areas"].get(code)
    if not entry:
        return None
    country, name, landscape, polygon = entry
    prints = _prints()
    country_name = catalog["countries"][country]
    artwork = prints.get(code) or prints.get(country)
    scenery = prints.get(landscape)
    if not artwork or not scenery:
        return None
    label = name if name and name == country_name else " · ".join(filter(None, [country_name, name]))
    return {
        "code": code,
        "label": label,
        "art": artwork,
        "landscape": scenery,
        "outline": ",".join(f"{x}% {y}%" for x, y in polygon),
    }


def subdivision_detail(code: str) -> dict | None:
    """Return enriched metadata (country + subdivision + plate artwork) for one area key."""
    try:
        _, catalog = _atlas()
        entry = catalog["areas"].get(code)
        if not entry:
            return None
        country, name, landscape, polygon = entry
        country_name = catalog["countries"].get(country, country)
        plate = _plate(code)
        label = (
            plate["label"]
            if plate
            else (name if name and name == country_name else " · ".join(filter(None, [country_name, name])))
        )
        return {
            "code": code,
            "country_code": country,
            "country_name": country_name,
            "name": name or country_name,
            "label": label,
            "art": plate["art"] if plate else None,
            "landscape": plate["landscape"] if plate else None,
            "outline": plate["outline"] if plate else ",".join(f"{x}% {y}%" for x, y in polygon),
            "outline_points": [[x, y] for x, y in polygon],
        }
    except (OSError, BadZipFile, ValueError, KeyError, TypeError):
        return None


def _simplify_ring(ring: list[list[float]], tolerance: float) -> list[list[float]]:
    """Ramer-Douglas-Peucker simplification for a closed lat/lng ring."""
    if len(ring) <= 4 or tolerance <= 0:
        return ring
    tol_sq = tolerance * tolerance

    def _dist_sq(pt: list[float], a: list[float], b: list[float]) -> float:
        dx = b[0] - a[0]
        dy = b[1] - a[1]
        if dx == 0.0 and dy == 0.0:
            return (pt[0] - a[0]) ** 2 + (pt[1] - a[1]) ** 2
        t = max(0.0, min(1.0, ((pt[0] - a[0]) * dx + (pt[1] - a[1]) * dy) / (dx * dx + dy * dy)))
        px = a[0] + t * dx
        py = a[1] + t * dy
        return (pt[0] - px) ** 2 + (pt[1] - py) ** 2

    keep = [False] * len(ring)
    keep[0] = True
    keep[-1] = True
    stack = [(0, len(ring) - 1)]
    while stack:
        start, end = stack.pop()
        max_d = -1.0
        idx = -1
        a, b = ring[start], ring[end]
        for i in range(start + 1, end):
            d = _dist_sq(ring[i], a, b)
            if d > max_d:
                max_d = d
                idx = i
        if max_d > tol_sq and idx != -1:
            keep[idx] = True
            stack.append((start, idx))
            stack.append((idx, end))
    return [ring[i] for i, flag in enumerate(keep) if flag]


def basemap_polygons(
    min_lat: float,
    min_lng: float,
    max_lat: float,
    max_lng: float,
    *,
    visited_codes: set[str] | frozenset[str] = frozenset(),
    max_land_rings: int = 240,
    max_visited_rings: int = 160,
) -> dict:
    """Extract simplified offline land & visited-region polygons for a map bounding box.

    Used by the annual summary canvas map so exports render real cartographic
    coastlines offline with zero external tile requests or CORS tainting.
    """
    try:
        _, catalog = _atlas()
        step = int(catalog["step"])
        scale = float(catalog["scale"])
    except (OSError, BadZipFile, ValueError, KeyError, TypeError):
        return {"visited": [], "land": []}

    lat0 = max(-84.0, min(84.0, float(min_lat)))
    lat1 = max(-84.0, min(84.0, float(max_lat)))
    lng0 = max(-180.0, min(180.0, float(min_lng)))
    lng1 = max(-180.0, min(180.0, float(max_lng)))
    if lat0 > lat1:
        lat0, lat1 = lat1, lat0
    if lng0 > lng1:
        lng0, lng1 = lng1, lng0

    span = max(lat1 - lat0, lng1 - lng0, 0.25)
    tolerance = max(0.006, min(0.32, span / 240.0))
    min_ring_span = span * 0.008

    tx0 = math.floor(lng0 / step)
    tx1 = math.floor(lng1 / step)
    ty0 = math.floor(lat0 / step)
    ty1 = math.floor(lat1 / step)

    tile_coords: list[tuple[int, int]] = [
        (tx, ty) for tx in range(tx0, tx1 + 1) for ty in range(ty0, ty1 + 1)
    ]
    # Keep wide multi-continent spans fast by sampling a uniform grid of tiles when huge.
    if len(tile_coords) > 280:
        stride = max(2, int(math.ceil(math.sqrt(len(tile_coords) / 220.0))))
        tile_coords = [
            (tx, ty)
            for tx in range(tx0, tx1 + 1, stride)
            for ty in range(ty0, ty1 + 1, stride)
        ]

    visited_set = set(visited_codes or ())
    seen_rings: set[tuple[str, int, int, int]] = set()
    visited_candidates: list[tuple[float, list[list[float]]]] = []
    land_candidates: list[tuple[float, list[list[float]]]] = []

    x_min, x_max = lng0 * scale, lng1 * scale
    y_min, y_max = lat0 * scale, lat1 * scale

    for tx, ty in tile_coords:
        areas = _tile(tx, ty)
        for code, (west, south, east, north), rings in areas:
            if east < x_min or west > x_max or north < y_min or south > y_max:
                continue
            is_visited = code in visited_set
            for ring in rings:
                if len(ring) < 3:
                    continue
                xs = [pt[0] for pt in ring]
                ys = [pt[1] for pt in ring]
                r_span_lng = (max(xs) - min(xs)) / scale
                r_span_lat = (max(ys) - min(ys)) / scale
                area_proxy = max(r_span_lng, r_span_lat)
                if not is_visited and area_proxy < min_ring_span:
                    continue
                sig = (code, len(ring), ring[0][0], ring[0][1])
                if sig in seen_rings:
                    continue
                seen_rings.add(sig)
                latlng = [[round(pt[1] / scale, 4), round(pt[0] / scale, 4)] for pt in ring]
                simplified = _simplify_ring(latlng, tolerance)
                if len(simplified) < 3:
                    continue
                if is_visited:
                    visited_candidates.append((area_proxy, simplified))
                else:
                    land_candidates.append((area_proxy, simplified))

    visited_candidates.sort(key=lambda item: item[0], reverse=True)
    land_candidates.sort(key=lambda item: item[0], reverse=True)
    return {
        "visited": [ring for _, ring in visited_candidates[:max_visited_rings]],
        "land": [ring for _, ring in land_candidates[:max_land_rings]],
    }


def journey_plates(coordinates, center):
    """Choose the most photographed subdivision first, then offer the other visited areas."""
    try:
        # A local memo avoids repeated polygon tests for bursts taken at the same spot.
        memo = {}
        counts = Counter()
        for lat, lng in coordinates:
            location = round(lat, 4), round(lng, 4)
            if location not in memo:
                memo[location] = subdivision_at(lat, lng)
            key = memo[location]
            if key:
                counts[key] += 1
        if not counts:
            return []
        central = subdivision_at(*center)
        ordered = sorted(counts, key=lambda key: (-counts[key], key != central, key))
        return [plate for key in ordered if (plate := _plate(key))]
    except (OSError, BadZipFile, ValueError, KeyError, TypeError):
        logger.warning("无法读取地域图集，使用旧版区域题图", exc_info=True)
        return []
