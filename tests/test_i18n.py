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
