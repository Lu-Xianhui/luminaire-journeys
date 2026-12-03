"""文件夹扫描器 — 目录树生成、智能去重、AI/本地分组。"""
import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)


def _fmt_size(size_bytes: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size_bytes < 1024:
            return f"{size_bytes:.0f}{unit}"
        size_bytes /= 1024
    return f"{size_bytes:.1f}TB"


SUPPORTED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp"}
RAW_EXTENSIONS = {".cr2", ".dng", ".nef", ".arw"}
IGNORE_EXTS = {".mov", ".mp4", ".pdf", ".xlsx", ".docx", ".txt"}
PREFERRED_FOLDER_NAMES = {"日志用", "精选", "已整理", "整理后", "journal", "selected"}
DERIVATIVE_FOLDER_NAMES = {
    "converted_jpgs", "converted-jpgs", "converted jpgs", "converted",
    "转为jpg", "转换后的jpg", "jpg转换",
}
EXCLUDED_FOLDER_KEYWORDS = {
    "缓存", "cache", "thumbnail",
}


def generate_tree(root: Path, max_depth: int = 4) -> str:
    """生成目录树文本"""
    lines = [root.name + "/"]
    _seen: set[int] = set()

    def _walk(path: Path, prefix: str, depth: int):
        if depth > max_depth:
            lines.append(f"{prefix}└── ...")
            return
        try:
            real = path.resolve()
            inode = real.stat().st_ino if hasattr(real.stat(), "st_ino") else hash(str(real))
            if inode in _seen:
                lines.append(f"{prefix}└── [symlink loop]")
                return
            _seen.add(inode)
            entries = sorted(path.iterdir(), key=lambda e: (not e.is_dir(), e.name.lower()))
        except PermissionError:
            lines.append(f"{prefix}└── [permission denied]")
            return
        except OSError as e:
            lines.append(f"{prefix}└── [error: {e}]")
            return

        dirs = [e for e in entries if e.is_dir()]
        files = [e for e in entries if e.is_file()]
        photo_count = sum(1 for f in files if f.suffix.lower() in SUPPORTED_EXTENSIONS)
        zip_count = sum(1 for f in files if f.suffix.lower() == ".zip")

        for i, d in enumerate(dirs):
            is_last = (i == len(dirs) - 1) and photo_count == 0 and zip_count == 0
            lines.append(f"{prefix}{'└── ' if is_last else '├── '}{d.name}/")
            _walk(d, prefix + ("    " if is_last else "│   "), depth + 1)

        if photo_count or zip_count:
            parts = []
            if photo_count: parts.append(f"{photo_count} photos")
            if zip_count:
                total_zip_size = sum(f.stat().st_size for f in files if f.suffix.lower() == ".zip")
                parts.append(f"{zip_count} ZIPs ({_fmt_size(total_zip_size)}；请从“收进照片”导入)")
            lines.append(f"{prefix}└── [{', '.join(parts)}]")

    _walk(root, "  ", 0)
    return "\n".join(lines)


def collect_photos(root: Path, progress_callback=None) -> list[Path]:
    """以流式目录遍历收集照片，避免先把数万路径一次性装入内存。"""
    photos: list[Path] = []
    root = Path(root)
    scanned = 0
    try:
        for current, dirs, files in os.walk(root, followlinks=False):
            dirs[:] = sorted(
                d for d in dirs
                if not d.startswith(".") and d.lower() not in {"cache", "thumbnail_cache"}
            )
            for filename in sorted(files):
                scanned += 1
                if progress_callback and scanned % 250 == 0:
                    progress_callback(scanned, None, "collecting")
                if filename.startswith("."):
                    continue
                entry = Path(current) / filename
                if entry.suffix.lower() in SUPPORTED_EXTENSIONS:
                    photos.append(entry)
    except OSError as exc:
        logger.error("扫描失败 %s: %s", root, exc)
    if progress_callback:
        progress_callback(scanned, scanned, "done")
    logger.info("收集: %d 张照片", len(photos))
    return photos


def suggest_groups(root: Path) -> list[dict]:
    """在没有配置 AI 时给出可用的本地分组建议。

    以一级目录为旅程；如果其下存在“日志用/精选”等整理目录，则优先导入
    这些目录。其他含照片的路径仍列在 ``excluded`` 预览中，用户可以恢复，
    不会因旧课程项目里的私人目录命名习惯而静默消失。
    """
    root = Path(root).expanduser().resolve()
    groups: list[dict] = []
    try:
        children = sorted((item for item in root.iterdir() if item.is_dir()), key=lambda p: p.name.lower())
    except OSError as exc:
        logger.warning("无法生成本地分组建议: %s", exc)
        return groups

    for child in children:
        if not _contains_photo(child):
            continue
        if _excluded(child.name):
            groups.append(
                {
                    "name": child.name,
                    "paths": [],
                    "excluded": [_relative_text(child, root)],
                    "reason": "疑似缓存或缩略图目录，暂不导入；可在预览中恢复",
                }
            )
            continue
        preferred = [
            path for path in child.rglob("*")
            if path.is_dir()
            and path.name.lower() in PREFERRED_FOLDER_NAMES
            and _contains_photo(path)
        ]
        selected = _drop_nested(preferred) or [child]
        derivative_folders = [
            path for path in child.rglob("*")
            if path.is_dir()
            and path.name.lower() in DERIVATIVE_FOLDER_NAMES
            and _contains_photo(path)
        ]
        if derivative_folders and not _contains_photo_outside(child, derivative_folders):
            # 有些旧相册只保留了转换后的 JPEG；没有原片可替代时不能默认排空。
            derivative_folders = []
        excluded: list[Path] = list(derivative_folders)
        if preferred:
            try:
                preview_candidates = sorted(
                    (
                        path for path in child.iterdir()
                        if path.is_dir() and _contains_photo(path)
                    ),
                    key=lambda path: path.name.lower(),
                )
            except OSError:
                preview_candidates = []
            excluded.extend(
                path for path in preview_candidates
                if not any(
                    _is_relative_to(path, chosen) or _is_relative_to(chosen, path)
                    for chosen in selected
                )
            )
        excluded = _drop_nested(list(dict.fromkeys(excluded)))
        reason = "优先采用已整理目录；其余候选可在预览中恢复" if preferred else "按一级旅行文件夹分组"
        if derivative_folders:
            reason += "；转换得到的 JPG 副本已暂不导入，可在预览中恢复"
        groups.append(
            {
                "name": child.name,
                "paths": [_relative_text(path, root) for path in selected],
                "excluded": [_relative_text(path, root) for path in excluded],
                "reason": reason,
            }
        )

    root_photos = [item for item in root.iterdir() if item.is_file() and item.suffix.lower() in SUPPORTED_EXTENSIONS]
    if root_photos:
        groups.insert(
            0,
            {"name": root.name, "paths": ["."], "excluded": [], "reason": "根目录中的照片"},
        )
    return groups


def _contains_photo(root: Path) -> bool:
    try:
        for current, dirs, files in os.walk(root, followlinks=False):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            if any(Path(name).suffix.lower() in SUPPORTED_EXTENSIONS for name in files):
                return True
    except OSError:
        return False
    return False


def _contains_photo_outside(root: Path, excluded: list[Path]) -> bool:
    try:
        for current, dirs, files in os.walk(root, followlinks=False):
            current_path = Path(current)
            dirs[:] = [
                name for name in dirs
                if not any(_is_relative_to(current_path / name, blocked) for blocked in excluded)
            ]
            if any(Path(name).suffix.lower() in SUPPORTED_EXTENSIONS for name in files):
                return True
    except OSError:
        return False
    return False


def _excluded(name: str) -> bool:
    lowered = name.lower()
    return any(keyword.lower() in lowered for keyword in EXCLUDED_FOLDER_KEYWORDS)


def _drop_nested(paths: list[Path]) -> list[Path]:
    result: list[Path] = []
    for candidate in sorted(paths, key=lambda item: len(item.parts)):
        if not any(_is_relative_to(candidate, parent) for parent in result):
            result.append(candidate)
    return result


def _is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def _relative_text(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix() or "."
