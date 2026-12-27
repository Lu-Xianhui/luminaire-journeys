"""道路与公共交通路径规划服务及本地磁盘缓存。

设计原则：
1. 直线、距离护栏与只查缓存的请求均不访问外部路线服务；
2. 统一对外使用 WGS-84 坐标系，与照片 EXIF GPS 及 OpenStreetMap 底图完全一致；
   调用高德路径规划 API 时自动执行 WGS-84 → GCJ-02 与 GCJ-02 → WGS-84 双向转换；
3. 支持双引擎自动路由：中国大陆坐标且已配置 ``AMAP_API_KEY`` 时优先走高德，失败自动
   回退 OpenStreetMap OSRM（道路）或 Transitous（公交）。港澳优先使用境外引擎；
4. 仅缓存成功的路线几何结果到本地 ``route_cache`` 目录（原子写入 + 简化折线），
   暂时的网络异常不会写死缓存，便于联网后自动重试。
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Mapping

import requests

from app.services.coordinate import gcj02_to_wgs84, wgs84_to_gcj02
from app.services.route_geometry import (
    MAX_SIMPLIFIED_POINTS,
    _polyline_length_meters,
    _safe_float,
    _simplify_polyline,
    _validate_coordinate,
    haversine_meters,
)
from app.services.region_illustration import _is_geographic_china, _is_hong_kong
from app.services.transit_plans import MAX_TRANSIT_PLANS, normalise_plans

logger = logging.getLogger(__name__)

ROUTE_MODES = ("straight", "walking", "cycling", "transit", "driving")
VALID_PROVIDERS = ("auto", "amap", "osrm", "transitous", "google")

CACHE_VERSION = "v1"
ROAD_CACHE_VERSION = "v2"
CACHE_TTL_SECONDS = 30 * 24 * 3600
SHORT_SEGMENT_METERS = 30.0
ROAD_SNAP_TOLERANCE_METERS = 35.0
MAX_WALKING_STRAIGHT_METERS = 80_000.0
MAX_CYCLING_STRAIGHT_METERS = 400_000.0
MIN_TRANSIT_METERS = 150.0
MAX_TRANSIT_METERS = 3_000_000.0
MAX_DRIVING_STRAIGHT_METERS = 6_000_000.0
MAX_SNAP_ANCHOR_METERS = 350.0
MAX_BATCH_SEGMENTS = 25
MAX_SEGMENT_WAYPOINTS = 50
MAX_CONCURRENT_REQUESTS = 2
MAX_STITCHED_POINTS = 2_000

AMAP_WALKING_URL = "https://restapi.amap.com/v3/direction/walking"
AMAP_CYCLING_URL = "https://restapi.amap.com/v4/direction/bicycling"
AMAP_DRIVING_URL = "https://restapi.amap.com/v3/direction/driving"
AMAP_REGEO_URL = "https://restapi.amap.com/v3/geocode/regeo"
AMAP_TRANSIT_URL = "https://restapi.amap.com/v3/direction/transit/integrated"
DEFAULT_TRANSITOUS_BASE_URL = "https://api.transitous.org"
DEFAULT_GOOGLE_ROUTES_BASE_URL = "https://routes.googleapis.com"
GOOGLE_ROUTES_FIELD_MASK = (
    "routes.distanceMeters,routes.duration,"
    "routes.legs.steps.travelMode,routes.legs.steps.distanceMeters,"
    "routes.legs.steps.staticDuration,routes.legs.steps.polyline.encodedPolyline,"
    "routes.legs.steps.startLocation,routes.legs.steps.endLocation,"
    "routes.legs.steps.transitDetails"
)
DEFAULT_OSRM_WALKING_BASE_URL = "https://routing.openstreetmap.de/routed-foot"
DEFAULT_OSRM_CYCLING_BASE_URL = "https://routing.openstreetmap.de/routed-bike"
DEFAULT_OSRM_DRIVING_BASE_URL = "https://routing.openstreetmap.de/routed-car"
USER_AGENT = "LuminaireJourneys/1.0 (interactive personal travel journal)"

_MACAU_BOX = (22.10, 22.22, 113.52, 113.60)
_MODE_LABELS = {"straight": "直线", "walking": "步行", "cycling": "骑行", "transit": "公交", "driving": "驾车"}


class RoutingError(RuntimeError):
    """单家路线服务调用失败（可区分无陆路路线与网络/服务错误）。"""

    def __init__(self, message: str, *, no_route: bool = False) -> None:
        super().__init__(message)
        self.no_route = no_route


def is_valid_mode(mode: object) -> bool:
    return isinstance(mode, str) and mode in ROUTE_MODES


def _is_macau(lat: float, lng: float) -> bool:
    min_lat, max_lat, min_lng, max_lng = _MACAU_BOX
    return min_lat <= lat <= max_lat and min_lng <= lng <= max_lng


def is_amap_mainland_china(lat: float, lng: float) -> bool:
    """判断坐标是否位于中国大陆（不含港澳台与境外）。"""
    return (
        _is_geographic_china(lat, lng)
        and not _is_hong_kong(lat, lng)
        and not _is_macau(lat, lng)
    )


def _is_hk_or_macau(lat: float, lng: float) -> bool:
    return _is_hong_kong(lat, lng) or _is_macau(lat, lng)


def resolve_provider_chain(
    lat1: float,
    lng1: float,
    lat2: float,
    lng2: float,
    *,
    provider: str = "auto",
    amap_api_key: str = "",
    google_maps_api_key: str = "",
    mode: str = "walking",
) -> tuple[str, ...]:
    """根据起终点位置与配置决定路线提供方优先级链。"""
    normalized = str(provider or "auto").strip().lower()
    if normalized not in VALID_PROVIDERS:
        normalized = "auto"
    has_amap = bool(str(amap_api_key or "").strip())
    has_google = bool(str(google_maps_api_key or "").strip())

    if normalized == "amap":
        return ("amap",) if has_amap else ()
    if mode == "transit" and normalized == "google":
        return ("google",) if has_google else ()
    if mode == "transit" and normalized == "transitous":
        return ("transitous",)
    if mode != "transit" and normalized == "osrm":
        return ("osrm",)

    external = "transitous" if mode == "transit" else "osrm"
    if has_amap and is_amap_mainland_china(lat1, lng1) and is_amap_mainland_china(lat2, lng2):
        return ("amap", external)
    if _is_hk_or_macau(lat1, lng1) and _is_hk_or_macau(lat2, lng2):
        chain: list[str] = [external]
        if mode == "transit" and has_google:
            chain.append("google")
        if has_amap:
            chain.append("amap")
        return tuple(chain)
    if mode == "transit" and has_google:
        return ("transitous", "google")
    return (external,)


def route_segment(
    start_lat: float,
    start_lng: float,
    end_lat: float,
    end_lng: float,
    mode: str,
    *,
    waypoints: Iterable[Iterable[float]] | None = None,
    cache_dir: Path | None = None,
    amap_api_key: str = "",
    provider: str = "auto",
    osrm_walking_base_url: str = DEFAULT_OSRM_WALKING_BASE_URL,
    osrm_cycling_base_url: str = DEFAULT_OSRM_CYCLING_BASE_URL,
    osrm_driving_base_url: str = DEFAULT_OSRM_DRIVING_BASE_URL,
    transitous_base_url: str = DEFAULT_TRANSITOUS_BASE_URL,
    google_maps_api_key: str = "",
    google_routes_base_url: str = DEFAULT_GOOGLE_ROUTES_BASE_URL,
    plan_index: int = 0,
    transit_style: str = "",
    cache_only: bool = False,
    segment_key: str = "",
) -> dict:
    """道路按途经点分片，公共交通按起终点一次解析并缓存全部候选。"""
    if not is_valid_mode(mode):
        raise ValueError(f"不支持的路线模式: {mode}")
    lat1, lng1 = _validate_coordinate(start_lat, start_lng)
    lat2, lng2 = _validate_coordinate(end_lat, end_lng)
    if mode == "transit":
        if str(transit_style or "").strip().lower() == "bus_road":
            return _route_bus_road_transit(
                (lat1, lng1), (lat2, lng2),
                waypoints=waypoints,
                cache_dir=cache_dir,
                amap_api_key=amap_api_key,
                provider=provider,
                osrm_walking_base_url=osrm_walking_base_url,
                osrm_cycling_base_url=osrm_cycling_base_url,
                osrm_driving_base_url=osrm_driving_base_url,
                cache_only=cache_only,
                segment_key=segment_key,
            )
        return _route_transit(
            (lat1, lng1), (lat2, lng2), plan_index=_plan_index(plan_index),
            provider=provider, amap_api_key=amap_api_key, transitous_base_url=transitous_base_url,
            google_maps_api_key=google_maps_api_key, google_routes_base_url=google_routes_base_url,
            cache_dir=cache_dir, cache_only=cache_only, segment_key=segment_key,
        )
    clean_waypoints = _validate_waypoints(waypoints)

    if clean_waypoints and mode != "straight":
        return _route_segment_with_waypoints(
            (lat1, lng1),
            (lat2, lng2),
            clean_waypoints,
            mode,
            cache_dir=cache_dir,
            amap_api_key=amap_api_key,
            provider=provider,
            osrm_walking_base_url=osrm_walking_base_url,
            osrm_cycling_base_url=osrm_cycling_base_url,
            osrm_driving_base_url=osrm_driving_base_url,
            cache_only=cache_only,
            segment_key=segment_key,
        )

    straight_points = [[round(lat1, 6), round(lng1, 6)], [round(lat2, 6), round(lng2, 6)]]
    straight_distance = round(haversine_meters(lat1, lng1, lat2, lng2), 1)

    if mode == "straight":
        return _result_dict(
            segment_key=segment_key,
            mode="straight",
            effective_mode="straight",
            status="straight",
            provider="direct",
            points=straight_points,
            distance_m=straight_distance,
            duration_s=None,
            cached=False,
            needs_fetch=False,
            fallback_reason="",
        )

    if straight_distance < SHORT_SEGMENT_METERS:
        return _result_dict(
            segment_key=segment_key,
            mode=mode,
            effective_mode="straight",
            status="short_distance",
            provider="direct",
            points=straight_points,
            distance_m=straight_distance,
            duration_s=None,
            cached=False,
            needs_fetch=False,
            fallback_reason="两点距离不足 30 米，已直接连线",
        )

    if mode == "walking" and straight_distance > MAX_WALKING_STRAIGHT_METERS:
        return _result_dict(
            segment_key=segment_key,
            mode=mode,
            effective_mode="straight",
            status="fallback",
            provider="direct",
            points=straight_points,
            distance_m=straight_distance,
            duration_s=None,
            cached=False,
            needs_fetch=False,
            fallback_reason="两地相距超过 80 公里，步行路线已保持直线",
        )

    if mode == "cycling" and straight_distance > MAX_CYCLING_STRAIGHT_METERS:
        return _result_dict(
            segment_key=segment_key,
            mode=mode,
            effective_mode="straight",
            status="fallback",
            provider="direct",
            points=straight_points,
            distance_m=straight_distance,
            duration_s=None,
            cached=False,
            needs_fetch=False,
            fallback_reason="两地相距超过 400 公里，骑行路线已保持直线",
        )

    if mode == "driving" and straight_distance > MAX_DRIVING_STRAIGHT_METERS:
        return _result_dict(
            segment_key=segment_key,
            mode=mode,
            effective_mode="straight",
            status="fallback",
            provider="direct",
            points=straight_points,
            distance_m=straight_distance,
            duration_s=None,
            cached=False,
            needs_fetch=False,
            fallback_reason="两地相距过远，驾车路线已保持直线",
        )

    chain = resolve_provider_chain(
        lat1,
        lng1,
        lat2,
        lng2,
        provider=provider,
        amap_api_key=amap_api_key,
    )
    if not chain:
        return _result_dict(
            segment_key=segment_key,
            mode=mode,
            effective_mode="straight",
            status="fallback",
            provider="direct",
            points=straight_points,
            distance_m=straight_distance,
            duration_s=None,
            cached=False,
            needs_fetch=False,
            fallback_reason="未配置高德地图 API Key，已保持直线连线",
        )

    cache_key = _cache_key(mode, lat1, lng1, lat2, lng2, chain)
    cached_payload = _read_cache(cache_dir, cache_key) if cache_dir is not None else None
    if cached_payload is not None:
        cached_status = cached_payload.get("status") or "ok"
        if cached_status == "ok" and _is_implausible_detour(mode, straight_distance, cached_payload["distance_m"]):
            return _result_dict(
                segment_key=segment_key,
                mode=mode,
                effective_mode="straight",
                status="fallback",
                provider="direct",
                points=straight_points,
                distance_m=straight_distance,
                duration_s=None,
                cached=True,
                needs_fetch=False,
                fallback_reason="此处景区步道在路网中未连通（规划路线绕行过远），已保持直线连线",
            )
        if cached_status == "ok" and _is_collapsed_offroad_snap(
            mode, straight_distance, cached_payload["distance_m"], cached_payload["points"]
        ):
            return _result_dict(
                segment_key=segment_key,
                mode=mode,
                effective_mode="straight",
                status="fallback",
                provider="direct",
                points=straight_points,
                distance_m=straight_distance,
                duration_s=None,
                cached=True,
                needs_fetch=False,
                fallback_reason="此处林间步道未收录在路网中，已直接连线（可点「调整走法」手点路径）",
            )
        return _result_dict(
            segment_key=segment_key,
            mode=mode,
            effective_mode=cached_payload.get("effective_mode") or mode,
            status=cached_status,
            provider=cached_payload["provider"],
            points=cached_payload["points"],
            distance_m=cached_payload["distance_m"],
            duration_s=cached_payload["duration_s"],
            cached=True,
            needs_fetch=False,
            fallback_reason=cached_payload.get("fallback_reason") or "",
        )

    if cache_only:
        return _result_dict(
            segment_key=segment_key,
            mode=mode,
            effective_mode="straight",
            status="uncached",
            provider="direct",
            points=straight_points,
            distance_m=straight_distance,
            duration_s=None,
            cached=False,
            needs_fetch=True,
            fallback_reason="",
        )

    last_error: RoutingError | None = None
    any_no_route = False
    for backend in chain:
        try:
            if backend == "amap":
                routed = _fetch_amap_route(lat1, lng1, lat2, lng2, mode, amap_api_key)
            else:
                routed = _fetch_osrm_with_rural_road_rescue(
                    lat1,
                    lng1,
                    lat2,
                    lng2,
                    mode,
                    straight_distance=straight_distance,
                    osrm_walking_base_url=osrm_walking_base_url,
                    osrm_cycling_base_url=osrm_cycling_base_url,
                    osrm_driving_base_url=osrm_driving_base_url,
                )
            if routed.get("same_node_short_hop"):
                reason = "两点紧邻同一路网节点，已直接连线"
                payload = {
                    "provider": "direct",
                    "mode": mode,
                    "effective_mode": "straight",
                    "status": "short_distance",
                    "fallback_reason": reason,
                    "points": straight_points,
                    "distance_m": straight_distance,
                    "duration_s": None,
                    "cached_at": time.time(),
                }
                if cache_dir is not None:
                    _write_cache(cache_dir, cache_key, payload)
                return _result_dict(
                    segment_key=segment_key,
                    mode=mode,
                    effective_mode="straight",
                    status="short_distance",
                    provider="direct",
                    points=straight_points,
                    distance_m=straight_distance,
                    duration_s=None,
                    cached=False,
                    needs_fetch=False,
                    fallback_reason=reason,
                )
            route_dist = round(float(routed["distance_m"]), 1)
            if _is_implausible_detour(mode, straight_distance, route_dist):
                reason = "此处景区步道在路网中未连通（规划路线绕行过远），已保持直线连线"
                payload = {
                    "provider": "direct",
                    "mode": mode,
                    "effective_mode": "straight",
                    "status": "fallback",
                    "fallback_reason": reason,
                    "points": straight_points,
                    "distance_m": straight_distance,
                    "duration_s": None,
                    "cached_at": time.time(),
                }
                if cache_dir is not None:
                    _write_cache(cache_dir, cache_key, payload)
                return _result_dict(
                    segment_key=segment_key,
                    mode=mode,
                    effective_mode="straight",
                    status="fallback",
                    provider="direct",
                    points=straight_points,
                    distance_m=straight_distance,
                    duration_s=None,
                    cached=False,
                    needs_fetch=False,
                    fallback_reason=reason,
                )
            diag_anchored = _anchor_endpoints(routed["points"], (lat1, lng1), (lat2, lng2), min_gap=2.0)
            if _is_collapsed_offroad_snap(mode, straight_distance, route_dist, diag_anchored):
                reason = "此处林间步道未收录在路网中，已直接连线（可点「调整走法」手点路径）"
                payload = {
                    "provider": "direct",
                    "mode": mode,
                    "effective_mode": "straight",
                    "status": "fallback",
                    "fallback_reason": reason,
                    "points": straight_points,
                    "distance_m": straight_distance,
                    "duration_s": None,
                    "cached_at": time.time(),
                }
                if cache_dir is not None:
                    _write_cache(cache_dir, cache_key, payload)
                return _result_dict(
                    segment_key=segment_key,
                    mode=mode,
                    effective_mode="straight",
                    status="fallback",
                    provider="direct",
                    points=straight_points,
                    distance_m=straight_distance,
                    duration_s=None,
                    cached=False,
                    needs_fetch=False,
                    fallback_reason=reason,
                )
            # 照片 GPS 仅偏离道路 <= 35m 时保持贴合路网中心线，避免把沿路轨迹横向扯进林地/建筑形成毛刺
            anchored = _anchor_endpoints(
                routed["points"], (lat1, lng1), (lat2, lng2), min_gap=ROAD_SNAP_TOLERANCE_METERS
            )
            simplified = _simplify_polyline(
                anchored,
                tolerance=0.00003,
                max_points=MAX_SIMPLIFIED_POINTS,
            )
            payload = {
                "provider": backend,
                "mode": mode,
                "points": simplified,
                "distance_m": route_dist,
                "duration_s": round(float(routed["duration_s"]), 1)
                if routed.get("duration_s") is not None
                else None,
                "cached_at": time.time(),
            }
            if cache_dir is not None:
                _write_cache(cache_dir, cache_key, payload)
            return _result_dict(
                segment_key=segment_key,
                mode=mode,
                effective_mode=mode,
                status="ok",
                provider=backend,
                points=payload["points"],
                distance_m=payload["distance_m"],
                duration_s=payload["duration_s"],
                cached=False,
                needs_fetch=False,
                fallback_reason="",
            )
        except RoutingError as exc:
            last_error = exc
            if exc.no_route:
                any_no_route = True
            logger.info("路线提供方 %s 未能规划 %s 路线: %s", backend, mode, exc)
        except Exception as exc:  # pragma: no cover - 防御性兜底
            last_error = RoutingError(str(exc))
            logger.warning("路线提供方 %s 出现未预期错误: %s", backend, exc)

    mode_label = _MODE_LABELS.get(mode, mode)
    if any_no_route and (last_error is None or last_error.no_route):
        reason = f"两地之间暂无可用的{mode_label}陆路路线，已保持直线连线"
    else:
        reason = f"{mode_label}路线服务暂时不可用，已先保持直线，稍后可重试"
    return _result_dict(
        segment_key=segment_key,
        mode=mode,
        effective_mode="straight",
        status="fallback",
        provider="direct",
        points=straight_points,
        distance_m=straight_distance,
        duration_s=None,
        cached=False,
        needs_fetch=False,
        fallback_reason=reason,
    )


def _validate_waypoints(waypoints: Iterable[Iterable[float]] | None) -> list[tuple[float, float]]:
    if waypoints is None:
        return []
    raw_list = list(waypoints)
    if len(raw_list) > MAX_SEGMENT_WAYPOINTS:
        raise ValueError(f"单段最多设置 {MAX_SEGMENT_WAYPOINTS} 个途经点")
    cleaned: list[tuple[float, float]] = []
    for item in raw_list:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            raise ValueError("途经点坐标格式无效")
        lat, lng = _validate_coordinate(item[0], item[1])
        cleaned.append((round(lat, 6), round(lng, 6)))
    return cleaned


def _route_segment_with_waypoints(
    start: tuple[float, float],
    end: tuple[float, float],
    waypoints: list[tuple[float, float]],
    mode: str,
    *,
    cache_dir: Path | None,
    amap_api_key: str,
    provider: str,
    osrm_walking_base_url: str,
    osrm_cycling_base_url: str,
    osrm_driving_base_url: str,
    cache_only: bool,
    segment_key: str,
) -> dict:
    """将含多个隐藏途经点的整段拆成相邻子段，逐段命中磁盘缓存/独立请求后再无缝拼接。"""
    chain = [start, *waypoints, end]
    leg_pairs = [(chain[i], chain[i + 1]) for i in range(len(chain) - 1)]
    fallback_points = [[round(lat, 6), round(lng, 6)] for lat, lng in chain]
    total_chain_distance = round(_polyline_length_meters(fallback_points), 1)

    leg_results: list[dict | None] = [None] * len(leg_pairs)
    pending_by_sig: dict[tuple, list[int]] = {}
    pending_coords: dict[tuple, tuple[float, float, float, float]] = {}

    for idx, (pt_a, pt_b) in enumerate(leg_pairs):
        local = route_segment(
            pt_a[0],
            pt_a[1],
            pt_b[0],
            pt_b[1],
            mode,
            cache_dir=cache_dir,
            amap_api_key=amap_api_key,
            provider=provider,
            osrm_walking_base_url=osrm_walking_base_url,
            osrm_cycling_base_url=osrm_cycling_base_url,
            osrm_driving_base_url=osrm_driving_base_url,
            cache_only=True,
        )
        if not local["needs_fetch"]:
            leg_results[idx] = local
            continue
        if cache_only:
            return _result_dict(
                segment_key=segment_key,
                mode=mode,
                effective_mode="straight",
                status="uncached",
                provider="direct",
                points=fallback_points,
                distance_m=total_chain_distance,
                duration_s=None,
                cached=False,
                needs_fetch=True,
                fallback_reason="",
            )
        sig = (round(pt_a[0], 5), round(pt_a[1], 5), round(pt_b[0], 5), round(pt_b[1], 5))
        pending_by_sig.setdefault(sig, []).append(idx)
        pending_coords.setdefault(sig, (pt_a[0], pt_a[1], pt_b[0], pt_b[1]))

    if pending_coords:
        def _fetch_leg(sig: tuple) -> tuple[tuple, dict]:
            a_lat, a_lng, b_lat, b_lng = pending_coords[sig]
            return sig, route_segment(
                a_lat,
                a_lng,
                b_lat,
                b_lng,
                mode,
                cache_dir=cache_dir,
                amap_api_key=amap_api_key,
                provider=provider,
                osrm_walking_base_url=osrm_walking_base_url,
                osrm_cycling_base_url=osrm_cycling_base_url,
                osrm_driving_base_url=osrm_driving_base_url,
                cache_only=False,
            )

        workers = min(MAX_CONCURRENT_REQUESTS, len(pending_coords))
        if workers == 1:
            fetched = [_fetch_leg(sig) for sig in pending_coords]
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                fetched = list(pool.map(_fetch_leg, pending_coords.keys()))
        for sig, res in fetched:
            for idx in pending_by_sig[sig]:
                leg_results[idx] = res

    resolved_legs = [item for item in leg_results if item is not None]
    road_legs = [leg for leg in resolved_legs if leg["status"] == "ok"]
    if not road_legs:
        first_reason = next((leg["fallback_reason"] for leg in resolved_legs if leg["fallback_reason"]), "")
        return _result_dict(
            segment_key=segment_key,
            mode=mode,
            effective_mode="straight",
            status="fallback",
            provider="direct",
            points=fallback_points,
            distance_m=total_chain_distance,
            duration_s=None,
            cached=False,
            needs_fetch=False,
            fallback_reason="已按你标记的途经点顺次连线（此林间步道暂未收录在路网中）"
            if ("林间步道" in first_reason or "未连通" in first_reason)
            else (first_reason or "途经路段暂无可用路线，已暂按途经点直连"),
        )

    stitched: list[list[float]] = []
    total_distance = 0.0
    total_duration = 0.0
    has_duration = False
    for leg in resolved_legs:
        total_distance += float(leg.get("distance_m") or 0.0)
        if leg.get("duration_s") is not None:
            total_duration += float(leg["duration_s"])
            has_duration = True
        for pt in leg["points"]:
            pair = [round(float(pt[0]), 6), round(float(pt[1]), 6)]
            if not stitched or stitched[-1] != pair:
                stitched.append(pair)

    point_budget = min(MAX_STITCHED_POINTS, max(MAX_SIMPLIFIED_POINTS, 220 + 80 * len(waypoints)))
    if len(stitched) > point_budget:
        stitched = _simplify_polyline(stitched, tolerance=0.000025, max_points=point_budget)

    all_cached = all(leg["cached"] or leg["status"] == "short_distance" for leg in resolved_legs)
    providers = [leg["provider"] for leg in road_legs if leg["provider"] != "direct"]
    primary_provider = providers[0] if providers else "osrm"
    partial_fallback = sum(1 for leg in resolved_legs if leg["status"] == "fallback")
    note = f"含 {partial_fallback} 个途经子段暂按直连" if partial_fallback else ""
    return _result_dict(
        segment_key=segment_key,
        mode=mode,
        effective_mode=mode,
        status="ok",
        provider=primary_provider,
        points=stitched if len(stitched) >= 2 else fallback_points,
        distance_m=round(total_distance, 1),
        duration_s=round(total_duration, 1) if has_duration else None,
        cached=all_cached,
        needs_fetch=False,
        fallback_reason=note,
    )


def resolve_route_segments(
    segments: Iterable[Mapping],
    *,
    cache_dir: Path | None = None,
    amap_api_key: str = "",
    provider: str = "auto",
    osrm_walking_base_url: str = DEFAULT_OSRM_WALKING_BASE_URL,
    osrm_cycling_base_url: str = DEFAULT_OSRM_CYCLING_BASE_URL,
    osrm_driving_base_url: str = DEFAULT_OSRM_DRIVING_BASE_URL,
    transitous_base_url: str = DEFAULT_TRANSITOUS_BASE_URL,
    google_maps_api_key: str = "",
    google_routes_base_url: str = DEFAULT_GOOGLE_ROUTES_BASE_URL,
    cache_only: bool = False,
) -> list[dict]:
    """批量规划多段路线；相同起终点、模式与途经点去重，远程请求限流并发。"""
    items = list(segments)
    if len(items) > MAX_BATCH_SEGMENTS:
        raise ValueError(f"单次最多请求 {MAX_BATCH_SEGMENTS} 段路线")
    if not items:
        return []

    results: list[dict | None] = [None] * len(items)
    pending_by_signature: dict[tuple, list[tuple[int, str, int]]] = {}
    pending_specs: dict[tuple, tuple[float, float, float, float, str, tuple[tuple[float, float], ...]]] = {}

    for index, item in enumerate(items):
        seg_key = str(item.get("segment_key") or "")
        mode = str(item.get("mode") or "straight")
        if not is_valid_mode(mode):
            raise ValueError(f"不支持的路线模式: {mode}")
        lat1, lng1 = _validate_coordinate(item.get("start_lat"), item.get("start_lng"))
        lat2, lng2 = _validate_coordinate(item.get("end_lat"), item.get("end_lng"))
        plan_index = _plan_index(item.get("plan_index", 0)) if mode == "transit" else 0
        transit_style = str(item.get("transit_style") or "").strip().lower() if mode == "transit" else ""
        if transit_style not in ("", "auto", "bus_road"):
            raise ValueError("不支持的公交路线样式")
        allow_waypoints = mode != "transit" or transit_style == "bus_road"
        waypoints = tuple(_validate_waypoints(item.get("waypoints"))) if allow_waypoints else ()

        # 先尝试零网络开销解析（直线、短距、超距、或已命中磁盘缓存）
        local_result = route_segment(
            lat1,
            lng1,
            lat2,
            lng2,
            mode,
            waypoints=waypoints,
            cache_dir=cache_dir,
            amap_api_key=amap_api_key,
            provider=provider,
            osrm_walking_base_url=osrm_walking_base_url,
            osrm_cycling_base_url=osrm_cycling_base_url,
            osrm_driving_base_url=osrm_driving_base_url,
            transitous_base_url=transitous_base_url,
            google_maps_api_key=google_maps_api_key,
            google_routes_base_url=google_routes_base_url,
            plan_index=plan_index,
            transit_style=transit_style,
            cache_only=True,
            segment_key=seg_key,
        )
        if cache_only or not local_result["needs_fetch"]:
            results[index] = local_result
            continue

        wp_sig = tuple((round(lat, 5), round(lng, 5)) for lat, lng in waypoints)
        signature = (mode, transit_style, round(lat1, 5), round(lng1, 5), round(lat2, 5), round(lng2, 5), wp_sig)
        pending_by_signature.setdefault(signature, []).append((index, seg_key, plan_index))
        pending_specs.setdefault(signature, (lat1, lng1, lat2, lng2, mode, transit_style, waypoints))

    if pending_specs:
        def _fetch_one(signature: tuple) -> tuple[tuple, dict]:
            lat1, lng1, lat2, lng2, mode, transit_style, waypoints = pending_specs[signature]
            resolved = route_segment(
                lat1,
                lng1,
                lat2,
                lng2,
                mode,
                waypoints=waypoints,
                cache_dir=cache_dir,
                amap_api_key=amap_api_key,
                provider=provider,
                osrm_walking_base_url=osrm_walking_base_url,
                osrm_cycling_base_url=osrm_cycling_base_url,
                osrm_driving_base_url=osrm_driving_base_url,
                transitous_base_url=transitous_base_url,
                google_maps_api_key=google_maps_api_key,
                google_routes_base_url=google_routes_base_url,
                transit_style=transit_style,
                cache_only=False,
            )
            return signature, resolved

        workers = min(MAX_CONCURRENT_REQUESTS, len(pending_specs))
        if workers == 1:
            fetched_pairs = [_fetch_one(sig) for sig in pending_specs]
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                fetched_pairs = list(pool.map(_fetch_one, pending_specs.keys()))

        for signature, resolved in fetched_pairs:
            for index, seg_key, plan_index in pending_by_signature[signature]:
                selected = _select_plan(resolved, plan_index) if resolved.get("plans") else resolved
                results[index] = {
                    **selected,
                    "segment_key": seg_key,
                    "points": [list(pt) for pt in selected["points"]],
                }

    return [item for item in results if item is not None]


def _plan_index(value: object) -> int:
    if type(value) is not int or not 0 <= value < MAX_TRANSIT_PLANS:
        raise ValueError("公交方案编号应为 0、1 或 2")
    return value


def _select_plan(result: dict, requested: int) -> dict:
    """The index is a view onto one cached collection, not part of its cache key."""
    plans = result["plans"]
    index = requested if requested < len(plans) else 0
    plan = plans[index]
    return {
        **result,
        "selected_plan": index,
        "points": plan["points"],
        "distance_m": plan["distance_m"],
        "duration_s": plan["duration_s"],
    }


def _route_bus_road_transit(
    start: tuple[float, float],
    end: tuple[float, float],
    *,
    waypoints: Iterable[Iterable[float]] | None,
    cache_dir: Path | None,
    amap_api_key: str,
    provider: str,
    osrm_walking_base_url: str,
    osrm_cycling_base_url: str,
    osrm_driving_base_url: str,
    cache_only: bool,
    segment_key: str,
) -> dict:
    """无在线公交班次数据时，沿真实公路路网绘制绿色公交车线路（支持隐藏途经点）。"""
    road_provider = "auto" if str(provider or "").strip().lower() in ("transitous", "google") else provider
    road = route_segment(
        start[0], start[1], end[0], end[1], "driving",
        waypoints=waypoints,
        cache_dir=cache_dir,
        amap_api_key=amap_api_key,
        provider=road_provider,
        osrm_walking_base_url=osrm_walking_base_url,
        osrm_cycling_base_url=osrm_cycling_base_url,
        osrm_driving_base_url=osrm_driving_base_url,
        cache_only=cache_only,
        segment_key=segment_key,
    )
    if road["status"] != "ok":
        return {**road, "mode": "transit"}
    pts = road["points"]
    bus_leg = {
        "kind": "bus",
        "line": "公路公交",
        "from_stop": "",
        "to_stop": "",
        "from_coord": pts[0],
        "to_coord": pts[-1],
        "via_stops": [],
        "points": pts,
        "distance_m": road["distance_m"],
        "duration_s": road["duration_s"],
    }
    plan = {
        "index": 0,
        "summary": "按公路贴合（公交车）",
        "lines": ["公路公交"],
        "primary_kind": "bus",
        "distance_m": road["distance_m"],
        "duration_s": road["duration_s"],
        "walking_distance_m": 0.0,
        "transfers": 0,
        "points": pts,
        "sub_legs": [bus_leg],
    }
    return {
        **road,
        "mode": "transit",
        "effective_mode": "transit",
        "provider": "bus_road",
        "selected_plan": 0,
        "plans": [plan],
    }


def _route_transit(start, end, *, plan_index, provider, amap_api_key, transitous_base_url,
                   google_maps_api_key="", google_routes_base_url=DEFAULT_GOOGLE_ROUTES_BASE_URL,
                   cache_dir, cache_only, segment_key):
    distance = haversine_meters(*start, *end)
    straight = _result_dict(
        segment_key=segment_key, mode="transit", effective_mode="straight",
        status="fallback", provider="direct", points=[list(start), list(end)],
        distance_m=round(distance, 1), duration_s=None, cached=False, needs_fetch=False,
        fallback_reason="",
    )
    if distance < MIN_TRANSIT_METERS:
        return {**straight, "status": "short_distance", "fallback_reason": "不足 150 米，步行直达更方便，已直接连线"}
    if distance > MAX_TRANSIT_METERS:
        return {**straight, "fallback_reason": "两地相距超过 3,000 公里，已保持直线"}

    chain = resolve_provider_chain(
        *start, *end, mode="transit", provider=provider,
        amap_api_key=amap_api_key, google_maps_api_key=google_maps_api_key,
    )
    if not chain:
        missing = "Google Maps API Key" if str(provider or "").strip().lower() == "google" else "高德地图 API Key"
        return {**straight, "fallback_reason": f"未配置{missing}，已保持直线"}
    key = _cache_key("transit", *start, *end, chain)
    payload = _read_fresh_json(cache_dir, key)
    cached = bool(payload and payload.get("provider") in chain and _valid_cached_plans(payload.get("plans")))
    if not cached:
        if cache_only:
            return {**straight, "status": "uncached", "needs_fetch": True}
        no_route = False
        for backend in chain:
            try:
                if backend == "amap":
                    plans = _fetch_amap_transit(*start, *end, amap_api_key, cache_dir)
                elif backend == "google":
                    plans = _fetch_google_transit(*start, *end, google_maps_api_key, google_routes_base_url)
                else:
                    plans = _fetch_transitous_transit(*start, *end, transitous_base_url)
            except RoutingError as exc:
                no_route = no_route or exc.no_route
                logger.info("公交服务 %s 暂不可用：%s", backend, exc)
                continue
            if plans:
                payload = {"provider": backend, "mode": "transit", "plans": plans, "cached_at": time.time()}
                if cache_dir is not None:
                    _write_cache(cache_dir, key, payload)
                break
            no_route = True
        else:
            reason = (
                "这段路暂无可用的公交班次，已保留直线。可以改选步行、骑行或驾车，或在下方手写补充线路。"
                if no_route else "公交服务暂时无法连接，已保留直线，稍后可重试。"
            )
            return {**straight, "fallback_reason": reason}

    return _select_plan({
        **straight, "effective_mode": "transit", "status": "ok",
        "provider": payload["provider"], "cached": cached, "plans": payload["plans"],
    }, plan_index)


def _valid_cached_plans(plans):
    if not isinstance(plans, list) or not 1 <= len(plans) <= MAX_TRANSIT_PLANS:
        return False
    try:
        for i, plan in enumerate(plans):
            if plan["index"] != i or not plan["sub_legs"] or not plan["lines"]:
                return False
            if not isinstance(plan["points"], list) or len(plan["points"]) < 2:
                return False
            if not all(isinstance(s, str) for s in plan["lines"]):
                return False
            for field in ("walking_distance_m", "transfers", "distance_m", "duration_s"):
                if field == "duration_s" and plan[field] is None:
                    continue
                if _safe_float(plan[field]) is None or plan[field] < 0:
                    return False
            cursor = 0
            for leg in plan["sub_legs"]:
                if not isinstance(leg["points"], list) or len(leg["points"]) < 2:
                    return False
                if leg["kind"] not in ("walk", "bus", "ferry", "rail", "subway", "tram"):
                    return False
                if leg["points"] != plan["points"][cursor:cursor + len(leg["points"])]:
                    return False
                cursor += len(leg["points"]) - 1
            if cursor != len(plan["points"]) - 1:
                return False
            for lat, lng in plan["points"]:
                _validate_coordinate(lat, lng)
    except (KeyError, TypeError, ValueError, OverflowError):
        return False
    return True


def _transit_request(url, params):
    try:
        response = requests.get(url, params=params, headers={"User-Agent": USER_AGENT}, timeout=(5, 18))
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        # HTTP exception strings can include the full URL, coordinates and the API key.
        raise RoutingError("请求失败或响应无法解析") from exc
    if not isinstance(payload, dict):
        raise RoutingError("公交响应格式异常")
    return payload


def _amap_city_code(lat, lng, location, api_key, cache_dir):
    key = f"city_{lat:.2f}_{lng:.2f}"
    cached = _read_fresh_json(cache_dir, key)
    if cached and isinstance(cached.get("citycode"), str) and cached["citycode"].isdigit():
        return cached["citycode"]
    data = _transit_request(AMAP_REGEO_URL, {
        "key": api_key.strip(), "location": location, "extensions": "base",
    })
    geo = data.get("regeocode")
    component = geo.get("addressComponent") if isinstance(geo, dict) else None
    if str(data.get("status")) == "1" and isinstance(component, dict):
        for field in ("citycode", "adcode"):
            value = component.get(field)
            if isinstance(value, str) and value.strip().isdigit():
                code = value.strip()
                if cache_dir is not None:
                    _write_cache(cache_dir, key, {"citycode": code, "cached_at": time.time()})
                return code
    raise RoutingError("无法识别高德公交出发城市")


def _fetch_amap_transit(lat1, lng1, lat2, lng2, api_key, cache_dir=None):
    a, b = wgs84_to_gcj02(lat1, lng1), wgs84_to_gcj02(lat2, lng2)
    origin = f"{a[1]:.6f},{a[0]:.6f}"
    city = _amap_city_code(lat1, lng1, origin, api_key, cache_dir)
    data = _transit_request(AMAP_TRANSIT_URL, {
        "key": api_key.strip(), "origin": origin, "destination": f"{b[1]:.6f},{b[0]:.6f}",
        "city": city, "strategy": "0", "extensions": "all",
    })
    if str(data.get("status")) != "1":
        no_route = str(data.get("infocode")) in {"20800", "20801", "20802", "20803"}
        raise RoutingError("高德未能返回公交路线", no_route=no_route)
    route = data.get("route")
    itineraries = route.get("transits") if isinstance(route, dict) else []
    return normalise_plans(itineraries or [], "amap", (lat1, lng1), (lat2, lng2))


def _next_morning_departure_iso(lng: float) -> str:
    # 旅行回忆只需辨认路线。用出发地次日上午十点的班次，避免深夜时刻无车。
    local_zone = timezone(timedelta(hours=round(lng / 15)))
    tomorrow = datetime.now(local_zone) + timedelta(days=1)
    departure = tomorrow.replace(hour=10, minute=0, second=0, microsecond=0)
    return departure.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _fetch_transitous_transit(lat1, lng1, lat2, lng2, base_url=DEFAULT_TRANSITOUS_BASE_URL):
    data = _transit_request(base_url.rstrip("/") + "/api/v1/plan", {
        "fromPlace": f"{lat1:.6f},{lng1:.6f}", "toPlace": f"{lat2:.6f},{lng2:.6f}",
        "time": _next_morning_departure_iso(lng1),
        "numItineraries": 6,
    })
    itineraries = data.get("itineraries")
    if not isinstance(itineraries, list):
        raise RoutingError("Transitous 未返回可用的班次", no_route=True)
    return normalise_plans(itineraries, "transitous", (lat1, lng1), (lat2, lng2))


def _fetch_google_transit(lat1, lng1, lat2, lng2, api_key, base_url=DEFAULT_GOOGLE_ROUTES_BASE_URL):
    url = base_url.rstrip("/") + "/directions/v2:computeRoutes"
    body = {
        "origin": {"location": {"latLng": {"latitude": round(lat1, 6), "longitude": round(lng1, 6)}}},
        "destination": {"location": {"latLng": {"latitude": round(lat2, 6), "longitude": round(lng2, 6)}}},
        "travelMode": "TRANSIT",
        "computeAlternativeRoutes": True,
        "departureTime": _next_morning_departure_iso(lng1),
        "languageCode": "zh-CN",
    }
    headers = {
        "User-Agent": USER_AGENT,
        "Content-Type": "application/json",
        "X-Goog-Api-Key": str(api_key or "").strip(),
        "X-Goog-FieldMask": GOOGLE_ROUTES_FIELD_MASK,
    }
    try:
        response = requests.post(url, json=body, headers=headers, timeout=(5, 18))
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise RoutingError("Google 公交接口请求失败或响应无法解析") from exc
    if not isinstance(payload, dict):
        raise RoutingError("Google 公交响应格式异常")
    routes = payload.get("routes")
    if not routes:
        return []
    if not isinstance(routes, list):
        raise RoutingError("Google 公交未返回可用的班次", no_route=True)
    return normalise_plans(routes, "google", (lat1, lng1), (lat2, lng2))


def _fetch_amap_route(
    lat1: float,
    lng1: float,
    lat2: float,
    lng2: float,
    mode: str,
    api_key: str,
) -> dict:
    if mode == "cycling":
        return _fetch_amap_cycling(lat1, lng1, lat2, lng2, api_key)
    gcj_lat1, gcj_lng1 = wgs84_to_gcj02(lat1, lng1)
    gcj_lat2, gcj_lng2 = wgs84_to_gcj02(lat2, lng2)
    url = AMAP_WALKING_URL if mode == "walking" else AMAP_DRIVING_URL
    params = {
        "key": api_key.strip(),
        "origin": f"{gcj_lng1:.6f},{gcj_lat1:.6f}",
        "destination": f"{gcj_lng2:.6f},{gcj_lat2:.6f}",
    }
    if mode == "driving":
        params["extensions"] = "base"
        params["strategy"] = "0"

    try:
        response = requests.get(
            url,
            params=params,
            headers={"User-Agent": USER_AGENT},
            timeout=(5, 12),
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise RoutingError(f"高德接口请求失败: {exc}") from exc

    if str(payload.get("status")) != "1":
        info = str(payload.get("info") or "unknown")
        infocode = str(payload.get("infocode") or "")
        # 高德 20800/20801/20802/20803 为距离过长、无路网或起终点无法规划
        no_route = infocode in {"20800", "20801", "20802", "20803"} or "OVER_DIRECTION_RANGE" in info
        raise RoutingError(f"高德返回异常({infocode}): {info}", no_route=no_route)

    paths = (payload.get("route") or {}).get("paths") or []
    if not paths:
        raise RoutingError("高德未返回可用路径", no_route=True)

    best = paths[0]
    points = _parse_amap_polyline(best.get("steps") or [])
    if len(points) < 2:
        raise RoutingError("高德路径坐标点不足", no_route=True)

    distance_m = _safe_float(best.get("distance"))
    duration_s = _safe_float(best.get("duration"))
    if distance_m is None:
        distance_m = _polyline_length_meters(points)
    return {"points": points, "distance_m": distance_m, "duration_s": duration_s}


def _fetch_amap_cycling(
    lat1: float,
    lng1: float,
    lat2: float,
    lng2: float,
    api_key: str,
) -> dict:
    gcj_lat1, gcj_lng1 = wgs84_to_gcj02(lat1, lng1)
    gcj_lat2, gcj_lng2 = wgs84_to_gcj02(lat2, lng2)
    params = {
        "key": api_key.strip(),
        "origin": f"{gcj_lng1:.6f},{gcj_lat1:.6f}",
        "destination": f"{gcj_lng2:.6f},{gcj_lat2:.6f}",
    }
    try:
        response = requests.get(
            AMAP_CYCLING_URL,
            params=params,
            headers={"User-Agent": USER_AGENT},
            timeout=(5, 12),
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise RoutingError(f"高德骑行接口请求失败: {exc}") from exc

    errcode = payload.get("errcode")
    if errcode != 0:
        errmsg = str(payload.get("errdetail") or payload.get("errmsg") or "unknown")
        no_route = errcode in {30001, 30002, 30003} or "OVER_DIRECTION_RANGE" in errmsg
        raise RoutingError(f"高德骑行返回异常({errcode}): {errmsg}", no_route=no_route)

    paths = (payload.get("data") or {}).get("paths") or []
    if not paths:
        raise RoutingError("高德未返回可用骑行路径", no_route=True)

    best = paths[0]
    points = _parse_amap_polyline(best.get("steps") or [])
    if len(points) < 2:
        raise RoutingError("高德骑行路径坐标点不足", no_route=True)

    distance_m = _safe_float(best.get("distance"))
    duration_s = _safe_float(best.get("duration"))
    if distance_m is None:
        distance_m = _polyline_length_meters(points)
    return {"points": points, "distance_m": distance_m, "duration_s": duration_s}


def _parse_amap_polyline(steps: Iterable[Mapping]) -> list[list[float]]:
    points: list[list[float]] = []
    for step in steps:
        raw = str(step.get("polyline") or "").strip()
        if not raw:
            continue
        for token in raw.split(";"):
            parts = token.split(",")
            if len(parts) != 2:
                continue
            try:
                gcj_lng = float(parts[0])
                gcj_lat = float(parts[1])
            except ValueError:
                continue
            if not (math.isfinite(gcj_lat) and math.isfinite(gcj_lng)):
                continue
            wgs_lat, wgs_lng = gcj02_to_wgs84(gcj_lat, gcj_lng)
            pair = [round(wgs_lat, 6), round(wgs_lng, 6)]
            if not points or points[-1] != pair:
                points.append(pair)
    return points


def _fetch_osrm_route(
    lat1: float,
    lng1: float,
    lat2: float,
    lng2: float,
    mode: str,
    base_url: str,
) -> dict:
    if mode == "walking":
        profile = "foot"
    elif mode == "cycling":
        profile = "bike"
    else:
        profile = "driving"
    clean_base = str(base_url or "").rstrip("/")
    if not clean_base:
        raise RoutingError("未配置 OSRM 服务地址")
    url = f"{clean_base}/route/v1/{profile}/{lng1:.6f},{lat1:.6f};{lng2:.6f},{lat2:.6f}"
    params = {"overview": "full", "geometries": "geojson", "steps": "false"}

    try:
        response = requests.get(
            url,
            params=params,
            headers={"User-Agent": USER_AGENT},
            timeout=(5, 15),
        )
        # OSRM 无路线时可能返回 400 + {"code": "NoRoute"}
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise RoutingError(f"OSRM 接口请求失败: {exc}") from exc

    code = str(payload.get("code") or "")
    if response.status_code >= 400 and code not in {"NoRoute", "NoSegment"}:
        raise RoutingError(f"OSRM HTTP {response.status_code}: {code or 'error'}")
    if code in {"NoRoute", "NoSegment"}:
        raise RoutingError(f"OSRM 无可用路线: {code}", no_route=True)
    if code != "Ok":
        raise RoutingError(f"OSRM 返回异常: {code or 'unknown'}")

    routes = payload.get("routes") or []
    if not routes:
        raise RoutingError("OSRM 未返回路线", no_route=True)

    best = routes[0]
    raw_coords = (best.get("geometry") or {}).get("coordinates") or []
    points: list[list[float]] = []
    for coord in raw_coords:
        if not isinstance(coord, (list, tuple)) or len(coord) < 2:
            continue
        try:
            lng = float(coord[0])
            lat = float(coord[1])
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(lat) and math.isfinite(lng) and -90 <= lat <= 90 and -180 <= lng <= 180):
            continue
        pair = [round(lat, 6), round(lng, 6)]
        if not points or points[-1] != pair:
            points.append(pair)

    if len(points) < 2:
        if len(points) == 1 and haversine_meters(lat1, lng1, lat2, lng2) < 150.0:
            return {"same_node_short_hop": True, "points": points, "distance_m": 0.0, "duration_s": 0.0}
        raise RoutingError("OSRM 路径坐标点不足", no_route=True)

    distance_m = _safe_float(best.get("distance"))
    duration_s = _safe_float(best.get("duration"))
    if distance_m is None:
        distance_m = _polyline_length_meters(points)
    return {"points": points, "distance_m": distance_m, "duration_s": duration_s}


def _osrm_endpoint_snaps(
    points: list[list[float]],
    lat1: float,
    lng1: float,
    lat2: float,
    lng2: float,
) -> tuple[float, float]:
    if not points:
        return float("inf"), float("inf")
    s1 = haversine_meters(lat1, lng1, points[0][0], points[0][1])
    s2 = haversine_meters(lat2, lng2, points[-1][0], points[-1][1])
    return s1, s2


def _fetch_osrm_with_rural_road_rescue(
    lat1: float,
    lng1: float,
    lat2: float,
    lng2: float,
    mode: str,
    *,
    straight_distance: float,
    osrm_walking_base_url: str,
    osrm_cycling_base_url: str,
    osrm_driving_base_url: str,
) -> dict:
    """步行/骑行优先走 foot/bike 路网；遇乡村公路/旧国道被 foot.lua 过滤时自动以车行路网兜底。"""
    if mode == "walking":
        base_url = osrm_walking_base_url
    elif mode == "cycling":
        base_url = osrm_cycling_base_url
    else:
        return _fetch_osrm_route(lat1, lng1, lat2, lng2, mode, osrm_driving_base_url)

    primary: dict | None = None
    primary_error: RoutingError | None = None
    try:
        primary = _fetch_osrm_route(lat1, lng1, lat2, lng2, mode, base_url)
    except RoutingError as exc:
        if not exc.no_route:
            raise
        primary_error = exc

    needs_rescue = False
    primary_usable = False
    foot_s1 = foot_s2 = float("inf")
    if primary is None:
        needs_rescue = True
    elif primary.get("same_node_short_hop"):
        needs_rescue = straight_distance >= SHORT_SEGMENT_METERS
    else:
        pts = primary["points"]
        dist = round(float(primary["distance_m"]), 1)
        foot_s1, foot_s2 = _osrm_endpoint_snaps(pts, lat1, lng1, lat2, lng2)
        diag_anchored = _anchor_endpoints(pts, (lat1, lng1), (lat2, lng2), min_gap=2.0)
        if _is_implausible_detour(mode, straight_distance, dist) or _is_collapsed_offroad_snap(
            mode, straight_distance, dist, diag_anchored
        ):
            needs_rescue = True
        else:
            primary_usable = True
            if max(foot_s1, foot_s2) > 65.0 and (foot_s1 + foot_s2) > max(90.0, straight_distance * 0.35):
                needs_rescue = True

    clean_driving_url = str(osrm_driving_base_url or "").strip()
    if needs_rescue and clean_driving_url and clean_driving_url.rstrip("/") != str(base_url or "").strip().rstrip("/"):
        try:
            car = _fetch_osrm_route(lat1, lng1, lat2, lng2, "driving", clean_driving_url)
        except RoutingError:
            car = None
        if car and not car.get("same_node_short_hop"):
            car_pts = car["points"]
            car_dist = round(float(car["distance_m"]), 1)
            car_s1, car_s2 = _osrm_endpoint_snaps(car_pts, lat1, lng1, lat2, lng2)
            car_diag = _anchor_endpoints(car_pts, (lat1, lng1), (lat2, lng2), min_gap=2.0)
            tightly_on_road = max(car_s1, car_s2) <= ROAD_SNAP_TOLERANCE_METERS
            plausible_road = (
                not _is_implausible_detour(mode, straight_distance, car_dist)
                and not _is_collapsed_offroad_snap(mode, straight_distance, car_dist, car_diag)
                and car_dist <= max(1200.0, straight_distance * 6.0)
            )
            clearly_closer = (not primary_usable) or (car_s1 + car_s2 + 40.0 < foot_s1 + foot_s2)
            if tightly_on_road and plausible_road and clearly_closer:
                human_speed_mps = 1.25 if mode == "walking" else 4.2
                return {
                    "points": car_pts,
                    "distance_m": car_dist,
                    "duration_s": round(car_dist / human_speed_mps, 1),
                }

    if primary is not None:
        return primary
    assert primary_error is not None
    raise primary_error


def _anchor_endpoints(
    points: list[list[float]],
    start_wgs: tuple[float, float],
    end_wgs: tuple[float, float],
    *,
    min_gap: float = ROAD_SNAP_TOLERANCE_METERS,
) -> list[list[float]]:
    """当照片明显位于路网之外（> min_gap 且 <= 350m）时衔接到标记中心；贴路 GPS 误差直接保留路网端点。"""
    if len(points) < 2:
        return points
    anchored = [list(pt) for pt in points]
    start_pt = [round(start_wgs[0], 6), round(start_wgs[1], 6)]
    end_pt = [round(end_wgs[0], 6), round(end_wgs[1], 6)]

    start_gap = haversine_meters(start_pt[0], start_pt[1], anchored[0][0], anchored[0][1])
    if min_gap < start_gap <= MAX_SNAP_ANCHOR_METERS:
        anchored.insert(0, start_pt)

    end_gap = haversine_meters(end_pt[0], end_pt[1], anchored[-1][0], anchored[-1][1])
    if min_gap < end_gap <= MAX_SNAP_ANCHOR_METERS:
        anchored.append(end_pt)
    return anchored


def _cache_key(
    mode: str,
    lat1: float,
    lng1: float,
    lat2: float,
    lng2: float,
    chain: tuple[str, ...],
) -> str:
    version = ROAD_CACHE_VERSION if mode in {"walking", "cycling", "driving"} else CACHE_VERSION
    descriptor = json.dumps(
        [
            version,
            mode,
            list(chain),
            round(lat1, 5),
            round(lng1, 5),
            round(lat2, 5),
            round(lng2, 5),
        ],
        separators=(",", ":"),
    )
    return hashlib.sha256(descriptor.encode("utf-8")).hexdigest()


def _read_fresh_json(cache_dir: Path | None, cache_key: str) -> dict | None:
    if cache_dir is None:
        return None
    path = Path(cache_dir) / f"{cache_key}.json"
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return None
        cached_at = _safe_float(raw.get("cached_at"))
        if cached_at is None or not 0 <= time.time() - cached_at <= CACHE_TTL_SECONDS:
            return None
        return raw
    except (OSError, ValueError, TypeError, OverflowError):
        return None


def _is_implausible_detour(mode: str, straight_distance: float, route_distance: float) -> bool:
    """识别因 OSM 景区/峡谷步道断链导致的数十公里离谱大绕行。"""
    if mode not in {"walking", "cycling"}:
        return False
    return straight_distance < 2000.0 and route_distance > max(5000.0, straight_distance * 20.0)


def _is_collapsed_offroad_snap(
    mode: str,
    straight_distance: float,
    route_distance: float,
    anchored_points: list[list[float]] | None = None,
) -> bool:
    """识别林间步道/隧道缺失时照片被吸附到远处路网导致的缩水短线或折返大三角。"""
    if mode not in {"walking", "cycling", "driving"}:
        return False
    if (straight_distance >= 30.0 and route_distance <= 5.0) or (
        straight_distance >= 45.0 and route_distance < straight_distance * 0.45
    ):
        return True
    if anchored_points and len(anchored_points) >= 2 and straight_distance < 2000.0:
        poly_len = _polyline_length_meters(anchored_points)
        snap_extra = poly_len - max(route_distance, 0.0)
        if snap_extra > max(80.0, straight_distance * 0.9) and snap_extra > max(80.0, route_distance * 0.8):
            return True
    return False


def _read_cache(cache_dir: Path, cache_key: str) -> dict | None:
    raw = _read_fresh_json(cache_dir, cache_key)
    if not raw:
        return None
    try:
        points = raw.get("points")
        if not isinstance(points, list) or len(points) < 2:
            return None
        clean_points = [
            [float(pair[0]), float(pair[1])]
            for pair in points
            if isinstance(pair, (list, tuple)) and len(pair) == 2
        ]
        if len(clean_points) < 2:
            return None
        return {
            "provider": str(raw.get("provider") or "osrm"),
            "status": str(raw.get("status") or "ok"),
            "effective_mode": str(raw.get("effective_mode") or raw.get("mode") or ""),
            "fallback_reason": str(raw.get("fallback_reason") or ""),
            "points": clean_points,
            "distance_m": float(raw.get("distance_m", 0.0)),
            "duration_s": _safe_float(raw.get("duration_s")),
        }
    except (OSError, ValueError, TypeError):
        return None


def _write_cache(cache_dir: Path, cache_key: str, payload: dict) -> None:
    folder = Path(cache_dir)
    target = folder / f"{cache_key}.json"
    temporary = folder / f"{cache_key}.{uuid.uuid4().hex}.tmp"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        os.replace(temporary, target)
    except OSError as exc:
        logger.warning("写入路线缓存失败 %s: %s", target, exc)
    finally:
        temporary.unlink(missing_ok=True)


def _result_dict(
    *,
    segment_key: str,
    mode: str,
    effective_mode: str,
    status: str,
    provider: str,
    points: list[list[float]],
    distance_m: float,
    duration_s: float | None,
    cached: bool,
    needs_fetch: bool,
    fallback_reason: str,
) -> dict:
    return {
        "segment_key": segment_key,
        "mode": mode,
        "effective_mode": effective_mode,
        "status": status,
        "provider": provider,
        "points": points,
        "distance_m": distance_m,
        "duration_s": duration_s,
        "cached": cached,
        "needs_fetch": needs_fetch,
        "fallback_reason": fallback_reason,
    }
