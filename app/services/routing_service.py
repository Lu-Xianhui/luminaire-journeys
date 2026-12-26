"""步行/驾车路径规划服务与本地磁盘缓存。

设计原则：
1. 仅在用户显式请求步行或驾车路线时向地图 API 发送起点与终点坐标，不后台静默外发；
2. 统一对外使用 WGS-84 坐标系，与照片 EXIF GPS 及 OpenStreetMap 底图完全一致；
   调用高德路径规划 API 时自动执行 WGS-84 → GCJ-02 与 GCJ-02 → WGS-84 双向转换；
3. 支持双引擎自动路由：中国大陆坐标且已配置 ``AMAP_API_KEY`` 时优先走高德，失败自动
   回退 OpenStreetMap OSRM；境外（含港澳台）或未配置高德 Key 时直接走 OSRM；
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
from pathlib import Path
from typing import Iterable, Mapping

import requests

from app.services.coordinate import gcj02_to_wgs84, wgs84_to_gcj02
from app.services.region_illustration import _is_geographic_china, _is_hong_kong

logger = logging.getLogger(__name__)

ROUTE_MODES = ("straight", "walking", "cycling", "driving")
VALID_PROVIDERS = ("auto", "amap", "osrm")

CACHE_VERSION = "v1"
CACHE_TTL_SECONDS = 30 * 24 * 3600
SHORT_SEGMENT_METERS = 30.0
MAX_WALKING_STRAIGHT_METERS = 80_000.0
MAX_CYCLING_STRAIGHT_METERS = 400_000.0
MAX_DRIVING_STRAIGHT_METERS = 6_000_000.0
MAX_SNAP_ANCHOR_METERS = 350.0
MAX_BATCH_SEGMENTS = 25
MAX_SEGMENT_WAYPOINTS = 50
MAX_CONCURRENT_REQUESTS = 2
MAX_SIMPLIFIED_POINTS = 500
MAX_STITCHED_POINTS = 2_000

AMAP_WALKING_URL = "https://restapi.amap.com/v3/direction/walking"
AMAP_CYCLING_URL = "https://restapi.amap.com/v4/direction/bicycling"
AMAP_DRIVING_URL = "https://restapi.amap.com/v3/direction/driving"
DEFAULT_OSRM_WALKING_BASE_URL = "https://routing.openstreetmap.de/routed-foot"
DEFAULT_OSRM_CYCLING_BASE_URL = "https://routing.openstreetmap.de/routed-bike"
DEFAULT_OSRM_DRIVING_BASE_URL = "https://routing.openstreetmap.de/routed-car"
USER_AGENT = "LuminaireJourneys/1.0 (interactive personal travel journal)"

_MACAU_BOX = (22.10, 22.22, 113.52, 113.60)
_MODE_LABELS = {"straight": "直线", "walking": "步行", "cycling": "骑行", "driving": "驾车"}


class RoutingError(RuntimeError):
    """单家路线服务调用失败（可区分无陆路路线与网络/服务错误）。"""

    def __init__(self, message: str, *, no_route: bool = False) -> None:
        super().__init__(message)
        self.no_route = no_route


def is_valid_mode(mode: object) -> bool:
    return isinstance(mode, str) and mode in ROUTE_MODES


def haversine_meters(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """计算两点之间的球面直线距离（米）。"""
    radius = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    delta_lat = math.radians(lat2 - lat1)
    delta_lng = math.radians(lng2 - lng1)
    value = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(p1) * math.cos(p2) * math.sin(delta_lng / 2) ** 2
    )
    value = min(1.0, max(0.0, value))
    return radius * 2.0 * math.atan2(math.sqrt(value), math.sqrt(1.0 - value))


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
) -> tuple[str, ...]:
    """根据起终点位置与配置决定路线提供方优先级链。"""
    normalized = str(provider or "auto").strip().lower()
    if normalized not in VALID_PROVIDERS:
        normalized = "auto"
    has_amap = bool(str(amap_api_key or "").strip())

    if normalized == "amap":
        return ("amap",) if has_amap else ()
    if normalized == "osrm":
        return ("osrm",)

    if has_amap and is_amap_mainland_china(lat1, lng1) and is_amap_mainland_china(lat2, lng2):
        return ("amap", "osrm")
    if has_amap and _is_hk_or_macau(lat1, lng1) and _is_hk_or_macau(lat2, lng2):
        return ("osrm", "amap")
    return ("osrm",)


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
    cache_only: bool = False,
    segment_key: str = "",
) -> dict:
    """为单段起终点规划直线/步行/骑行/驾车路线；有隐藏途经点时按子段分片独立缓存并无缝拼接。"""
    if not is_valid_mode(mode):
        raise ValueError(f"不支持的路线模式: {mode}")
    lat1, lng1 = _validate_coordinate(start_lat, start_lng)
    lat2, lng2 = _validate_coordinate(end_lat, end_lng)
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
        return _result_dict(
            segment_key=segment_key,
            mode=mode,
            effective_mode=mode,
            status="ok",
            provider=cached_payload["provider"],
            points=cached_payload["points"],
            distance_m=cached_payload["distance_m"],
            duration_s=cached_payload["duration_s"],
            cached=True,
            needs_fetch=False,
            fallback_reason="",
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
                if mode == "walking":
                    base_url = osrm_walking_base_url
                elif mode == "cycling":
                    base_url = osrm_cycling_base_url
                else:
                    base_url = osrm_driving_base_url
                routed = _fetch_osrm_route(lat1, lng1, lat2, lng2, mode, base_url)
            simplified = _simplify_polyline(
                _anchor_endpoints(routed["points"], (lat1, lng1), (lat2, lng2)),
                tolerance=0.00003,
                max_points=MAX_SIMPLIFIED_POINTS,
            )
            payload = {
                "provider": backend,
                "mode": mode,
                "points": simplified,
                "distance_m": round(float(routed["distance_m"]), 1),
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
            fallback_reason=first_reason or "途经路段暂无可用路线，已暂按途经点直连",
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
    cache_only: bool = False,
) -> list[dict]:
    """批量规划多段路线；相同起终点、模式与途经点去重，远程请求限流并发。"""
    items = list(segments)
    if len(items) > MAX_BATCH_SEGMENTS:
        raise ValueError(f"单次最多请求 {MAX_BATCH_SEGMENTS} 段路线")
    if not items:
        return []

    results: list[dict | None] = [None] * len(items)
    pending_by_signature: dict[tuple, list[tuple[int, str]]] = {}
    pending_specs: dict[tuple, tuple[float, float, float, float, str, tuple[tuple[float, float], ...]]] = {}

    for index, item in enumerate(items):
        seg_key = str(item.get("segment_key") or "")
        mode = str(item.get("mode") or "straight")
        if not is_valid_mode(mode):
            raise ValueError(f"不支持的路线模式: {mode}")
        lat1, lng1 = _validate_coordinate(item.get("start_lat"), item.get("start_lng"))
        lat2, lng2 = _validate_coordinate(item.get("end_lat"), item.get("end_lng"))
        waypoints = tuple(_validate_waypoints(item.get("waypoints")))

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
            cache_only=True,
            segment_key=seg_key,
        )
        if cache_only or not local_result["needs_fetch"]:
            results[index] = local_result
            continue

        wp_sig = tuple((round(lat, 5), round(lng, 5)) for lat, lng in waypoints)
        signature = (mode, round(lat1, 5), round(lng1, 5), round(lat2, 5), round(lng2, 5), wp_sig)
        pending_by_signature.setdefault(signature, []).append((index, seg_key))
        pending_specs.setdefault(signature, (lat1, lng1, lat2, lng2, mode, waypoints))

    if pending_specs:
        def _fetch_one(signature: tuple) -> tuple[tuple, dict]:
            lat1, lng1, lat2, lng2, mode, waypoints = pending_specs[signature]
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
            for index, seg_key in pending_by_signature[signature]:
                results[index] = {
                    **resolved,
                    "segment_key": seg_key,
                    "points": [list(pt) for pt in resolved["points"]],
                }

    return [item for item in results if item is not None]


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
        raise RoutingError("OSRM 路径坐标点不足", no_route=True)

    distance_m = _safe_float(best.get("distance"))
    duration_s = _safe_float(best.get("duration"))
    if distance_m is None:
        distance_m = _polyline_length_meters(points)
    return {"points": points, "distance_m": distance_m, "duration_s": duration_s}


def _anchor_endpoints(
    points: list[list[float]],
    start_wgs: tuple[float, float],
    end_wgs: tuple[float, float],
) -> list[list[float]]:
    """当路网吸附起终点靠近原照片坐标时，平滑衔接到标记中心。"""
    if len(points) < 2:
        return points
    anchored = [list(pt) for pt in points]
    start_pt = [round(start_wgs[0], 6), round(start_wgs[1], 6)]
    end_pt = [round(end_wgs[0], 6), round(end_wgs[1], 6)]

    start_gap = haversine_meters(start_pt[0], start_pt[1], anchored[0][0], anchored[0][1])
    if 2.0 < start_gap <= MAX_SNAP_ANCHOR_METERS:
        anchored.insert(0, start_pt)

    end_gap = haversine_meters(end_pt[0], end_pt[1], anchored[-1][0], anchored[-1][1])
    if 2.0 < end_gap <= MAX_SNAP_ANCHOR_METERS:
        anchored.append(end_pt)
    return anchored


def _simplify_polyline(
    points: list[list[float]],
    *,
    tolerance: float = 0.00003,
    max_points: int = MAX_SIMPLIFIED_POINTS,
) -> list[list[float]]:
    """使用非递归 Douglas-Peucker 压缩折线并限制最大顶点数。"""
    if len(points) <= 2:
        return points

    simplified = _douglas_peucker(points, tolerance)
    current_tol = tolerance
    while len(simplified) > max_points and current_tol < 0.05:
        current_tol *= 1.8
        simplified = _douglas_peucker(simplified, current_tol)

    if len(simplified) > max_points:
        step = (len(simplified) - 1) / float(max_points - 1)
        simplified = [simplified[round(i * step)] for i in range(max_points - 1)] + [simplified[-1]]
    return simplified


def _douglas_peucker(points: list[list[float]], tolerance: float) -> list[list[float]]:
    if len(points) <= 2 or tolerance <= 0:
        return points
    keep = [False] * len(points)
    keep[0] = True
    keep[-1] = True
    stack = [(0, len(points) - 1)]
    tol_sq = tolerance * tolerance

    while stack:
        start_idx, end_idx = stack.pop()
        if end_idx - start_idx <= 1:
            continue
        ax, ay = points[start_idx]
        bx, by = points[end_idx]
        dx = bx - ax
        dy = by - ay
        seg_len_sq = dx * dx + dy * dy

        max_dist_sq = -1.0
        farthest = -1
        for idx in range(start_idx + 1, end_idx):
            px, py = points[idx]
            if seg_len_sq == 0.0:
                dist_sq = (px - ax) ** 2 + (py - ay) ** 2
            else:
                t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg_len_sq))
                proj_x = ax + t * dx
                proj_y = ay + t * dy
                dist_sq = (px - proj_x) ** 2 + (py - proj_y) ** 2
            if dist_sq > max_dist_sq:
                max_dist_sq = dist_sq
                farthest = idx

        if max_dist_sq > tol_sq and farthest != -1:
            keep[farthest] = True
            stack.append((start_idx, farthest))
            stack.append((farthest, end_idx))

    return [point for point, flag in zip(points, keep) if flag]


def _polyline_length_meters(points: list[list[float]]) -> float:
    total = 0.0
    for idx in range(len(points) - 1):
        total += haversine_meters(
            points[idx][0], points[idx][1], points[idx + 1][0], points[idx + 1][1]
        )
    return total


def _cache_key(
    mode: str,
    lat1: float,
    lng1: float,
    lat2: float,
    lng2: float,
    chain: tuple[str, ...],
) -> str:
    descriptor = json.dumps(
        [
            CACHE_VERSION,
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


def _read_cache(cache_dir: Path, cache_key: str) -> dict | None:
    path = Path(cache_dir) / f"{cache_key}.json"
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        cached_at = float(raw.get("cached_at", 0))
        if time.time() - cached_at > CACHE_TTL_SECONDS:
            return None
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
            "points": clean_points,
            "distance_m": float(raw.get("distance_m", 0.0)),
            "duration_s": _safe_float(raw.get("duration_s")),
        }
    except (OSError, ValueError, TypeError):
        return None


def _write_cache(cache_dir: Path, cache_key: str, payload: dict) -> None:
    folder = Path(cache_dir)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{cache_key}.json"
    temporary = folder / f"{cache_key}.{uuid.uuid4().hex}.tmp"
    try:
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        os.replace(temporary, target)
    except OSError as exc:
        logger.warning("写入路线缓存失败 %s: %s", target, exc)
    finally:
        temporary.unlink(missing_ok=True)


def _validate_coordinate(lat: object, lng: object) -> tuple[float, float]:
    if isinstance(lat, bool) or isinstance(lng, bool):
        raise ValueError("坐标格式无效")
    try:
        latitude = float(lat)
        longitude = float(lng)
    except (TypeError, ValueError) as exc:
        raise ValueError("坐标格式无效") from exc
    if not (
        math.isfinite(latitude)
        and math.isfinite(longitude)
        and -90.0 <= latitude <= 90.0
        and -180.0 <= longitude <= 180.0
    ):
        raise ValueError("坐标超出有效范围")
    return latitude, longitude


def _safe_float(value: object) -> float | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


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
