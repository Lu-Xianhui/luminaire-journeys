"""Technical acceptance checks for bundled regional journal artwork.

The illustrations may either use real transparency or an intentionally opaque
white/warm-white print ground.  A transparency-preview checkerboard and a
solid black export ground are never valid finished assets.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from PIL import Image

from app.services.region_illustration import THEMES


REGION_ASSET_DIR = Path(__file__).parents[1] / "app" / "static" / "img" / "regions"


def _flattened_pixels(image: Image.Image):
    getter = getattr(image, "get_flattened_data", image.getdata)
    return getter()


def _corner_pixels(image: Image.Image) -> list[tuple[int, int, int]]:
    """Sample sizeable corner patches while staying clear of central artwork."""

    rgb = image.convert("RGB")
    width, height = rgb.size
    patch_width = max(12, width // 16)
    patch_height = max(12, height // 16)
    boxes = (
        (0, 0, patch_width, patch_height),
        (width - patch_width, 0, width, patch_height),
        (0, height - patch_height, patch_width, height),
        (width - patch_width, height - patch_height, width, height),
    )
    pixels: list[tuple[int, int, int]] = []
    for box in boxes:
        patch = rgb.crop(box)
        pixels.extend(list(_flattened_pixels(patch))[::4])
    return pixels


def _edge_alpha_fraction(alpha: Image.Image, threshold: int = 8) -> float:
    width, height = alpha.size
    band = max(4, min(width, height) // 50)
    samples: list[int] = []
    samples.extend(_flattened_pixels(alpha.crop((0, 0, width, band))))
    samples.extend(_flattened_pixels(alpha.crop((0, height - band, width, height))))
    samples.extend(_flattened_pixels(alpha.crop((0, band, band, height - band))))
    samples.extend(_flattened_pixels(alpha.crop((width - band, band, width, height - band))))
    return sum(value <= threshold for value in samples) / len(samples)


def _edge_rgb_pixels(image: Image.Image) -> list[tuple[int, int, int]]:
    rgb = image.convert("RGB")
    width, height = rgb.size
    band = max(4, min(width, height) // 50)
    strips = (
        rgb.crop((0, 0, width, band)),
        rgb.crop((0, height - band, width, height)),
        rgb.crop((0, band, band, height - band)),
        rgb.crop((width - band, band, width, height - band)),
    )
    samples: list[tuple[int, int, int]] = []
    for strip in strips:
        samples.extend(list(_flattened_pixels(strip))[::4])
    return samples


def _has_baked_checkerboard(pixels: list[tuple[int, int, int]]) -> bool:
    """Detect the dominant two-tone neutral grid used by transparency previews.

    Quantisation makes the check insensitive to PNG encoder noise.  Requiring
    two well-populated, separated light-neutral tones avoids confusing normal
    paper texture or artwork touching one corner with a checkerboard.
    """

    neutral_light = [
        (red + green + blue) / 3
        for red, green, blue in pixels
        if min(red, green, blue) >= 215 and max(red, green, blue) - min(red, green, blue) <= 18
    ]
    if len(neutral_light) < len(pixels) * 0.8:
        return False
    bins = Counter(int(value) // 8 * 8 for value in neutral_light)
    common = bins.most_common(2)
    if len(common) < 2:
        return False
    (first_tone, first_count), (second_tone, second_count) = common
    total = len(neutral_light)
    return (
        first_count / total >= 0.30
        and second_count / total >= 0.30
        and (first_count + second_count) / total >= 0.85
        and abs(first_tone - second_tone) >= 8
    )


def test_checkerboard_detector_ignores_normal_light_print_texture():
    warm_paper = [(250 - index % 3, 247 - index % 3, 239 - index % 3) for index in range(2_000)]
    checkerboard = [
        (248, 248, 248) if index % 2 else (240, 240, 240)
        for index in range(2_000)
    ]

    assert not _has_baked_checkerboard(warm_paper)
    assert _has_baked_checkerboard(checkerboard)


def test_region_theme_assets_are_complete_and_have_descriptive_metadata():
    declared = {theme.asset_filename for theme in THEMES.values()}
    actual = {
        path.relative_to(REGION_ASSET_DIR.parents[1]).as_posix()
        for path in REGION_ASSET_DIR.glob("region-*.png")
    }

    assert actual == declared
    assert len(actual) == 41
    for key, theme in THEMES.items():
        assert theme.asset_filename == f"img/regions/region-{key}.png"
        assert theme.label.strip()
        assert theme.alt.endswith("手账插画")
        assert len(theme.alt) >= 12
        assert theme.family.strip()


def test_region_assets_have_safe_transparency_or_print_background():
    problems: list[str] = []
    for path in sorted(REGION_ASSET_DIR.glob("region-*.png")):
        try:
            with Image.open(path) as image:
                image.load()
                width, height = image.size
                if image.format != "PNG":
                    problems.append(f"{path.name}: format is {image.format}, expected PNG")
                    continue
                if not (600 <= width <= 2400 and 350 <= height <= 1600 and 1.35 <= width / height <= 2.0):
                    problems.append(f"{path.name}: unexpected dimensions {width}x{height}")
                if not (10_000 <= path.stat().st_size <= 5_000_000):
                    problems.append(f"{path.name}: unusual file size {path.stat().st_size} bytes")

                if "A" in image.getbands() or "transparency" in image.info:
                    alpha = image.convert("RGBA").getchannel("A")
                    minimum, maximum = alpha.getextrema()
                    histogram = alpha.histogram()
                    transparent_fraction = sum(histogram[:9]) / (width * height)
                    if minimum > 8 or maximum < 200 or transparent_fraction < 0.05:
                        problems.append(
                            f"{path.name}: alpha is not meaningful "
                            f"(range={minimum}..{maximum}, transparent={transparent_fraction:.1%})"
                        )
                    if _edge_alpha_fraction(alpha) < 0.70:
                        problems.append(f"{path.name}: transparent artwork does not clear the outer edge")
                    continue

                corners = _corner_pixels(image)
                edges = _edge_rgb_pixels(image)
                dark_fraction = sum(max(pixel) < 55 for pixel in corners) / len(corners)
                dark_edge_fraction = sum(max(pixel) < 55 for pixel in edges) / len(edges)
                light_warm_fraction = sum(
                    red >= 225
                    and green >= 218
                    and blue >= 202
                    and max(red, green, blue) - min(red, green, blue) <= 45
                    for red, green, blue in corners
                ) / len(corners)
                if dark_fraction > 0.05 or dark_edge_fraction > 0.50:
                    problems.append(f"{path.name}: opaque export has a black/dark background")
                elif light_warm_fraction < 0.85:
                    problems.append(f"{path.name}: opaque background is not a light print ground")
                elif _has_baked_checkerboard(corners) or _has_baked_checkerboard(edges):
                    problems.append(f"{path.name}: transparency checkerboard appears baked into the PNG")
        except (OSError, ValueError) as exc:
            problems.append(f"{path.name}: unreadable PNG ({exc})")

    assert not problems, "Region artwork acceptance failed:\n" + "\n".join(problems)
