from pathlib import Path

import pillow_heif
import pytest
from PIL import Image, JpegImagePlugin

from app.services import thumbnail_service
from app.services.thumbnail_service import PreviewTooLargeError, cached_preview


def test_preview_is_cached_as_browser_friendly_jpeg(tmp_path: Path):
    original = tmp_path / "portrait.png"
    Image.new("RGBA", (900, 1200), (120, 90, 70, 180)).save(original)
    cache = tmp_path / "cache"

    preview = cached_preview(original, cache, "thumb")
    second = cached_preview(original, cache, "thumb")

    assert preview == second
    with Image.open(preview) as image:
        assert image.format == "JPEG"
        assert image.mode == "RGB"
        assert image.width <= 520
        assert image.height <= 390


def test_large_jpeg_uses_decoder_reduction_and_keeps_exif_orientation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    original = tmp_path / "rotated.jpg"
    exif = Image.Exif()
    exif[274] = 6
    Image.new("RGB", (1600, 1200), (90, 120, 150)).save(original, exif=exif)

    monkeypatch.setattr(thumbnail_service, "MAX_FULL_DECODE_PIXELS", 1_000_000)
    draft_calls: list[tuple[str | None, tuple[int, int] | None]] = []
    real_draft = JpegImagePlugin.JpegImageFile.draft

    def recording_draft(self, mode, size):
        draft_calls.append((mode, size))
        return real_draft(self, mode, size)

    monkeypatch.setattr(JpegImagePlugin.JpegImageFile, "draft", recording_draft)

    preview = cached_preview(original, tmp_path / "cache", "thumb")

    assert draft_calls[0] == ("RGB", (520, 390))
    with Image.open(preview) as image:
        assert image.width < image.height
        assert image.width <= 520
        assert image.height <= 390


def test_png_above_full_decode_budget_fails_without_cache_artifact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    original = tmp_path / "large.png"
    Image.new("RGB", (1000, 800), (20, 40, 60)).save(original)
    cache = tmp_path / "cache"
    monkeypatch.setattr(thumbnail_service, "MAX_FULL_DECODE_PIXELS", 500_000)

    with pytest.raises(PreviewTooLargeError, match="需要完整解码"):
        cached_preview(original, cache, "thumb")

    assert not list(cache.rglob("*.jpg"))
    assert not list(cache.rglob("*.tmp"))


def test_hard_pixel_limit_rejects_jpeg_before_draft(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    original = tmp_path / "too-large.jpg"
    Image.new("RGB", (900, 700), (30, 50, 70)).save(original)
    monkeypatch.setattr(thumbnail_service, "MAX_SOURCE_PIXELS", 500_000)

    with pytest.raises(PreviewTooLargeError, match="超过安全预览上限"):
        cached_preview(original, tmp_path / "cache", "thumb")


def test_heic_remains_supported_and_obeys_full_decode_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    original = tmp_path / "photo.heic"
    source = Image.new("RGB", (640, 480), (100, 130, 160))
    pillow_heif.from_pillow(source).save(original)

    preview = cached_preview(original, tmp_path / "normal-cache", "thumb")
    with Image.open(preview) as image:
        assert image.format == "JPEG"
        assert image.size == (520, 390)

    monkeypatch.setattr(thumbnail_service, "MAX_FULL_DECODE_PIXELS", 200_000)
    with pytest.raises(PreviewTooLargeError, match="需要完整解码"):
        cached_preview(original, tmp_path / "limited-cache", "preview")
