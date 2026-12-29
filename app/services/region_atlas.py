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
    country, name, landscape, polygon = catalog["areas"][code]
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
