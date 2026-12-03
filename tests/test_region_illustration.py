import pytest

from app.services.region_illustration import (
    THEMES,
    classify_location,
    select_journey_illustration,
)


@pytest.mark.parametrize(
    ("coordinate", "expected"),
    [
        ((39.9042, 116.4074), "china-north"),       # Beijing
        ((30.2741, 120.1551), "china-jiangnan"),    # Hangzhou
        ((23.1291, 113.2644), "china-lingnan"),     # Guangzhou
        ((22.2930, 114.1690), "china-hongkong"),    # Victoria Harbour
        ((22.3080, 113.9185), "china-hongkong"),    # Hong Kong airport / Lantau
        ((22.5431, 114.0579), "china-lingnan"),     # Shenzhen remains outside Hong Kong
        ((22.1987, 113.5439), "china-lingnan"),     # Macau remains outside Hong Kong
        ((30.5728, 104.0668), "china-southwest"),   # Chengdu
        ((43.8256, 87.6168), "china-northwest"),    # Urumqi
        ((43.0618, 141.3545), "japan-north"),       # Sapporo
        ((35.6762, 139.6503), "japan-east"),        # Tokyo
        ((35.0116, 135.7681), "japan-west"),        # Kyoto
        ((51.5074, -0.1278), "europe-uk"),          # London
        ((48.8566, 2.3522), "europe-france"),       # Paris
        ((40.4168, -3.7038), "europe-iberia"),      # Madrid
        ((41.3874, 2.1686), "europe-iberia"),       # Barcelona
        ((41.9028, 12.4964), "europe-italy"),       # Rome
        ((52.3676, 4.9041), "europe-benelux"),      # Amsterdam
        ((46.6863, 7.8632), "europe-alpine"),       # Interlaken
        ((53.3498, -6.2603), "europe-atlantic"),    # Dublin
        ((59.9139, 10.7522), "europe-north"),       # Oslo
        ((52.5200, 13.4050), "europe-central"),     # Berlin
        ((48.2082, 16.3738), "europe-central"),    # Vienna, not Alpine
        ((47.4979, 19.0402), "europe-central"),    # Budapest, not Alpine
        ((48.1486, 17.1077), "europe-central"),    # Bratislava, not Alpine
        ((46.2044, 6.1432), "europe-alpine"),      # Geneva, not France
        ((37.9838, 23.7275), "europe-mediterranean"),  # Athens
        ((37.5665, 126.9780), "korea"),              # Seoul
        ((13.7563, 100.5018), "southeast-asia"),     # Bangkok
        ((28.6139, 77.2090), "south-asia"),          # Delhi
        ((25.2048, 55.2708), "west-central-asia"),   # Dubai
        ((55.0084, 82.9357), "north-asia"),          # Novosibirsk
        ((40.7128, -74.0060), "us-east"),            # New York
        ((34.0522, -118.2437), "us-west"),           # Los Angeles
        ((43.6532, -79.3832), "canada"),             # Toronto
        ((60.7212, -135.0568), "canada"),            # Whitehorse, not Alaska
        ((54.3150, -130.3208), "canada"),            # Prince Rupert, not Alaska
        ((61.2181, -149.9003), "us-west"),           # Anchorage remains Alaska
        ((58.3019, -134.4197), "us-west"),           # Juneau remains Alaska
        ((59.4583, -135.3139), "us-west"),           # Skagway remains Alaska
        ((19.4326, -99.1332), "mexico-central-america"),  # Mexico City
        ((-13.5320, -71.9675), "andes"),             # Cusco
        ((-22.9068, -43.1729), "south-america-tropical"),  # Rio de Janeiro
        ((-54.8019, -68.3030), "patagonia"),         # Ushuaia
        ((30.0444, 31.2357), "africa-north"),        # Cairo
        ((-1.2921, 36.8219), "africa-east"),         # Nairobi
        ((-33.9249, 18.4241), "africa-southern"),    # Cape Town
        ((6.5244, 3.3792), "africa-west-central"),   # Lagos
        ((-33.8688, 151.2093), "australia"),         # Sydney
        ((-36.8509, 174.7645), "new-zealand"),       # Auckland
        ((21.3069, -157.8583), "pacific"),           # Honolulu
        ((0.0, 0.0), "wander"),
    ],
)
def test_classifies_representative_regions(coordinate, expected):
    assert classify_location(*coordinate).key == expected


@pytest.mark.parametrize("coordinate", [(None, None), (91, 1), (1, 181), (float("nan"), 1), (True, 1)])
def test_bad_coordinates_use_neutral_fallback(coordinate):
    assert classify_location(*coordinate) == THEMES["wander"]


def test_journey_uses_photo_majority_and_ignores_manual_note_when_photos_exist():
    journey = {
        "photos": [
            {"path": "kyoto-1.jpg", "lat": 35.01, "lng": 135.77, "kind": "photo"},
            {"path": "kyoto-2.jpg", "lat": 35.03, "lng": 135.75, "kind": "photo"},
            {"path": "", "lat": 51.50, "lng": -0.12, "kind": "manual"},
        ]
    }

    selected = select_journey_illustration(journey)

    assert selected.theme.key == "japan-west"
    assert selected.total_points == 2
    assert selected.matched_points == 2
    assert selected.representative_lat == pytest.approx(35.02)


def test_manual_coordinates_are_used_for_a_note_only_journey():
    selected = select_journey_illustration(
        [{"kind": "manual", "lat": "46.6863", "lng": "7.8632"}]
    )

    assert selected.theme.key == "europe-alpine"
    assert selected.total_points == 1


def test_no_gps_has_stable_local_placeholder():
    selected = select_journey_illustration({"photos": [{"path": "no-gps.jpg"}]})

    assert selected.theme.key == "wander"
    assert selected.total_points == 0
    assert selected.as_dict()["asset_filename"] == "img/regions/region-wander.png"


def test_theme_asset_contract_is_unique_and_local():
    filenames = [theme.asset_filename for theme in THEMES.values()]

    assert len(filenames) == len(set(filenames))
    assert all(name.startswith("img/regions/region-") and name.endswith(".png") for name in filenames)
    assert all(".." not in name and "://" not in name for name in filenames)
