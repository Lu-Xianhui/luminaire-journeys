"""统一 EXIF/GPS 解析器
合并原有 generate_map_core.py、generate_map_core_China.py、api_core.py、share_map_core.py 中
四处独立的 EXIF 解析实现。支持 JPG/JPEG/PNG/HEIC，优雅降级。
"""
import logging
from datetime import datetime
from pathlib import Path
from typing import Optional

import exifread
import piexif
import pillow_heif
from PIL import Image

pillow_heif.register_heif_opener()

logger = logging.getLogger(__name__)

# EXIF 时间戳可能的标签名
_TIME_TAGS = [
    "EXIF DateTimeOriginal",
    "Image DateTime",
    "EXIF DateTimeDigitized",
]


def extract_gps(file_path: Path) -> Optional[dict]:
    """从照片文件中提取 GPS 坐标和时间戳

    Args:
        file_path: 照片文件的 Path 对象

    Returns:
        {'lat': float, 'lng': float, 'time': datetime | None} 或 None（无GPS/解析失败）
    """
    if not file_path.exists():
        logger.warning("文件不存在: %s", file_path)
        return None

    ext = file_path.suffix.lower()

    # 先尝试 exifread（支持更广泛的格式）
    result = _extract_with_exifread(file_path)
    if result:
        return result

    # fallback: piexif
    result = _extract_with_piexif(file_path)
    if result:
        return result

    logger.debug("未提取到 GPS 信息: %s", file_path.name)
    return None


def extract_timestamp(file_path: Path) -> Optional[datetime]:
    """仅提取时间戳（不解析 GPS）"""
    import exifread
    try:
        with open(file_path, "rb") as f:
            tags = exifread.process_file(f, details=False)
        for tag_name in _TIME_TAGS:
            if tag_name in tags:
                return datetime.strptime(str(tags[tag_name]), "%Y:%m:%d %H:%M:%S")
    except Exception:
        pass
    return None


def _extract_with_exifread(file_path: Path) -> Optional[dict]:
    """使用 exifread 库提取 GPS"""
    try:
        with open(file_path, "rb") as f:
            tags = exifread.process_file(f, details=False)

        if "GPS GPSLatitude" not in tags or "GPS GPSLongitude" not in tags:
            return None

        lat = _exifread_to_degrees(tags["GPS GPSLatitude"].values)
        lng = _exifread_to_degrees(tags["GPS GPSLongitude"].values)

        if str(tags.get("GPS GPSLatitudeRef", "N")).upper() != "N":
            lat = -lat
        if str(tags.get("GPS GPSLongitudeRef", "E")).upper() != "E":
            lng = -lng

        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            logger.warning("照片中的 GPS 坐标超出范围: %s", file_path.name)
            return None

        time = None
        for tag_name in _TIME_TAGS:
            if tag_name in tags:
                try:
                    time = datetime.strptime(str(tags[tag_name]), "%Y:%m:%d %H:%M:%S")
                except ValueError:
                    pass
                break

        return {"lat": round(lat, 6), "lng": round(lng, 6), "time": time}
    except Exception as e:
        logger.debug("exifread 解析失败 (%s): %s", file_path.name, e)
        return None


def _extract_with_piexif(file_path: Path) -> Optional[dict]:
    """使用 piexif 库提取 GPS（fallback）"""
    try:
        with Image.open(file_path) as img:
            exif_dict = piexif.load(img.info.get("exif", b""))
        gps = exif_dict.get("GPS", {})

        if piexif.GPSIFD.GPSLatitude not in gps:
            return None

        lat = _piexif_to_degrees(gps[piexif.GPSIFD.GPSLatitude])
        lng = _piexif_to_degrees(gps[piexif.GPSIFD.GPSLongitude])

        lat_ref = gps.get(piexif.GPSIFD.GPSLatitudeRef, b"N")
        if isinstance(lat_ref, bytes):
            lat_ref = lat_ref.decode()
        lng_ref = gps.get(piexif.GPSIFD.GPSLongitudeRef, b"E")
        if isinstance(lng_ref, bytes):
            lng_ref = lng_ref.decode()

        if lat_ref == "S":
            lat = -lat
        if lng_ref == "W":
            lng = -lng

        time = None
        if "Exif" in exif_dict:
            dt = exif_dict["Exif"].get(piexif.ExifIFD.DateTimeOriginal, b"")
            if dt:
                try:
                    time = datetime.strptime(dt.decode(), "%Y:%m:%d %H:%M:%S")
                except (ValueError, UnicodeDecodeError):
                    pass

        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            return None
        return {"lat": round(lat, 6), "lng": round(lng, 6), "time": time}
    except Exception as e:
        logger.debug("piexif 解析失败 (%s): %s", file_path.name, e)
        return None


def _exifread_to_degrees(values) -> float:
    """exifread Ratio 值 → 十进制度数"""
    d = float(values[0].num) / float(values[0].den)
    m = float(values[1].num) / float(values[1].den)
    s = float(values[2].num) / float(values[2].den)
    return d + m / 60.0 + s / 3600.0


def _piexif_to_degrees(values) -> float:
    """piexif 元组值 → 十进制度数"""
    d = float(values[0][0]) / float(values[0][1])
    m = float(values[1][0]) / float(values[1][1])
    s = float(values[2][0]) / float(values[2][1])
    return d + m / 60.0 + s / 3600.0
