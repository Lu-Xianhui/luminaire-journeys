"""浏览器友好的本地照片预览缓存（包括 HEIC）。"""
from __future__ import annotations

import hashlib
import logging
import threading
import warnings
from pathlib import Path

import pillow_heif
from PIL import Image, ImageOps

pillow_heif.register_heif_opener()
logger = logging.getLogger(__name__)
_cache_lock = threading.RLock()

PREVIEW_SIZES = {
    "thumb": (520, 390),
    "preview": (1800, 1350),
}

# Keep full-image decoding bounded.  JPEG can ask libjpeg to reduce while it
# decodes; HEIF/PNG/WebP currently cannot do that reliably through Pillow, so
# sources above the full-decode budget fail predictably instead of risking an
# out-of-memory process termination.  The hard ceiling also bounds malicious
# dimensions even for formats with decoder-assisted reduction.
MAX_FULL_DECODE_PIXELS = 50_000_000
MAX_SOURCE_PIXELS = 120_000_000
MAX_SOURCE_EDGE = 65_535
_DRAFT_FORMATS = {"JPEG", "MPO"}


class PreviewTooLargeError(ValueError):
    """The source cannot be decoded within the preview memory budget."""


def _pixel_count(size: tuple[int, int]) -> int:
    width, height = size
    return width * height


def _prepare_for_bounded_decode(image: Image.Image, target: tuple[int, int]) -> None:
    """Validate dimensions and use decoder-level JPEG reduction when needed."""
    width, height = image.size
    pixels = _pixel_count(image.size)
    if width <= 0 or height <= 0:
        raise PreviewTooLargeError("图片尺寸无效，无法生成预览")
    if width > MAX_SOURCE_EDGE or height > MAX_SOURCE_EDGE or pixels > MAX_SOURCE_PIXELS:
        raise PreviewTooLargeError(
            f"图片尺寸 {width}×{height} 超过安全预览上限"
        )

    if pixels <= MAX_FULL_DECODE_PIXELS:
        return
    if image.format not in _DRAFT_FORMATS:
        raise PreviewTooLargeError(
            f"图片尺寸 {width}×{height} 需要完整解码，超过安全预览上限"
        )

    # JPEG draft() changes the decoder configuration before load(), avoiding a
    # full-resolution pixel buffer.  It only supports power-of-two reductions.
    image.draft("RGB", target)
    if _pixel_count(image.size) > MAX_FULL_DECODE_PIXELS:
        raise PreviewTooLargeError(
            f"图片尺寸 {width}×{height} 无法安全降采样生成预览"
        )


def _open_image(image_path: Path) -> Image.Image:
    """Open headers under our local limits without changing Pillow globals."""
    try:
        with warnings.catch_warnings():
            # Pillow's warning threshold is global and lower than our hard
            # limit.  We immediately apply our own bounds before any load().
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            return Image.open(image_path)
    except Image.DecompressionBombError as exc:
        raise PreviewTooLargeError("图片像素规模超过安全预览上限") from exc


def cached_preview(image_path: Path, cache_dir: Path, variant: str = "thumb") -> Path:
    """生成 JPEG 缓存；原图始终以只读方式打开。"""
    image_path = Path(image_path).resolve()
    cache_dir = Path(cache_dir)
    size = PREVIEW_SIZES.get(variant, PREVIEW_SIZES["thumb"])
    stat = image_path.stat()
    identity = f"{image_path}|{stat.st_size}|{stat.st_mtime_ns}|{variant}".encode("utf-8")
    digest = hashlib.sha256(identity).hexdigest()
    output = cache_dir / digest[:2] / f"{digest}.jpg"

    with _cache_lock:
        if output.exists() and output.stat().st_size > 0:
            return output
        output.parent.mkdir(parents=True, exist_ok=True)
        temporary = output.with_suffix(".tmp")
        try:
            with _open_image(image_path) as opened:
                _prepare_for_bounded_decode(opened, size)
                # In-place transposition avoids the full-size copy previously
                # made even for the common EXIF orientation=1 case.
                ImageOps.exif_transpose(opened, in_place=True)
                image = opened
                image.thumbnail(size, Image.Resampling.LANCZOS)
                if image.mode in {"RGBA", "LA"}:
                    background = Image.new("RGB", image.size, "#f4efe5")
                    background.paste(image, mask=image.getchannel("A"))
                    image = background
                elif image.mode != "RGB":
                    image = image.convert("RGB")
                image.save(temporary, format="JPEG", quality=86, optimize=True)
            temporary.replace(output)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise
    return output
