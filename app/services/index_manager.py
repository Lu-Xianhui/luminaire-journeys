"""``.travel_log_index.json`` 本地旅程索引管理。

提供容错读取、原子写入、并发保护以及旅程/地图注记 CRUD。所有照片路径均以
资料库根目录为基准保存，原图不会被修改。
"""
from __future__ import annotations

import json
import hashlib
import logging
import math
import os
import shutil
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from app.services.routing_service import MAX_SEGMENT_WAYPOINTS, ROUTE_MODES
from app.services.transit_plans import MAX_TRANSIT_PLANS

logger = logging.getLogger(__name__)

INDEX_FILENAME = ".travel_log_index.json"
SCHEMA_VERSION = "1.0"
MAX_ROUTE_SEGMENT_OVERRIDES = 2_000
MAX_SEGMENT_NOTE_LENGTH = 120
VALID_STRAIGHT_STYLES = ("direct", "flight", "ferry")
VALID_TRANSIT_STYLES = ("auto", "bus_road")
VALID_SEGMENT_STYLES = VALID_STRAIGHT_STYLES + VALID_TRANSIT_STYLES
_index_lock = threading.RLock()

INDEX_SCHEMA = {
    "type": "object",
    "required": ["version", "created_at", "source_root", "journeys"],
    "properties": {
        "version": {"type": "string"},
        "created_at": {"type": "string"},
        "updated_at": {"type": "string"},
        "source_root": {"type": "string"},
        "journeys": {"type": "array"},
    },
}


def load_index(source_dir: Path) -> dict:
    """加载索引；语法损坏时保留 ``.bak`` 并返回安全的新索引。"""
    source_dir = Path(source_dir).expanduser().resolve()
    index_path = source_dir / INDEX_FILENAME
    with _index_lock:
        if not index_path.exists():
            return _new_index(source_dir)
        try:
            with index_path.open("r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            logger.error("索引文件损坏: %s — %s", index_path, exc)
            _backup_corrupted(index_path)
            return _new_index(source_dir)

        if not _validate(data):
            logger.warning("索引结构不符合要求，已备份并恢复空索引: %s", index_path)
            _backup_corrupted(index_path)
            return _new_index(source_dir)
        return _repair_index(data, source_dir)


def save_index(source_dir: Path, data: dict) -> None:
    """以同目录临时文件 + ``os.replace`` 原子保存索引。"""
    source_dir = Path(source_dir).expanduser().resolve()
    source_dir.mkdir(parents=True, exist_ok=True)
    index_path = source_dir / INDEX_FILENAME
    with _index_lock:
        clean = _repair_index(data, source_dir)
        clean["updated_at"] = datetime.now(timezone.utc).isoformat()
        tmp_path = index_path.with_suffix(index_path.suffix + ".tmp")
        with tmp_path.open("w", encoding="utf-8") as handle:
            json.dump(clean, handle, ensure_ascii=False, indent=2, default=str)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, index_path)
        data.clear()
        data.update(clean)


def add_journey(
    source_dir: Path,
    name: str,
    photos: list[dict],
    description: str = "",
    *,
    origin: str = "scan",
) -> str:
    """按名称新增/同步旅程，并保留已有照片注记和手动地图点。"""
    with _index_lock:
        data = load_index(source_dir)
        journey = _build_journey(name, photos, description, origin=origin)
        replaced = False
        for index, existing in enumerate(data["journeys"]):
            if existing.get("name") == journey["name"]:
                journey["id"] = existing["id"]
                if not description:
                    journey["description"] = existing.get("description", "")
                journey["photos"] = (
                    _append_entries(existing.get("photos", []), journey["photos"])
                    if origin == "upload"
                    else _merge_entries(existing.get("photos", []), journey["photos"])
                )
                journey["route_preferences"] = _normalise_route_preferences(
                    existing.get("route_preferences")
                )
                journey["date_range"] = _date_range(journey["photos"])
                data["journeys"][index] = journey
                replaced = True
                break
        if not replaced:
            data["journeys"].append(journey)
        save_index(source_dir, data)
        logger.info("旅程%s: %s (%d photos)", "同步" if replaced else "新增", journey["name"], len(photos))
        return journey["id"]


def upsert_journeys(source_dir: Path, groups: list[dict], *, origin: str = "scan") -> list[str]:
    """一次写入多个分组，避免大型索引被反复读写。

    扫描导入的旅程允许用户在旅程册里改名。再次扫描时，目录分组仍会带回
    原来的文件夹名称，因此不能只按显示名称判断身份；名称不匹配时再用照片
    路径重合度识别同一组，并保留用户改过的标题。
    """
    ids: list[str] = []
    with _index_lock:
        data = load_index(source_dir)
        by_name = {item.get("name"): index for index, item in enumerate(data["journeys"])}
        claimed_existing: set[int] = set()
        for group in groups:
            journey = _build_journey(
                str(group.get("name", "")),
                list(group.get("photos", [])),
                str(group.get("description", "")),
                origin=origin,
            )
            existing_index = by_name.get(journey["name"])
            if existing_index in claimed_existing:
                existing_index = None
            matched_by_photos = False
            if existing_index is None and origin == "scan":
                existing_index = _scan_overlap_match(
                    data["journeys"], journey["photos"], claimed_existing
                )
                matched_by_photos = existing_index is not None
            if existing_index is not None:
                existing = data["journeys"][existing_index]
                journey["id"] = existing["id"]
                if matched_by_photos:
                    journey["name"] = existing.get("name") or journey["name"]
                if not journey["description"]:
                    journey["description"] = existing.get("description", "")
                journey["photos"] = _merge_entries(existing.get("photos", []), journey["photos"])
                journey["route_preferences"] = _normalise_route_preferences(
                    existing.get("route_preferences")
                )
                journey["date_range"] = _date_range(journey["photos"])
                data["journeys"][existing_index] = journey
                claimed_existing.add(existing_index)
            else:
                by_name[journey["name"]] = len(data["journeys"])
                data["journeys"].append(journey)
            ids.append(journey["id"])
        save_index(source_dir, data)
    return ids


def update_journey(source_dir: Path, journey_id: str, updates: dict) -> bool:
    """更新旅程标题或摘要；忽略未授权字段。"""
    allowed = {key: updates[key] for key in ("name", "description") if key in updates}
    if "name" in allowed:
        allowed["name"] = str(allowed["name"]).strip()[:120]
        if not allowed["name"]:
            allowed.pop("name")
    if "description" in allowed:
        allowed["description"] = str(allowed["description"]).strip()[:10_000]
    if not allowed:
        return False
    with _index_lock:
        data = load_index(source_dir)
        for journey in data["journeys"]:
            if journey["id"] == journey_id:
                journey.update(allowed)
                save_index(source_dir, data)
                return True
    return False


def update_journey_route_preferences(
    source_dir: Path,
    journey_id: str,
    *,
    default_mode: Optional[str] = None,
    segment_updates: Optional[dict] = None,
    waypoint_updates: Optional[dict] = None,
    plan_updates: Optional[dict] = None,
    note_updates: Optional[dict] = None,
    style_updates: Optional[dict] = None,
    reset_segments: bool = False,
) -> Optional[dict]:
    """原子更新默认方式、路段覆盖、道路途经点、公交方案、直线样式和手写备注。"""
    if default_mode is not None:
        if not isinstance(default_mode, str) or default_mode not in ROUTE_MODES:
            raise ValueError("不支持的路线模式")
    if segment_updates is not None:
        if not isinstance(segment_updates, dict):
            raise ValueError("路段偏好格式不正确")
        if len(segment_updates) > MAX_ROUTE_SEGMENT_OVERRIDES:
            raise ValueError("单次更新的路段偏好数量过多")
        for seg_key, seg_mode in segment_updates.items():
            if not _is_valid_segment_key(seg_key):
                raise ValueError("路段标识格式不正确")
            if seg_mode not in (None, "") and (
                not isinstance(seg_mode, str) or seg_mode not in ROUTE_MODES
            ):
                raise ValueError("不支持的路线模式")
    if waypoint_updates is not None:
        if not isinstance(waypoint_updates, dict):
            raise ValueError("途经点格式不正确")
        if len(waypoint_updates) > MAX_ROUTE_SEGMENT_OVERRIDES:
            raise ValueError("单次更新的途经点路段过多")
        for seg_key, pts in waypoint_updates.items():
            if not _is_valid_segment_key(seg_key):
                raise ValueError("路段标识格式不正确")
            if pts is None:
                continue
            if not isinstance(pts, list) or len(pts) > MAX_SEGMENT_WAYPOINTS:
                raise ValueError(f"单段最多设置 {MAX_SEGMENT_WAYPOINTS} 个途经点")
            for pair in pts:
                if _normalise_waypoint_pair(pair) is None:
                    raise ValueError("途经点坐标超出有效范围")
    if plan_updates is not None:
        if not isinstance(plan_updates, dict) or len(plan_updates) > MAX_ROUTE_SEGMENT_OVERRIDES:
            raise ValueError("公交方案偏好格式不正确或数量过多")
        for seg_key, index in plan_updates.items():
            if not _is_valid_segment_key(seg_key):
                raise ValueError("路段标识格式不正确")
            if index is not None and (type(index) is not int or not 0 <= index < MAX_TRANSIT_PLANS):
                raise ValueError("公交方案编号应为 0、1 或 2")
    if note_updates is not None:
        if not isinstance(note_updates, dict) or len(note_updates) > MAX_ROUTE_SEGMENT_OVERRIDES:
            raise ValueError("路段备注格式不正确或数量过多")
        for seg_key, text in note_updates.items():
            if not _is_valid_segment_key(seg_key):
                raise ValueError("路段标识格式不正确")
            if text is not None:
                if not isinstance(text, str):
                    raise ValueError("路段备注应为文字内容")
                if len(" ".join(text.split())) > MAX_SEGMENT_NOTE_LENGTH:
                    raise ValueError(f"单段备注不能超过 {MAX_SEGMENT_NOTE_LENGTH} 字")
    if style_updates is not None:
        if not isinstance(style_updates, dict) or len(style_updates) > MAX_ROUTE_SEGMENT_OVERRIDES:
            raise ValueError("路段样式格式不正确或数量过多")
        for seg_key, style in style_updates.items():
            if not _is_valid_segment_key(seg_key):
                raise ValueError("路段标识格式不正确")
            if style not in (None, "") and (
                not isinstance(style, str) or style not in VALID_SEGMENT_STYLES
            ):
                raise ValueError("不支持的路段样式")

    with _index_lock:
        data = load_index(source_dir)
        for journey in data["journeys"]:
            if journey["id"] != journey_id:
                continue
            current = _normalise_route_preferences(journey.get("route_preferences"))
            next_default = default_mode if default_mode is not None else current["default_mode"]
            next_segments = {} if reset_segments else dict(current["segments"])
            next_plans = {} if reset_segments else dict(current.get("segment_plans") or {})
            next_styles = (
                {}
                if (reset_segments and next_default not in ("straight", "transit"))
                else dict(current.get("segment_styles") or {})
            )
            next_notes = dict(current.get("segment_notes") or {})
            next_waypoints = (
                {}
                if (reset_segments and next_default in ("straight", "transit"))
                else dict(current.get("segment_waypoints") or {})
            )
            if segment_updates:
                for seg_key, seg_mode in segment_updates.items():
                    if seg_mode in (None, ""):
                        next_segments.pop(seg_key, None)
                    else:
                        next_segments[seg_key] = seg_mode
            for seg_key, index in (plan_updates or {}).items():
                if index:
                    next_plans[seg_key] = index
                else:
                    next_plans.pop(seg_key, None)
            for seg_key, text in (note_updates or {}).items():
                cleaned = " ".join(text.split()) if isinstance(text, str) else ""
                if cleaned:
                    next_notes[seg_key] = cleaned
                else:
                    next_notes.pop(seg_key, None)
            for seg_key, style in (style_updates or {}).items():
                if style in VALID_SEGMENT_STYLES and style != "auto":
                    next_styles[seg_key] = style
                else:
                    next_styles.pop(seg_key, None)
            if waypoint_updates:
                for seg_key, pts in waypoint_updates.items():
                    if not pts:
                        next_waypoints.pop(seg_key, None)
                    else:
                        clean = [
                            pair
                            for raw_pair in pts
                            if (pair := _normalise_waypoint_pair(raw_pair)) is not None
                        ]
                        if clean:
                            next_waypoints[seg_key] = clean
                        else:
                            next_waypoints.pop(seg_key, None)
            payload = {"default_mode": next_default, "segments": next_segments}
            if next_waypoints:
                payload["segment_waypoints"] = next_waypoints
            if next_plans:
                payload["segment_plans"] = next_plans
            if next_styles:
                payload["segment_styles"] = next_styles
            if next_notes:
                payload["segment_notes"] = next_notes
            normalised = _normalise_route_preferences(payload)
            journey["route_preferences"] = normalised
            save_index(source_dir, data)
            return normalised
    return None


def delete_journey(source_dir: Path, journey_id: str) -> bool:
    with _index_lock:
        data = load_index(source_dir)
        remaining = [item for item in data["journeys"] if item["id"] != journey_id]
        if len(remaining) == len(data["journeys"]):
            return False
        data["journeys"] = remaining
        save_index(source_dir, data)
        return True


def get_journey(source_dir: Path, journey_id: str) -> Optional[dict]:
    for journey in load_index(source_dir)["journeys"]:
        if journey["id"] == journey_id:
            return journey
    return None


def list_journeys(source_dir: Path) -> list[dict]:
    journeys = load_index(source_dir).get("journeys", [])
    return sorted(
        journeys,
        key=lambda item: ((item.get("date_range") or {}).get("start") or "", item.get("name", "")),
        reverse=True,
    )


def add_entry(source_dir: Path, journey_id: str, entry: dict) -> Optional[dict]:
    """在地图上添加一条手写注记点。"""
    normalized = _normalise_entry({**entry, "kind": entry.get("kind", "manual")})
    _validate_coordinates(normalized.get("lat"), normalized.get("lng"))
    with _index_lock:
        data = load_index(source_dir)
        for journey in data["journeys"]:
            if journey["id"] == journey_id:
                journey["photos"].append(normalized)
                journey["date_range"] = _date_range(journey["photos"])
                save_index(source_dir, data)
                return normalized
    return None


def update_entry(source_dir: Path, journey_id: str, entry_id: str, updates: dict) -> Optional[dict]:
    """更新照片说明或手动注记。"""
    allowed_keys = {"caption", "timestamp", "lat", "lng", "tags"}
    allowed = {key: value for key, value in updates.items() if key in allowed_keys}
    with _index_lock:
        data = load_index(source_dir)
        for journey in data["journeys"]:
            if journey["id"] != journey_id:
                continue
            for index, entry in enumerate(journey["photos"]):
                if entry.get("id") != entry_id:
                    continue
                merged = _normalise_entry({**entry, **allowed})
                _validate_coordinates(merged.get("lat"), merged.get("lng"), allow_empty=True)
                journey["photos"][index] = merged
                journey["date_range"] = _date_range(journey["photos"])
                save_index(source_dir, data)
                return merged
    return None


def delete_entry(source_dir: Path, journey_id: str, entry_id: str) -> bool:
    with _index_lock:
        data = load_index(source_dir)
        for journey in data["journeys"]:
            if journey["id"] != journey_id:
                continue
            before = len(journey["photos"])
            journey["photos"] = [entry for entry in journey["photos"] if entry.get("id") != entry_id]
            if len(journey["photos"]) == before:
                return False
            prefs = _normalise_route_preferences(journey.get("route_preferences"))
            for field in ("segments", "segment_waypoints", "segment_plans", "segment_styles", "segment_notes"):
                if field in prefs:
                    prefs[field] = {
                        key: value for key, value in prefs[field].items()
                        if entry_id not in key.split("-->", 1)
                    }
            journey["route_preferences"] = _normalise_route_preferences(prefs)
            journey["date_range"] = _date_range(journey["photos"])
            save_index(source_dir, data)
            return True
    return False


def get_entry(source_dir: Path, journey_id: str, entry_id: str) -> Optional[dict]:
    journey = get_journey(source_dir, journey_id)
    if not journey:
        return None
    return next((entry for entry in journey["photos"] if entry.get("id") == entry_id), None)


def resolve_photo_path(source_dir: Path, entry: dict) -> Optional[Path]:
    """解析并限制照片必须位于资料库根目录内。"""
    raw = str(entry.get("path", "")).strip()
    if not raw:
        return None
    root = Path(source_dir).expanduser().resolve()
    candidate = (root / raw).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        logger.warning("拒绝越界照片路径: %s", raw)
        return None
    return candidate if candidate.is_file() else None


def _build_journey(name: str, photos: list[dict], description: str, *, origin: str) -> dict:
    clean_photos = [_normalise_entry(entry) for entry in photos]
    clean_name = name.strip()[:120] or "未命名旅程"
    return {
        "id": uuid.uuid4().hex[:12],
        "name": clean_name,
        "description": description.strip()[:10_000],
        "date_range": _date_range(clean_photos),
        "origin": origin,
        "photos": clean_photos,
        "route_preferences": _normalise_route_preferences(None),
    }


def _normalise_entry(entry: dict) -> dict:
    raw = entry if isinstance(entry, dict) else {}
    timestamp = raw.get("timestamp")
    if isinstance(timestamp, datetime):
        timestamp = timestamp.isoformat()
    caption = str(raw.get("caption") or "").strip()[:10_000]
    tags = raw.get("tags", [])
    if not isinstance(tags, list):
        tags = []
    return {
        "id": str(raw.get("id") or _stable_entry_id(raw)),
        "path": str(raw.get("path") or "").replace("\\", "/"),
        "lat": _number_or_none(raw.get("lat")),
        "lng": _number_or_none(raw.get("lng")),
        "timestamp": str(timestamp) if timestamp else None,
        "caption": caption,
        "tags": [str(tag)[:80] for tag in tags if str(tag).strip()][:20],
        "kind": "manual" if raw.get("kind") == "manual" or not raw.get("path") else "photo",
    }


def _merge_entries(existing: list[dict], incoming: list[dict]) -> list[dict]:
    existing_by_path = {entry.get("path"): entry for entry in existing if entry.get("path")}
    merged: list[dict] = []
    seen_paths: set[str] = set()
    for item in incoming:
        path = item.get("path", "")
        if path and path in seen_paths:
            continue
        old = existing_by_path.get(path)
        if old:
            item["id"] = old.get("id") or item["id"]
            if not item.get("caption"):
                item["caption"] = old.get("caption", "")
            if not item.get("tags"):
                item["tags"] = old.get("tags", [])
            incoming_has_gps = item.get("lat") is not None and item.get("lng") is not None
            old_has_gps = old.get("lat") is not None and old.get("lng") is not None
            if not incoming_has_gps and old_has_gps:
                # A photo without EXIF GPS may have been placed manually on the map.
                # Keep that saved position unless a later scan supplies a complete
                # coordinate pair from the photo metadata.
                item["lat"] = old["lat"]
                item["lng"] = old["lng"]
        merged.append(_normalise_entry(item))
        if path:
            seen_paths.add(path)
    # 手动注记不是扫描结果，必须跨重新导入保留。
    for item in existing:
        if item.get("kind") == "manual" or not item.get("path"):
            merged.append(_normalise_entry(item))
    return merged


def _scan_overlap_match(
    journeys: list[dict], incoming: list[dict], claimed: set[int]
) -> Optional[int]:
    """按照片路径识别被用户改过标题的扫描旅程。

    至少六成照片来自同一现有分组，或现有分组至少六成仍在新结果中，才视为
    同一旅程。这样能容纳相册新增/删除照片，又避免仅有一张偶然重复时误合并。
    """
    incoming_paths = {item.get("path") for item in incoming if item.get("path")}
    if not incoming_paths:
        return None

    best: tuple[float, float, int] | None = None
    for index, existing in enumerate(journeys):
        if index in claimed or existing.get("origin") not in {"scan", "legacy"}:
            continue
        existing_paths = {
            item.get("path")
            for item in existing.get("photos", [])
            if item.get("path") and item.get("kind") != "manual"
        }
        if not existing_paths:
            continue
        overlap = len(incoming_paths & existing_paths)
        if not overlap:
            continue
        incoming_coverage = overlap / len(incoming_paths)
        existing_coverage = overlap / len(existing_paths)
        if max(incoming_coverage, existing_coverage) < 0.6:
            continue
        score = (min(incoming_coverage, existing_coverage), max(incoming_coverage, existing_coverage), index)
        if best is None or score[:2] > best[:2]:
            best = score
    return best[2] if best is not None else None


def _append_entries(existing: list[dict], incoming: list[dict]) -> list[dict]:
    """上传到同名旅程时追加照片，而不是让新一批覆盖旧一批。"""
    merged = [_normalise_entry(item) for item in existing]
    seen_paths = {item.get("path") for item in merged if item.get("path")}
    for item in incoming:
        path = item.get("path")
        if path and path in seen_paths:
            continue
        merged.append(_normalise_entry(item))
        if path:
            seen_paths.add(path)
    return merged


def _date_range(entries: list[dict]) -> Optional[dict]:
    timestamps = sorted(str(item["timestamp"]) for item in entries if item.get("timestamp"))
    return {"start": timestamps[0], "end": timestamps[-1]} if timestamps else None


def _repair_index(data: dict, source_dir: Path) -> dict:
    now = datetime.now(timezone.utc).isoformat()
    journeys: list[dict] = []
    for raw_journey in data.get("journeys", []):
        if not isinstance(raw_journey, dict):
            continue
        raw_photos = raw_journey.get("photos", [])
        if not isinstance(raw_photos, list):
            raw_photos = []
        journey = {
            "id": str(raw_journey.get("id") or _stable_journey_id(raw_journey)),
            "name": str(raw_journey.get("name") or "未命名旅程")[:120],
            "description": str(raw_journey.get("description") or "")[:10_000],
            "origin": str(raw_journey.get("origin") or "legacy"),
            "photos": [_normalise_entry(item) for item in raw_photos if isinstance(item, dict)],
            "route_preferences": _normalise_route_preferences(raw_journey.get("route_preferences")),
        }
        journey["date_range"] = _date_range(journey["photos"])
        journeys.append(journey)
    return {
        "version": SCHEMA_VERSION,
        "created_at": str(data.get("created_at") or now),
        "updated_at": str(data.get("updated_at") or now),
        "source_root": str(source_dir),
        "journeys": journeys,
    }


def _new_index(source_dir: Path) -> dict:
    now = datetime.now(timezone.utc).isoformat()
    return {
        "version": SCHEMA_VERSION,
        "created_at": now,
        "updated_at": now,
        "source_root": str(Path(source_dir).resolve()),
        "journeys": [],
    }


def _backup_corrupted(index_path: Path) -> None:
    backup = index_path.with_suffix(".json.bak")
    try:
        shutil.copy2(index_path, backup)
    except OSError as exc:
        logger.error("备份索引失败: %s", exc)


def _validate(data: dict) -> bool:
    return (
        isinstance(data, dict)
        and isinstance(data.get("version"), str)
        and isinstance(data.get("journeys"), list)
    )


def _number_or_none(value):
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _stable_entry_id(entry: dict) -> str:
    """给旧索引中没有 ID 的记录生成跨进程稳定的 ID。"""
    seed = "|".join(
        str(entry.get(key) or "")
        for key in ("path", "timestamp", "lat", "lng", "caption", "kind")
    )
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]


def _stable_journey_id(journey: dict) -> str:
    seed = f"{journey.get('name', '')}|{journey.get('created_at', '')}"
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]


def _is_valid_segment_key(value: object) -> bool:
    if not isinstance(value, str) or not (3 <= len(value) <= 128) or "-->" not in value:
        return False
    left, right = value.split("-->", 1)
    return bool(left.strip() and right.strip() and "-->" not in right)


def _normalise_waypoint_pair(value: object) -> Optional[list[float]]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return None
    if isinstance(value[0], bool) or isinstance(value[1], bool):
        return None
    lat = _number_or_none(value[0])
    lng = _number_or_none(value[1])
    if lat is None or lng is None or not (-90.0 <= lat <= 90.0) or not (-180.0 <= lng <= 180.0):
        return None
    return [round(lat, 6), round(lng, 6)]


def _normalise_route_preferences(raw: object) -> dict:
    if not isinstance(raw, dict):
        return {"default_mode": "straight", "segments": {}}
    default_mode = raw.get("default_mode")
    if not isinstance(default_mode, str) or default_mode not in ROUTE_MODES:
        default_mode = "straight"
    clean_segments: dict[str, str] = {}
    raw_segments = raw.get("segments")
    if isinstance(raw_segments, dict):
        for seg_key, seg_mode in raw_segments.items():
            if len(clean_segments) >= MAX_ROUTE_SEGMENT_OVERRIDES:
                break
            if not _is_valid_segment_key(seg_key):
                continue
            if not isinstance(seg_mode, str) or seg_mode not in ROUTE_MODES:
                continue
            if seg_mode == default_mode:
                continue
            clean_segments[seg_key] = seg_mode
    raw_styles = raw.get("segment_styles")
    clean_styles: dict[str, str] = {}
    if isinstance(raw_styles, dict):
        for key, style in raw_styles.items():
            if len(clean_styles) >= MAX_ROUTE_SEGMENT_OVERRIDES:
                break
            if not _is_valid_segment_key(key) or not isinstance(style, str):
                continue
            eff_mode = clean_segments.get(key, default_mode)
            if eff_mode == "straight" and style in VALID_STRAIGHT_STYLES:
                clean_styles[key] = style
            elif eff_mode == "transit" and style == "bus_road":
                clean_styles[key] = style
    clean_waypoints: dict[str, list[list[float]]] = {}
    raw_waypoints = raw.get("segment_waypoints")
    if isinstance(raw_waypoints, dict):
        for seg_key, raw_list in raw_waypoints.items():
            if len(clean_waypoints) >= MAX_ROUTE_SEGMENT_OVERRIDES:
                break
            if not _is_valid_segment_key(seg_key) or not isinstance(raw_list, list):
                continue
            effective_mode = clean_segments.get(seg_key, default_mode)
            if effective_mode == "straight" or (
                effective_mode == "transit" and clean_styles.get(seg_key) != "bus_road"
            ):
                continue
            clean_list: list[list[float]] = []
            for item in raw_list[:MAX_SEGMENT_WAYPOINTS]:
                pair = _normalise_waypoint_pair(item)
                if pair is not None:
                    clean_list.append(pair)
            if clean_list:
                clean_waypoints[seg_key] = clean_list
    result: dict = {"default_mode": default_mode, "segments": clean_segments}
    if clean_waypoints:
        result["segment_waypoints"] = clean_waypoints
    raw_plans = raw.get("segment_plans")
    if isinstance(raw_plans, dict):
        clean_plans = {}
        for key, index in raw_plans.items():
            if len(clean_plans) >= MAX_ROUTE_SEGMENT_OVERRIDES:
                break
            if not _is_valid_segment_key(key) or clean_segments.get(key, default_mode) != "transit":
                continue
            if clean_styles.get(key) == "bus_road":
                continue
            if type(index) is int and 0 < index < MAX_TRANSIT_PLANS:
                clean_plans[key] = index
        if clean_plans:
            result["segment_plans"] = clean_plans
    if clean_styles:
        result["segment_styles"] = clean_styles
    raw_notes = raw.get("segment_notes")
    if isinstance(raw_notes, dict):
        clean_notes = {}
        for key, text in raw_notes.items():
            if len(clean_notes) >= MAX_ROUTE_SEGMENT_OVERRIDES:
                break
            if not _is_valid_segment_key(key) or not isinstance(text, str):
                continue
            cleaned = " ".join(text.split())[:MAX_SEGMENT_NOTE_LENGTH]
            if cleaned:
                clean_notes[key] = cleaned
        if clean_notes:
            result["segment_notes"] = clean_notes
    return result


def _validate_coordinates(lat, lng, *, allow_empty: bool = False) -> None:
    if allow_empty and lat is None and lng is None:
        return
    if lat is None or lng is None or not (-90 <= lat <= 90) or not (-180 <= lng <= 180):
        raise ValueError("坐标超出有效范围")
