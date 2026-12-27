"""Build the bundled offline region index from Natural Earth 1:10m, version 5.1.1.

Development only: install pyshp, shapely 2 and opencc-python-reimplemented.
Run python tools/build_region_atlas.py <source_directory>. The directory should contain
admin_1_states_provinces.zip and admin_0_countries.zip (10m_cultural), plus
geography_regions_polys.zip and coastline.zip (10m_physical). The source URLs are
https://naturalearth.s3.amazonaws.com/<category>/ne_10m_<filename>.
Natural Earth data is public domain: https://www.naturalearthdata.com/about/terms-of-use/
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import io
import json
import logging
import math
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import shapefile
from opencc import OpenCC
from shapely import STRtree, box, clip_by_rect, make_valid, union_all
from shapely.geometry import shape

from region_groups import REGION_NAMES, area_code

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "app/data/region-atlas.zip"
STEP = 3
SCALE = 10000
PADDING = .18
SHA256 = {
    "admin_1_states_provinces": "efc59726337323058f9446210adc96673179cd344e053666ee3d28cb58ba2b05",
    "admin_0_countries": "ce1ac7036499a0edd641fbc093cd209a98f96a49d2eca8480aaacad35138a7f6",
    "geography_regions_polys": "cb7b9db200284ed1551f20eacc7f3333e9b5f311c19f7cb2670694529f688682",
    "coastline": "bfa04cdbcbef07ef90dfca1dabb48062eca29900a113df0f389303e255484017",
}


def records(folder, name):
    path = folder / (name + ".zip")
    if hashlib.sha256(path.read_bytes()).hexdigest() != SHA256[name]:
        raise ValueError(f"Unexpected Natural Earth edition: {path}")
    with ZipFile(path) as data:
        fields = {ext: io.BytesIO(data.read(f"ne_10m_{name}.{ext}")) for ext in ("dbf", "shp", "shx")}
        with shapefile.Reader(**fields, encoding="utf8") as reader:
            for row in reader.iterShapeRecords():
                yield row.record.as_dict(), shape(row.shape.__geo_interface__)


def polygons(geometry):
    if geometry.is_empty:
        return
    if geometry.geom_type == "Polygon":
        yield geometry
    elif hasattr(geometry, "geoms"):
        for part in geometry.geoms:
            yield from polygons(part)


def seal_outline(geom):
    """Project the largest contiguous landmass for the small ink seal."""
    land = max(polygons(geom), key=lambda p: p.area)
    west, south, east, north = land.bounds
    dx = max(.05, math.cos(math.radians((south + north) / 2)))
    factor = 96 / max((east - west) * dx, north - south, 1e-8)
    simplified = land.simplify(1.1 / factor)
    cx, cy = (east + west) / 2, (south + north) / 2
    return [[round(50 + (x - cx) * dx * factor), round(50 + (cy - y) * factor)]
            for x, y in simplified.exterior.coords[:-1]]


def landscape(country, code, lat, lon, coastal, terrain):
    """A small companion print selected from geography, separately from national artwork."""
    if country in {"ATA", "GRL", "HMD", "ATF", "SGS"} or abs(lat) > 68:
        return "arctic"
    if country == "AUS":
        return "australian" if coastal else "outback"
    if country == "NZL":
        return "zealand"
    if code in {"FR-GUF", "FR-MTQ", "FR-GUA", "FR-MAY", "FR-LRE", "ES-CN"}:
        return "amazon" if code == "FR-GUF" else "islands"
    if country in {"KOR", "PRK"}:
        return "china-sea" if coastal else "korea"
    if country in {"NPL", "BTN"} or code in {"IN-LA", "IN-HP", "IN-SK", "IN-UT", "IN-JK", "CN-54"}:
        return "himalaya"
    if "Desert" in terrain or (country in {"DZA", "LBY", "MRT", "SAU", "OMN", "NAM", "ARE"} and not coastal):
        return "desert"
    if country == "EGY":
        return "nile"
    if country in {"MAR", "DZA", "TUN", "LBY"}:
        return "maghreb"
    if country in {"MLI", "NER", "TCD", "SDN", "BFA", "SEN", "MRT", "ERI"}:
        return "sahel"
    if country in {"SYC", "MUS", "MDV", "COM", "IOT"} or (country == "MDG" and coastal):
        return "indian-ocean"
    if country in {"GHA", "GNB", "GIN", "CIV", "LBR", "SLE", "NGA", "TGO", "BEN", "GMB"}:
        return "west-africa" if coastal else "savanna"
    if country in {"CAF", "COD", "GAB", "COG", "CMR", "GNQ", "STP"}:
        return "rainforest" if abs(lat) < 6 else "savanna"
    if country in {"ZAF", "LSO", "SWZ", "NAM"}:
        return "southern" if lat < -30 else "savanna"
    if country in {"ETH", "KEN", "TZA", "UGA", "RWA", "BDI", "MOZ", "ZMB", "ZWE", "MWI", "AGO", "BWA", "SSD", "SOM"}:
        if coastal:
            return "indian-ocean"
        return "east-highland" if "Range/mtn" in terrain or country in {"ETH", "RWA"} else "savanna"
    if country == "CAN":
        return "taiga" if lat > 55 else "canada"
    if country == "MEX":
        return "mesoamerica" if lon > -93 else "mexico"
    if country in {"BLZ", "GTM", "HND", "SLV"}:
        return "mesoamerica"
    if -92 < lon < -58 and 9 < lat < 28:
        return "caribbean"
    if country in {"BRA", "GUY", "SUR", "COL", "ECU", "BOL", "PER", "CHL", "ARG", "URY", "PRY", "VEN"}:
        if lat < -42:
            return "patagonia"
        if "Range/mtn" in terrain and lon < -63:
            return "andes"
        if -16 < lat < 7 and lon < -48:
            return "amazon"
        if country == "BRA":
            return "brazil" if coastal else "pampas"
        return "pampas" if lat < -20 else "andes"
    if country in {"NLD", "BEL"}:
        return "lowlands"
    if country in {"LTU", "EST", "LVA"}:
        return "baltic"
    if country in {"NOR", "ISL", "FRO"}:
        return "fjord" if coastal else "taiga"
    if country in {"SWE", "FIN", "DNK", "ALD"}:
        return "nordic" if lat < 62 else "taiga"
    if country in {"CHE", "AUT", "LIE"} or code in {"IT-21", "IT-23", "IT-32", "FR-ARA", "DE-BY"}:
        return "alps"
    if country == "FRA":
        return "med" if code in {"FR-PAC", "FR-OCC", "FR-COR"} else "oceanic" if coastal else "french"
    if country in {"ESP", "PRT", "AND"}:
        return "med-island" if code == "ES-PM" else "iberia"
    if country in {"ITA", "GRC", "ALB", "MNE", "HRV", "CYP", "MLT", "CYN", "TUR"}:
        return "med-island" if coastal else "med" if lon < 29 else "plateau"
    if country in {"DEU", "LUX", "POL", "CZE", "SVK", "HUN", "SVN", "SRB", "ROU", "BGR", "BIH"}:
        return "central" if "Range/mtn" not in terrain else "mountains"
    if country in {"BLR", "UKR", "MDA"} or (country == "RUS" and lon < 50 and lat < 60):
        return "east"
    if country in {"MNG", "KAZ"} or code == "CN-15":
        return "steppe"
    if country in {"UZB", "TKM", "TJK", "KGZ", "AFG", "IRN"}:
        return "silk" if "Range/mtn" not in terrain else "mountains"
    if country in {"IND", "PAK", "LKA", "BGD"}:
        if code in {"IN-AS", "IN-KL", "IN-WB"} or country == "LKA":
            return "monsoon"
        return "delta" if country == "BGD" else "india"
    if country in {"THA", "KHM", "LAO", "MMR", "VNM"}:
        return "delta" if "Delta" in terrain or 9 < lat < 11 else "seasia"
    if country in {"SGP", "MYS", "BRN"}:
        return "malay" if coastal or country == "SGP" else "paddy"
    if country in {"PHL", "IDN", "TLS", "PNG"}:
        return "volcano" if "Range/mtn" in terrain else "islands" if coastal else "paddy"
    if country in {"ARE", "SAU", "IRQ", "OMN", "BHR", "YEM", "QAT", "KWT", "JOR", "SYR", "LBN"}:
        return "desert-city"
    if "Plateau" in terrain or "Gorge" in terrain:
        return "plateau"
    if "Range/mtn" in terrain or "Foothills" in terrain:
        return "mountains"
    if coastal and abs(lat) < 26:
        return "coral" if country in {"KIR", "TUV", "MHL", "FSM", "PLW", "COK"} else "islands"
    if coastal:
        return "oceanic"
    if abs(lat) > 54:
        return "taiga"
    return "paddy" if 0 < lat < 31 and 90 < lon < 140 else "valley"


def pack_geometry(geom):
    for polygon in polygons(geom):
        rings = []
        for ring in (polygon.exterior, *polygon.interiors):
            pairs = [[round(x * SCALE), round(y * SCALE)] for x, y in ring.coords[:-1]]
            if len(pairs) >= 3:
                rings.append(pairs)
        if rings:
            yield [[round(n * SCALE) for n in polygon.bounds], rings]


def put_json(archive, name, obj):
    entry = ZipInfo(name)
    entry.external_attr = 0o644 << 16
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()
    archive.writestr(entry, raw, compress_type=ZIP_DEFLATED, compresslevel=9)


def build(folder):
    logging.getLogger("shapefile").setLevel(logging.ERROR)
    converter = OpenCC("t2s")
    countries = {row["ADM0_A3"]: row for row, _ in records(folder, "admin_0_countries")}
    geography = list(records(folder, "geography_regions_polys"))
    terrain_tree = STRtree([g for _, g in geography])
    coast_tree = STRtree([g for _, g in records(folder, "coastline")])
    rows = list(records(folder, "admin_1_states_provinces"))
    frequencies = Counter(row["iso_3166_2"].strip() for row, _ in rows)
    grouped = defaultdict(list)
    metadata = {}
    for row, geometry in rows:
        code = area_code(row, frequencies)
        country = "CHN" if code.startswith("CN-") else row["adm0_a3"]
        label = REGION_NAMES.get(code) or row["name_zh"] or row["name_en"] or row["name"]
        # Several records in 5.1.1 inherit the same translated parent name.
        # Retain the more specific source name instead of relabelling the whole area.
        if country == "LVA" and row["name_en"] == "Valmiera" and row["name"] != "Valmiera":
            label = row["name"]
        if country == "MDG":
            label = row["name"]
        if country == "IRL" and row["type_en"] == "City":
            label = label.removesuffix("郡") + "市"
        if country == "LVA" and row["type_en"] == "Republican City":
            label += "市"
        if country == "CAN" and code not in {"CA-NT", "CA-NU", "CA-YT"} and not label.endswith("省"):
            label += "省"
        if country == "DEU" and code not in {"DE-BE", "DE-HB", "DE-HH"} and not label.endswith("州"):
            label += "州"
        label = {
            "AFG-1769": "潘杰希尔省", "AFG-1753": "代孔迪省", "MWI-1194": "卡龙加县",
            "RU-ALT": "阿尔泰边疆区", "UA-30": "基辅市", "UA-32": "基辅州",
            "TT-ETO": "东多巴哥", "TT-WTO": "西多巴哥", "GY-ES": "埃塞奎博群岛-西德梅拉拉区",
            "IRL-724": "北蒂珀雷里", "IRL-5572": "南蒂珀雷里", "PER-587": "利马市",
            "PHL-5527": "哥打巴托市", "AZE-5562": "连科兰市", "AZE-5564": "舍基市",
            "YE-SA": "萨那市", "SC-13": "马埃大安塞区", "ARE-344": "富查伊拉中立区",
            "ARE-347": "赛赫穆代拉中立区",
        }.get(code, label)
        if code in metadata:
            assert country == metadata[code][0], code
        metadata[code] = (country, converter.convert(label))
        if not geometry.is_valid:
            geometry = make_valid(geometry)
        grouped[code].extend(polygons(geometry))
    catalog = {}
    dedicated = {}
    for family in ("asia", "us", "uk"):
        manifest = ROOT / "app/static/img/regions/detail" / family / "manifest.json"
        dedicated.update(json.loads(manifest.read_text(encoding="utf-8")))
    tiles = defaultdict(list)
    for code, pieces in sorted(grouped.items()):
        country, label = metadata[code]
        geom = union_all(pieces) if len(pieces) > 1 else pieces[0]
        main = max(polygons(geom), key=lambda g: g.area)
        pt = main.representative_point()
        terrain = {geography[i][0]["FEATURECLA"] for i in terrain_tree.query(pt, predicate="intersects")}
        coastal = bool(len(coast_tree.query(main, predicate="dwithin", distance=.008)))
        scene = landscape(country, code, pt.y, pt.x, coastal, terrain)
        if code in dedicated:
            label = dedicated[code]["label"]
        catalog[code] = [country, label, scene, seal_outline(geom)]
        # Keep small islands and holes. A padded border allows for waterfront positions.
        for part in polygons(geom):
            part = part.simplify(min(.002, math.sqrt(part.area) / 100))
            west, south, east, north = part.bounds
            for x in range(math.floor((west-PADDING)/STEP), math.floor((east+PADDING)/STEP)+1):
                for y in range(math.floor((south-PADDING)/STEP), math.floor((north+PADDING)/STEP)+1):
                    clipped = clip_by_rect(part, x*STEP-PADDING, y*STEP-PADDING,
                                           (x+1)*STEP+PADDING, (y+1)*STEP+PADDING)
                    for bounds, rings in pack_geometry(clipped):
                        tiles[x, y].append([code, bounds, rings])
    labels = {k:converter.convert(r["NAME_ZH"] or r["NAME"]) for k, r in countries.items()}
    labels.update(CHN="中国", KOR="韩国", PRK="朝鲜", PGA="南沙群岛", CYN="塞浦路斯北部",
                  ESB="泽凯利亚", WSB="阿克罗蒂里")
    assert set(catalog) == {code for parts in tiles.values() for code, _, _ in parts}
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(TARGET.with_suffix(".tmp"), "w") as archive:
        put_json(archive, "catalog.json", {
            "source": "Natural Earth 1:10m v5.1.1", "step": STEP, "scale": SCALE,
            "countries": labels, "areas": catalog,
        })
        for (x, y), contents in sorted(tiles.items()):
            put_json(archive, f"{x}_{y}.json", contents)
    TARGET.with_suffix(".tmp").replace(TARGET)
    print(len(rows), "source records,", len(catalog), "illustration areas,", len(tiles), "tiles,", TARGET.stat().st_size, "bytes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    build(parser.parse_args().folder)
