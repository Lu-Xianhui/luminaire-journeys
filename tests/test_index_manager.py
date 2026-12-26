"""索引管理测试"""
import json
import pytest
from pathlib import Path
from app.services.index_manager import (
    _validate,
    add_entry,
    add_journey,
    get_journey,
    load_index,
    resolve_photo_path,
    save_index,
    upsert_journeys,
    update_entry,
    update_journey,
    update_journey_route_preferences,
    delete_entry,
)


class TestIndexManager:
    """索引文件管理测试"""

    def test_validate_good_schema(self):
        """有效 Schema 应通过"""
        data = {
            "version": "1.0",
            "created_at": "2026-01-01",
            "source_root": "/photos",
            "journeys": [],
        }
        assert _validate(data) is True

    def test_validate_bad_schema(self):
        """无效 Schema 应拒绝"""
        assert _validate(None) is False
        assert _validate({}) is False
        assert _validate({"version": "1.0"}) is False

    def test_new_index_creation(self, tmp_path: Path):
        """新索引创建"""
        data = load_index(tmp_path)
        assert data["version"] == "1.0"
        assert data["journeys"] == []
        assert str(tmp_path.resolve()) in data["source_root"]

    def test_save_and_load(self, tmp_path: Path):
        """保存后加载"""
        save_index(tmp_path, {"version": "1.0", "source_root": "/test", "journeys": []})
        data = load_index(tmp_path)
        assert data["version"] == "1.0"

    def test_corrupted_json_recovery(self, tmp_path: Path):
        """损坏 JSON 自动恢复"""
        index_path = tmp_path / ".travel_log_index.json"
        index_path.write_text("not valid json{{{", encoding="utf-8")
        data = load_index(tmp_path)
        assert data["version"] == "1.0"  # 应该恢复到新索引
        assert index_path.with_suffix(".json.bak").exists()  # 备份应存在

    def test_add_journey(self, tmp_path: Path):
        """添加旅程"""
        photos = [
            {"path": "img1.jpg", "lat": 35.0, "lng": 135.0, "timestamp": "2024-03-10T08:00:00"},
        ]
        jid = add_journey(tmp_path, "京都之旅", photos, "赏樱")
        data = load_index(tmp_path)
        assert len(data["journeys"]) == 1
        assert data["journeys"][0]["name"] == "京都之旅"

    def test_manual_note_survives_rescan(self, tmp_path: Path):
        jid = add_journey(tmp_path, "京都之旅", [{"path": "a.jpg", "lat": 35, "lng": 135}])
        photo = get_journey(tmp_path, jid)["photos"][0]
        update_entry(tmp_path, jid, photo["id"], {"caption": "清晨的石阶"})
        manual = add_entry(tmp_path, jid, {"lat": 35.01, "lng": 135.01, "caption": "没有拍照的一站"})

        add_journey(tmp_path, "京都之旅", [{"path": "a.jpg", "lat": 35, "lng": 135}])
        journey = get_journey(tmp_path, jid)
        assert next(item for item in journey["photos"] if item["path"] == "a.jpg")["caption"] == "清晨的石阶"
        assert any(item["id"] == manual["id"] for item in journey["photos"])

    def test_manual_photo_location_survives_rescan_without_exif_gps(self, tmp_path: Path):
        jid = add_journey(tmp_path, "等一个地点", [{"path": "a.jpg", "lat": None, "lng": None}])
        photo = get_journey(tmp_path, jid)["photos"][0]
        update_entry(tmp_path, jid, photo["id"], {"lat": 22.293, "lng": 114.169})

        add_journey(tmp_path, "等一个地点", [{"path": "a.jpg", "lat": None, "lng": None}])

        rescanned = get_journey(tmp_path, jid)["photos"][0]
        assert rescanned["lat"] == 22.293
        assert rescanned["lng"] == 114.169

    def test_new_exif_gps_overrides_existing_photo_location_on_rescan(self, tmp_path: Path):
        jid = add_journey(tmp_path, "后来有了定位", [{"path": "a.jpg", "lat": None, "lng": None}])
        photo = get_journey(tmp_path, jid)["photos"][0]
        update_entry(tmp_path, jid, photo["id"], {"lat": 22.293, "lng": 114.169})

        add_journey(tmp_path, "后来有了定位", [{"path": "a.jpg", "lat": 35.0116, "lng": 135.7681}])

        rescanned = get_journey(tmp_path, jid)["photos"][0]
        assert rescanned["lat"] == 35.0116
        assert rescanned["lng"] == 135.7681

    def test_renamed_scan_journey_is_not_duplicated_on_rescan(self, tmp_path: Path):
        [jid] = upsert_journeys(
            tmp_path,
            [{"name": "HongKong", "photos": [{"path": "HongKong/one.heic"}, {"path": "HongKong/two.heic"}]}],
        )
        assert update_journey(tmp_path, jid, {"name": "港岛旧日"}) is True

        [rescanned_id] = upsert_journeys(
            tmp_path,
            [{"name": "HongKong", "photos": [{"path": "HongKong/one.heic"}, {"path": "HongKong/two.heic"}, {"path": "HongKong/three.heic"}]}],
        )

        data = load_index(tmp_path)
        assert rescanned_id == jid
        assert len(data["journeys"]) == 1
        assert data["journeys"][0]["name"] == "港岛旧日"
        assert {item["path"] for item in data["journeys"][0]["photos"]} == {
            "HongKong/one.heic",
            "HongKong/two.heic",
            "HongKong/three.heic",
        }

    def test_unrelated_scan_groups_do_not_merge_by_small_overlap(self, tmp_path: Path):
        existing = [{"path": f"old/{index}.jpg"} for index in range(10)]
        [old_id] = upsert_journeys(tmp_path, [{"name": "旧旅程", "photos": existing}])
        incoming = [{"path": "old/0.jpg"}, *({"path": f"new/{index}.jpg"} for index in range(9))]

        [new_id] = upsert_journeys(tmp_path, [{"name": "新旅程", "photos": incoming}])

        assert new_id != old_id
        assert len(load_index(tmp_path)["journeys"]) == 2

    def test_photo_path_cannot_escape_library(self, tmp_path: Path):
        outside = tmp_path.parent / "private.jpg"
        outside.write_bytes(b"not-an-image")
        assert resolve_photo_path(tmp_path, {"path": "../private.jpg"}) is None

    def test_legacy_photo_id_is_stable(self, tmp_path: Path):
        (tmp_path / ".travel_log_index.json").write_text(json.dumps({
            "version": "1.0",
            "source_root": str(tmp_path),
            "journeys": [{"id": "old", "name": "旧旅程", "photos": [{"path": "old.jpg"}]}],
        }), encoding="utf-8")
        first = load_index(tmp_path)["journeys"][0]["photos"][0]["id"]
        second = load_index(tmp_path)["journeys"][0]["photos"][0]["id"]
        assert first == second

    def test_repeated_upload_appends_to_same_journey(self, tmp_path: Path):
        jid = add_journey(tmp_path, "同一旅程", [{"path": "one.jpg"}], origin="upload")
        assert add_journey(tmp_path, "同一旅程", [{"path": "two.jpg"}], origin="upload") == jid
        paths = [item["path"] for item in get_journey(tmp_path, jid)["photos"]]
        assert paths == ["one.jpg", "two.jpg"]

    def test_route_preferences_persist_across_rescan_and_prune_on_delete(self, tmp_path: Path):
        jid = add_journey(
            tmp_path,
            "江南漫步",
            [
                {"path": "a.jpg", "lat": 30.25, "lng": 120.15},
                {"path": "b.jpg", "lat": 30.26, "lng": 120.16},
            ],
        )
        journey = get_journey(tmp_path, jid)
        assert journey["route_preferences"] == {"default_mode": "straight", "segments": {}}
        first_id, second_id = journey["photos"][0]["id"], journey["photos"][1]["id"]
        seg_key = f"{first_id}-->{second_id}"

        saved = update_journey_route_preferences(
            tmp_path,
            jid,
            default_mode="walking",
            segment_updates={seg_key: "driving"},
        )
        assert saved == {"default_mode": "walking", "segments": {seg_key: "driving"}}

        # 与默认模式一致的单段覆盖应被自动折叠清理
        folded = update_journey_route_preferences(
            tmp_path, jid, segment_updates={seg_key: "walking"}
        )
        assert folded == {"default_mode": "walking", "segments": {}}

        update_journey_route_preferences(tmp_path, jid, segment_updates={seg_key: "driving"})
        # 重新扫描同一旅程时不应丢失已保存的路线偏好
        add_journey(
            tmp_path,
            "江南漫步",
            [
                {"path": "a.jpg", "lat": 30.25, "lng": 120.15},
                {"path": "b.jpg", "lat": 30.26, "lng": 120.16},
            ],
        )
        assert get_journey(tmp_path, jid)["route_preferences"] == {
            "default_mode": "walking",
            "segments": {seg_key: "driving"},
        }

        # 删除条目时应清理引用该条目的单段覆盖
        assert delete_entry(tmp_path, jid, second_id) is True
        assert get_journey(tmp_path, jid)["route_preferences"]["segments"] == {}

        # 支持骑行模式偏好持久化与隐藏途经点生命周期（保留、切换直线清空、删点清理）
        cycling_saved = update_journey_route_preferences(
            tmp_path,
            jid,
            default_mode="cycling",
            waypoint_updates={seg_key: [[30.253, 120.154], [30.257, 120.158]]},
            reset_segments=True,
        )
        assert cycling_saved == {
            "default_mode": "cycling",
            "segments": {},
            "segment_waypoints": {seg_key: [[30.253, 120.154], [30.257, 120.158]]},
        }
        # 切换该段为直线时自动清除其隐藏途经点，且空 map 不冗余输出
        cleared_on_straight = update_journey_route_preferences(
            tmp_path, jid, segment_updates={seg_key: "straight"}
        )
        assert cleared_on_straight == {
            "default_mode": "cycling",
            "segments": {seg_key: "straight"},
        }
        assert "segment_waypoints" not in cleared_on_straight

        # 非法模式或键名应报错
        with pytest.raises(ValueError):
            update_journey_route_preferences(tmp_path, jid, default_mode="flying")
        with pytest.raises(ValueError):
            update_journey_route_preferences(tmp_path, jid, waypoint_updates={seg_key: [[999, 0]]})
        with pytest.raises(ValueError):
            update_journey_route_preferences(tmp_path, jid, segment_updates={"bad": "walking"})
