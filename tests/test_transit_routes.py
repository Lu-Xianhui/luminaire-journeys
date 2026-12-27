"""Transit adapters, candidate cache and endpoint/plan isolation."""
from datetime import datetime, timedelta, timezone
import json
from unittest.mock import Mock

import pytest
import requests

from app.services import routing_service as routes
from app.services.coordinate import wgs84_to_gcj02
from app.services.index_manager import (
    add_journey, delete_entry, get_journey, update_journey_route_preferences,
)
from app.services.transit_plans import decode_polyline, normalise_plans


START = (22.33065, 114.19937)
END = (22.29756, 114.17221)


def _encoded(points, precision):
    # Reference encoder uses arithmetic division rather than the decoder's bit accumulator.
    out = []
    previous = [0, 0]
    for point in points:
        for axis, value in enumerate(point):
            scaled = round(value * 10**precision)
            delta = scaled - previous[axis]
            previous[axis] = scaled
            number = 2 * abs(delta) - int(delta < 0)
            while number >= 32:
                number, remainder = divmod(number, 32)
                out.append(chr(95 + remainder))
            out.append(chr(63 + number))
    return "".join(out)


def _leg(mode, name, start, end, a, b, precision=7):
    mid = [start[0] + 0.0003, (start[1] + end[1]) / 2]
    return {
        "mode": mode, "routeShortName": name, "duration": 500,
        "from": {"name": a, "lat": start[0], "lon": start[1]},
        "to": {"name": b, "lat": end[0], "lon": end[1]},
        "legGeometry": {"points": _encoded([start, mid, end], precision), "precision": precision},
    }


def _itineraries():
    change = (22.31, 114.18)
    train = _leg("SUBWAY", "TML", START, change, "启德", "尖东")
    train["intermediateStops"] = [{"name": "宋皇台", "lat": 22.32, "lon": 114.19}]
    walk = _leg("WALK", "", change, END, "尖东", "END", 6)
    walk["distance"] = 321
    walk["legGeometry"].pop("precision")
    bus = _leg("BUS", "5A", START, END, "启德", "尖沙咀")
    return [
        {"legs": [walk]},
        {"legs": [dict(train, legGeometry={"points": "~~~~"})]},
        {"legs": [train, walk], "duration": 700, "transfers": 0},
        {"legs": [train, walk], "duration": 800, "transfers": 0},
        {"legs": [bus], "duration": 1100},
        {"legs": [dict(bus, mode="FERRY", routeShortName="F1")]},
        {"legs": [dict(bus, routeShortName="7")]},
    ]


def _response(data):
    return Mock(status_code=200, json=Mock(return_value=data), raise_for_status=Mock(return_value=None))


def test_provider_order_and_public_transport_distance_guards(monkeypatch):
    def chain(*points, key="k", provider="auto"):
        return routes.resolve_provider_chain(*points, mode="transit", amap_api_key=key, provider=provider)

    assert routes.ROUTE_MODES == ("straight", "walking", "cycling", "transit", "driving")
    assert chain(39.9, 116.4, 39.91, 116.41) == ("amap", "transitous")
    assert chain(*START, *END) == ("transitous", "amap")
    assert chain(22.1987, 113.5439, 22.19, 113.55) == ("transitous", "amap")
    assert chain(35.0116, 135.7681, 34.9949, 135.785) == ("transitous",)
    assert chain(39.9, 116.4, 39.91, 116.41, key="") == ("transitous",)
    assert chain(39.9, 116.4, 39.91, 116.41, provider="transitous") == ("transitous",)
    call = Mock(side_effect=AssertionError("unexpected request"))
    monkeypatch.setattr(routes.requests, "get", call)
    short = routes.route_segment(30, 120, 30.001, 120, "transit")
    assert short["status"] == "short_distance" and "步行" in short["fallback_reason"]
    assert routes.route_segment(*START, 48.8566, 2.3522, "transit")["status"] == "fallback"
    assert routes.route_segment(*START, *END, "transit", cache_only=True)["needs_fetch"]
    call.assert_not_called()


def test_transitous_geometry_dedup_and_plan_selection(tmp_path, monkeypatch):
    call = Mock(return_value=_response({"itineraries": _itineraries()}))
    monkeypatch.setattr(routes.requests, "get", call)
    options = dict(cache_dir=tmp_path, transitous_base_url="https://planner.example/")
    specs = [dict(start_lat=START[0], start_lng=START[1], end_lat=END[0], end_lng=END[1],
                  segment_key=f"a-->{i}", mode="transit", plan_index=i) for i in (0, 1)]
    before = datetime.now(timezone(timedelta(hours=8))).date()
    first, second = routes.resolve_route_segments(specs, **options)
    assert call.call_count == 1
    assert call.call_args.args[0] == "https://planner.example/api/v1/plan"
    params = call.call_args.kwargs["params"]
    assert int(params["numItineraries"]) == 6
    assert [float(n) for n in params["fromPlace"].split(",")] == list(START)
    when = datetime.fromisoformat(params["time"].replace("Z", "+00:00"))
    assert when.hour == 2 and when.minute == 0 and when.date() == before + timedelta(days=1)
    assert first["provider"] == "transitous" and first["effective_mode"] == "transit"
    assert [p["lines"] for p in first["plans"]] == [["TML"], ["5A"], ["F1"]]
    assert first["selected_plan"] == 0 and second["selected_plan"] == 1
    assert first["duration_s"] == 700 and second["duration_s"] == 1100
    assert first["points"] != second["points"]
    assert first["plans"][0]["walking_distance_m"] == 321
    rail, walk = first["plans"][0]["sub_legs"]
    assert rail["kind"] == "subway" and rail["from_stop"] == "启德"
    assert rail["from_coord"] == list(START) and walk["to_coord"] == list(END)
    assert rail["via_stops"][0]["name"] == "宋皇台"
    assert rail["points"][-1] == walk["points"][0] == [22.31, 114.18]
    assert rail["points"][1][0] == 22.33095 and walk["points"][1][0] == 22.3103
    expected_rail = sum(routes.haversine_meters(*a, *b) for a, b in zip(rail["points"], rail["points"][1:]))
    assert first["distance_m"] == pytest.approx(expected_rail + 321, abs=0.1)
    assert len(list(tmp_path.glob("*.json"))) == 1
    cached = routes.route_segment(*START, *END, "transit", cache_only=True, plan_index=2, **options)
    assert cached["cached"] and cached["points"] == first["plans"][2]["points"]
    assert call.call_count == 1
    cache_file = next(tmp_path.glob("*.json"))
    payload = json.loads(cache_file.read_text(encoding="utf-8"))
    payload["plans"][0]["sub_legs"] = []
    cache_file.write_text(json.dumps(payload), encoding="utf-8")
    assert routes.route_segment(*START, *END, "transit", cache_only=True, **options)["needs_fetch"]


@pytest.mark.parametrize("encoded", ["?", "_", "~~~~", "!" * 10])
def test_malformed_polyline_is_rejected(encoded):
    with pytest.raises(ValueError):
        decode_polyline(encoded, 7)


def test_amap_converts_city_stops_and_walk_and_reuses_city_grid(tmp_path, monkeypatch):
    start, board, mid, end = (39.9042, 116.4074), (39.905, 116.408), (39.911, 116.407), (39.918, 116.401)

    def gcj(pair):
        lat, lng = wgs84_to_gcj02(*pair)
        return f"{lng:.6f},{lat:.6f}"

    city = _response({"status": "1", "regeocode": {"addressComponent": {"citycode": [], "adcode": "110101"}}})
    plan = {"distance": "2310", "duration": "954", "walking_distance": "180", "segments": [{
        "walking": {"distance": "180", "steps": [{"polyline": f"{gcj(start)};{gcj(board)}"}]},
        "bus": {"buslines": [{
            "name": "地铁1号线八通线(环球度假区--苹果园)", "type": "地铁线路",
            "departure_stop": {"name": "甲站", "location": gcj(board)},
            "arrival_stop": {"name": "乙站", "location": gcj(end)},
            "polyline": ";".join(map(gcj, (board, mid, end))),
            "via_stops": [{"name": "中间站", "location": gcj(mid)}],
        }]},
    }]}
    arrival = _response({"status": "1", "route": {"transits": [plan, plan]}})
    call = Mock(side_effect=[city, arrival, arrival])
    monkeypatch.setattr(routes.requests, "get", call)
    opts = dict(cache_dir=tmp_path, amap_api_key="dummy", plan_index=2)
    result = routes.route_segment(*start, *end, "transit", **opts)
    assert result["provider"] == "amap" and result["selected_plan"] == 0
    assert len(result["plans"]) == 1
    assert result["plans"][0]["lines"] == ["地铁1号线八通线"]
    assert result["plans"][0]["duration_s"] == 954
    vehicle = next(l for l in result["plans"][0]["sub_legs"] if l["kind"] == "subway")
    for original, back in [(board,vehicle["from_coord"]), (end,vehicle["to_coord"]),
                           (mid,vehicle["via_stops"][0]["coord"]), (mid,vehicle["points"][1])]:
        assert routes.haversine_meters(*original, *back) < 10
    assert call.call_args_list[0].args[0] == routes.AMAP_REGEO_URL
    assert call.call_args_list[0].kwargs["params"]["location"] == gcj(start)
    assert call.call_args.args[0] == routes.AMAP_TRANSIT_URL
    params = call.call_args.kwargs["params"]
    assert (params["city"], params["strategy"], params["extensions"]) == ("110101", "0", "all")
    assert (params["origin"], params["destination"]) == (gcj(start), gcj(end))
    assert (tmp_path/"city_39.90_116.41.json").exists()
    assert routes.route_segment(*start, 39.919, 116.401, "transit", **opts)["status"] == "ok"
    assert call.call_count == 3 and call.call_args.args[0] == routes.AMAP_TRANSIT_URL


def test_no_gtfs_and_provider_failures_do_not_poison_cache(tmp_path, monkeypatch):
    call = Mock(side_effect=[_response({"itineraries": _itineraries()[:1]}), requests.Timeout(),
                              _response({"itineraries": _itineraries()})])
    monkeypatch.setattr(routes.requests, "get", call)
    args = (*START, *END, "transit")
    absent = routes.route_segment(*args, cache_dir=tmp_path)
    assert absent["effective_mode"] == "straight" and "步行" in absent["fallback_reason"]
    waiting = routes.route_segment(*args, cache_dir=tmp_path)
    assert "重试" in waiting["fallback_reason"] and not list(tmp_path.iterdir())
    assert routes.route_segment(*args, cache_dir=tmp_path)["status"] == "ok"


def test_hong_kong_falls_back_to_amap_when_transitous_has_no_service(tmp_path, monkeypatch):
    city = _response({"status": "1", "regeocode": {"addressComponent": {"citycode": "00852"}}})
    call = Mock(side_effect=[_response({"itineraries": []}), city,
                             _response({"status": "0", "infocode": "10045"})])
    monkeypatch.setattr(routes.requests, "get", call)
    result = routes.route_segment(*START, *END, "transit", cache_dir=tmp_path, amap_api_key="dummy")
    assert [request.args[0] for request in call.call_args_list] == [
        routes.DEFAULT_TRANSITOUS_BASE_URL + "/api/v1/plan", routes.AMAP_REGEO_URL, routes.AMAP_TRANSIT_URL,
    ]
    assert call.call_args.kwargs["params"]["city"] == "00852"
    assert result["status"] == "fallback" and result["effective_mode"] == "straight"
    assert all(p.name.startswith("city_") for p in tmp_path.iterdir())


def test_plan_preferences_survive_rescan_and_prune_per_mode_reset_and_delete(tmp_path):
    files = [{"id": key, "path": key + ".jpg"} for key in "abc"]
    jid = add_journey(tmp_path, "地铁与步行", files)
    first, other = "a-->b", "b-->c"

    def save(**kwargs):
        return update_journey_route_preferences(tmp_path, jid, **kwargs)

    save(default_mode="walking", waypoint_updates={first: [[22.31, 114.18]]})
    choice = save(segment_updates={first: "transit"}, plan_updates={first: 2})
    assert choice == {"default_mode": "walking", "segments": {first: "transit"}, "segment_plans": {first: 2}}
    assert add_journey(tmp_path, "地铁与步行", files) == jid
    assert get_journey(tmp_path, jid)["route_preferences"] == choice
    for invalid in (True, -1, 3, "2", 1.5):
        with pytest.raises(ValueError):
            save(plan_updates={first: invalid})
    assert get_journey(tmp_path, jid)["route_preferences"] == choice
    assert "segment_plans" not in save(plan_updates={first: 0})
    save(plan_updates={first: 1})
    assert "segment_plans" not in save(segment_updates={first: "driving"})
    save(default_mode="transit", reset_segments=True, plan_updates={first: 2})
    assert save(reset_segments=True) == {"default_mode": "transit", "segments": {}}
    save(plan_updates={first: 1, other: 2})
    assert delete_entry(tmp_path, jid, "a")
    assert get_journey(tmp_path, jid)["route_preferences"]["segment_plans"] == {other: 2}
    assert save(default_mode="straight") == {"default_mode": "straight", "segments": {}}


def test_journal_uses_stored_endpoints_and_reloads_selected_plan(client, app, tmp_path, monkeypatch):
    app.config["TRANSITOUS_BASE_URL"] = "https://example.invalid/hk"
    call = Mock(return_value=_response({"itineraries": _itineraries()}))
    monkeypatch.setattr(routes.requests, "get", call)
    jid = add_journey(tmp_path, "香港转车", [
        {"id": "a", "path": "a.jpg", "lat": START[0], "lng": START[1]},
        {"id": "b", "path": "b.jpg", "lat": END[0], "lng": END[1]},
    ])
    api = f"/journal/api/journey/{jid}"
    source = {"source": str(tmp_path)}
    seg = {"mode": "transit", "from_id": "a", "to_id": "b", "start_lat": 0, "end_lng": 0,
           "waypoints": [[0, 0]], "plan_index": 0}
    response = client.post(api + "/routes/resolve", json={**source, "segments": [seg]})
    assert response.status_code == 200 and response.get_json()["results"][0]["selected_plan"] == 0
    assert call.call_args.args[0] == "https://example.invalid/hk/api/v1/plan"
    params = call.call_args.kwargs["params"]
    assert params["fromPlace"] == "22.330650,114.199370"
    assert params["toPlace"] == "22.297560,114.172210"
    prefs = api + "/route-preferences"
    client.patch(prefs, json={**source, "segments": {"a-->b": "transit"}})
    saved = client.patch(prefs, json={**source, "segment_plans": {"a-->b": 1}})
    assert saved.get_json()["route_preferences"]["segment_plans"] == {"a-->b": 1}
    doc = client.get(api + "/map-document", query_string=source).get_data(as_text=True)
    assert '"segment_plans":{"a-->b":1}' in doc
    seg.pop("plan_index")
    reload = client.post(api + "/routes/resolve", json={**source, "cache_only": True, "segments": [seg]})
    restored = reload.get_json()["results"][0]
    assert restored["cached"] and restored["selected_plan"] == 1
    assert restored["points"] == restored["plans"][1]["points"]
    assert client.patch(prefs, json={**source, "segment_plans": {"a-->b": 5}}).status_code == 400
    bad = {**seg, "plan_index": False}
    assert client.post(api + "/routes/resolve", json={**source, "segments": [bad]}).status_code == 400
    assert call.call_count == 1


def test_transitous_replaces_opaque_numeric_trip_ids_with_agency_and_deduplicates():
    start, end = (35.24632, 139.03564), (35.24866, 139.04550)
    geom = _encoded([start, (35.2475, 139.0405), end], 6)
    itins = [
        {
            "duration": 840,
            "legs": [{
                "mode": "REGIONAL_RAIL",
                "routeShortName": trip_id,
                "routeLongName": "",
                "agencyName": "小田急箱根",
                "from": {"name": "早雲山", "lat": start[0], "lon": start[1]},
                "to": {"name": "公園下", "lat": end[0], "lon": end[1]},
                "legGeometry": {"points": geom, "precision": 6},
                "distance": 1258,
                "duration": 840,
            }],
        }
        for trip_id in ("7473370", "7473380", "7473390")
    ]
    plans = normalise_plans(itins, "transitous", start, end)
    assert len(plans) == 1
    assert plans[0]["lines"] == ["小田急箱根"]
    assert plans[0]["summary"] == "小田急箱根"


def test_google_routes_transit_fallback_after_transitous_and_caching(tmp_path, monkeypatch):
    gora, motohakone = (35.2488, 139.0484), (35.2042, 139.0284)
    # 优先级链校验：海外有 Google Key 时 Transitous 优先、Google 补位；大陆仍保持高德优先
    assert routes.resolve_provider_chain(*gora, *motohakone, mode="transit", google_maps_api_key="gkey") == (
        "transitous", "google",
    )
    assert routes.resolve_provider_chain(*START, *END, mode="transit", amap_api_key="akey", google_maps_api_key="gkey") == (
        "transitous", "google", "amap",
    )
    assert routes.resolve_provider_chain(39.90, 116.40, 39.92, 116.41, mode="transit", amap_api_key="akey", google_maps_api_key="gkey") == (
        "amap", "transitous",
    )
    assert routes.resolve_provider_chain(*gora, *motohakone, mode="transit", provider="google", google_maps_api_key="gkey") == (
        "google",
    )

    mid = (35.2260, 139.0380)
    bus_poly = _encoded([gora, mid, motohakone], 5)
    google_payload = {
        "routes": [
            {
                "distanceMeters": 9500,
                "duration": "1500s",
                "legs": [{
                    "steps": [
                        {
                            "travelMode": "TRANSIT",
                            "distanceMeters": 9500,
                            "staticDuration": "1500s",
                            "polyline": {"encodedPolyline": bus_poly},
                            "transitDetails": {
                                "stopDetails": {
                                    "departureStop": {"name": "强罗站", "location": {"latLng": {"latitude": gora[0], "longitude": gora[1]}}},
                                    "arrivalStop": {"name": "元箱根港", "location": {"latLng": {"latitude": motohakone[0], "longitude": motohakone[1]}}},
                                },
                                "transitLine": {
                                    "nameShort": "H线",
                                    "name": "箱根登山巴士 H线",
                                    "agencies": [{"name": "箱根登山バス"}],
                                    "vehicle": {"type": "BUS"},
                                },
                            },
                        }
                    ]
                }],
            }
        ]
    }
    get_mock = Mock(return_value=_response({"itineraries": []}))
    post_mock = Mock(return_value=_response(google_payload))
    monkeypatch.setattr(routes.requests, "get", get_mock)
    monkeypatch.setattr(routes.requests, "post", post_mock)

    res = routes.route_segment(
        *gora, *motohakone, "transit",
        cache_dir=tmp_path,
        google_maps_api_key="g-secret-key",
        google_routes_base_url="https://routes.example.invalid",
    )
    assert res["status"] == "ok" and res["effective_mode"] == "transit"
    assert res["provider"] == "google" and res["cached"] is False
    assert res["plans"][0]["lines"] == ["H线"]
    assert res["plans"][0]["duration_s"] == 1500.0
    assert res["plans"][0]["sub_legs"][0]["kind"] == "bus"
    assert res["plans"][0]["sub_legs"][0]["from_stop"] == "强罗站"
    assert res["plans"][0]["sub_legs"][0]["to_stop"] == "元箱根港"
    assert get_mock.call_count == 1
    assert post_mock.call_count == 1
    assert post_mock.call_args.args[0] == "https://routes.example.invalid/directions/v2:computeRoutes"
    assert post_mock.call_args.kwargs["headers"]["X-Goog-Api-Key"] == "g-secret-key"

    # 第二次直接命中本机 30 天缓存，不再调用 Transitous 或 Google
    cached = routes.route_segment(
        *gora, *motohakone, "transit",
        cache_dir=tmp_path,
        google_maps_api_key="g-secret-key",
        cache_only=True,
    )
    assert cached["status"] == "ok" and cached["cached"] is True and cached["provider"] == "google"
    assert get_mock.call_count == 1 and post_mock.call_count == 1


def test_segment_notes_persist_across_modes_and_prune_on_delete(client, tmp_path):
    jid = add_journey(tmp_path, "手写交通备注", [
        {"id": "a", "path": "a.jpg", "lat": 35.2488, "lng": 139.0484},
        {"id": "b", "path": "b.jpg", "lat": 35.2042, "lng": 139.0284},
        {"id": "c", "path": "c.jpg", "lat": 35.1900, "lng": 139.0240},
    ])
    api = f"/journal/api/journey/{jid}/route-preferences"
    source = {"source": str(tmp_path)}
    resp = client.patch(api, json={**source, "segment_notes": {"a-->b": "  箱根登山巴士   H线\n强罗→元箱根  "}})
    assert resp.status_code == 200
    assert resp.get_json()["route_preferences"]["segment_notes"] == {"a-->b": "箱根登山巴士 H线 强罗→元箱根"}

    # 切换全局模式或重置路段覆盖时，保留用户手写备注不丢失
    switched = client.patch(api, json={**source, "default_mode": "walking", "reset_segments": True})
    assert switched.status_code == 200
    assert switched.get_json()["route_preferences"]["segment_notes"] == {"a-->b": "箱根登山巴士 H线 强罗→元箱根"}

    # 超过 120 字应拒绝
    too_long = client.patch(api, json={**source, "segment_notes": {"a-->b": "字" * 121}})
    assert too_long.status_code == 400

    # 写入第二段并删除端点 a 后，a-->b 自动清理、b-->c 完整保留
    client.patch(api, json={**source, "segment_notes": {"b-->c": "箱根海贼船"}})
    assert delete_entry(tmp_path, jid, "a")
    assert get_journey(tmp_path, jid)["route_preferences"]["segment_notes"] == {"b-->c": "箱根海贼船"}

    # 传空串即可清空备注
    cleared = client.patch(api, json={**source, "segment_notes": {"b-->c": ""}})
    assert "segment_notes" not in cleared.get_json()["route_preferences"]


def test_straight_segment_styles_persist_and_prune_on_mode_change(client, tmp_path):
    jid = add_journey(tmp_path, "航线与轮渡样式", [
        {"id": "a", "path": "a.jpg", "lat": 23.3826, "lng": 113.2999},
        {"id": "b", "path": "b.jpg", "lat": 35.5491, "lng": 139.7742},
        {"id": "c", "path": "c.jpg", "lat": 35.2413, "lng": 139.0005},
    ])
    api = f"/journal/api/journey/{jid}/route-preferences"
    source = {"source": str(tmp_path)}
    resp = client.patch(api, json={**source, "segment_styles": {"a-->b": "flight", "b-->c": "ferry"}})
    assert resp.status_code == 200
    assert resp.get_json()["route_preferences"]["segment_styles"] == {"a-->b": "flight", "b-->c": "ferry"}

    # 非法样式拒绝
    bad = client.patch(api, json={**source, "segment_styles": {"a-->b": "rocket"}})
    assert bad.status_code == 400

    # 将 b-->c 切走直线改为驾车时，自动清理其 straight 样式；a-->b 保持不变
    switched = client.patch(api, json={**source, "segments": {"b-->c": "driving"}})
    assert switched.status_code == 200
    assert switched.get_json()["route_preferences"]["segment_styles"] == {"a-->b": "flight"}

    # 删除端点 a 时同步清理 a-->b 的样式
    assert delete_entry(tmp_path, jid, "a")
    assert "segment_styles" not in get_journey(tmp_path, jid)["route_preferences"]


def test_transitous_skips_cancelled_in_station_walk_transfer_and_supports_bus_road_style(tmp_path, monkeypatch):
    # 1. MOTIS/Transitous 跨运营商站内换乘（如小田原 JR -> 箱根登山铁道）常带 cancelled=True 空步行占位段
    start, mid, end = (35.33744, 139.48909), (35.25620, 139.15580), (35.25171, 139.05194)
    leg1 = _leg("REGIONAL_RAIL", "JT", start, mid, "藤沢", "小田原", precision=7)
    broken_walk = {"mode": "WALK", "cancelled": True, "legGeometry": {"points": "", "precision": 6},
                   "from": {"name": "小田原", "lat": mid[0], "lon": mid[1]},
                   "to": {"name": "小田原", "lat": mid[0] + 0.0002, "lon": mid[1] - 0.0002}}
    leg2 = _leg("REGIONAL_RAIL", "OH", (mid[0] + 0.0002, mid[1] - 0.0002), end, "小田原", "強羅", precision=7)
    plans = normalise_plans([{"duration": 4200, "legs": [leg1, broken_walk, leg2]}], "transitous", start, end)
    assert len(plans) == 1
    assert plans[0]["lines"] == ["JT", "OH"]
    assert plans[0]["transfers"] == 1

    # 2. 缺班次的山区公交启用 bus_road 样式时，沿公路路网绘制绿色公交车线并支持途经点
    monkeypatch.setattr(
        routes.requests,
        "get",
        lambda *args, **kwargs: _response({
            "code": "Ok",
            "routes": [{
                "distance": 4003.0,
                "duration": 500.0,
                "geometry": {"type": "LineString", "coordinates": [[138.93648, 34.82406], [138.934, 34.812], [138.93330, 34.80086]]},
            }],
        }),
    )
    bus = routes.route_segment(
        34.82406, 138.93648, 34.80086, 138.93330, "transit",
        transit_style="bus_road", cache_dir=tmp_path,
    )
    assert bus["status"] == "ok" and bus["effective_mode"] == "transit"
    assert bus["provider"] == "bus_road"
    assert bus["plans"][0]["sub_legs"][0]["kind"] == "bus"
    assert bus["distance_m"] == 4003.0
