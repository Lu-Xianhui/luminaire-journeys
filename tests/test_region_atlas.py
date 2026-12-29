"""Administrative artwork coverage, local lookup and original map fallbacks."""
import json
from pathlib import Path
from zipfile import ZipFile

from PIL import Image
import pytest

from app.services.index_manager import add_journey
from app.services.region_atlas import _atlas, _plate, _prints, subdivision_at
from app.services.region_illustration import select_journey_illustration


@pytest.mark.parametrize(("lat", "lng", "code"), [
    (39.9042, 116.4074, "CN-11"), (34.3416, 108.9398, "CN-61"),
    (22.5431, 114.0579, "CN-44"), (22.293, 114.169, "CN-81"),
    (22.308, 113.9185, "CN-81"), (22.1987, 113.5439, "CN-82"), (25.033, 121.5654, "CN-71"),
    (35.0116, 135.7681, "JP-26"), (35.6762, 139.6503, "JP-13"),
    (43.0618, 141.3545, "JP-01"), (26.2124, 127.6809, "JP-47"),
    (38.9072, -77.0369, "US-DC"), (40.7128, -74.006, "US-NY"),
    (37.7749, -122.4194, "US-CA"), (21.3069, -157.8583, "US-HI"),
    (51.5074, -.1278, "GB-ENG-greater-london"), (51.513, -.09, "GB-ENG-city-of-london"),
    (55.9533, -3.1883, "GB-SCT-city-of-edinburgh"),
    (54.5973, -5.9301, "GB-NIR-belfast"), (51.4816, -3.1791, "GB-WLS-south-glamorgan"),
    (48.8566, 2.3522, "FR-IDF"), (40.4168, -3.7038, "ES-MD"), (41.9028, 12.4964, "IT-62"),
    (48.137, 11.576, "DE-BY"), (49.2827, -123.1207, "CA-BC"),
    (37.5665, 126.978, "KR-11"), (28.6139, 77.209, "IN-DL"), (30.0444, 31.2357, "EG-C"),
    (-33.9249, 18.4241, "ZA-WC"), (-23.5505, -46.6333, "BR-SP"),
    (-33.8688, 151.2093, "AUS-2654"), (-36.8509, 174.7645, "NZ-AUK"),
    (-77.85, 166.66, "ATA+00?"), (0, 0, None),
])
def test_public_landmarks_match_the_right_subdivision(lat, lng, code):
    assert subdivision_at(lat, lng) == code


def test_entire_catalog_has_valid_prints_and_geographic_seals():
    archive, catalog = _atlas()
    assert isinstance(archive, ZipFile) and archive.testzip() is None
    places = catalog["areas"]
    assert len(places) > 4000
    assert len({country for country, *_ in places.values()}) >= 240
    for nation, expected in (("CHN", 34), ("JPN", 47), ("GBR", 99), ("USA", 51)):
        codes = [code for code, (country, *_) in places.items() if nation == country]
        assert len(codes) == expected and all(code in _prints() for code in codes)
    for code, (_, _, _, polygon) in places.items():
        plate = _plate(code)
        assert plate and plate["label"] and plate["art"]["alt"] and plate["landscape"]["alt"], code
        assert len(polygon) >= 3 and all(0 <= n <= 100 for pair in polygon for n in pair), code


def test_sheet_crops_and_files_are_consistent():
    detail = Path(__file__).parents[1] / "app/static/img/regions/detail"
    keys = set()
    boxes = {}
    for manifest in detail.glob("*/manifest.json"):
        records = json.loads(manifest.read_text(encoding="utf8"))
        assert not keys.intersection(records)
        keys.update(records)
        for key, item in records.items():
            path = manifest.parent / item["file"]
            assert path.resolve().parent == manifest.parent.resolve() and path.suffix == ".png"
            with Image.open(path) as image:
                assert list(image.size) == item["size"]
            w, h = item["size"]
            left, top, width, height = item["crop"]
            assert width >= 250 and height >= 130 and left >= 0 and top >= 0, key
            right, bottom = left + width, top + height
            assert right <= w and bottom <= h
            for x1, y1, x2, y2 in boxes.setdefault(path, []):
                assert right <= x1 or bottom <= y1 or left >= x2 or top >= y2, key
            boxes[path].append((left, top, right, bottom))
    assert set(detail.glob("*/*.png")) == set(boxes)
    assert keys == _prints().keys()


def test_two_regions_in_one_theme_get_different_plates_in_photo_order_of_prevalence(client, tmp_path):
    entries = [
        {"path": "a.jpg", "lat": 35.0116, "lng": 135.7681},
        {"path": "b.jpg", "lat": 34.6937, "lng": 135.5023},
        {"path": "c.jpg", "lat": 34.68, "lng": 135.51},
        {"kind": "manual", "lat": 51.5074, "lng": -.1278},
    ]
    result = select_journey_illustration(entries)
    assert result.theme.key == "japan-west"
    assert [plate["code"] for plate in result.plates] == ["JP-27", "JP-26"]
    assert result.plates[0]["art"] != result.plates[1]["art"]
    jid = add_journey(tmp_path, "关西两站", entries)
    page = client.get(f"/journal/journey/{jid}/map", query_string={"source": str(tmp_path)}).get_data(as_text=True)
    assert 'data-area="JP-27"' in page and "大阪府" in page
    assert 'aria-label="下一个地区"' in page and 'id="journey-plates"' in page
    assert "途经 2 个地区" in page and "西日本古都" not in page
    assert select_journey_illustration([entries[-1]]).plates[0]["code"] == "GB-ENG-greater-london"
    assert select_journey_illustration([]).plates == ()
    assert select_journey_illustration([{"lat": 0, "lng": 0}]).plates == ()


def test_distinct_subdivisions_share_national_art_but_have_their_own_stamps():
    paris = _plate(subdivision_at(48.8566, 2.3522))
    nice = _plate(subdivision_at(43.7102, 7.262))
    assert paris["label"] != nice["label"] and paris["outline"] != nice["outline"]
    assert paris["art"] == nice["art"] and paris["landscape"] != nice["landscape"]


def test_unreadable_atlas_keeps_the_original_map_header(client, tmp_path, monkeypatch):
    from app.services import region_atlas

    def missing_atlas():
        raise FileNotFoundError("region-atlas.zip")

    monkeypatch.setattr(region_atlas, "_atlas", missing_atlas)
    entries = [{"path": "kyoto.jpg", "lat": 35.0116, "lng": 135.7681}]
    jid = add_journey(tmp_path, "京都", entries)
    response = client.get(f"/journal/journey/{jid}/map", query_string={"source": str(tmp_path)})
    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert "region-japan-west.png" in page and "西日本古都" in page
    assert 'id="journey-plates"' not in page and "region-plates.js" not in page
