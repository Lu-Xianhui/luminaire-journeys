"""无需密钥的 OpenStreetMap 周边地点查询。"""
from __future__ import annotations

import math
from functools import lru_cache

import requests

from app.services.i18n import t

OVERPASS_URL = "https://overpass-api.de/api/interpreter"


@lru_cache(maxsize=32)
def find_nearby(lat: float, lng: float, food_radius: int, attraction_radius: int, locale: str = "zh") -> dict:
    """查询餐饮与可散步地点，并按直线距离排序。"""
    query = f"""
    [out:json][timeout:24];
    (
      nwr["amenity"~"restaurant|cafe|fast_food"](around:{food_radius},{lat},{lng});
      nwr["tourism"~"attraction|museum|viewpoint|gallery"](around:{attraction_radius},{lat},{lng});
      nwr["historic"](around:{attraction_radius},{lat},{lng});
      nwr["leisure"="park"](around:{attraction_radius},{lat},{lng});
    );
    out center 300;
    """
    response = requests.post(OVERPASS_URL, data={"data": query}, timeout=(6, 30))
    response.raise_for_status()
    payload = response.json()
    food: list[dict] = []
    attractions: list[dict] = []
    seen: set[tuple[str, int, int]] = set()

    for element in payload.get("elements", []):
        tags = element.get("tags", {})
        name = tags.get("name:zh") or tags.get("name")
        if not name:
            continue
        point_lat = element.get("lat") or element.get("center", {}).get("lat")
        point_lng = element.get("lon") or element.get("center", {}).get("lon")
        if point_lat is None or point_lng is None:
            continue
        identity = (str(name), round(float(point_lat), 5), round(float(point_lng), 5))
        if identity in seen:
            continue
        seen.add(identity)
        distance = _distance_meters(lat, lng, float(point_lat), float(point_lng))
        item = {
            "name": str(name),
            "lat": float(point_lat),
            "lng": float(point_lng),
            "distance": round(distance),
            "address": _address(tags),
            "category": _category(tags, locale),
            "osm_url": f"https://www.openstreetmap.org/?mlat={point_lat}&mlon={point_lng}#map=17/{point_lat}/{point_lng}",
        }
        if tags.get("amenity") in {"restaurant", "cafe", "fast_food"}:
            food.append(item)
        else:
            attractions.append(item)

    food.sort(key=lambda item: item["distance"])
    attractions.sort(key=lambda item: item["distance"])
    return {"food": food[:16], "attractions": attractions[:16]}


def _distance_meters(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    radius = 6_371_000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    delta_lat = math.radians(lat2 - lat1)
    delta_lng = math.radians(lng2 - lng1)
    value = math.sin(delta_lat / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(delta_lng / 2) ** 2
    return radius * 2 * math.atan2(math.sqrt(value), math.sqrt(1 - value))


def _address(tags: dict) -> str:
    if tags.get("addr:full"):
        return str(tags["addr:full"])
    parts = [tags.get("addr:street"), tags.get("addr:housenumber"), tags.get("addr:city")]
    return " ".join(str(part) for part in parts if part)


def _category(tags: dict, locale: str = "zh") -> str:
    mapping = {
        "restaurant": "recommend.cat_restaurant",
        "cafe": "recommend.cat_cafe",
        "fast_food": "recommend.cat_fast_food",
        "museum": "recommend.cat_museum",
        "viewpoint": "recommend.cat_viewpoint",
        "gallery": "recommend.cat_gallery",
        "attraction": "recommend.cat_attraction",
        "park": "recommend.cat_park",
    }
    key = tags.get("amenity") or tags.get("tourism") or tags.get("leisure")
    if tags.get("historic"):
        return t("recommend.cat_historic", locale=locale)
    return t(mapping.get(key, "recommend.cat_default"), locale=locale)
