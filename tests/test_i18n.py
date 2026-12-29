"""Tests for multi-language key maps (zh / en / ja) and locale switching."""
from pathlib import Path
from urllib.parse import urlencode

from PIL import Image

from app.services.i18n import (
    DEFAULT_LOCALE,
    html_lang_for,
    load_catalog,
    locale_codes,
    supported_locales,
    t,
)
from app.services.index_manager import add_journey
from app.services.library_state import remember_source
from app.services.scrapbook_materials import MATERIALS


def test_locales_registry_and_complete_key_parity():
    codes = locale_codes()
    assert {"zh", "en", "ja"}.issubset(set(codes))
    base = load_catalog(DEFAULT_LOCALE)
    assert len(base) > 100
    for item in supported_locales():
        catalog = load_catalog(item["code"])
        assert set(catalog.keys()) == set(base.keys()), f"Key mismatch in {item['code']}"
        for key, value in catalog.items():
            assert value.strip(), f"Empty value for {item['code']}:{key}"
    for material in MATERIALS:
        key = f"scrapbook.material.{material['id']}"
        for code in ("zh", "en", "ja"):
            assert key in load_catalog(code)


def test_interpolation_and_fallback():
    assert t("scrapbook.materials.cat_all", locale="zh", count=60) == "全部装饰 · 60 种"
    assert t("scrapbook.materials.cat_all", locale="en", count=60) == "All Decor · 60 items"
    assert t("scrapbook.materials.cat_all", locale="ja", count=60) == "すべての飾り · 60 種"
    assert t("nonexistent.key", locale="en") == "nonexistent.key"
    assert html_lang_for("zh") == "zh-CN"
    assert html_lang_for("en") == "en"
    assert html_lang_for("ja") == "ja"


def test_language_switch_endpoint_and_page_rendering(client, app, tmp_path):
    source = tmp_path / "photos"
    source.mkdir()
    Image.new("RGB", (60, 40), "#8eaa99").save(source / "sample.jpg")
    jid = add_journey(source, "Kyoto Trip", [dict(path="sample.jpg", lat=35.0, lng=135.7, timestamp="2026-10-20T10:30:00", caption="Rain")])
    remember_source(Path(app.config["LIBRARY_STATE_FILE"]), source)
    query = urlencode({"source": str(source)})

    # Reject unsupported language
    assert client.post("/api/language", json={"lang": "xx"}).status_code == 400

    # Switch to English via API cookie
    resp = client.post("/api/language", json={"lang": "en"})
    assert resp.status_code == 200
    assert resp.json["lang"] == "en"

    for url, expected in [
        ("/", "Open Journal"),
        ("/index", "Open My Journeys"),
        ("/journal/", "My Journeys"),
        ("/journal/upload", "Add a New Journey"),
        ("/journal/scan", "Scan an Existing Folder"),
        ("/caption/", "Words from a Photograph"),
        ("/recommend/", "Nearby Discoveries"),
        (f"/scrapbook/?{query}", "Travel Scrapbooks"),
        (f"/scrapbook/journey/{jid}?{query}", "All Decor · 60 items"),
    ]:
        page = client.get(url)
        assert page.status_code == 200, url
        html = page.get_data(as_text=True)
        assert 'lang="en"' in html, url
        assert expected in html, f"{url} missing {expected!r}"

    # Switch to Japanese via API cookie
    resp_ja = client.post("/api/language", json={"lang": "ja"})
    assert resp_ja.status_code == 200
    html_home_ja = client.get("/index").get_data(as_text=True)
    assert 'lang="ja"' in html_home_ja and "旅の一覧をひらく" in html_home_ja
    html_sb_ja = client.get(f"/scrapbook/journey/{jid}?{query}").get_data(as_text=True)
    assert 'lang="ja"' in html_sb_ja and "すべての飾り · 60 種" in html_sb_ja
    # Decorative English script subtitles stay untranslated
    assert "Moments on a string" in html_sb_ja and "Little treasures" in html_sb_ja


def test_map_view_and_map_document_i18n_and_single_typography_link(client, app, tmp_path):
    source = tmp_path / "kansai"
    source.mkdir()
    Image.new("RGB", (60, 40), "#8eaa99").save(source / "kyoto.jpg")
    Image.new("RGB", (60, 40), "#a88f70").save(source / "osaka.jpg")
    jid = add_journey(
        source,
        "Kansai Walk",
        [
            dict(path="kyoto.jpg", lat=35.0116, lng=135.7681, timestamp="2026-10-20T09:00:00"),
            dict(path="osaka.jpg", lat=34.6937, lng=135.5023, timestamp="2026-10-20T14:00:00"),
        ],
    )
    remember_source(Path(app.config["LIBRARY_STATE_FILE"]), source)
    query = urlencode({"source": str(source)})

    # English map shell + iframe document
    assert client.post("/api/language", json={"lang": "en"}).status_code == 200
    map_page_en = client.get(f"/journal/journey/{jid}/map?{query}").get_data(as_text=True)
    assert "Back to Journeys" in map_page_en
    assert "Edit Chapter" in map_page_en
    assert "2 regions visited" in map_page_en
    assert 'aria-label="Previous region"' in map_page_en
    assert 'aria-label="Next region"' in map_page_en

    map_doc_en = client.get(f"/journal/api/journey/{jid}/map-document?{query}").get_data(as_text=True)
    assert 'lang="en"' in map_doc_en
    assert map_doc_en.count("typography.css") == 1
    assert "Photo route planner" in map_doc_en
    assert "Snap to road (Bus)" in map_doc_en
    assert "Shape route" in map_doc_en

    # Japanese map shell + iframe document
    assert client.post("/api/language", json={"lang": "ja"}).status_code == 200
    map_page_ja = client.get(f"/journal/journey/{jid}/map?{query}").get_data(as_text=True)
    assert "扉頁を編集" in map_page_ja
    assert "2 つの地域を巡る" in map_page_ja
    assert 'aria-label="次の地域"' in map_page_ja

    map_doc_ja = client.get(f"/journal/api/journey/{jid}/map-document?{query}").get_data(as_text=True)
    assert 'lang="ja"' in map_doc_ja
    assert map_doc_ja.count("typography.css") == 1
    assert "写真ルート案内" in map_doc_ja
    assert "道路に沿わせる（バス）" in map_doc_ja
    assert "経路を調整" in map_doc_ja

    # Route fallback reason localization keeps zh intact and translates en/ja
    from app.routes.journal import _localize_route_fallback
    assert "Over 80 km" in _localize_route_fallback("两地相距超过 80 公里，步行路线已保持直线", locale="en")
    assert "80 km" in _localize_route_fallback("两地相距超过 80 公里，步行路线已保持直线", locale="ja")
    assert "retry" in _localize_route_fallback("步行路线服务暂时不可用，已先保持直线，稍后可重试", locale="en").lower()
    assert "再試行" in _localize_route_fallback("公交服务暂时无法连接，已保留直线，稍后可重试。", locale="ja")

    # Query-string ?lang=en on map view propagates to iframe src even when cookie is zh
    assert client.post("/api/language", json={"lang": "zh"}).status_code == 200
    qs_map = client.get(f"/journal/journey/{jid}/map?{query}&lang=en").get_data(as_text=True)
    assert "Back to Journeys" in qs_map
    assert "lang=en" in qs_map

    # Bare :lang(ja) must not override global vintage typography on <html lang="ja">
    typo_css = client.get("/static/css/typography.css").get_data(as_text=True)
    assert ".classic-quote-text:lang(ja)" in typo_css
    assert "\n:lang(ja)" not in typo_css
