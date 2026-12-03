import hashlib
import json
import shutil
from pathlib import Path

import pytest

from app.routes import journal as journal_routes
from app.services.coordinate import wgs84_to_gcj02
from app.services.index_manager import add_journey
from app.services.legacy_map_migrator import ensure_lightweight_legacy_map, parse_legacy_map


def _legacy_leaflet_html(image_bytes: int = 0) -> str:
    embedded = "A" * image_bytes
    return f"""<!doctype html>
<html><head><title>旧日京都 — Luminaire Journeys</title></head><body>
<img src="data:image/jpeg;base64,{embedded}">
<script>
var m0 = L.marker([35.0116, 135.7681], {{
  title: "2025年04月02日 08:15",
}});
m0.bindPopup('<img src=\'data:image/jpeg;base64,{embedded}\'>');
var m1 = L.marker([35.0214, 135.7556], {{
  title: "2025年04月02日 09:40",
}});
</script></body></html>"""


def test_stream_parser_skips_embedded_images_and_recovers_points(tmp_path: Path):
    source = tmp_path / "map_old.html"
    source.write_text(_legacy_leaflet_html(300_000), encoding="utf-8")

    parsed = parse_legacy_map(source)

    assert parsed.title == "旧日京都"
    assert len(parsed.points) == 2
    assert parsed.points[0]["lat"] == 35.0116
    assert parsed.points[0]["lng"] == 135.7681
    assert parsed.points[0]["time"] == "2025-04-02T08:15:00"
    assert all("img_url" not in point for point in parsed.points)


def test_parser_supports_legacy_amap_coordinate_order(tmp_path: Path):
    wgs_lat, wgs_lng = 30.2741, 120.1551
    gcj_lat, gcj_lng = wgs84_to_gcj02(wgs_lat, wgs_lng)
    source = tmp_path / "map_china.html"
    source.write_text(
        f"""<title>江南旧页</title><script>
var marker0 = new AMap.Marker({{
  position: [{gcj_lng}, {gcj_lat}],
  title: '2024-06-03 12:30:00'
}});
</script>""",
        encoding="utf-8",
    )

    parsed = parse_legacy_map(source)

    assert parsed.points[0]["lat"] == pytest.approx(wgs_lat, abs=3e-5)
    assert parsed.points[0]["lng"] == pytest.approx(wgs_lng, abs=3e-5)
    assert parsed.points[0]["time"] == "2024-06-03T12:30:00"


def test_migration_is_atomic_cached_and_never_changes_original(tmp_path: Path):
    source = tmp_path / "map_kept.html"
    source.write_text(_legacy_leaflet_html(400_000), encoding="utf-8")
    original = source.read_bytes()
    original_stat = source.stat()
    cache = tmp_path / "cache"

    first = ensure_lightweight_legacy_map(source, cache)
    second = ensure_lightweight_legacy_map(source, cache)

    assert first.cached is False
    assert second.cached is True
    assert first.output_path == second.output_path
    lightweight = first.output_path.read_text(encoding="utf-8")
    assert "data:image" not in lightweight
    assert ";base64," not in lightweight
    assert first.output_path.stat().st_size < source.stat().st_size
    manifest = json.loads((cache / "map_kept.json").read_text(encoding="utf-8"))
    assert manifest["source_sha256"] == hashlib.sha256(original).hexdigest()
    assert manifest["output_sha256"] == hashlib.sha256(first.output_path.read_bytes()).hexdigest()
    assert source.read_bytes() == original
    assert source.stat().st_mtime_ns == original_stat.st_mtime_ns


def test_cache_remains_valid_after_original_is_relocated_out_of_static(tmp_path: Path):
    static_dir = tmp_path / "static" / "map_output"
    archive_dir = tmp_path / "user_data" / "legacy_map_archive"
    static_dir.mkdir(parents=True)
    archive_dir.mkdir(parents=True)
    source = static_dir / "map_kept.html"
    source.write_text(_legacy_leaflet_html(), encoding="utf-8")
    cache = tmp_path / "cache"

    first = ensure_lightweight_legacy_map(source, cache)
    relocated = archive_dir / source.name
    shutil.move(source, relocated)
    second = ensure_lightweight_legacy_map(relocated, cache)

    assert first.cached is False
    assert second.cached is True
    assert second.output_path == first.output_path


def test_tampered_cache_is_rebuilt_even_when_size_is_unchanged(tmp_path: Path):
    source = tmp_path / "map_kept.html"
    source.write_text(_legacy_leaflet_html(), encoding="utf-8")
    cache = tmp_path / "cache"
    first = ensure_lightweight_legacy_map(source, cache)
    expected = first.output_path.read_bytes()
    tampered = bytearray(expected)
    tampered[len(tampered) // 2] ^= 1
    first.output_path.write_bytes(tampered)

    rebuilt = ensure_lightweight_legacy_map(source, cache)

    assert rebuilt.cached is False
    assert rebuilt.output_path.read_bytes() == expected


def test_legacy_route_uses_lightweight_document_and_downloads_original(app, client, tmp_path: Path, monkeypatch):
    monkeypatch.setattr(journal_routes, "_MAP_DIR", tmp_path)
    source = tmp_path / "map_kept-session.html"
    source.write_text(_legacy_leaflet_html(300_000), encoding="utf-8")
    original = source.read_bytes()

    wrapper = client.get("/journal/map/kept-session")
    document = client.get("/journal/map/kept-session/lightweight")
    backup = client.get("/journal/map/kept-session/original")

    assert wrapper.status_code == 200
    assert "/journal/map/kept-session/lightweight" in wrapper.get_data(as_text=True)
    assert 'sandbox="allow-scripts"' in wrapper.get_data(as_text=True)
    assert "allow-same-origin" not in wrapper.get_data(as_text=True)
    assert "map_kept-session.html" not in wrapper.get_data(as_text=True)
    assert document.status_code == 200
    assert document.mimetype == "text/html"
    assert document.headers["Cache-Control"] == "private, no-cache"
    assert document.headers["X-Content-Type-Options"] == "nosniff"
    assert b"data:image" not in document.data
    assert len(document.data) < len(original)
    assert backup.status_code == 200
    assert "attachment" in backup.headers["Content-Disposition"]
    assert backup.headers["X-Content-Type-Options"] == "nosniff"
    assert backup.headers["Content-Security-Policy"].startswith("sandbox;")
    assert backup.data == original
    assert source.read_bytes() == original
    assert (Path(app.config["DATA_DIR"]) / "legacy_map_cache" / source.name).is_file()
    assert not (tmp_path / "_lightweight").exists()


def test_existing_index_is_preferred_over_lightweight_rebuild(app, client, tmp_path: Path, monkeypatch):
    archive = tmp_path / "archive"
    archive.mkdir()
    library = tmp_path / "photos"
    library.mkdir()
    photo = library / "one.jpg"
    photo.write_bytes(b"not decoded by this test")
    journey_id = add_journey(
        library,
        "旧旅程",
        [{"path": "one.jpg", "lat": 30.2741, "lng": 120.1551, "timestamp": "2024-06-03T12:30:00"}],
    )
    source = archive / f"map_{journey_id}_abcdef.html"
    source.write_text(
        f"""<title>旧旅程</title><script>
var m0 = L.marker([30.2741, 120.1551], {{ title: "2024年06月03日 12:30" }});
m0.bindPopup('<img src=\'/journal/photo?src={photo.as_posix()}\'>');
</script>""",
        encoding="utf-8",
    )
    monkeypatch.setattr(journal_routes, "_MAP_DIR", archive)

    response = client.get(f"/journal/map/{journey_id}_abcdef")

    assert response.status_code == 302
    assert f"/journal/journey/{journey_id}/map" in response.headers["Location"]
    assert not (Path(app.config["DATA_DIR"]) / "legacy_map_cache").exists()


def test_direct_static_legacy_html_is_redirected_to_safe_route(client):
    response = client.get("/static/map_output/map_kept-session.html")

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/journal/map/kept-session")


@pytest.mark.parametrize(
    "path",
    [
        "/static//map_output/map_kept-session.html",
        "//static/map_output/map_kept-session.html",
        "/%2fstatic/map_output/map_kept-session.html",
        "/./static/map_output/map_kept-session.html",
        "/static/./map_output/map_kept-session.html",
        "/static/%2e/map_output/map_kept-session.html",
        "/static/%2E/map_output/map_kept-session.html",
        "/static/map_output%2fmap_kept-session.html",
        "/static/map_output%2Fmap_kept-session.html",
        "/STATIC/map_output/map_kept-session.html",
        "/static/MAP_OUTPUT/map_kept-session.html",
        "/static/map_output/map_kept-session.html.",
        "/static/map_output/map_kept-session.html%20",
        "/static/map_output/map_kept-session.html:payload",
        "/static/map_output/../map_output/map_kept-session.html",
        "/static/map_output/%2e%2e/map_output/map_kept-session.html",
        "/static/map_output%252Fmap_kept-session.html",
    ],
)
def test_static_legacy_path_aliases_are_never_served(client, path: str):
    response = client.get(path)

    assert response.status_code != 200


def test_smaller_legacy_snapshot_is_scanned_before_requested_large_copy(
    app, client, tmp_path: Path, monkeypatch
):
    archive = tmp_path / "archive"
    archive.mkdir()
    requested = archive / "map_trip_large.html"
    smaller = archive / "map_trip_small.html"
    requested.write_text(_legacy_leaflet_html(500_000), encoding="utf-8")
    smaller.write_text(_legacy_leaflet_html(), encoding="utf-8")
    scanned: list[Path] = []

    def record_scan(path: Path, *, limit: int = 8) -> list[Path]:
        scanned.append(path)
        return []

    monkeypatch.setattr(journal_routes, "_MAP_DIR", archive)
    monkeypatch.setattr(journal_routes, "extract_legacy_photo_paths", record_scan)

    response = client.get("/journal/map/trip_large")

    assert response.status_code == 200
    assert [item.name for item in scanned[:2]] == [smaller.name, requested.name]


def test_legacy_source_rejects_symlink(client, tmp_path: Path, monkeypatch):
    archive = tmp_path / "archive"
    archive.mkdir()
    outside = tmp_path / "outside.html"
    outside.write_text(_legacy_leaflet_html(), encoding="utf-8")
    link = archive / "map_linked.html"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("当前平台不允许创建测试符号链接")
    monkeypatch.setattr(journal_routes, "_MAP_DIR", archive)

    response = client.get("/journal/map/linked/original")

    assert response.status_code == 404
    assert outside.read_text(encoding="utf-8") == _legacy_leaflet_html()


def test_unparseable_legacy_map_never_falls_back_to_rendering_original(client, tmp_path: Path, monkeypatch):
    monkeypatch.setattr(journal_routes, "_MAP_DIR", tmp_path)
    source = tmp_path / "map_broken.html"
    source.write_text('<html><img src="data:image/jpeg;base64,AAAA"></html>', encoding="utf-8")
    original = source.read_bytes()

    response = client.get("/journal/map/broken")
    document = client.get("/journal/map/broken/lightweight")

    assert response.status_code == 422
    page = response.get_data(as_text=True)
    assert "没有从旧地图中恢复出有效坐标" in page
    assert "下载原始备份" in page
    assert "<iframe" not in page
    assert document.status_code == 422
    assert len(document.data) < 500
    assert source.read_bytes() == original
