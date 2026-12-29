"""步行/驾车路径规划服务单元测试。"""
from __future__ import annotations

import json
import math
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import requests

from app.services.coordinate import gcj02_to_wgs84, wgs84_to_gcj02
from app.services.routing_service import (
    AMAP_CYCLING_URL,
    AMAP_DRIVING_URL,
    AMAP_WALKING_URL,
    MAX_BATCH_SEGMENTS,
    MAX_SIMPLIFIED_POINTS,
    _simplify_polyline,
    haversine_meters,
    is_amap_mainland_china,
    resolve_provider_chain,
    resolve_route_segments,
    route_segment,
)


def _mock_response(payload: dict, status_code: int = 200):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = payload
    if status_code >= 400:
        resp.raise_for_status.side_effect = requests.HTTPError(f"HTTP {status_code}")
    else:
        resp.raise_for_status.return_value = None
    return resp


@pytest.mark.parametrize(
    ("lat", "lng", "expected"),
    [
        (39.9042, 116.4074, True),   # 北京
        (31.2304, 121.4737, True),   # 上海
        (30.5728, 104.0668, True),   # 成都
        (23.1291, 113.2644, True),   # 广州
        (18.2528, 109.5119, True),   # 三亚
        (22.2930, 114.1690, False),  # 香港（走原生 WGS-84 OSRM 优先）
        (22.1987, 113.5439, False),  # 澳门
        (25.0330, 121.5654, False),  # 台北
        (35.0116, 135.7681, False),  # 京都
        (37.5665, 126.9780, False),  # 首尔
        (48.8566, 2.3522, False),    # 巴黎
    ],
)
def test_mainland_china_detection_excludes_overseas_and_hk_macau(lat, lng, expected):
    assert is_amap_mainland_china(lat, lng) is expected


def test_provider_chain_respects_region_and_config():
    # 中国大陆 + 有高德 Key -> 优先高德，回退 OSRM
    assert resolve_provider_chain(
        39.9042, 116.4074, 39.9163, 116.3972, provider="auto", amap_api_key="k"
    ) == ("amap", "osrm")
    # 中国大陆 + 无高德 Key -> 直接 OSRM
    assert resolve_provider_chain(
        39.9042, 116.4074, 39.9163, 116.3972, provider="auto", amap_api_key=""
    ) == ("osrm",)
    # 日本京都 + 有高德 Key -> 直接 OSRM
    assert resolve_provider_chain(
        35.0116, 135.7681, 34.9949, 135.7850, provider="auto", amap_api_key="k"
    ) == ("osrm",)
    # 香港 + 有高德 Key -> 优先 OSRM，回退高德
    assert resolve_provider_chain(
        22.2800, 114.1588, 22.2930, 114.1690, provider="auto", amap_api_key="k"
    ) == ("osrm", "amap")
    # 强制 amap 但无 Key -> 空链
    assert resolve_provider_chain(
        39.9042, 116.4074, 39.9163, 116.3972, provider="amap", amap_api_key=""
    ) == ()
    # 强制 osrm
    assert resolve_provider_chain(
        39.9042, 116.4074, 39.9163, 116.3972, provider="osrm", amap_api_key="k"
    ) == ("osrm",)


def test_amap_walking_converts_wgs84_to_gcj02_and_back_and_caches(tmp_path: Path, monkeypatch):
    start_wgs = (39.9042, 116.4074)
    mid_wgs = (39.9100, 116.4020)
    end_wgs = (39.9163, 116.3972)

    s_gcj = wgs84_to_gcj02(*start_wgs)
    m_gcj = wgs84_to_gcj02(*mid_wgs)
    e_gcj = wgs84_to_gcj02(*end_wgs)
    calls = []

    def fake_get(url, params=None, headers=None, timeout=None):
        calls.append((url, params))
        return _mock_response(
            {
                "status": "1",
                "route": {
                    "paths": [
                        {
                            "distance": "1850",
                            "duration": "1480",
                            "steps": [
                                {"polyline": f"{s_gcj[1]:.6f},{s_gcj[0]:.6f};{m_gcj[1]:.6f},{m_gcj[0]:.6f}"},
                                {"polyline": f"{m_gcj[1]:.6f},{m_gcj[0]:.6f};{e_gcj[1]:.6f},{e_gcj[0]:.6f}"},
                            ],
                        }
                    ]
                },
            }
        )

    monkeypatch.setattr("app.services.routing_service.requests.get", fake_get)
    first = route_segment(
        start_wgs[0],
        start_wgs[1],
        end_wgs[0],
        end_wgs[1],
        "walking",
        cache_dir=tmp_path,
        amap_api_key="test-amap-key",
    )

    assert len(calls) == 1
    assert calls[0][0] == AMAP_WALKING_URL
    assert calls[0][1]["origin"] == f"{s_gcj[1]:.6f},{s_gcj[0]:.6f}"
    assert calls[0][1]["destination"] == f"{e_gcj[1]:.6f},{e_gcj[0]:.6f}"
    assert first["status"] == "ok"
    assert first["provider"] == "amap"
    assert first["effective_mode"] == "walking"
    assert first["distance_m"] == 1850.0
    assert first["duration_s"] == 1480.0
    assert first["cached"] is False
    # 转回 WGS-84 后与原始坐标高度贴合（误差在数十米以内）
    assert haversine_meters(first["points"][0][0], first["points"][0][1], *start_wgs) < 15.0
    assert haversine_meters(first["points"][1][0], first["points"][1][1], *mid_wgs) < 15.0
    assert haversine_meters(first["points"][-1][0], first["points"][-1][1], *end_wgs) < 15.0

    # 第二次相同请求应命中磁盘缓存且不触发网络请求
    second = route_segment(
        start_wgs[0],
        start_wgs[1],
        end_wgs[0],
        end_wgs[1],
        "walking",
        cache_dir=tmp_path,
        amap_api_key="test-amap-key",
    )
    assert len(calls) == 1
    assert second["status"] == "ok"
    assert second["cached"] is True
    assert second["points"] == first["points"]


def test_amap_failure_falls_back_to_osrm_and_does_not_cache_errors(tmp_path: Path, monkeypatch):
    calls = []

    def fake_get(url, params=None, headers=None, timeout=None):
        calls.append(url)
        if url == AMAP_DRIVING_URL:
            return _mock_response({"status": "0", "info": "DAILY_QUERY_OVER_LIMIT", "infocode": "10003"})
        return _mock_response(
            {
                "code": "Ok",
                "routes": [
                    {
                        "distance": 4200.5,
                        "duration": 610.0,
                        "geometry": {
                            "type": "LineString",
                            "coordinates": [
                                [116.4074, 39.9042],
                                [116.4150, 39.9100],
                                [116.4270, 39.9210],
                            ],
                        },
                    }
                ],
            }
        )

    monkeypatch.setattr("app.services.routing_service.requests.get", fake_get)
    result = route_segment(
        39.9042,
        116.4074,
        39.9210,
        116.4270,
        "driving",
        cache_dir=tmp_path,
        amap_api_key="over-quota-key",
    )

    assert len(calls) == 2
    assert calls[0] == AMAP_DRIVING_URL
    assert "/route/v1/driving/" in calls[1]
    assert result["status"] == "ok"
    assert result["provider"] == "osrm"
    assert result["effective_mode"] == "driving"
    assert result["points"][0] == [39.9042, 116.4074]
    assert result["points"][-1] == [39.921, 116.427]


def test_osrm_overseas_walking_flips_geojson_and_handles_no_route(tmp_path: Path, monkeypatch):
    seen_urls = []

    def fake_ok(url, params=None, headers=None, timeout=None):
        seen_urls.append(url)
        return _mock_response(
            {
                "code": "Ok",
                "routes": [
                    {
                        "distance": 2350.0,
                        "duration": 1820.0,
                        "geometry": {
                            "type": "LineString",
                            "coordinates": [
                                [135.7681, 35.0116],
                                [135.7760, 35.0040],
                                [135.7850, 34.9949],
                            ],
                        },
                    }
                ],
            }
        )

    monkeypatch.setattr("app.services.routing_service.requests.get", fake_ok)
    ok = route_segment(
        35.0116,
        135.7681,
        34.9949,
        135.7850,
        "walking",
        cache_dir=tmp_path,
        amap_api_key="should-not-use-in-japan",
    )
    assert len(seen_urls) == 1
    assert "/route/v1/foot/" in seen_urls[0]
    assert ok["provider"] == "osrm"
    assert ok["points"] == [[35.0116, 135.7681], [35.004, 135.776], [34.9949, 135.785]]

    # 跨海无路线应返回温和回退提示且不抛异常
    monkeypatch.setattr(
        "app.services.routing_service.requests.get",
        lambda *args, **kwargs: _mock_response({"code": "NoRoute"}, status_code=400),
    )
    no_route = route_segment(
        35.0116, 135.7681, 26.2124, 127.6809, "driving", cache_dir=tmp_path
    )
    assert no_route["status"] == "fallback"
    assert no_route["effective_mode"] == "straight"
    assert "暂无可用" in no_route["fallback_reason"]
    assert list(tmp_path.glob("*.json"))  # 仅保留成功路线缓存，不缓存失败


def test_distance_guardrails_and_straight_mode_never_call_network(tmp_path: Path, monkeypatch):
    def must_not_call(*_args, **_kwargs):
        raise AssertionError("不应触发网络请求")

    monkeypatch.setattr("app.services.routing_service.requests.get", must_not_call)

    straight = route_segment(35.0, 135.0, 35.1, 135.1, "straight", cache_dir=tmp_path)
    assert straight["status"] == "straight"
    assert straight["effective_mode"] == "straight"

    short = route_segment(35.00000, 135.00000, 35.00005, 135.00005, "walking", cache_dir=tmp_path)
    assert short["status"] == "short_distance"
    assert short["effective_mode"] == "straight"

    too_far_walk = route_segment(31.2304, 121.4737, 39.9042, 116.4074, "walking", cache_dir=tmp_path)
    assert too_far_walk["status"] == "fallback"
    assert "80 公里" in too_far_walk["fallback_reason"]

    too_far_drive = route_segment(35.6762, 139.6503, 40.7128, -74.0060, "driving", cache_dir=tmp_path)
    assert too_far_drive["status"] == "fallback"
    assert "驾车路线已保持直线" in too_far_drive["fallback_reason"]


def test_cache_only_and_corrupt_cache_recovery(tmp_path: Path, monkeypatch):
    calls = []

    def fake_get(*_args, **_kwargs):
        calls.append(1)
        return _mock_response(
            {
                "code": "Ok",
                "routes": [
                    {
                        "distance": 1200.0,
                        "duration": 900.0,
                        "geometry": {
                            "type": "LineString",
                            "coordinates": [[135.7681, 35.0116], [135.775, 35.005], [135.785, 34.9949]],
                        },
                    }
                ],
            }
        )

    monkeypatch.setattr("app.services.routing_service.requests.get", fake_get)

    miss = route_segment(35.0116, 135.7681, 34.9949, 135.785, "walking", cache_dir=tmp_path, cache_only=True)
    assert miss["status"] == "uncached"
    assert miss["needs_fetch"] is True
    assert len(calls) == 0

    fetched = route_segment(35.0116, 135.7681, 34.9949, 135.785, "walking", cache_dir=tmp_path)
    assert fetched["status"] == "ok" and len(calls) == 1

    hit = route_segment(35.0116, 135.7681, 34.9949, 135.785, "walking", cache_dir=tmp_path, cache_only=True)
    assert hit["status"] == "ok" and hit["cached"] is True and hit["needs_fetch"] is False
    assert len(calls) == 1

    # 破坏缓存文件后应自动重拉而不崩溃
    cache_file = next(tmp_path.glob("*.json"))
    cache_file.write_text("{corrupt", encoding="utf-8")
    recovered = route_segment(35.0116, 135.7681, 34.9949, 135.785, "walking", cache_dir=tmp_path)
    assert recovered["status"] == "ok" and len(calls) == 2


def test_network_error_is_not_cached_so_retry_can_succeed(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(
        "app.services.routing_service.requests.get",
        MagicMock(side_effect=requests.Timeout("timeout")),
    )
    failed = route_segment(35.0116, 135.7681, 34.9949, 135.785, "walking", cache_dir=tmp_path)
    assert failed["status"] == "fallback"
    assert "重试" in failed["fallback_reason"]
    assert list(tmp_path.glob("*.json")) == []


def test_batch_deduplicates_and_enforces_limits(tmp_path: Path, monkeypatch):
    calls = []

    def fake_get(*_args, **_kwargs):
        calls.append(1)
        return _mock_response(
            {
                "code": "Ok",
                "routes": [
                    {
                        "distance": 1500.0,
                        "duration": 1100.0,
                        "geometry": {
                            "type": "LineString",
                            "coordinates": [[135.7681, 35.0116], [135.785, 34.9949]],
                        },
                    }
                ],
            }
        )

    monkeypatch.setattr("app.services.routing_service.requests.get", fake_get)
    results = resolve_route_segments(
        [
            {"segment_key": "a-->b", "start_lat": 35.0116, "start_lng": 135.7681, "end_lat": 34.9949, "end_lng": 135.785, "mode": "walking"},
            {"segment_key": "c-->d", "start_lat": 35.0116, "start_lng": 135.7681, "end_lat": 34.9949, "end_lng": 135.785, "mode": "walking"},
        ],
        cache_dir=tmp_path,
    )
    assert len(calls) == 1
    assert [item["segment_key"] for item in results] == ["a-->b", "c-->d"]
    assert all(item["status"] == "ok" for item in results)

    with pytest.raises(ValueError):
        resolve_route_segments(
            [
                {"segment_key": f"p{i}-->p{i+1}", "start_lat": 35.0, "start_lng": 135.0, "end_lat": 35.01, "end_lng": 135.01, "mode": "straight"}
                for i in range(MAX_BATCH_SEGMENTS + 1)
            ],
            cache_dir=tmp_path,
        )


def test_simplify_polyline_caps_point_count_and_preserves_endpoints():
    dense = [
        [35.0 + i * 0.0005, 135.0 + math.sin(i / 8.0) * 0.01]
        for i in range(1500)
    ]
    simplified = _simplify_polyline(dense, tolerance=0.00003, max_points=MAX_SIMPLIFIED_POINTS)
    assert len(simplified) <= MAX_SIMPLIFIED_POINTS
    assert len(simplified) >= 10
    assert simplified[0] == dense[0]
    assert simplified[-1] == dense[-1]


def test_amap_cycling_v4_converts_gcj02_and_osrm_bike_fallback_and_guardrail(tmp_path: Path, monkeypatch):
    start_wgs = (39.9093, 116.3974)
    mid_wgs = (39.9118, 116.4070)
    end_wgs = (39.9140, 116.4170)
    s_gcj = wgs84_to_gcj02(*start_wgs)
    m_gcj = wgs84_to_gcj02(*mid_wgs)
    e_gcj = wgs84_to_gcj02(*end_wgs)
    calls = []

    def fake_amap_bike(url, params=None, headers=None, timeout=None):
        calls.append((url, params))
        return _mock_response(
            {
                "errcode": 0,
                "errmsg": "OK",
                "data": {
                    "paths": [
                        {
                            "distance": 2576,
                            "duration": 618,
                            "steps": [
                                {"polyline": f"{s_gcj[1]:.6f},{s_gcj[0]:.6f};{m_gcj[1]:.6f},{m_gcj[0]:.6f}"},
                                {"polyline": f"{m_gcj[1]:.6f},{m_gcj[0]:.6f};{e_gcj[1]:.6f},{e_gcj[0]:.6f}"},
                            ],
                        }
                    ]
                },
            }
        )

    monkeypatch.setattr("app.services.routing_service.requests.get", fake_amap_bike)
    bj_bike = route_segment(
        *start_wgs,
        *end_wgs,
        "cycling",
        cache_dir=tmp_path,
        amap_api_key="bike-key",
    )
    assert len(calls) == 1
    assert calls[0][0] == AMAP_CYCLING_URL
    assert bj_bike["status"] == "ok"
    assert bj_bike["provider"] == "amap"
    assert bj_bike["effective_mode"] == "cycling"
    assert bj_bike["distance_m"] == 2576.0
    assert bj_bike["duration_s"] == 618.0
    assert haversine_meters(bj_bike["points"][1][0], bj_bike["points"][1][1], *mid_wgs) < 15.0

    # 境外（京都）骑行走 OSRM routed-bike
    osrm_urls = []

    def fake_osrm_bike(url, params=None, headers=None, timeout=None):
        osrm_urls.append(url)
        return _mock_response(
            {
                "code": "Ok",
                "routes": [
                    {
                        "distance": 3594.5,
                        "duration": 917.2,
                        "geometry": {
                            "type": "LineString",
                            "coordinates": [[135.7681, 35.0116], [135.777, 35.003], [135.785, 34.9949]],
                        },
                    }
                ],
            }
        )

    monkeypatch.setattr("app.services.routing_service.requests.get", fake_osrm_bike)
    kyoto_bike = route_segment(
        35.0116,
        135.7681,
        34.9949,
        135.7850,
        "cycling",
        cache_dir=tmp_path,
        amap_api_key="bike-key",
    )
    assert len(osrm_urls) == 1
    assert "routed-bike/route/v1/bike/" in osrm_urls[0]
    assert kyoto_bike["status"] == "ok"
    assert kyoto_bike["provider"] == "osrm"
    assert kyoto_bike["effective_mode"] == "cycling"

    # 超过 400 公里应直接退回直线，不触发网络请求
    far_bike = route_segment(39.9042, 116.4074, 31.2304, 121.4737, "cycling", cache_dir=tmp_path)
    assert far_bike["status"] == "fallback"
    assert "400 公里" in far_bike["fallback_reason"]
    assert len(osrm_urls) == 1


def test_waypoints_split_into_independent_cached_sublegs_and_stitch(tmp_path: Path, monkeypatch):
    seen_pairs = []

    def fake_osrm(url, params=None, headers=None, timeout=None):
        # URL 末段形如 lng1,lat1;lng2,lat2
        coords_part = url.rsplit("/", 1)[-1]
        a_str, b_str = coords_part.split(";")
        lng1, lat1 = map(float, a_str.split(","))
        lng2, lat2 = map(float, b_str.split(","))
        seen_pairs.append(((round(lat1, 4), round(lng1, 4)), (round(lat2, 4), round(lng2, 4))))
        mid_lat = round((lat1 + lat2) / 2.0, 6)
        mid_lng = round((lng1 + lng2) / 2.0, 6)
        return _mock_response(
            {
                "code": "Ok",
                "routes": [
                    {
                        "distance": 600.0,
                        "duration": 420.0,
                        "geometry": {
                            "type": "LineString",
                            "coordinates": [[lng1, lat1], [mid_lng, mid_lat], [lng2, lat2]],
                        },
                    }
                ],
            }
        )

    monkeypatch.setattr("app.services.routing_service.requests.get", fake_osrm)
    a = (35.0116, 135.7681)
    wp1 = (35.0080, 135.7720)
    wp2 = (35.0020, 135.7790)
    b = (34.9949, 135.7850)

    first = route_segment(a[0], a[1], b[0], b[1], "walking", waypoints=[wp1, wp2], cache_dir=tmp_path)
    assert first["status"] == "ok"
    assert first["effective_mode"] == "walking"
    assert first["distance_m"] == 1800.0
    assert first["duration_s"] == 1260.0
    assert first["cached"] is False
    # 拆成 3 个独立 2 点子段，绝不一次性把整串坐标发给云端
    assert len(seen_pairs) == 3
    assert first["points"][0] == [35.0116, 135.7681]
    assert first["points"][-1] == [34.9949, 135.785]

    # 拖动第 2 个途经点时，第 1 子段 (a->wp1) 应直接命中磁盘缓存，仅重新请求变动的 2 个子段
    wp2_moved = (35.0010, 135.7810)
    second = route_segment(a[0], a[1], b[0], b[1], "walking", waypoints=[wp1, wp2_moved], cache_dir=tmp_path)
    assert second["status"] == "ok"
    assert len(seen_pairs) == 5

    # 完全相同的途经点序列应全子段命中缓存且零网络请求
    cached = route_segment(
        a[0], a[1], b[0], b[1], "walking", waypoints=[wp1, wp2_moved], cache_dir=tmp_path, cache_only=True
    )
    assert cached["status"] == "ok" and cached["cached"] is True and cached["needs_fetch"] is False
    assert len(seen_pairs) == 5

    # 超过 50 个途经点或非法坐标应拒绝
    with pytest.raises(ValueError):
        route_segment(a[0], a[1], b[0], b[1], "walking", waypoints=[(35.0, 135.7)] * 51)


def test_osrm_same_node_short_hop_and_implausible_canyon_detour_guardrails(tmp_path: Path, monkeypatch):
    # 1. 短距景区步道两张照片吸附到同一 OSRM 路网节点（返回 1 个去重坐标点）时，应柔和归为 short_distance 并缓存
    same_node_calls = []

    def fake_same_node(*args, **kwargs):
        same_node_calls.append(1)
        return _mock_response(
            {
                "code": "Ok",
                "routes": [
                    {
                        "distance": 0.0,
                        "duration": 0.0,
                        "geometry": {
                            "type": "LineString",
                            "coordinates": [[138.9326, 34.8323], [138.9326, 34.8323]],
                        },
                    }
                ],
            }
        )

    monkeypatch.setattr("app.services.routing_service.requests.get", fake_same_node)
    hop = route_segment(34.8323, 138.9326, 34.8327, 138.9329, "walking", cache_dir=tmp_path)
    assert hop["status"] == "short_distance"
    assert hop["effective_mode"] == "straight"
    assert hop["cached"] is False
    calls_after_first = len(same_node_calls)
    hop_cached = route_segment(34.8323, 138.9326, 34.8327, 138.9329, "walking", cache_dir=tmp_path, cache_only=True)
    assert hop_cached["status"] == "short_distance"
    assert hop_cached["cached"] is True and hop_cached["needs_fetch"] is False
    assert len(same_node_calls) == calls_after_first

    # 2. 直线仅 200 米却因 OSM 峡谷步道断链绕行 50 公里时，应触发断链护栏回退为直线而不画跨半岛绕路
    def fake_detour(*args, **kwargs):
        return _mock_response(
            {
                "code": "Ok",
                "routes": [
                    {
                        "distance": 49375.0,
                        "duration": 35500.0,
                        "geometry": {
                            "type": "LineString",
                            "coordinates": [[138.9301, 34.8369], [139.05, 34.95], [138.9320, 34.8375]],
                        },
                    }
                ],
            }
        )

    monkeypatch.setattr("app.services.routing_service.requests.get", fake_detour)
    detour = route_segment(34.8369, 138.9301, 34.8375, 138.9320, "walking", cache_dir=tmp_path)
    assert detour["status"] == "fallback"
    assert detour["effective_mode"] == "straight"
    assert "未连通" in detour["fallback_reason"]
    assert detour["distance_m"] < 250.0

    # 3. 直线 481 米的隧道/林间步道被 OSRM 误吸附到远处公路并返回物理不可能的 41 米短折线时，应识别并回退
    def fake_collapsed_snap(*args, **kwargs):
        return _mock_response(
            {
                "code": "Ok",
                "routes": [
                    {
                        "distance": 41.0,
                        "duration": 30.0,
                        "geometry": {
                            "type": "LineString",
                            "coordinates": [[138.9300, 34.8310], [138.9304, 34.8308]],
                        },
                    }
                ],
            }
        )

    monkeypatch.setattr("app.services.routing_service.requests.get", fake_collapsed_snap)
    tunnel = route_segment(34.83221, 138.93286, 34.82963, 138.93709, "walking", cache_dir=tmp_path)
    assert tunnel["status"] == "fallback"
    assert tunnel["effective_mode"] == "straight"
    assert "林间步道" in tunnel["fallback_reason"]
    assert tunnel["distance_m"] > 400.0

    # 4. 直线 157 米却因两端分别被吸附到 330 米 / 230 米外的不同路网形成折返大三角时，同样应识别并回退
    def fake_boomerang_snap(*args, **kwargs):
        return _mock_response(
            {
                "code": "Ok",
                "routes": [
                    {
                        "distance": 229.0,
                        "duration": 165.0,
                        "geometry": {
                            "type": "LineString",
                            "coordinates": [[138.934938, 34.831057], [138.933335, 34.830208], [138.932827, 34.830208]],
                        },
                    }
                ],
            }
        )

    monkeypatch.setattr("app.services.routing_service.requests.get", fake_boomerang_snap)
    boomerang = route_segment(34.833633, 138.933119, 34.832275, 138.932647, "walking", cache_dir=tmp_path)
    assert boomerang["status"] == "fallback"
    assert boomerang["effective_mode"] == "straight"
    assert "林间步道" in boomerang["fallback_reason"]
    assert 140.0 < boomerang["distance_m"] < 180.0


def test_osrm_walking_rescues_rural_road_and_omits_small_offroad_whiskers(tmp_path: Path, monkeypatch):
    # 模拟旧天城街道：OSRM foot.lua 过滤了无侧道旧国道导致 50km 大绕行，
    # 而 routed-car 紧贴照片（4m / 19m）返回真实旧道几何，此时步行应自动用道路几何兜底并重算步行耗时，
    # 且 <=35m 的出隧道 GPS 偏移不横向扯出离路毛刺。
    seen_urls = []

    def fake_get(url, params=None, headers=None, timeout=None):
        seen_urls.append(url)
        if "/route/v1/foot/" in url:
            return _mock_response(
                {
                    "code": "Ok",
                    "routes": [
                        {
                            "distance": 50163.0,
                            "duration": 40135.0,
                            "geometry": {
                                "type": "LineString",
                                "coordinates": [[138.93286, 34.83221], [139.05, 34.95], [138.93709, 34.82963]],
                            },
                        }
                    ],
                }
            )
        return _mock_response(
            {
                "code": "Ok",
                "routes": [
                    {
                        "distance": 486.0,
                        "duration": 22.3,
                        "geometry": {
                            "type": "LineString",
                            # 终点紧贴旧道（距偏进树林的照片约 19m），不应被拉偏离路
                            "coordinates": [[138.93288, 34.83219], [138.93490, 34.83085], [138.93693, 34.82952]],
                        },
                    }
                ],
            }
        )

    monkeypatch.setattr("app.services.routing_service.requests.get", fake_get)
    rescued = route_segment(34.832206, 138.932861, 34.829631, 138.937089, "walking", cache_dir=tmp_path)
    assert any("/route/v1/foot/" in u for u in seen_urls)
    assert any("/route/v1/driving/" in u for u in seen_urls)
    assert rescued["status"] == "ok"
    assert rescued["effective_mode"] == "walking"
    assert rescued["provider"] == "osrm"
    assert rescued["distance_m"] == 486.0
    # 耗时应按人类步速（约 4.5 km/h）重算，而非车行 22 秒
    assert rescued["duration_s"] > 300.0
    # 终点保持贴合路网，不横向拉出 19m 离路毛刺到 34.829631, 138.937089
    assert rescued["points"][-1] == [34.82952, 138.93693]
