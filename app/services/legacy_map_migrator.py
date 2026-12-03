"""把旧式内嵌 base64 的静态地图按需重建为轻量只读地图。

旧 HTML 永远只读打开；迁移结果与清单写入独立缓存目录。解析器逐行读取并
主动跳过 base64 行，不会把整份二三十 MB 的文档或图片数据载入内存。
"""
from __future__ import annotations

import html
import hashlib
import json
import math
import os
import re
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from app.services.coordinate import gcj02_to_wgs84
from app.services.map_generator import generate_map_html


CACHE_VERSION = 3
MAX_SOURCE_BYTES = 512 * 1024 * 1024
MAX_LINE_BYTES = 256 * 1024
MAX_POINTS = 20_000
MAX_CACHE_BYTES = 8 * 1024 * 1024

_migration_lock = threading.RLock()
_number = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
_title_re = re.compile(r"<title>\s*(?P<title>[^<]{1,300})\s*</title>", re.IGNORECASE)
_leaflet_marker_re = re.compile(
    rf"\bvar\s+(?P<name>(?:m|marker)(?P<index>\d+))\s*=\s*L\.marker\s*\(\s*"
    rf"\[\s*(?P<lat>{_number})\s*,\s*(?P<lng>{_number})\s*\]"
)
_amap_marker_re = re.compile(r"\bvar\s+(?P<name>marker(?P<index>\d+))\s*=\s*new\s+AMap\.Marker")
_amap_position_re = re.compile(rf"\bposition\s*:\s*\[\s*(?P<lng>{_number})\s*,\s*(?P<lat>{_number})\s*\]")
_marker_title_re = re.compile(r"\btitle\s*:\s*(?P<quote>['\"])(?P<value>.*?)(?P=quote)")
_legacy_photo_re = re.compile(r"/journal/photo\?src=(?P<path>[^'\"\\]{1,4096})")


class LegacyMapMigrationError(RuntimeError):
    """旧地图无法安全迁移时返回给路由层的可说明错误。"""


@dataclass(frozen=True)
class ParsedLegacyMap:
    title: str
    points: list[dict]
    source_sha256: str
    source_size: int
    source_mtime_ns: int
    source_ctime_ns: int


@dataclass(frozen=True)
class LegacyMapMigration:
    output_path: Path
    title: str
    point_count: int
    source_size: int
    cached: bool


def parse_legacy_map(
    source_path: Path,
    *,
    expected_signature: tuple[int, int, int] | None = None,
) -> ParsedLegacyMap:
    """流式提取旧 Leaflet/高德地图中的标题、坐标和拍摄时间。"""

    source = Path(source_path)
    try:
        stat = source.stat()
    except OSError as exc:
        raise LegacyMapMigrationError("旧地图文件不存在或当前不可读取") from exc
    if not source.is_file():
        raise LegacyMapMigrationError("旧地图文件不存在或当前不可读取")
    if stat.st_size > MAX_SOURCE_BYTES:
        raise LegacyMapMigrationError("旧地图文件过大，已停止自动迁移以保护内存")
    if expected_signature is not None and _stat_signature(stat) != expected_signature:
        raise LegacyMapMigrationError("旧地图在迁移开始前发生变化，已停止读取")

    page_title = "历史旅程"
    points: list[dict] = []
    seen_names: set[str] = set()
    pending: dict | None = None
    pending_amap: dict | None = None
    source_hash = hashlib.sha256()
    source_signature = _stat_signature(stat)

    try:
        for line in _iter_safe_lines(source, digest=source_hash, expected_signature=source_signature):
            stripped = line.lstrip()
            if stripped.startswith("//") or stripped.startswith("<!--"):
                continue

            if page_title == "历史旅程":
                title_match = _title_re.search(line)
                if title_match:
                    page_title = _clean_page_title(title_match.group("title"))

            marker_match = _leaflet_marker_re.search(line)
            if marker_match:
                pending = _append_point(
                    points,
                    seen_names,
                    marker_match.group("name"),
                    marker_match.group("lat"),
                    marker_match.group("lng"),
                )
                pending_amap = None
            else:
                amap_match = _amap_marker_re.search(line)
                if amap_match:
                    pending_amap = {"name": amap_match.group("name")}
                    pending = None
                elif pending_amap:
                    position_match = _amap_position_re.search(line)
                    if position_match:
                        pending = _append_point(
                            points,
                            seen_names,
                            pending_amap["name"],
                            position_match.group("lat"),
                            position_match.group("lng"),
                        )
                        if pending is not None:
                            pending["lat"], pending["lng"] = gcj02_to_wgs84(
                                pending["lat"], pending["lng"]
                            )

            title_property = _marker_title_re.search(line)
            if pending is not None and title_property:
                pending["time"] = _normalise_time(title_property.group("value"))
                pending = None

            if len(points) > MAX_POINTS:
                raise LegacyMapMigrationError("旧地图中的足迹数量过多，已停止自动迁移")
    except LegacyMapMigrationError:
        raise
    except OSError as exc:
        raise LegacyMapMigrationError("读取旧地图时发生错误，原始文件仍保持不变") from exc

    if not points:
        raise LegacyMapMigrationError("没有从旧地图中恢复出有效坐标，原始文件仍可下载备份")
    return ParsedLegacyMap(
        title=page_title,
        points=points,
        source_sha256=source_hash.hexdigest(),
        source_size=stat.st_size,
        source_mtime_ns=stat.st_mtime_ns,
        source_ctime_ns=stat.st_ctime_ns,
    )


def extract_legacy_photo_paths(source_path: Path, *, limit: int = 8) -> list[Path]:
    """从旧直链地图中提取少量照片路径，用于寻找已有资料库索引。

    图片载荷不会被解码；内嵌 base64 行与超长行会直接跳过。返回值仅是
    候选路径，调用方仍须验证资料库索引和旅程 ID。
    """

    if limit <= 0:
        return []
    source = Path(source_path)
    try:
        stat = source.stat()
    except OSError:
        return []
    if not source.is_file() or stat.st_size > MAX_SOURCE_BYTES:
        return []

    found: list[Path] = []
    try:
        for line in _iter_safe_lines(source):
            for match in _legacy_photo_re.finditer(line):
                raw = html.unescape(match.group("path")).strip()
                if raw:
                    found.append(Path(raw))
                if len(found) >= limit:
                    return found
    except (OSError, LegacyMapMigrationError):
        return []
    return found


def ensure_lightweight_legacy_map(source_path: Path, cache_dir: Path) -> LegacyMapMigration:
    """返回与源文件版本匹配的轻量缓存；必要时安全重建。"""

    source = Path(source_path).resolve()
    cache_root = Path(cache_dir)
    output_path = cache_root / source.name
    manifest_path = cache_root / f"{source.stem}.json"

    try:
        source_stat = source.stat()
    except OSError as exc:
        raise LegacyMapMigrationError("旧地图文件不存在或当前不可读取") from exc

    with _migration_lock:
        manifest = _load_manifest(manifest_path)
        if _manifest_matches_source_stat(manifest, source_stat):
            source_sha256 = _hash_file_stable(source, _stat_signature(source_stat))
        else:
            source_sha256 = ""
        if _cache_matches(manifest, output_path, source_stat, source_sha256):
            return LegacyMapMigration(
                output_path=output_path,
                title=str(manifest["title"]),
                point_count=int(manifest["point_count"]),
                source_size=source_stat.st_size,
                cached=True,
            )

        parsed = parse_legacy_map(source, expected_signature=_stat_signature(source_stat))
        if _stat_signature(source_stat) != (
            parsed.source_size,
            parsed.source_mtime_ns,
            parsed.source_ctime_ns,
        ):
            raise LegacyMapMigrationError("旧地图在迁移期间发生变化，已停止写入以保护原始文件")
        if source_sha256 and parsed.source_sha256 != source_sha256:
            raise LegacyMapMigrationError("旧地图在迁移期间发生变化，已停止写入以保护原始文件")
        document = generate_map_html(parsed.points, title=parsed.title)
        if "data:image" in document or ";base64," in document:
            raise LegacyMapMigrationError("轻量地图生成失败：检测到不应写入的内嵌图片")
        document_bytes = document.encode("utf-8")
        if len(document_bytes) > MAX_CACHE_BYTES:
            raise LegacyMapMigrationError("恢复出的足迹过多，轻量地图仍然过大，已停止写入")

        cache_root.mkdir(parents=True, exist_ok=True)
        _atomic_write_text(output_path, document)
        output_stat = output_path.stat()
        output_sha256 = hashlib.sha256(document_bytes).hexdigest()
        if output_stat.st_size != len(document_bytes) or _hash_file_stable(
            output_path, _stat_signature(output_stat)
        ) != output_sha256:
            raise LegacyMapMigrationError("轻量地图缓存校验失败，原始文件没有改动")
        new_manifest = {
            "version": CACHE_VERSION,
            "source_name": source.name,
            "source_size": source_stat.st_size,
            "source_mtime_ns": source_stat.st_mtime_ns,
            "source_sha256": parsed.source_sha256,
            "title": parsed.title,
            "point_count": len(parsed.points),
            "embedded_images": False,
            "output_size": len(document_bytes),
            "output_sha256": output_sha256,
        }
        _atomic_write_text(manifest_path, json.dumps(new_manifest, ensure_ascii=False, indent=2))
        return LegacyMapMigration(
            output_path=output_path,
            title=parsed.title,
            point_count=len(parsed.points),
            source_size=source_stat.st_size,
            cached=False,
        )


def _iter_safe_lines(
    source: Path,
    *,
    digest: "hashlib._Hash | None" = None,
    expected_signature: tuple[int, int, int] | None = None,
):
    try:
        initial_path_stat = source.stat()
    except OSError as exc:
        raise LegacyMapMigrationError("旧地图在迁移开始前变得不可读取，已停止读取") from exc
    initial_path_signature = _stat_signature(initial_path_stat)
    if expected_signature is not None and initial_path_signature != expected_signature:
        raise LegacyMapMigrationError("旧地图在迁移开始前发生变化，已停止读取")

    with source.open("rb") as handle:
        initial_handle_stat = os.fstat(handle.fileno())
        initial_handle_signature = _stat_signature(initial_handle_stat)
        if not _same_path_and_handle_state(initial_path_stat, initial_handle_stat):
            raise LegacyMapMigrationError("旧地图在迁移开始前发生变化，已停止读取")
        while True:
            raw = handle.readline(MAX_LINE_BYTES + 1)
            if not raw:
                break
            if digest is not None:
                digest.update(raw)
            if len(raw) > MAX_LINE_BYTES:
                while raw and not raw.endswith((b"\n", b"\r")):
                    raw = handle.readline(MAX_LINE_BYTES + 1)
                    if digest is not None:
                        digest.update(raw)
                continue
            if b"base64," in raw:
                continue
            yield raw.decode("utf-8", errors="replace")
        final_handle_stat = os.fstat(handle.fileno())
        final_handle_signature = _stat_signature(final_handle_stat)
    try:
        final_path_stat = source.stat()
        final_path_signature = _stat_signature(final_path_stat)
    except OSError as exc:
        raise LegacyMapMigrationError("旧地图在迁移期间变得不可读取，已停止写入") from exc
    if (
        initial_handle_signature != final_handle_signature
        or not _same_file_identity(initial_handle_stat, final_handle_stat)
        or initial_path_signature != final_path_signature
        or not _same_file_identity(initial_path_stat, final_path_stat)
    ):
        raise LegacyMapMigrationError("旧地图在迁移期间发生变化，已停止写入以保护原始文件")


def _append_point(points: list[dict], seen_names: set[str], name: str, raw_lat: str, raw_lng: str) -> dict | None:
    if name in seen_names:
        return None
    try:
        lat, lng = float(raw_lat), float(raw_lng)
    except ValueError:
        return None
    if not (math.isfinite(lat) and math.isfinite(lng) and -90 <= lat <= 90 and -180 <= lng <= 180):
        return None
    seen_names.add(name)
    point = {
        "id": f"legacy-{len(points) + 1}",
        "lat": lat,
        "lng": lng,
        "time": None,
        "caption": "历史足迹 · 原图保留在只读备份中",
        "kind": "photo",
    }
    points.append(point)
    return point


def _normalise_time(raw: str) -> str:
    value = html.unescape(raw).strip()
    for format_string in (
        "%Y年%m月%d日 %H:%M:%S",
        "%Y年%m月%d日 %H:%M",
        "%Y-%m-%d %H:%M:%S",
        "%Y:%m:%d %H:%M:%S",
    ):
        try:
            return datetime.strptime(value, format_string).isoformat()
        except ValueError:
            continue
    return value[:120]


def _clean_page_title(raw: str) -> str:
    title = html.unescape(raw).strip()
    for suffix in ("— Luminaire Journeys", "- Luminaire Journeys", "· Luminaire Journeys"):
        if title.endswith(suffix):
            title = title[: -len(suffix)].rstrip()
    return title[:120] or "历史旅程"


def _load_manifest(path: Path) -> dict:
    try:
        if path.stat().st_size > 128 * 1024:
            return {}
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}


def _manifest_matches_source_stat(manifest: dict, source_stat: os.stat_result) -> bool:
    return (
        manifest.get("version") == CACHE_VERSION
        and manifest.get("source_size") == source_stat.st_size
        and manifest.get("source_mtime_ns") == source_stat.st_mtime_ns
        and isinstance(manifest.get("source_sha256"), str)
        and len(manifest["source_sha256"]) == 64
    )


def _cache_matches(
    manifest: dict,
    output_path: Path,
    source_stat: os.stat_result,
    source_sha256: str,
) -> bool:
    if not output_path.is_file() or not _manifest_matches_source_stat(manifest, source_stat):
        return False
    if manifest.get("source_sha256") != source_sha256:
        return False
    if not isinstance(manifest.get("title"), str) or not manifest["title"]:
        return False
    point_count = manifest.get("point_count")
    if not isinstance(point_count, int) or not 0 < point_count <= MAX_POINTS:
        return False
    output_size = manifest.get("output_size")
    output_sha256 = manifest.get("output_sha256")
    if not isinstance(output_size, int) or not 0 < output_size <= MAX_CACHE_BYTES:
        return False
    if not isinstance(output_sha256, str) or len(output_sha256) != 64:
        return False
    try:
        output_stat = output_path.stat()
        if output_stat.st_size != output_size:
            return False
        return _hash_file_stable(output_path, _stat_signature(output_stat)) == output_sha256
    except (OSError, LegacyMapMigrationError):
        return False


def _stat_signature(stat: os.stat_result) -> tuple[int, int, int]:
    return stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _same_file_identity(first: os.stat_result, second: os.stat_result) -> bool:
    """在平台提供稳定文件标识时，拒绝读取期间的路径替换。"""

    first_identity = (getattr(first, "st_dev", 0), getattr(first, "st_ino", 0))
    second_identity = (getattr(second, "st_dev", 0), getattr(second, "st_ino", 0))
    if 0 in first_identity or 0 in second_identity:
        return True
    return first_identity == second_identity


def _same_path_and_handle_state(path_stat: os.stat_result, handle_stat: os.stat_result) -> bool:
    """比较同一文件的路径/句柄状态，并兼容 Windows 的 ctime 语义差异。"""

    if not _same_file_identity(path_stat, handle_stat):
        return False
    if path_stat.st_size != handle_stat.st_size or path_stat.st_mtime_ns != handle_stat.st_mtime_ns:
        return False
    # Windows 的 path.stat() 与 fstat() 可能分别报告创建/元数据时间，且差值
    # 会随打开时机增长；它们不能跨 API 比较。路径前后、句柄前后仍各自精确
    # 校验 ctime，因此这里忽略它不会放宽读取期间的变更检测。
    return os.name == "nt" or path_stat.st_ctime_ns == handle_stat.st_ctime_ns


def _hash_file_stable(path: Path, expected_signature: tuple[int, int, int]) -> str:
    digest = hashlib.sha256()
    try:
        initial_path_stat = Path(path).stat()
        initial_path_signature = _stat_signature(initial_path_stat)
        if initial_path_signature != expected_signature:
            raise LegacyMapMigrationError("文件在校验开始前发生变化")
        with Path(path).open("rb") as handle:
            initial_handle_stat = os.fstat(handle.fileno())
            initial_handle_signature = _stat_signature(initial_handle_stat)
            if not _same_path_and_handle_state(initial_path_stat, initial_handle_stat):
                raise LegacyMapMigrationError("文件在校验开始前发生变化")
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
            final_handle_stat = os.fstat(handle.fileno())
            final_handle_signature = _stat_signature(final_handle_stat)
        final_path_stat = Path(path).stat()
        final_path_signature = _stat_signature(final_path_stat)
    except OSError as exc:
        raise LegacyMapMigrationError("校验文件完整性时发生错误") from exc
    if (
        initial_handle_signature != final_handle_signature
        or not _same_file_identity(initial_handle_stat, final_handle_stat)
        or initial_path_signature != final_path_signature
        or not _same_file_identity(initial_path_stat, final_path_stat)
    ):
        raise LegacyMapMigrationError("文件在校验期间发生变化")
    return digest.hexdigest()


def _atomic_write_text(path: Path, value: str) -> None:
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(value)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except OSError as exc:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise LegacyMapMigrationError("无法写入轻量地图缓存，原始文件没有改动") from exc
