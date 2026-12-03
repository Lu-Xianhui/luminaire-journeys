from pathlib import Path


PROJECT_ROOT = Path(__file__).parents[1]


def test_home_has_verified_quote_fallback(client):
    html = client.get("/index").get_data(as_text=True)

    assert "行到水穷处，坐看云起时。" in html
    assert "王维《终南别业》" in html
    assert 'id="classic-quote-next"' in html
    assert 'aria-label="换一页古典原文"' in html
    assert 'target="_blank" rel="noopener noreferrer"' in html
    assert 'js/classic-quotes.js' in html
    assert "安静地接住你" not in html


def test_classic_quote_script_contains_only_text_safe_rendering():
    script = (PROJECT_ROOT / "app" / "static" / "js" / "classic-quotes.js").read_text(encoding="utf-8")

    expected_originals = [
        "行到水穷处，坐看云起时。",
        "明月松间照，清泉石上流。",
        "水光潋滟晴方好，山色空蒙雨亦奇。",
        "朝辞白帝彩云间，千里江陵一日还。",
        "月日は百代の過客にしてゆきかふ年も又旅人なり。",
        "あら海や佐渡に橫たふ天河",
        "閑さや岩にしみ込せみの聲",
        "から衣きつゝなれにしつましあれは遙々きぬる旅をしそ思",
        "春の海終日のたりのたり哉",
        "I travel not to go anywhere, but to go. I travel for travel’s sake. The great affair is to move;",
        "Afoot and light-hearted I take to the open road,",
        "Only that day dawns to which we are awake. There is more day to dawn. The sun is but a morning star.",
        "If adventures will not befall a young lady in her own village, she must seek them abroad.",
    ]
    for original in expected_originals:
        assert original in script

    assert script.count("sourceUrl:") == 13
    assert "sessionStorage" in script
    assert "innerHTML" not in script
