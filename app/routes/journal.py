"""旅行日志路由 — 本地资料库、导入、地图编辑与照片预览。"""
from __future__ import annotations

import logging
import re
import shutil
import threading
import time
import uuid
import zipfile
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit

from flask import (
    Blueprint,
    Response,
    current_app,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)
from werkzeug.utils import secure_filename

from app.services.ai_service import analyze_directory_tree
from app.services.exif_parser import extract_gps, extract_timestamp
from app.services.folder_picker import FolderPickerBusy, FolderPickerUnavailable, pick_directory
from app.services.index_manager import (
    INDEX_FILENAME,
    add_entry,
    add_journey,
    delete_entry,
    delete_journey,
    get_entry,
    get_journey,
    list_journeys,
    resolve_photo_path,
    update_entry,
    update_journey,
    update_journey_route_preferences,
    upsert_journeys,
)
from app.services.library_state import choose_source, remember_source, valid_recent_sources
from app.services.legacy_map_migrator import (
    LegacyMapMigrationError,
    ensure_lightweight_legacy_map,
    extract_legacy_photo_paths,
)
from app.services.i18n import get_locale, t
from app.services.map_generator import generate_map_html
from app.services.routing_service import (
    DEFAULT_GOOGLE_ROUTES_BASE_URL,
    DEFAULT_OSRM_CYCLING_BASE_URL,
    DEFAULT_OSRM_DRIVING_BASE_URL,
    DEFAULT_OSRM_WALKING_BASE_URL,
    DEFAULT_TRANSITOUS_BASE_URL,
    MAX_BATCH_SEGMENTS,
    is_valid_mode,
    resolve_route_segments,
)
from app.services.scanner import SUPPORTED_EXTENSIONS, collect_photos, generate_tree, suggest_groups
from app.services.thumbnail_service import PreviewTooLargeError, cached_preview
from app.services.region_illustration import select_journey_illustration

journal_bp = Blueprint("journal", __name__)
logger = logging.getLogger(__name__)

# 原始 HTML 含内嵌照片和旧脚本，只能留在非 Web 根目录的只读归档中。
# 保留模块级变量以兼容既有测试、缓存文件名和旧索引恢复逻辑。
_MAP_DIR = Path(__file__).resolve().parents[2] / "user_data" / "legacy_map_archive"
_MAP_DIR.mkdir(parents=True, exist_ok=True)
_LEGACY_SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{1,120}$")

_import_progress: dict[str, dict] = {}
_progress_lock = threading.RLock()


@journal_bp.route("/")
def journal_home():
    source = _choose_request_source()
    journeys = list_journeys(source) if source else []
    recent = valid_recent_sources(_state_file())
    return render_template(
        "journal/index.html",
        journeys=journeys,
        journey_count=len(journeys),
        photo_count=sum(
            1
            for item in journeys
            for entry in item.get("photos", [])
            if entry.get("kind") != "manual"
        ),
        source_root=str(source) if source else "",
        recent_sources=recent,
        highlight=request.args.get("highlight", ""),
    )


@journal_bp.route("/upload")
def upload_page():
    source = _choose_request_source()
    return render_template(
        "journal/upload.html",
        source_root=str(source) if source else "",
        library_root=str(Path(current_app.config["LIBRARY_DIR"])),
    )


@journal_bp.route("/scan")
def scan_page():
    source = _choose_request_source()
    return render_template(
        "journal/scan.html",
        source_root=str(source) if source else "",
        recent_sources=valid_recent_sources(_state_file()),
        auto_start=request.args.get("autostart") == "1",
        cloud_grouping_ready=bool(current_app.config.get("DEEPSEEK_API_KEY")),
    )


@journal_bp.route("/map/<session_id>")
def map_view(session_id: str):
    """把旧静态地图按需迁移为不含 base64 的轻量只读版本。"""
    source = _legacy_map_source(session_id)
    if source is None:
        return render_template("journal/map_missing.html"), 404
    indexed = _legacy_index_target(session_id, source)
    if indexed is not None:
        library_root, journey_id = indexed
        return redirect(
            url_for(
                "journal.journey_map_view",
                journey_id=journey_id,
                source=str(library_root),
            )
        )
    try:
        migration = ensure_lightweight_legacy_map(source, _legacy_map_cache_dir())
    except LegacyMapMigrationError as exc:
        logger.warning("历史地图轻量迁移失败 %s: %s", source.name, exc)
        return render_template(
            "journal/legacy_map_unavailable.html",
            legacy_error=str(exc),
            original_url=url_for("journal.legacy_map_original", session_id=session_id),
        ), 422
    return render_template(
        "journal/map_view.html",
        legacy_map=True,
        legacy_map_url=url_for("journal.legacy_map_document", session_id=session_id),
        legacy_title=migration.title,
        legacy_point_count=migration.point_count,
        journey=None,
        source_root="",
    )


@journal_bp.route("/map/<session_id>/lightweight")
def legacy_map_document(session_id: str):
    source = _legacy_map_source(session_id)
    if source is None:
        return Response("历史地图不存在", status=404)
    try:
        migration = ensure_lightweight_legacy_map(source, _legacy_map_cache_dir())
    except LegacyMapMigrationError as exc:
        logger.warning("历史地图轻量文档不可用 %s: %s", source.name, exc)
        return Response("轻量地图暂时不可用；原始备份没有被修改。", status=422)
    response = send_file(migration.output_path, mimetype="text/html", conditional=True, max_age=0)
    # 地图可能反映私人行程；即使内容已轻量化，也不能进入共享缓存。
    response.headers["Cache-Control"] = "private, no-cache"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@journal_bp.route("/map/<session_id>/original")
def legacy_map_original(session_id: str):
    """只以附件形式提供原始 HTML，避免浏览器误把大文件直接渲染。"""

    source = _legacy_map_source(session_id)
    if source is None:
        return Response("历史地图不存在", status=404)
    response = send_file(
        source,
        mimetype="text/html",
        as_attachment=True,
        download_name=source.name,
        conditional=True,
    )
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = "sandbox; default-src 'none'; base-uri 'none'; form-action 'none'"
    return response


@journal_bp.route("/journey/<journey_id>/map")
def journey_map_view(journey_id: str):
    source = _required_source()
    if isinstance(source, Response):
        return source
    journey = get_journey(source, journey_id)
    if not journey:
        return render_template("journal/map_missing.html"), 404
    region_illustration = select_journey_illustration(journey).as_dict()
    doc_params = {"journey_id": journey_id, "source": str(source)}
    if request.args.get("lang"):
        doc_params["lang"] = get_locale()
    return render_template(
        "journal/map_view.html",
        legacy_map=False,
        journey=journey,
        region_illustration=region_illustration,
        source_root=str(source),
        map_document_url=url_for("journal.journey_map_document", **doc_params),
    )


@journal_bp.route("/api/upload", methods=["POST"])
def api_upload():
    files = [item for item in request.files.getlist("files") if item and item.filename]
    if not files:
        return jsonify({"error": "请先选择照片或 ZIP 压缩包"}), 400

    library_root = Path(current_app.config["LIBRARY_DIR"]).resolve()
    media_root = library_root / "media" / uuid.uuid4().hex[:12]
    media_root.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []
    warnings: list[str] = []

    try:
        for storage in files:
            suffix = Path(storage.filename).suffix.lower()
            if suffix == ".zip":
                try:
                    saved.extend(_extract_zip_images(storage.stream, media_root))
                except (zipfile.BadZipFile, ValueError, OSError) as exc:
                    warnings.append(f"{storage.filename}: {exc}")
                continue
            if suffix not in SUPPORTED_EXTENSIONS:
                warnings.append(f"已跳过不支持的文件：{storage.filename}")
                continue
            safe_name = secure_filename(Path(storage.filename).name) or f"photo{suffix}"
            destination = media_root / f"{uuid.uuid4().hex[:8]}_{safe_name}"
            storage.save(destination)
            saved.append(destination)

        if not saved:
            shutil.rmtree(media_root, ignore_errors=True)
            return jsonify({"error": "没有找到可导入的照片", "warnings": warnings}), 400

        entries = _photo_entries(saved, library_root)
        journey_name = request.form.get("group_name", "").strip() or time.strftime("%Y年%m月%d日 · 新旅程")
        journey_id = add_journey(
            library_root,
            journey_name,
            entries,
            request.form.get("journey_desc", ""),
            origin="upload",
        )
        remember_source(_state_file(), library_root)
        located_count = sum(1 for item in entries if item.get("lat") is not None and item.get("lng") is not None)
        return jsonify(
            {
                "journey_id": journey_id,
                "photo_count": len(entries),
                "located_count": located_count,
                "warnings": warnings,
                "redirect": url_for("journal.journey_map_view", journey_id=journey_id, source=str(library_root)),
            }
        )
    except Exception:
        logger.exception("上传导入失败")
        shutil.rmtree(media_root, ignore_errors=True)
        return jsonify({"error": "导入失败，请查看应用日志了解具体原因"}), 500


@journal_bp.route("/api/library/select", methods=["POST"])
def api_select_library():
    data = request.get_json(silent=True) or request.form
    raw = str(data.get("source", "")).strip()
    if not raw:
        return jsonify({"error": "请输入照片文件夹路径"}), 400
    path = Path(raw).expanduser()
    if not path.is_dir():
        return jsonify({"error": "该文件夹不存在或当前不可访问"}), 400
    state = remember_source(_state_file(), path)
    return jsonify({"source": state["active_source"], "redirect": url_for("journal.journal_home")})


@journal_bp.route("/api/library/browse", methods=["POST"])
def api_browse_library():
    """在运行 Flask 的本机打开系统目录选择窗口。

    这不是普通的远程 Web 能力：只有浏览器、Host 与 Origin/Referer 都指向
    回环地址时才允许触发，避免局域网或其他网页唤起用户桌面窗口。
    """

    if not _is_loopback_picker_request():
        return jsonify({"error": "系统文件夹选择仅能在运行应用的本机使用"}), 403

    data = request.get_json(silent=True) or request.form
    initial = _picker_initial_directory(str(data.get("initial", "")).strip())
    try:
        selected = pick_directory(initial)
    except FolderPickerBusy as exc:
        return jsonify({"error": str(exc), "code": "picker_busy"}), 409
    except FolderPickerUnavailable as exc:
        logger.warning("系统目录选择器不可用: %s", exc)
        return jsonify(
            {
                "error": f"{exc}；请展开“无法弹出系统窗口？”手动粘贴路径",
                "code": "picker_unavailable",
            }
        ), 503

    if selected is None:
        return jsonify({"cancelled": True})

    state = remember_source(_state_file(), selected)
    return jsonify(
        {
            "cancelled": False,
            "source": state["active_source"],
            "scan_url": url_for("journal.scan_page", autostart=1),
        }
    )


@journal_bp.route("/api/scan/tree", methods=["POST"])
def api_scan_tree():
    data = request.get_json(silent=True) or {}
    raw = str(data.get("path", "")).strip()
    if not raw:
        return jsonify({"error": "请提供照片文件夹路径"}), 400
    source = Path(raw).expanduser()
    if not source.is_dir():
        return jsonify({"error": "文件夹不存在或当前不可访问"}), 400
    source = source.resolve()
    remember_source(_state_file(), source)
    return jsonify({"tree": generate_tree(source), "source": str(source)})


@journal_bp.route("/api/scan/ai-analyze", methods=["POST"])
def api_scan_ai():
    data = request.get_json(silent=True) or {}
    tree = str(data.get("tree", ""))
    hint = str(data.get("hint", ""))
    raw_source = str(data.get("source", ""))
    use_cloud = data.get("use_cloud") is True
    if not tree:
        return jsonify({"error": "缺少目录树"}), 400

    result: dict = {"groups": []}
    fallback_notice = ""
    if use_cloud:
        if current_app.config.get("DEEPSEEK_API_KEY"):
            try:
                result = analyze_directory_tree(tree, hint)
                if result.get("groups"):
                    result["notice"] = "已使用配置的 DeepSeek 兼容服务：发送了目录名称、层级、照片/ZIP 数量与补充说明；没有发送照片内容或完整本地路径。"
                else:
                    fallback_notice = "在线分析未返回可用分组，已使用本地规则。"
            except Exception:
                logger.exception("在线文件夹分组不可用，改用本地规则")
                fallback_notice = "在线分析暂不可用，已使用本地规则。"
        else:
            fallback_notice = "未配置 DeepSeek 云端分组，已使用本地规则。"
    if not result.get("groups") and raw_source and Path(raw_source).is_dir():
        result = {
            "groups": suggest_groups(Path(raw_source)),
            "fallback": True,
            "notice": fallback_notice or "已在本机按目录结构生成建议；没有向云端发送目录树。",
        }
    elif fallback_notice:
        result["notice"] = fallback_notice
    return jsonify(result)


@journal_bp.route("/api/scan/confirm", methods=["POST"])
def api_scan_confirm():
    """后台导入；索引最终一次性写入，前端轮询真实照片进度。"""
    data = request.get_json(silent=True) or {}
    raw_source = str(data.get("source", "")).strip()
    groups = data.get("groups", [])
    if not raw_source or not isinstance(groups, list) or not groups:
        return jsonify({"error": "缺少照片目录或分组方案"}), 400
    if len(groups) > 200 or any(
        not isinstance(group, dict)
        or not isinstance(group.get("paths", []), list)
        or not isinstance(group.get("excluded", []), list)
        or len(group.get("paths", [])) + len(group.get("excluded", [])) > 2_000
        for group in groups
    ):
        return jsonify({"error": "分组方案格式不正确或数量过多"}), 400
    source = Path(raw_source).expanduser()
    if not source.is_dir():
        return jsonify({"error": "照片目录不存在或当前不可访问"}), 400
    source = source.resolve()
    remember_source(_state_file(), source)

    task_id = uuid.uuid4().hex[:10]
    with _progress_lock:
        _prune_progress()
        _import_progress[task_id] = {
            "status": "running",
            "stage": "collecting",
            "message": "正在整理分组…",
            "current": 0,
            "total": len(groups),
            "processed_photos": 0,
            "journey_count": 0,
            "photo_count": 0,
            "created_at": time.time(),
        }

    def _run_import() -> None:
        progress = _import_progress[task_id]
        imported_groups: list[dict] = []
        try:
            for group_index, group in enumerate(groups):
                name = str(group.get("name", "")).strip() or f"旅程 {group_index + 1}"
                progress.update(
                    current=group_index + 1,
                    stage="collecting",
                    message=f"正在整理「{name}」的照片",
                )
                files = _collect_group_files(source, group)

                progress.update(stage="metadata", current_group_total=len(files), current_group_photo=0)
                entries: list[dict] = []
                for photo_index, photo in enumerate(files, 1):
                    gps = extract_gps(photo)
                    timestamp = gps.get("time") if gps else extract_timestamp(photo)
                    entries.append(
                        {
                            "path": photo.relative_to(source).as_posix(),
                            "lat": gps.get("lat") if gps else None,
                            "lng": gps.get("lng") if gps else None,
                            "timestamp": timestamp.isoformat() if timestamp else None,
                        }
                    )
                    if photo_index == 1 or photo_index % 20 == 0 or photo_index == len(files):
                        progress.update(
                            current_group_photo=photo_index,
                            processed_photos=progress["photo_count"] + photo_index,
                            message=f"正在读取「{name}」照片信息 · {photo_index}/{len(files)}",
                        )
                imported_groups.append(
                    {
                        "name": name,
                        "description": str(group.get("description", "")),
                        "photos": entries,
                    }
                )
                progress["photo_count"] += len(entries)

            progress.update(stage="saving", message="正在保存旅程索引…")
            ids = upsert_journeys(source, imported_groups, origin="scan")
            progress.update(
                status="done",
                stage="done",
                message="导入完成",
                journey_count=len(ids),
                library_journey_count=len(list_journeys(source)),
                processed_photos=progress["photo_count"],
            )
        except Exception as exc:
            logger.exception("文件夹导入失败")
            progress.update(status="error", stage="error", message=str(exc))

    threading.Thread(target=_run_import, name=f"journal-import-{task_id}", daemon=True).start()
    return jsonify({"task_id": task_id})


@journal_bp.route("/api/scan/progress/<task_id>")
def api_scan_progress(task_id: str):
    with _progress_lock:
        progress = _import_progress.get(task_id)
        if not progress:
            return jsonify({"status": "not_found"}), 404
        return jsonify(progress)


@journal_bp.route("/api/journey/<journey_id>/map")
def api_journey_map(journey_id: str):
    """兼容旧链接，转到新的可编辑地图。"""
    source = _required_source()
    if isinstance(source, Response):
        return source
    if not get_journey(source, journey_id):
        return Response("旅程不存在", status=404)
    return redirect(url_for("journal.journey_map_view", journey_id=journey_id, source=str(source)))


@journal_bp.route("/api/journey/<journey_id>/map-document")
def journey_map_document(journey_id: str):
    source = _required_source()
    if isinstance(source, Response):
        return source
    journey = get_journey(source, journey_id)
    if not journey:
        return Response("旅程不存在", status=404)

    points = []
    for entry in journey.get("photos", []):
        has_image = resolve_photo_path(source, entry) is not None
        points.append(
            {
                "id": entry["id"],
                "lat": entry["lat"],
                "lng": entry["lng"],
                "time": entry.get("timestamp"),
                "caption": entry.get("caption", ""),
                "kind": entry.get("kind", "photo"),
                "img_url": (
                    url_for(
                        "journal.journey_photo",
                        journey_id=journey_id,
                        entry_id=entry["id"],
                        source=str(source),
                        variant="thumb",
                    )
                    if has_image
                    else ""
                ),
                "preview_url": (
                    url_for(
                        "journal.journey_photo",
                        journey_id=journey_id,
                        entry_id=entry["id"],
                        source=str(source),
                        variant="preview",
                    )
                    if has_image
                    else ""
                ),
            }
        )
    html = generate_map_html(
        points,
        title=journey["name"],
        journey_id=journey_id,
        source=str(source),
        entry_api=url_for("journal.api_journey_entries", journey_id=journey_id),
        route_api=url_for("journal.api_journey_routes_resolve", journey_id=journey_id),
        route_preferences_api=url_for("journal.api_journey_route_preferences", journey_id=journey_id),
        route_preferences=journey.get("route_preferences"),
        routing_providers={
            "provider": str(current_app.config.get("ROUTING_PROVIDER", "auto")),
            "amap": bool(current_app.config.get("AMAP_API_KEY")),
            "google": bool(current_app.config.get("GOOGLE_MAPS_API_KEY")),
            "osrm": True,
            "transitous": True,
        },
        font_stylesheet=url_for("static", filename="css/typography.css"),
    )
    return Response(html, mimetype="text/html")


@journal_bp.route("/api/journey/<journey_id>/route-preferences", methods=["PATCH"])
def api_journey_route_preferences(journey_id: str):
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "请求格式不正确"}), 400
    source = _source_from_payload(data)
    if isinstance(source, Response):
        return source
    default_mode = data.get("default_mode") if "default_mode" in data else None
    segment_updates = data.get("segments") if "segments" in data else None
    waypoint_updates = data.get("segment_waypoints") if "segment_waypoints" in data else None
    plan_updates = data.get("segment_plans")
    note_updates = data.get("segment_notes") if "segment_notes" in data else None
    style_updates = data.get("segment_styles") if "segment_styles" in data else None
    reset_segments = bool(data.get("reset_segments", False))
    if all(v is None for v in (default_mode, segment_updates, waypoint_updates, plan_updates, note_updates, style_updates)) and not reset_segments:
        return jsonify({"error": "没有可保存的路线偏好"}), 400
    try:
        preferences = update_journey_route_preferences(
            source,
            journey_id,
            default_mode=default_mode,
            segment_updates=segment_updates,
            waypoint_updates=waypoint_updates,
            plan_updates=plan_updates,
            note_updates=note_updates,
            style_updates=style_updates,
            reset_segments=reset_segments,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if preferences is None:
        return jsonify({"error": "旅程不存在"}), 404
    return jsonify({"ok": True, "route_preferences": preferences})


@journal_bp.route("/api/journey/<journey_id>/routes/resolve", methods=["POST"])
def api_journey_routes_resolve(journey_id: str):
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "请求格式不正确"}), 400
    source = _source_from_payload(data)
    if isinstance(source, Response):
        return source
    journey = get_journey(source, journey_id)
    if not journey:
        return jsonify({"error": "旅程不存在"}), 404

    raw_segments = data.get("segments")
    if not isinstance(raw_segments, list) or not raw_segments:
        return jsonify({"error": "请提供需要规划的路段列表"}), 400
    if len(raw_segments) > MAX_BATCH_SEGMENTS:
        return jsonify({"error": f"单次最多规划 {MAX_BATCH_SEGMENTS} 段路线"}), 400

    entry_by_id = {entry["id"]: entry for entry in journey.get("photos", [])}
    saved_prefs = journey.get("route_preferences") or {}
    saved_plans = saved_prefs.get("segment_plans", {})
    saved_styles = saved_prefs.get("segment_styles", {})
    specs: list[dict] = []
    for item in raw_segments:
        if not isinstance(item, dict):
            return jsonify({"error": "路段数据格式不正确"}), 400
        from_id = str(item.get("from_id") or "").strip()
        to_id = str(item.get("to_id") or "").strip()
        mode = item.get("mode")
        if not from_id or not to_id or from_id == to_id:
            return jsonify({"error": "路段起终点无效"}), 400
        if not is_valid_mode(mode):
            return jsonify({"error": "不支持的路线模式"}), 400
        start_entry = entry_by_id.get(from_id)
        end_entry = entry_by_id.get(to_id)
        if not start_entry or not end_entry:
            return jsonify({"error": "路段起终点不在当前旅程中"}), 400
        if (
            start_entry.get("lat") is None
            or start_entry.get("lng") is None
            or end_entry.get("lat") is None
            or end_entry.get("lng") is None
        ):
            return jsonify({"error": "路段起终点缺少有效坐标"}), 400
        segment_key = f"{from_id}-->{to_id}"
        transit_style = (
            str(item.get("transit_style", saved_styles.get(segment_key, "")) or "").strip().lower()
            if mode == "transit"
            else ""
        )
        raw_waypoints = None if (mode == "transit" and transit_style != "bus_road") else item.get("waypoints")
        if raw_waypoints is not None and not isinstance(raw_waypoints, list):
            return jsonify({"error": "途经点格式不正确"}), 400
        specs.append(
            {
                "segment_key": segment_key,
                "plan_index": item.get("plan_index", saved_plans.get(segment_key, 0)),
                "transit_style": transit_style,
                "start_lat": start_entry["lat"],
                "start_lng": start_entry["lng"],
                "end_lat": end_entry["lat"],
                "end_lng": end_entry["lng"],
                "mode": mode,
                "waypoints": raw_waypoints,
            }
        )

    cache_only = bool(data.get("cache_only", False))
    try:
        results = resolve_route_segments(
            specs,
            cache_dir=Path(current_app.config["ROUTE_CACHE_DIR"]),
            amap_api_key=str(current_app.config.get("AMAP_API_KEY", "")),
            provider=str(current_app.config.get("ROUTING_PROVIDER", "auto")),
            osrm_walking_base_url=str(
                current_app.config.get("OSRM_WALKING_BASE_URL", DEFAULT_OSRM_WALKING_BASE_URL)
            ),
            osrm_cycling_base_url=str(
                current_app.config.get("OSRM_CYCLING_BASE_URL", DEFAULT_OSRM_CYCLING_BASE_URL)
            ),
            osrm_driving_base_url=str(
                current_app.config.get("OSRM_DRIVING_BASE_URL", DEFAULT_OSRM_DRIVING_BASE_URL)
            ),
            transitous_base_url=str(current_app.config.get("TRANSITOUS_BASE_URL") or DEFAULT_TRANSITOUS_BASE_URL),
            google_maps_api_key=str(current_app.config.get("GOOGLE_MAPS_API_KEY", "")),
            google_routes_base_url=str(
                current_app.config.get("GOOGLE_ROUTES_BASE_URL") or DEFAULT_GOOGLE_ROUTES_BASE_URL
            ),
            cache_only=cache_only,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    active_locale = get_locale()
    if active_locale != "zh":
        bus_road_line = t("journal.map_route.provider_bus_road", locale=active_locale)
        bus_road_summary = t("journal.map_route.transit_road_btn_enable", locale=active_locale)
        for idx, item in enumerate(results):
            if not isinstance(item, dict):
                continue
            patched = dict(item)
            if patched.get("fallback_reason"):
                patched["fallback_reason"] = _localize_route_fallback(
                    str(patched["fallback_reason"]),
                    mode=str(patched.get("mode") or ""),
                    locale=active_locale,
                )
            if isinstance(patched.get("plans"), list):
                new_plans = []
                for plan in patched["plans"]:
                    if not isinstance(plan, dict):
                        new_plans.append(plan)
                        continue
                    p_copy = dict(plan)
                    if p_copy.get("summary") == "按公路贴合（公交车）":
                        p_copy["summary"] = bus_road_summary
                    if isinstance(p_copy.get("lines"), list):
                        p_copy["lines"] = [
                            bus_road_line if ln == "公路公交" else ln for ln in p_copy["lines"]
                        ]
                    if isinstance(p_copy.get("legs"), list):
                        p_copy["legs"] = [
                            {**leg, "line": bus_road_line}
                            if isinstance(leg, dict) and leg.get("line") == "公路公交"
                            else leg
                            for leg in p_copy["legs"]
                        ]
                    new_plans.append(p_copy)
                patched["plans"] = new_plans
            results[idx] = patched

    response = jsonify({"ok": True, "results": results})
    response.headers["Cache-Control"] = "private, no-store"
    return response


_EXACT_FALLBACK_KEYS = {
    "两点距离不足 30 米，已直接连线": "journal.map_route.fallback_under_30m",
    "两地相距超过 80 公里，步行路线已保持直线": "journal.map_route.fallback_walk_80km",
    "两地相距超过 400 公里，骑行路线已保持直线": "journal.map_route.fallback_cycle_400km",
    "两地相距过远，驾车路线已保持直线": "journal.map_route.fallback_drive_far",
    "未配置高德地图 API Key，已保持直线连线": "journal.map_route.fallback_no_amap_key",
    "此处景区步道在路网中未连通（规划路线绕行过远），已保持直线连线": "journal.map_route.fallback_scenic_detour",
    "此处林间步道未收录在路网中，已直接连线（可点「调整走法」手点路径）": "journal.map_route.fallback_forest_trail",
    "两点紧邻同一路网节点，已直接连线": "journal.map_route.fallback_same_node",
    "已按你标记的途经点顺次连线（此林间步道暂未收录在路网中）": "journal.map_route.fallback_waypoints_forest",
    "不足 150 米，步行直达更方便，已直接连线": "journal.map_route.fallback_transit_short",
    "两地相距超过 3,000 公里，已保持直线": "journal.map_route.fallback_transit_far",
    "这段路暂无可用的公交班次，已保留直线。可以改选步行、骑行或驾车，或在下方手写补充线路。": "journal.map_route.fallback_transit_none",
    "公交服务暂时无法连接，已保留直线，稍后可重试。": "journal.map_route.fallback_transit_retry",
}

_MODE_ZH_TO_KEY = {
    "步行": "journal.map_route.mode_walking",
    "骑行": "journal.map_route.mode_cycling",
    "公交": "journal.map_route.mode_transit",
    "驾车": "journal.map_route.mode_driving",
    "直线": "journal.map_route.mode_straight",
}


def _localize_route_fallback(reason: str, *, mode: str = "", locale: str = "zh") -> str:
    if locale == "zh" or not reason:
        return reason
    key = _EXACT_FALLBACK_KEYS.get(reason)
    if key:
        return t(key, locale=locale)
    m_key = re.fullmatch(r"未配置(.+)，已保持直线", reason)
    if m_key:
        provider_label = m_key.group(1)
        if provider_label == "高德地图 API Key":
            provider_label = f"{t('journal.map_route.provider_amap', locale=locale)} API Key"
        return t("journal.map_route.fallback_no_key", locale=locale, provider=provider_label)
    m_no = re.fullmatch(r"两地之间暂无可用的(.+)陆路路线，已保持直线连线", reason)
    if m_no:
        mode_key = _MODE_ZH_TO_KEY.get(m_no.group(1))
        mode_label = t(mode_key, locale=locale) if mode_key else (mode or m_no.group(1))
        return t("journal.map_route.fallback_no_land_route", locale=locale, mode=mode_label)
    m_retry = re.fullmatch(r"(.+)路线服务暂时不可用，已先保持直线，稍后可重试", reason)
    if m_retry:
        mode_key = _MODE_ZH_TO_KEY.get(m_retry.group(1))
        mode_label = t(mode_key, locale=locale) if mode_key else (mode or m_retry.group(1))
        return t("journal.map_route.fallback_service_retry", locale=locale, mode=mode_label)
    return reason


@journal_bp.route("/api/journey/<journey_id>", methods=["PATCH", "DELETE"])
def api_journey_detail(journey_id: str):
    data = request.get_json(silent=True) or {}
    source = _source_from_payload(data)
    if isinstance(source, Response):
        return source
    if request.method == "DELETE":
        if not delete_journey(source, journey_id):
            return jsonify({"error": "旅程不存在"}), 404
        return jsonify({"ok": True, "message": "旅程记录已移除；原始照片没有删除"})
    if not update_journey(source, journey_id, data):
        return jsonify({"error": "没有可保存的内容，或旅程不存在"}), 400
    return jsonify({"ok": True, "journey": get_journey(source, journey_id)})


@journal_bp.route("/api/journey/<journey_id>/entries", methods=["POST"])
def api_journey_entries(journey_id: str):
    data = request.get_json(silent=True) or {}
    source = _source_from_payload(data)
    if isinstance(source, Response):
        return source
    try:
        entry = add_entry(
            source,
            journey_id,
            {
                "lat": data.get("lat"),
                "lng": data.get("lng"),
                "caption": data.get("caption", ""),
                "timestamp": data.get("timestamp") or None,
                "kind": "manual",
            },
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if not entry:
        return jsonify({"error": "旅程不存在"}), 404
    return jsonify({"ok": True, "entry": entry}), 201


@journal_bp.route("/api/journey/<journey_id>/entries/<entry_id>", methods=["PATCH", "DELETE"])
def api_journey_entry(journey_id: str, entry_id: str):
    data = request.get_json(silent=True) or {}
    source = _source_from_payload(data)
    if isinstance(source, Response):
        return source
    if request.method == "DELETE":
        if not delete_entry(source, journey_id, entry_id):
            return jsonify({"error": "注记不存在"}), 404
        return jsonify({"ok": True})
    try:
        entry = update_entry(source, journey_id, entry_id, data)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if not entry:
        return jsonify({"error": "注记不存在"}), 404
    return jsonify({"ok": True, "entry": entry})


@journal_bp.route("/api/journey/<journey_id>/photo/<entry_id>")
def journey_photo(journey_id: str, entry_id: str):
    source = _required_source()
    if isinstance(source, Response):
        return source
    entry = get_entry(source, journey_id, entry_id)
    if not entry:
        return Response("照片不存在", status=404)
    photo = resolve_photo_path(source, entry)
    if not photo:
        return Response("照片路径不可用", status=404)
    variant = request.args.get("variant", "thumb")
    try:
        preview = cached_preview(photo, Path(current_app.config["THUMBNAIL_CACHE_DIR"]), variant)
    except PreviewTooLargeError as exc:
        logger.warning("照片尺寸超过安全预览预算 %s: %s", photo, exc)
        return Response("照片尺寸过大，暂时无法安全生成预览；原图没有受到影响", status=415)
    except Exception:
        logger.exception("照片预览生成失败: %s", photo)
        return Response("此照片暂时无法预览", status=415)
    return send_file(preview, mimetype="image/jpeg", conditional=True, max_age=86_400)


@journal_bp.route("/photo")
def legacy_serve_photo():
    """旧版任意路径照片接口已停用，避免本地文件被 URL 直接读取。"""
    return Response("旧照片链接已停用，请重新打开旅程地图", status=410)


def _state_file() -> Path:
    return Path(current_app.config["LIBRARY_STATE_FILE"])


def _legacy_map_source(session_id: str) -> Path | None:
    if not _LEGACY_SESSION_RE.fullmatch(session_id):
        return None
    try:
        root = _MAP_DIR.resolve(strict=True)
        candidate = root / f"map_{session_id}.html"
        if candidate.is_symlink() or getattr(candidate, "is_junction", lambda: False)():
            return None
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(root)
    except (OSError, RuntimeError, ValueError):
        return None
    return resolved if resolved.is_file() and resolved.parent == root else None


def _legacy_map_cache_dir() -> Path:
    return Path(current_app.config["DATA_DIR"]) / "legacy_map_cache"


def _legacy_index_target(session_id: str, legacy_source: Path) -> tuple[Path, str] | None:
    """优先把旧的 ``journey_id_random`` 会话接回现有资料库索引。"""

    journey_id = session_id.split("_", 1)[0]
    if not re.fullmatch(r"[A-Za-z0-9-]{4,64}", journey_id):
        return None

    candidates: list[Path | str] = []
    has_explicit_source = "source" in request.args
    if has_explicit_source:
        # 显式 source 是请求边界：无效、空白或找不到当前 journey 时都不能
        # 再去 active/recent 或旧 HTML 内的绝对路径中碰运气。
        requested = request.args.get("source", "").strip()
        if not requested:
            return None
        candidates.append(requested)
    else:
        selected = choose_source(_state_file())
        if selected is not None:
            candidates.append(selected)
        candidates.extend(valid_recent_sources(_state_file()))

    # 旧直链版 HTML 保留了绝对照片路径。把请求快照也放进统一的按大小
    # 排序，避免一个旧链接恰好指向 28 MB 快照时，先于数百 KB 的等价
    # 快照读取（历史数据中两个大副本合计约 59 MB）。
    if has_explicit_source:
        raw_archives = []
    else:
        try:
            raw_archives = [legacy_source, *_MAP_DIR.glob(f"map_{journey_id}_*.html")]
        except OSError:
            raw_archives = [legacy_source]

    archive_candidates: list[tuple[int, str, Path]] = []
    seen_archives: set[str] = set()
    for archive in raw_archives:
        safe_archive = _safe_legacy_archive(archive)
        if safe_archive is None:
            continue
        identity = str(safe_archive).casefold()
        if identity in seen_archives:
            continue
        seen_archives.add(identity)
        try:
            archive_candidates.append((safe_archive.stat().st_size, safe_archive.name, safe_archive))
        except OSError:
            continue

    for _, _, safe_archive in sorted(archive_candidates):
        for photo in extract_legacy_photo_paths(safe_archive, limit=4):
            if not photo.is_absolute():
                continue
            for parent in photo.parents:
                if (parent / INDEX_FILENAME).is_file():
                    candidates.append(parent)
                    break

    seen: set[str] = set()
    for raw in candidates:
        try:
            root = Path(raw).expanduser().resolve(strict=True)
        except (OSError, RuntimeError, ValueError):
            continue
        identity = str(root).casefold()
        if identity in seen or not root.is_dir() or not (root / INDEX_FILENAME).is_file():
            continue
        seen.add(identity)
        if get_journey(root, journey_id):
            return root, journey_id
    return None


def _safe_legacy_archive(candidate: Path) -> Path | None:
    try:
        root = _MAP_DIR.resolve(strict=True)
        path = Path(candidate)
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            return None
        resolved = path.resolve(strict=True)
        resolved.relative_to(root)
    except (OSError, RuntimeError, ValueError):
        return None
    return resolved if resolved.is_file() and resolved.parent == root else None


def _picker_initial_directory(raw: str) -> Path | None:
    if raw:
        try:
            candidate = Path(raw).expanduser().resolve()
            if candidate.is_dir():
                return candidate
        except (OSError, RuntimeError):
            pass
    return choose_source(_state_file())


def _is_loopback_picker_request() -> bool:
    """确认请求连接、Host 以及可用的来源头都来自本机回环地址。"""

    host = urlsplit(f"//{request.host}").hostname
    if not _is_loopback_address(host) or not _is_loopback_address(request.remote_addr):
        return False
    for header in ("Origin", "Referer"):
        value = request.headers.get(header)
        if value and not _is_loopback_address(urlsplit(value).hostname):
            return False
    return True


def _is_loopback_address(value: str | None) -> bool:
    if not value:
        return False
    candidate = value.strip().lower().split("%", 1)[0]
    if candidate == "localhost":
        return True
    try:
        address = ip_address(candidate)
    except ValueError:
        return False
    if address.is_loopback:
        return True
    mapped = getattr(address, "ipv4_mapped", None)
    return bool(mapped and mapped.is_loopback)


def _choose_request_source() -> Path | None:
    source = choose_source(_state_file(), request.args.get("source"))
    if source:
        remember_source(_state_file(), source)
    return source


def _required_source() -> Path | Response:
    source = _choose_request_source()
    if source is None:
        return Response("尚未选择照片资料库", status=400)
    return source


def _source_from_payload(data: dict) -> Path | Response:
    has_payload_source = isinstance(data, dict) and "source" in data
    has_query_source = "source" in request.args
    if has_payload_source:
        raw = data.get("source")
    elif has_query_source:
        raw = request.args.get("source")
    else:
        raw = None

    # ``None`` only means "not supplied" when neither request container has a
    # source key.  Explicit null/empty/non-string values are invalid and must
    # not reopen the active library.
    if (has_payload_source or has_query_source) and (not isinstance(raw, str) or not raw.strip()):
        return Response("照片资料库不可用", status=400)
    source = choose_source(_state_file(), raw.strip() if isinstance(raw, str) else None)
    if source is None:
        return Response("照片资料库不可用", status=400)
    remember_source(_state_file(), source)
    return source


def _photo_entries(files: list[Path], root: Path) -> list[dict]:
    entries: list[dict] = []
    for photo in files:
        gps = extract_gps(photo)
        timestamp = gps.get("time") if gps else extract_timestamp(photo)
        entries.append(
            {
                "path": photo.relative_to(root).as_posix(),
                "lat": gps.get("lat") if gps else None,
                "lng": gps.get("lng") if gps else None,
                "timestamp": timestamp.isoformat() if timestamp else None,
            }
        )
    return entries


def _extract_zip_images(stream, destination: Path) -> list[Path]:
    extracted: list[Path] = []
    with zipfile.ZipFile(stream) as archive:
        members = [member for member in archive.infolist() if not member.is_dir()]
        if len(members) > int(current_app.config["MAX_ZIP_FILES"]):
            raise ValueError("压缩包内文件过多")
        total_size = sum(member.file_size for member in members)
        if total_size > int(current_app.config["MAX_ZIP_UNCOMPRESSED"]):
            raise ValueError("压缩包解压后体积过大")
        for member in members:
            original_name = Path(member.filename.replace("\\", "/")).name
            suffix = Path(original_name).suffix.lower()
            if suffix not in SUPPORTED_EXTENSIONS:
                continue
            safe_name = secure_filename(original_name) or f"photo{suffix}"
            target = destination / f"{uuid.uuid4().hex[:8]}_{safe_name}"
            with archive.open(member) as source, target.open("wb") as output:
                shutil.copyfileobj(source, output, length=1024 * 1024)
            extracted.append(target)
    return extracted


def _resolve_group_target(source: Path, relative: str) -> Path | None:
    try:
        candidate = (source / relative).resolve()
        candidate.relative_to(source)
    except (OSError, ValueError):
        return None
    return candidate if candidate.exists() else None


def _collect_group_files(source: Path, group: dict) -> list[Path]:
    """收集单个扫描分组，并真正执行预览页中的嵌套排除项。"""
    excluded_roots: list[Path] = []
    for relative in group.get("excluded", []):
        target = _resolve_group_target(source, str(relative))
        if target is not None:
            excluded_roots.append(target)

    files: list[Path] = []
    seen: set[str] = set()
    for relative in group.get("paths", []):
        target = _resolve_group_target(source, str(relative))
        if target is None:
            logger.warning("已跳过越界或不存在的导入路径: %s", relative)
            continue
        candidates = collect_photos(target) if target.is_dir() else [target]
        for photo in candidates:
            if photo.suffix.lower() not in SUPPORTED_EXTENSIONS:
                continue
            resolved = photo.resolve()
            if any(_path_is_within(resolved, excluded) for excluded in excluded_roots):
                continue
            identity = str(resolved).casefold()
            if identity not in seen:
                seen.add(identity)
                files.append(photo)
    return files


def _path_is_within(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def _prune_progress() -> None:
    if len(_import_progress) < 100:
        return
    finished = sorted(
        ((key, value) for key, value in _import_progress.items() if value.get("status") != "running"),
        key=lambda item: item[1].get("created_at", 0),
    )
    for key, _ in finished[:50]:
        _import_progress.pop(key, None)
