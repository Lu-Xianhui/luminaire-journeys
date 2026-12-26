"""路网与公共交通共用的 WGS-84 距离、折线简化及数值校验。"""
from __future__ import annotations

import math

MAX_SIMPLIFIED_POINTS = 500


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
