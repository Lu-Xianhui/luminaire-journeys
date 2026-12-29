"""Select a decorative journey illustration from local GPS coordinates.

The original broad themes provide the page palette and fallback. An offline
atlas supplies subdivision names, silhouettes and more specific artwork.

Photo coordinates take precedence over manually added map notes.  This keeps
the illustration tied to the imported journey even after the user adds a note
somewhere else on the map.
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from statistics import median
from typing import Iterable, Mapping, Sequence

from app.services.region_atlas import journey_plates


@dataclass(frozen=True)
class IllustrationTheme:
    """Metadata for one bundled regional vignette."""

    key: str
    label: str
    asset_filename: str
    alt: str
    family: str


@dataclass(frozen=True)
class JourneyIllustration:
    """A theme selection plus non-sensitive aggregate matching metadata."""

    theme: IllustrationTheme
    matched_points: int
    total_points: int
    representative_lat: float | None = None
    representative_lng: float | None = None
    plates: tuple[dict, ...] = ()

    def as_dict(self) -> dict:
        """Return the small, template-friendly representation used by Flask."""

        return {
            "key": self.theme.key,
            "label": self.theme.label,
            "asset_filename": self.theme.asset_filename,
            "alt": self.theme.alt,
            "family": self.theme.family,
            "matched_points": self.matched_points,
            "total_points": self.total_points,
            "representative_lat": self.representative_lat,
            "representative_lng": self.representative_lng,
            "plates": list(self.plates),
        }


def _theme(key: str, label: str, alt: str, family: str) -> IllustrationTheme:
    return IllustrationTheme(
        key=key,
        label=label,
        asset_filename=f"img/regions/region-{key}.png",
        alt=alt,
        family=family,
    )


# File names are part of the UI contract.  Artwork may be replaced without
# changing the classifier as long as these paths remain stable.
THEMES: dict[str, IllustrationTheme] = {
    "china-north": _theme("china-north", "北方原野与古城", "北方长城、红梅与远山的手账插画", "china"),
    "china-jiangnan": _theme("china-jiangnan", "江南水色", "江南水巷、山茶与旧桥的手账插画", "china"),
    "china-lingnan": _theme("china-lingnan", "岭南风物", "岭南花木、骑楼与海风的手账插画", "china"),
    "china-hongkong": _theme(
        "china-hongkong", "维港山海", "维港山海天际线、叮叮车、唐楼与洋紫荆的手账插画", "china"
    ),
    "china-southwest": _theme("china-southwest", "西南云山", "西南梯田、山亭与山茶花的手账插画", "china"),
    "china-northwest": _theme("china-northwest", "西北与高原", "西北关隘、风沙古道与高原远山的手账插画", "china"),
    "japan-north": _theme("japan-north", "北国雪与林", "日本北部白桦、丹顶鹤与雪中旧屋的手账插画", "japan"),
    "japan-east": _theme("japan-east", "东日本山湖", "东日本富士山、山茶与沿湖铁道的手账插画", "japan"),
    "japan-west": _theme("japan-west", "西日本古都", "西日本町屋、枫叶与水畔鸟居的手账插画", "japan"),
    "europe-mediterranean": _theme(
        "europe-mediterranean", "地中海旧日", "地中海橄榄枝、拱窗与海岸的手账插画", "europe"
    ),
    "europe-alpine": _theme("europe-alpine", "阿尔卑斯山径", "欧洲高山、野花与登山地图的手账插画", "europe"),
    "europe-atlantic": _theme("europe-atlantic", "大西洋海岸", "大西洋灯塔、帆船与绣球花的手账插画", "europe"),
    "europe-north": _theme("europe-north", "北欧长昼", "北欧木教堂、针叶林与峡湾的手账插画", "europe"),
    "europe-central": _theme("europe-central", "中东欧旧城", "中东欧屋顶、菩提叶与旧邮戳的手账插画", "europe"),
    "europe-uk": _theme("europe-uk", "雾色英伦", "英国钟楼、蔷薇与砖石街巷的手账插画", "europe"),
    "europe-france": _theme("europe-france", "法兰西花园", "法国铁塔、塞纳河旧屋与鸢尾的手账插画", "europe"),
    "europe-iberia": _theme("europe-iberia", "伊比利亚日光", "伊比利亚花砖、柑橘与教堂拱廊的手账插画", "europe"),
    "europe-italy": _theme("europe-italy", "意大利旧巷", "意大利穹顶、柠檬枝与水城旧巷的手账插画", "europe"),
    "europe-benelux": _theme("europe-benelux", "低地花窗", "低地国家山墙屋、郁金香与运河的手账插画", "europe"),
    "korea": _theme("korea", "半岛风物", "朝鲜半岛屋檐、木槿与山影的手账插画", "asia"),
    "southeast-asia": _theme("southeast-asia", "南洋雨季", "东南亚寺塔、鸡蛋花与热带叶片的手账插画", "asia"),
    "south-asia": _theme("south-asia", "南亚花影", "南亚宫殿、古城与万寿菊的手账插画", "asia"),
    "west-central-asia": _theme("west-central-asia", "丝路与穹顶", "西亚与中亚穹顶、石榴花和古道的手账插画", "asia"),
    "north-asia": _theme("north-asia", "北亚林海", "北亚木屋、白桦林与湖岸针叶林的手账插画", "asia"),
    "us-east": _theme("us-east", "美东街影", "美国东部褐石建筑、布鲁克林桥与秋叶的手账插画", "north-america"),
    "us-west": _theme("us-west", "西部旷野", "美国西部金门桥、优胜美地与红杉的手账插画", "north-america"),
    "canada": _theme("canada", "枫林与湖", "加拿大魁北克古堡、枫叶与湖岸群山的手账插画", "north-america"),
    "mexico-central-america": _theme(
        "mexico-central-america", "中美洲日光", "墨西哥与中美洲石城、教堂、龙舌兰与花木的手账插画", "north-america"
    ),
    "andes": _theme("andes", "安第斯山路", "安第斯石城、坎图花与层叠山脊的手账插画", "south-america"),
    "south-america-tropical": _theme(
        "south-america-tropical", "热带南美", "热带南美殖民街屋、海湾山城与雨林花叶的手账插画", "south-america"
    ),
    "patagonia": _theme("patagonia", "南境长风", "巴塔哥尼亚尖峰、羽草与辽阔风原的手账插画", "south-america"),
    "africa-north": _theme("africa-north", "北非庭院", "北非拱门、棕榈与马赛克庭院的手账插画", "africa"),
    "africa-east": _theme("africa-east", "东非高地", "东非金合欢、石亭与高地远山的手账插画", "africa"),
    "africa-southern": _theme("africa-southern", "南部非洲原野", "南部非洲桌山、开普旧屋与帝王花的手账插画", "africa"),
    "africa-west-central": _theme(
        "africa-west-central", "西非与雨林", "西非与中非土塔、猴面包树和热带花叶的手账插画", "africa"
    ),
    "australia": _theme("australia", "澳洲旷野", "澳大利亚歌剧院、海湾、桉树花与赭色原野的手账插画", "oceania"),
    "new-zealand": _theme("new-zealand", "南岛长云", "新西兰木屋、银蕨与雪山海湾的手账插画", "oceania"),
    "pacific": _theme("pacific", "太平洋群岛", "太平洋岛屿屋舍、扶桑花与海浪的手账插画", "oceania"),
    "coast": _theme("coast", "沿海拾光", "海浪、贝壳与沿岸地图的手账插画", "landscape"),
    "mountain": _theme("mountain", "山径云影", "层峦、蕨叶与山径等高线的手账插画", "landscape"),
    "wander": _theme("wander", "途中风物", "折叠地图、野花与旧邮戳的旅行手账插画", "default"),
}


def classify_location(lat: object, lng: object) -> IllustrationTheme:
    """Classify one WGS84-like coordinate without using an online service."""

    point = _normalise_coordinate(lat, lng)
    if point is None:
        return THEMES["wander"]
    latitude, longitude = point

    japan_region = _japan_region(latitude, longitude)
    if japan_region:
        return THEMES[japan_region]

    if _is_geographic_china(latitude, longitude):
        return THEMES[_china_region(latitude, longitude)]

    korea_region = _korea_region(latitude, longitude)
    if korea_region:
        return THEMES[korea_region]

    europe_region = _europe_region(latitude, longitude)
    if europe_region:
        return THEMES[europe_region]

    north_america_region = _north_america_region(latitude, longitude)
    if north_america_region:
        return THEMES[north_america_region]

    south_america_region = _south_america_region(latitude, longitude)
    if south_america_region:
        return THEMES[south_america_region]

    africa_region = _africa_region(latitude, longitude)
    if africa_region:
        return THEMES[africa_region]

    oceania_region = _oceania_region(latitude, longitude)
    if oceania_region:
        return THEMES[oceania_region]

    asia_region = _asia_region(latitude, longitude)
    if asia_region:
        return THEMES[asia_region]

    # Landscape fallbacks are deliberately checked after the regional themes.
    # A Kyoto hill remains a Kyoto illustration, while an Andes journey still
    # receives a meaningful mountain vignette.
    if _in_any_box(latitude, longitude, _MOUNTAIN_ZONES):
        return THEMES["mountain"]
    if _is_coastal_fallback(latitude, longitude):
        return THEMES["coast"]
    return THEMES["wander"]


def select_journey_illustration(journey_or_entries: Mapping | Iterable[Mapping]) -> JourneyIllustration:
    """Choose a stable theme for a journey from its photo GPS distribution.

    The most frequent theme wins.  In a tie, the theme at the coordinate-wise
    median is preferred, which makes the outcome deterministic and resistant to
    a single far-away GPS outlier.
    """

    if isinstance(journey_or_entries, Mapping):
        raw_entries = journey_or_entries.get("photos", [])
    else:
        raw_entries = journey_or_entries
    if not isinstance(raw_entries, Iterable) or isinstance(raw_entries, (str, bytes)):
        raw_entries = []

    photo_coordinates: list[tuple[float, float]] = []
    fallback_coordinates: list[tuple[float, float]] = []
    for entry in raw_entries:
        if not isinstance(entry, Mapping):
            continue
        point = _normalise_coordinate(
            entry.get("lat", entry.get("latitude")),
            entry.get("lng", entry.get("lon", entry.get("longitude"))),
        )
        if point is None:
            continue
        fallback_coordinates.append(point)
        is_photo = bool(entry.get("path")) or entry.get("kind", "photo") != "manual"
        if is_photo:
            photo_coordinates.append(point)

    coordinates = photo_coordinates or fallback_coordinates
    if not coordinates:
        return JourneyIllustration(THEMES["wander"], matched_points=0, total_points=0)

    lat_center = float(median(point[0] for point in coordinates))
    lng_center = float(median(point[1] for point in coordinates))
    classifications = [classify_location(*point) for point in coordinates]
    counts = Counter(theme.key for theme in classifications)
    highest_count = max(counts.values())
    candidates = {key for key, count in counts.items() if count == highest_count}
    representative_theme = classify_location(lat_center, lng_center)
    selected_key = representative_theme.key if representative_theme.key in candidates else sorted(candidates)[0]

    return JourneyIllustration(
        THEMES[selected_key],
        matched_points=counts[selected_key],
        total_points=len(coordinates),
        representative_lat=round(lat_center, 4),
        representative_lng=round(lng_center, 4),
        plates=tuple(journey_plates(coordinates, (lat_center, lng_center))),
    )


def _normalise_coordinate(lat: object, lng: object) -> tuple[float, float] | None:
    if isinstance(lat, bool) or isinstance(lng, bool):
        return None
    try:
        latitude = float(lat)
        longitude = float(lng)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(latitude) and math.isfinite(longitude)):
        return None
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        return None
    return latitude, longitude


def _point_in_polygon(lat: float, lng: float, polygon: Sequence[tuple[float, float]]) -> bool:
    """Ray-casting containment; polygon points are expressed as ``(lat, lng)``."""

    inside = False
    previous = polygon[-1]
    for current in polygon:
        lat1, lng1 = current
        lat2, lng2 = previous
        crosses = (lat1 > lat) != (lat2 > lat)
        if crosses:
            crossing_lng = (lng2 - lng1) * (lat - lat1) / (lat2 - lat1) + lng1
            if lng < crossing_lng:
                inside = not inside
        previous = current
    return inside


def _in_box(lat: float, lng: float, box: tuple[float, float, float, float]) -> bool:
    min_lat, max_lat, min_lng, max_lng = box
    return min_lat <= lat <= max_lat and min_lng <= lng <= max_lng


def _in_any_box(lat: float, lng: float, boxes: Sequence[tuple[float, float, float, float]]) -> bool:
    return any(_in_box(lat, lng, box) for box in boxes)


# A deliberately low-resolution geographic outline.  It is sufficient for
# selecting decoration and avoids bundling a large border/geocoder database.
_CHINA_MAINLAND = (
    (39.0, 73.4),
    (32.0, 78.0),
    (27.0, 87.0),
    (28.0, 94.0),
    (21.0, 99.0),
    (20.0, 107.0),
    (18.0, 109.0),
    (20.0, 111.0),
    (22.0, 115.0),
    (25.0, 120.0),
    (30.0, 122.5),
    (35.0, 121.5),
    (39.0, 124.0),
    (42.0, 131.0),
    (48.0, 134.5),
    (53.5, 126.0),
    (53.0, 120.0),
    (49.0, 116.0),
    (42.0, 108.0),
    (42.5, 100.0),
    (48.5, 91.0),
    (49.0, 82.0),
    (46.0, 80.0),
)


def _is_geographic_china(lat: float, lng: float) -> bool:
    # Hainan is detached from the coarse mainland polygon.
    return _point_in_polygon(lat, lng, _CHINA_MAINLAND) or _in_box(lat, lng, (18.0, 20.6, 108.5, 111.5))


def _china_region(lat: float, lng: float) -> str:
    if _is_hong_kong(lat, lng):
        return "china-hongkong"
    if lng < 100 or (lat >= 35 and lng < 105):
        return "china-northwest"
    if lat < 34 and lng < 111:
        return "china-southwest"
    if lat < 27.5:
        return "china-lingnan"
    if lat < 34.5 and lng >= 111:
        return "china-jiangnan"
    return "china-north"


# Coarse Hong Kong administrative outline including Hong Kong Island, Kowloon,
# the New Territories and Lantau.  A polygon is used instead of the tempting
# 113.8–114.5 rectangle so nearby Shenzhen and Macau retain the Lingnan theme.
_HONG_KONG = (
    (22.14, 113.82),
    (22.15, 114.35),
    (22.35, 114.46),
    (22.55, 114.32),
    (22.55, 114.12),
    (22.50, 113.90),
    (22.35, 113.82),
)


def _is_hong_kong(lat: float, lng: float) -> bool:
    return _point_in_polygon(lat, lng, _HONG_KONG)


_JAPAN_ISLANDS = (
    # Hokkaido
    ((41.1, 139.2), (41.2, 141.4), (43.1, 146.2), (45.7, 145.0), (45.8, 141.0), (43.7, 139.2)),
    # Honshu (coarse corridor polygon)
    ((33.4, 130.7), (33.5, 133.4), (34.2, 136.2), (34.3, 139.6), (37.6, 141.8), (41.5, 141.5),
     (41.5, 139.5), (38.1, 138.1), (36.0, 135.0), (35.5, 132.0)),
    # Shikoku
    ((32.7, 132.0), (33.0, 134.9), (34.5, 134.7), (34.4, 132.0)),
    # Kyushu
    ((30.7, 129.5), (31.0, 132.0), (34.0, 132.1), (34.1, 129.4)),
)


def _japan_region(lat: float, lng: float) -> str | None:
    on_main_islands = any(_point_in_polygon(lat, lng, island) for island in _JAPAN_ISLANDS)
    on_ryukyu = _in_any_box(lat, lng, ((24.0, 28.8, 122.0, 131.5), (28.0, 30.9, 128.0, 131.5)))
    if not (on_main_islands or on_ryukyu):
        return None
    if lat >= 38.2:
        return "japan-north"
    if lng >= 137.0:
        return "japan-east"
    return "japan-west"


_GREAT_BRITAIN = (
    (50.0, -5.8), (50.7, 1.7), (53.0, 0.2), (54.7, -0.4), (58.8, -3.0),
    (58.7, -6.3), (55.2, -5.7), (54.4, -3.0), (52.0, -5.3),
)
_FRANCE_MAINLAND = (
    (42.3, -1.8), (43.5, -1.5), (46.0, -1.8), (48.7, -4.9), (49.8, -1.8),
    (51.2, 2.5), (49.5, 6.0), (48.6, 7.8), (45.8, 6.8), (43.5, 7.5),
    (42.4, 3.0), (42.8, 0.0),
)
_IBERIAN_PENINSULA = (
    (36.0, -6.2), (36.5, -0.5), (38.5, 0.3), (42.8, 3.4), (43.8, -1.5),
    (43.7, -9.0), (41.8, -9.6), (37.0, -7.6),
)
_ITALIAN_PENINSULA = (
    (43.6, 7.0), (46.8, 6.5), (46.7, 13.8), (45.0, 13.7), (43.0, 13.3),
    (40.0, 16.8), (37.8, 16.5), (38.2, 14.0), (40.5, 12.0), (42.7, 9.5),
)
_SWITZERLAND = (
    (45.75, 5.85), (46.35, 5.95), (47.85, 7.45), (47.75, 9.75),
    (46.55, 10.55), (45.80, 10.35), (45.75, 7.00),
)


def _europe_region(lat: float, lng: float) -> str | None:
    """Return a European art region, with country themes taking precedence."""

    in_northern_ireland = _in_box(lat, lng, (54.0, 55.6, -8.3, -5.3))
    if _point_in_polygon(lat, lng, _GREAT_BRITAIN) or in_northern_ireland:
        return "europe-uk"

    in_portugal = _in_box(lat, lng, (36.8, 42.2, -9.7, -6.0))
    if _point_in_polygon(lat, lng, _IBERIAN_PENINSULA) or in_portugal:
        return "europe-iberia"

    # Switzerland needs to be carved out before the intentionally coarse
    # France polygon.  Geneva otherwise inherits the France-specific artwork.
    if _point_in_polygon(lat, lng, _SWITZERLAND):
        return "europe-alpine"

    in_corsica = _in_box(lat, lng, (41.3, 43.1, 8.45, 9.75))
    if _point_in_polygon(lat, lng, _FRANCE_MAINLAND) or in_corsica:
        return "europe-france"

    in_sicily = _in_box(lat, lng, (36.4, 38.6, 11.8, 15.8))
    in_sardinia = _in_box(lat, lng, (38.7, 41.5, 8.0, 10.0))
    in_italian_mainland = _point_in_polygon(lat, lng, _ITALIAN_PENINSULA) and not (
        lat >= 45.7 and lng < 8.4
    )
    if in_italian_mainland or in_sicily or in_sardinia:
        return "europe-italy"

    in_benelux = _in_box(lat, lng, (49.4, 53.7, 2.5, 6.8)) and not (
        lat < 51.2 and lng > 6.25
    )
    if in_benelux:
        return "europe-benelux"

    in_mainland = _in_box(lat, lng, (35.0, 60.5, -10.8, 45.0))
    in_ireland = _in_box(lat, lng, (51.2, 55.6, -11.0, -5.3))
    in_nordic_region = _in_box(lat, lng, (55.0, 71.5, -11.0, 32.5))
    in_iceland = _in_box(lat, lng, (63.0, 68.0, -25.0, -12.0))
    if not (in_mainland or in_ireland or in_nordic_region or in_iceland):
        return None
    # The former 5E–27E rectangle swallowed the Danube capitals and most of
    # the Carpathian basin.  Keep the alpine theme on the actual Alpine arc;
    # Vienna, Bratislava and Budapest then naturally use the central theme.
    alpine_zones = ((44.0, 48.7, 5.0, 16.2),)
    if _in_any_box(lat, lng, alpine_zones):
        return "europe-alpine"
    if in_ireland or in_iceland:
        return "europe-atlantic"
    if lat >= 55.0 and lng <= 32.5:
        return "europe-north"
    if lat <= 45.7:
        return "europe-mediterranean"
    if lng <= 3.5:
        return "europe-atlantic"
    return "europe-central"


_KOREAN_PENINSULA = (
    (33.0, 126.0), (34.5, 129.7), (42.8, 130.8), (43.1, 125.0), (39.0, 124.0), (35.0, 125.0),
)


def _korea_region(lat: float, lng: float) -> str | None:
    return "korea" if _point_in_polygon(lat, lng, _KOREAN_PENINSULA) else None


_US_CONTIGUOUS = (
    (24.3, -81.5), (25.8, -97.2), (29.7, -101.0), (31.8, -106.5),
    (32.5, -117.2), (42.0, -124.8), (49.0, -124.8), (49.0, -95.0),
    (47.8, -89.0), (46.0, -84.0), (42.0, -82.5), (42.0, -79.0),
    (45.0, -75.0), (47.0, -67.0), (44.0, -66.0), (41.0, -71.0),
    (40.0, -74.0), (35.0, -75.0), (30.0, -81.0),
)
_SOUTHERN_CANADA = (
    (41.7, -83.5), (43.0, -82.0), (44.0, -76.0), (45.0, -74.0),
    (47.0, -67.0), (50.0, -57.0), (51.0, -95.0), (49.0, -95.0),
    (49.0, -83.0), (46.0, -83.0),
)
_MEXICO = (
    (14.3, -92.3), (16.0, -96.0), (23.0, -110.0), (32.7, -117.2),
    (31.5, -106.5), (25.8, -97.2), (21.5, -86.5), (18.0, -87.5),
)
_CENTRAL_AMERICA = (
    (7.0, -77.5), (8.0, -83.0), (12.0, -87.5), (14.5, -92.5),
    (18.0, -88.0), (15.0, -83.0), (9.0, -77.0),
)
_ALASKA_PANHANDLE = (
    (60.0, -141.0), (60.0, -136.5), (59.4, -134.7), (57.0, -132.0),
    (54.55, -130.0), (54.55, -134.8), (57.5, -139.5),
)


def _north_america_region(lat: float, lng: float) -> str | None:
    # Alaska is not a rectangle: its old east edge swallowed Yukon and the
    # northern British Columbia coast.  Keep mainland Alaska west of the
    # 141st meridian and model the narrow panhandle separately.
    in_alaska_mainland = _in_box(lat, lng, (51.0, 72.5, -170.0, -141.0))
    in_western_aleutians = _in_box(lat, lng, (51.0, 56.5, 170.0, 180.0))
    if in_alaska_mainland or in_western_aleutians or _point_in_polygon(lat, lng, _ALASKA_PANHANDLE):
        return "us-west"
    if lat >= 49.0 and _in_box(lat, lng, (41.5, 84.0, -141.0, -52.0)):
        return "canada"
    if _point_in_polygon(lat, lng, _SOUTHERN_CANADA):
        return "canada"
    if _point_in_polygon(lat, lng, _US_CONTIGUOUS):
        return "us-west" if lng < -100.0 else "us-east"
    if _point_in_polygon(lat, lng, _MEXICO) or _point_in_polygon(lat, lng, _CENTRAL_AMERICA):
        return "mexico-central-america"
    # Caribbean islands share the warm-climate journal theme.
    if _in_box(lat, lng, (10.0, 27.0, -86.0, -59.0)):
        return "mexico-central-america"
    return None


_SOUTH_AMERICA = (
    (12.5, -72.0), (8.0, -77.0), (1.0, -80.0), (-5.0, -81.0),
    (-18.0, -75.0), (-56.0, -75.0), (-55.0, -38.0), (-35.0, -53.0),
    (-23.0, -39.0), (-5.0, -35.0), (5.0, -52.0), (12.0, -62.0),
)


def _south_america_region(lat: float, lng: float) -> str | None:
    if not _point_in_polygon(lat, lng, _SOUTH_AMERICA):
        return None
    if lat <= -38.0:
        return "patagonia"
    if lng <= -66.0:
        return "andes"
    if lat <= -28.0:
        return "patagonia"
    return "south-america-tropical"


_AFRICA = (
    (37.0, -10.0), (31.0, 10.0), (33.0, 32.0), (30.0, 34.0),
    (12.0, 44.0), (10.0, 51.0), (1.0, 42.0), (-12.0, 44.0),
    (-35.0, 20.0), (-34.0, 17.0), (-5.0, 10.0), (5.0, -5.0),
    (15.0, -17.0), (28.0, -13.0),
)


def _africa_region(lat: float, lng: float) -> str | None:
    in_madagascar = _in_box(lat, lng, (-26.0, -11.0, 43.0, 51.0))
    if not (_point_in_polygon(lat, lng, _AFRICA) or in_madagascar):
        return None
    if lat >= 18.0:
        return "africa-north"
    if lng >= 28.0 and lat >= -12.5:
        return "africa-east"
    if lat < -12.0 or in_madagascar:
        return "africa-southern"
    return "africa-west-central"


def _oceania_region(lat: float, lng: float) -> str | None:
    if _in_box(lat, lng, (-44.5, -10.0, 112.0, 154.5)):
        return "australia"
    if _in_any_box(lat, lng, ((-48.0, -33.0, 165.0, 180.0), (-48.0, -33.0, -180.0, -175.0))):
        return "new-zealand"
    in_west_pacific = _in_box(lat, lng, (-32.0, 30.0, 130.0, 180.0))
    in_east_pacific = _in_box(lat, lng, (-32.0, 30.0, -180.0, -120.0))
    if in_west_pacific or in_east_pacific:
        return "pacific"
    return None


def _asia_region(lat: float, lng: float) -> str | None:
    # South Asia is evaluated before Southeast Asia around Bangladesh and
    # northeast India, where their coarse decorative regions meet.
    in_south_asia = _in_any_box(
        lat,
        lng,
        ((5.0, 36.5, 66.0, 94.0), (5.0, 10.5, 78.0, 82.5)),
    )
    if in_south_asia:
        return "south-asia"
    in_se_asia_mainland = _in_box(lat, lng, (-1.0, 28.5, 94.0, 109.8))
    in_se_asia_islands = _in_any_box(
        lat,
        lng,
        ((-12.0, 20.8, 106.0, 142.0), (-12.0, 8.0, 94.0, 106.0)),
    )
    if in_se_asia_mainland or in_se_asia_islands:
        return "southeast-asia"
    in_west_asia = _in_box(lat, lng, (12.0, 43.5, 34.0, 66.0))
    in_central_asia = _in_box(lat, lng, (34.0, 56.0, 46.0, 94.0))
    if lat >= 54.0 and _in_box(lat, lng, (50.0, 82.0, 60.0, 180.0)):
        return "north-asia"
    if in_west_asia or in_central_asia:
        return "west-central-asia"
    if _in_box(lat, lng, (50.0, 82.0, 45.0, 180.0)):
        return "north-asia"
    return None


_MOUNTAIN_ZONES = (
    (-56.0, 13.0, -80.5, -64.0),  # Andes
    (30.0, 63.0, -125.0, -105.0),  # Rockies and western ranges
    (25.5, 36.5, 69.0, 101.0),  # Himalaya and adjacent highlands
    (38.0, 44.8, 37.0, 51.5),  # Caucasus
    (-6.0, 15.0, 28.0, 43.0),  # East African highlands
    (28.0, 36.5, -11.0, 11.0),  # Atlas
    (-47.5, -40.0, 165.0, 175.0),  # New Zealand Southern Alps
)


def _is_coastal_fallback(lat: float, lng: float) -> bool:
    # These are broad coastal/archipelago corridors, not country boundaries.
    # They provide a graceful visual fallback for places outside the explicitly
    # themed East Asian and European areas.
    fixed_corridors = (
        (-12.0, 21.5, 95.0, 141.5),  # Southeast Asian archipelagos and coasts
        (6.0, 28.5, -91.5, -58.0),  # Central America and Caribbean
        (22.0, 61.0, -132.0, -116.0),  # Pacific coast of North America
        (24.0, 49.5, -82.5, -62.0),  # Atlantic coast of North America
        (-56.0, 13.0, -82.0, -75.0),  # Pacific coast of South America
        (-56.0, 13.0, -53.0, -34.0),  # Atlantic coast of South America
        (5.0, 31.0, 71.0, 77.5),  # western India and Sri Lanka
        (5.0, 24.0, 79.0, 82.5),  # eastern India and Sri Lanka
        (21.0, 26.5, 119.0, 123.0),  # Taiwan and nearby islands
        (33.0, 39.5, 124.0, 130.2),  # Korean peninsula
        (-48.0, -33.0, 165.0, 179.0),  # New Zealand
    )
    if _in_any_box(lat, lng, fixed_corridors):
        return True
    # Australia: use edge strips rather than labeling the inland desert coastal.
    if _in_box(lat, lng, (-44.0, -10.0, 112.0, 154.5)):
        return lng <= 119.0 or lng >= 145.0 or lat >= -18.0 or lat <= -33.0
    # African east/west/southern coastal strips.
    if _in_box(lat, lng, (-35.5, 15.5, -18.5, 52.5)):
        return lng <= -11.0 or lng >= 42.0 or lat <= -31.0
    return False
