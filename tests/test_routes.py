from io import BytesIO
from pathlib import Path

from PIL import Image

from app.services.index_manager import get_journey, list_journeys
from app.services.library_state import load_library_state


def _jpeg_bytes() -> BytesIO:
    buffer = BytesIO()
    Image.new("RGB", (80, 60), (134, 113, 87)).save(buffer, format="JPEG")
    buffer.seek(0)
    return buffer


def test_primary_pages_render(client):
    for path in ["/", "/index", "/journal/", "/journal/upload", "/journal/scan", "/caption/", "/recommend/"]:
        assert client.get(path).status_code == 200


def test_online_actions_disclose_sent_data_and_destinations(client):
    home = client.get("/index").get_data(as_text=True)
    caption = client.get("/caption/").get_data(as_text=True)
    scan = client.get("/journal/scan").get_data(as_text=True)
    nearby = client.get("/recommend/").get_data(as_text=True)

    assert "所有内容只留在这台电脑上" not in home
    assert "在线底图和可选云端功能" in home
    assert "压缩后的照片副本" in caption and "LLM_BASE_URL" in caption
    assert "第一张照片的 GPS" in caption
    assert 'id="use-cloud-grouping"' in scan
    assert "默认不勾选" in scan or "只使用本地规则" in scan
    assert "overpass-api.de" in nearby and "约五位小数的经纬度" in nearby


def test_folder_pages_offer_native_browse_with_manual_fallback(client):
    scan = client.get("/journal/scan").get_data(as_text=True)
    library = client.get("/journal/").get_data(as_text=True)

    assert 'id="btn-browse"' in scan
    assert 'id="folder-path"' in scan and "readonly" in scan
    assert 'id="manual-fallback"' in scan
    assert "无法弹出系统窗口？手动粘贴路径" in scan
    assert "data-browse-folder" in library
    assert "ZIP 压缩包只会列出来" in scan


def test_scan_group_nested_exclusion_is_honoured(tmp_path):
    from app.routes.journal import _collect_group_files

    trip = tmp_path / "HongKong"
    converted = trip / "converted_jpgs"
    converted.mkdir(parents=True)
    original = trip / "IMG_6590.HEIC"
    duplicate = converted / "IMG_6590.jpg"
    original.write_bytes(b"original")
    duplicate.write_bytes(b"derived")

    selected = _collect_group_files(
        tmp_path,
        {"paths": ["HongKong"], "excluded": ["HongKong/converted_jpgs"]},
    )
    restored = _collect_group_files(
        tmp_path,
        {"paths": ["HongKong", "HongKong/converted_jpgs"], "excluded": []},
    )

    assert selected == [original]
    assert set(restored) == {original, duplicate}


def test_native_folder_browse_remembers_selection(app, client, tmp_path, monkeypatch):
    initial = tmp_path / "previous-album"
    selected = tmp_path / "new-album"
    initial.mkdir()
    selected.mkdir()
    seen = {}

    def fake_picker(initial_directory):
        seen["initial"] = initial_directory
        return selected

    monkeypatch.setattr("app.routes.journal.pick_directory", fake_picker)
    response = client.post("/journal/api/library/browse", json={"initial": str(initial)})

    assert response.status_code == 200
    payload = response.get_json()
    assert seen["initial"] == initial.resolve()
    assert payload["cancelled"] is False
    assert payload["source"] == str(selected.resolve())
    assert payload["scan_url"].endswith("/journal/scan?autostart=1")
    state = load_library_state(Path(app.config["LIBRARY_STATE_FILE"]))
    assert state["active_source"] == str(selected.resolve())


def test_native_folder_browse_cancel_keeps_page_state(client, monkeypatch):
    monkeypatch.setattr("app.routes.journal.pick_directory", lambda _initial: None)

    response = client.post("/journal/api/library/browse", json={})

    assert response.status_code == 200
    assert response.get_json() == {"cancelled": True}


def test_native_folder_browse_rejects_remote_or_cross_origin(client, monkeypatch):
    def should_not_open(_initial):
        raise AssertionError("remote request must not open a desktop dialog")

    monkeypatch.setattr("app.routes.journal.pick_directory", should_not_open)
    remote = client.post(
        "/journal/api/library/browse",
        json={},
        environ_base={"REMOTE_ADDR": "192.0.2.20"},
    )
    foreign_origin = client.post(
        "/journal/api/library/browse",
        json={},
        headers={"Origin": "https://example.invalid"},
    )

    assert remote.status_code == 403
    assert foreign_origin.status_code == 403


def test_native_folder_browse_reports_headless_fallback(client, monkeypatch):
    from app.services.folder_picker import FolderPickerUnavailable

    def unavailable(_initial):
        raise FolderPickerUnavailable("当前桌面会话无法打开文件夹选择窗口")

    monkeypatch.setattr("app.routes.journal.pick_directory", unavailable)
    response = client.post("/journal/api/library/browse", json={})

    assert response.status_code == 503
    assert response.get_json()["code"] == "picker_unavailable"


def test_scan_ai_failure_falls_back_to_local_rules(app, client, tmp_path, monkeypatch):
    album = tmp_path / "旧相册"
    album.mkdir()
    (album / "walk.jpg").write_bytes(b"photo")
    app.config["DEEPSEEK_API_KEY"] = "configured-but-unavailable"

    def failed_online_analysis(_tree, _hint):
        raise RuntimeError("network unavailable")

    monkeypatch.setattr("app.routes.journal.analyze_directory_tree", failed_online_analysis)
    response = client.post(
        "/journal/api/scan/ai-analyze",
        json={"tree": "旧相册/\n  walk.jpg", "source": str(album), "use_cloud": True},
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["fallback"] is True
    assert payload["groups"][0]["paths"] == ["."]
    assert payload["notice"] == "在线分析暂不可用，已使用本地规则。"


def test_scan_defaults_to_local_rules_even_when_cloud_is_configured(app, client, tmp_path, monkeypatch):
    album = tmp_path / "本地优先"
    album.mkdir()
    (album / "walk.jpg").write_bytes(b"photo")
    app.config["DEEPSEEK_API_KEY"] = "configured"

    def must_not_send(_tree, _hint):
        raise AssertionError("目录树不应在未显式选择云端时发送")

    monkeypatch.setattr("app.routes.journal.analyze_directory_tree", must_not_send)
    response = client.post(
        "/journal/api/scan/ai-analyze",
        json={"tree": "本地优先/\n  └── [1 photos]", "source": str(album)},
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["fallback"] is True
    assert "没有向云端发送目录树" in payload["notice"]


def test_upload_persists_and_can_be_previewed(app, client):
    response = client.post(
        "/journal/api/upload",
        data={"group_name": "周末散步", "journey_desc": "风很轻", "files": [(_jpeg_bytes(), "walk.jpg")]},
        content_type="multipart/form-data",
    )
    assert response.status_code == 200
    payload = response.get_json()
    library = Path(app.config["LIBRARY_DIR"])
    journey = get_journey(library, payload["journey_id"])
    entry = journey["photos"][0]
    assert list_journeys(library)[0]["name"] == "周末散步"
    assert client.get(payload["redirect"]).status_code == 200

    preview = client.get(
        f"/journal/api/journey/{journey['id']}/photo/{entry['id']}",
        query_string={"source": str(library), "variant": "thumb"},
    )
    assert preview.status_code == 200
    assert preview.mimetype == "image/jpeg"


def test_oversized_preview_has_stable_local_error(client, tmp_path, monkeypatch):
    from app.services.index_manager import add_journey
    from app.services.thumbnail_service import PreviewTooLargeError

    photo = tmp_path / "huge.png"
    photo.write_bytes(b"header-only-test")
    jid = add_journey(tmp_path, "超大原图", [{"path": photo.name}])
    entry = get_journey(tmp_path, jid)["photos"][0]

    def reject_preview(*_args, **_kwargs):
        raise PreviewTooLargeError("test budget")

    monkeypatch.setattr("app.routes.journal.cached_preview", reject_preview)
    response = client.get(
        f"/journal/api/journey/{jid}/photo/{entry['id']}",
        query_string={"source": str(tmp_path), "variant": "preview"},
    )

    assert response.status_code == 415
    assert "照片尺寸过大" in response.get_data(as_text=True)
    assert "原图没有受到影响" in response.get_data(as_text=True)


def test_map_note_crud(tmp_path: Path, client):
    from app.services.index_manager import add_journey

    jid = add_journey(tmp_path, "空白地图", [])
    created = client.post(
        f"/journal/api/journey/{jid}/entries",
        json={"source": str(tmp_path), "lat": 35.1, "lng": 135.2, "caption": "第一笔"},
    )
    assert created.status_code == 201
    entry_id = created.get_json()["entry"]["id"]
    updated = client.patch(
        f"/journal/api/journey/{jid}/entries/{entry_id}",
        json={"source": str(tmp_path), "caption": "改过的一笔"},
    )
    assert updated.status_code == 200
    assert updated.get_json()["entry"]["caption"] == "改过的一笔"
    assert client.delete(
        f"/journal/api/journey/{jid}/entries/{entry_id}", json={"source": str(tmp_path)}
    ).status_code == 200


def test_unlocated_photo_can_be_previewed_then_placed_on_map(tmp_path: Path, client):
    from app.services.index_manager import add_journey

    photo = tmp_path / "without-gps.jpg"
    Image.new("RGB", (96, 72), (112, 133, 126)).save(photo, format="JPEG")
    jid = add_journey(
        tmp_path,
        "等一个地点",
        [{"path": photo.name, "caption": "先留下照片", "lat": None, "lng": None}],
    )
    entry_id = get_journey(tmp_path, jid)["photos"][0]["id"]

    document = client.get(
        f"/journal/api/journey/{jid}/map-document",
        query_string={"source": str(tmp_path)},
    )
    html = document.get_data(as_text=True)
    assert document.status_code == 200
    assert f'"id":"{entry_id}","lat":null,"lng":null' in html
    assert f"/journal/api/journey/{jid}/photo/{entry_id}" in html
    assert 'variant=thumb' in html and 'variant=preview' in html

    preview = client.get(
        f"/journal/api/journey/{jid}/photo/{entry_id}",
        query_string={"source": str(tmp_path), "variant": "preview"},
    )
    assert preview.status_code == 200
    assert preview.mimetype == "image/jpeg"

    placed = client.patch(
        f"/journal/api/journey/{jid}/entries/{entry_id}",
        json={"source": str(tmp_path), "lat": 22.293, "lng": 114.169},
    )
    assert placed.status_code == 200
    stored = get_journey(tmp_path, jid)
    assert len(stored["photos"]) == 1
    assert stored["photos"][0]["kind"] == "photo"
    assert stored["photos"][0]["lat"] == 22.293
    assert stored["photos"][0]["lng"] == 114.169

    refreshed = client.get(
        f"/journal/api/journey/{jid}/map-document",
        query_string={"source": str(tmp_path)},
    ).get_data(as_text=True)
    assert f'"id":"{entry_id}","lat":22.293,"lng":114.169' in refreshed


def test_library_photo_total_excludes_manual_notes(tmp_path: Path, client):
    from app.services.index_manager import add_entry, add_journey

    photo = tmp_path / "one-photo.jpg"
    photo.write_bytes(b"photo")
    jid = add_journey(tmp_path, "一张照片", [{"path": photo.name, "lat": 35, "lng": 135}])
    add_entry(tmp_path, jid, {"lat": 35.1, "lng": 135.1, "caption": "手写注记", "kind": "manual"})

    page = client.get("/journal/", query_string={"source": str(tmp_path)}).get_data(as_text=True)
    assert '<div class="stat"><strong>1</strong><span>PHOTOS</span></div>' in page


def test_explicit_invalid_source_does_not_read_or_modify_active_library(app, client, tmp_path: Path):
    from app.services.index_manager import add_journey
    from app.services.library_state import remember_source

    active = tmp_path / "active-library"
    active.mkdir()
    jid = add_journey(active, "不该被回退打开", [])
    remember_source(Path(app.config["LIBRARY_STATE_FILE"]), active)
    missing = tmp_path / "missing-library"

    page = client.get("/journal/", query_string={"source": str(missing)})
    assert page.status_code == 200
    assert "不该被回退打开" not in page.get_data(as_text=True)

    update = client.patch(
        f"/journal/api/journey/{jid}",
        json={"source": str(missing), "name": "错误改写"},
    )
    assert update.status_code == 400
    assert get_journey(active, jid)["name"] == "不该被回退打开"


def test_journey_map_exposes_offline_region_illustration(tmp_path: Path, client):
    from app.services.index_manager import add_journey

    jid = add_journey(
        tmp_path,
        "京都散步",
        [{"path": "kyoto.jpg", "lat": 35.0116, "lng": 135.7681}],
    )

    response = client.get(f"/journal/journey/{jid}/map", query_string={"source": str(tmp_path)})
    page = response.get_data(as_text=True)

    assert response.status_code == 200
    assert 'data-region-theme="japan-west"' in page
    assert 'data-region-asset="img/regions/region-japan-west.png"' in page
    assert 'class="engraved-art"' in page
    assert "--region-art-image:url('/static/img/regions/region-japan-west.png')" in page
    assert "mix-blend-mode: multiply" in page
    assert "mask-image: radial-gradient" in page
    assert "西日本古都" in page
    assert "在线底图 · OpenStreetMap" in page
    assert "OSM France" not in page
    assert "OpenStreetMap France" not in page
    assert "M0 4h44m8 0h52M44 4l4-3 4 3-4 3z" in page
    assert "font-family:var(--font-round)" in page
    assert "@media(max-width:900px) and (max-height:520px) and (orientation:landscape)" in page
    assert ".map-shell:not(.has-region-art) { --map-masthead-height:68px; }" in page
    assert ".map-region-art { display:none; }" in page


def test_optional_ai_reports_missing_configuration(client):
    response = client.post("/caption/api/analyze", data={"images": [(_jpeg_bytes(), "one.jpg")]})
    assert response.status_code == 503


def test_recommendation_rejects_bad_coordinates(client):
    assert client.get("/recommend/api/nearby?lat=999&lng=1").status_code == 400


def test_journey_route_preferences_and_resolve_use_server_coordinates(app, client, tmp_path: Path, monkeypatch):
    from unittest.mock import MagicMock
    from app.services.index_manager import add_journey

    jid = add_journey(
        tmp_path,
        "京都步行日",
        [
            {"path": "a.jpg", "lat": 35.0116, "lng": 135.7681, "timestamp": "2026-10-01T09:00:00"},
            {"path": "b.jpg", "lat": 34.9949, "lng": 135.7850, "timestamp": "2026-10-01T10:30:00"},
            {"path": "c.jpg", "lat": None, "lng": None, "timestamp": "2026-10-01T11:00:00"},
        ],
    )
    entries = get_journey(tmp_path, jid)["photos"]
    a_id, b_id, c_id = entries[0]["id"], entries[1]["id"], entries[2]["id"]
    seg_key = f"{a_id}-->{b_id}"

    # 保存路线偏好并在地图文档中带出
    pref_res = client.patch(
        f"/journal/api/journey/{jid}/route-preferences",
        json={"source": str(tmp_path), "default_mode": "straight", "segments": {seg_key: "walking"}},
    )
    assert pref_res.status_code == 200
    assert pref_res.get_json()["route_preferences"] == {
        "default_mode": "straight",
        "segments": {seg_key: "walking"},
    }

    doc = client.get(
        f"/journal/api/journey/{jid}/map-document",
        query_string={"source": str(tmp_path)},
    ).get_data(as_text=True)
    assert '"routingEnabled":true' in doc
    assert f'"{seg_key}":"walking"' in doc

    # 规划接口仅读取服务端索引坐标，忽略外部伪造坐标并拒绝非法路段
    seen = []

    def fake_get(url, params=None, headers=None, timeout=None):
        seen.append(url)
        resp = MagicMock()
        resp.status_code = 200
        resp.raise_for_status.return_value = None
        resp.json.return_value = {
            "code": "Ok",
            "routes": [
                {
                    "distance": 2410.0,
                    "duration": 1850.0,
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [[135.7681, 35.0116], [135.776, 35.004], [135.785, 34.9949]],
                    },
                }
            ],
        }
        return resp

    monkeypatch.setattr("app.services.routing_service.requests.get", fake_get)
    resolved = client.post(
        f"/journal/api/journey/{jid}/routes/resolve",
        json={
            "source": str(tmp_path),
            "segments": [{"from_id": a_id, "to_id": b_id, "mode": "walking", "start_lat": 0.0, "start_lng": 0.0}],
        },
    )
    assert resolved.status_code == 200
    assert resolved.headers.get("Cache-Control") == "private, no-store"
    payload = resolved.get_json()
    assert payload["ok"] is True
    assert payload["results"][0]["status"] == "ok"
    assert payload["results"][0]["effective_mode"] == "walking"
    assert payload["results"][0]["distance_m"] == 2410.0
    assert "135.768100,35.011600;135.785000,34.994900" in seen[0]

    # 骑行模式同样可通过接口规划与保存
    bike_pref = client.patch(
        f"/journal/api/journey/{jid}/route-preferences",
        json={"source": str(tmp_path), "segments": {seg_key: "cycling"}},
    )
    assert bike_pref.status_code == 200
    assert bike_pref.get_json()["route_preferences"]["segments"][seg_key] == "cycling"
    bike_res = client.post(
        f"/journal/api/journey/{jid}/routes/resolve",
        json={"source": str(tmp_path), "segments": [{"from_id": a_id, "to_id": b_id, "mode": "cycling"}]},
    )
    assert bike_res.status_code == 200
    assert bike_res.get_json()["results"][0]["effective_mode"] == "cycling"
    assert "/route/v1/bike/" in seen[-1]

    # 隐藏途经点偏好保存与分片规划接口
    wp_pref = client.patch(
        f"/journal/api/journey/{jid}/route-preferences",
        json={"source": str(tmp_path), "segment_waypoints": {seg_key: [[35.003, 135.776]]}},
    )
    assert wp_pref.status_code == 200
    assert wp_pref.get_json()["route_preferences"]["segment_waypoints"][seg_key] == [[35.003, 135.776]]
    wp_res = client.post(
        f"/journal/api/journey/{jid}/routes/resolve",
        json={
            "source": str(tmp_path),
            "segments": [{"from_id": a_id, "to_id": b_id, "mode": "cycling", "waypoints": [[35.003, 135.776]]}],
        },
    )
    assert wp_res.status_code == 200
    assert wp_res.get_json()["results"][0]["status"] == "ok"
    assert wp_res.get_json()["results"][0]["distance_m"] == 4820.0

    # 无坐标照片、不存在条目、非法模式、越界显式 source 均被拒绝
    assert client.post(
        f"/journal/api/journey/{jid}/routes/resolve",
        json={"source": str(tmp_path), "segments": [{"from_id": a_id, "to_id": c_id, "mode": "walking"}]},
    ).status_code == 400
    assert client.post(
        f"/journal/api/journey/{jid}/routes/resolve",
        json={"source": str(tmp_path), "segments": [{"from_id": a_id, "to_id": "missing", "mode": "walking"}]},
    ).status_code == 400
    assert client.post(
        f"/journal/api/journey/{jid}/routes/resolve",
        json={"source": str(tmp_path), "segments": [{"from_id": a_id, "to_id": b_id, "mode": "subway"}]},
    ).status_code == 400
    assert client.patch(
        f"/journal/api/journey/{jid}/route-preferences",
        json={"source": str(tmp_path / "does-not-exist"), "default_mode": "driving"},
    ).status_code == 400
