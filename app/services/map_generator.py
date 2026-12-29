"""生成可缩放、可注记的 Leaflet 旅行日志地图。"""
from __future__ import annotations

import html
import json
import logging
import math
from pathlib import Path
from typing import Optional

from app.services.i18n import get_locale, html_lang_for, t

logger = logging.getLogger(__name__)

ROUTE_COLORS = ["#9c443b", "#31594f", "#5c6074", "#9a7044", "#426477"]


def _bearing(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """返回以正北为 0°、顺时针递增的方位角。"""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    delta_lng = math.radians(lng2 - lng1)
    x = math.sin(delta_lng) * math.cos(phi2)
    y = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(delta_lng)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def generate_map_html(
    points: list[dict],
    title: str = "旅行轨迹",
    *,
    output_path: Optional[Path] = None,
    journey_id: str = "",
    source: str = "",
    entry_api: str = "",
    font_stylesheet: str = "",
    locale: Optional[str] = None,
) -> str:
    """生成地图文档。

    ``entry_api`` 非空时，地图点击与现有标记都可以直接新增/编辑日志文字。
    所有动态数据通过 JSON 注入并由 DOM API 渲染，避免日志文字破坏脚本或 HTML。
    """
    clean_points = []
    for index, raw in enumerate(points):
        try:
            lat = float(raw["lat"])
            lng = float(raw["lng"])
        except (KeyError, TypeError, ValueError):
            lat = lng = None
        if lat is not None and not (
            math.isfinite(lat)
            and math.isfinite(lng)
            and -90 <= lat <= 90
            and -180 <= lng <= 180
        ):
            lat = lng = None
        clean_points.append(
            {
                "id": str(raw.get("id") or f"point-{index}"),
                "lat": lat,
                "lng": lng,
                "time": str(raw.get("time")) if raw.get("time") else None,
                "caption": str(raw.get("caption") or ""),
                "kind": "manual" if raw.get("kind") == "manual" else "photo",
                "imgUrl": str(raw.get("img_url") or ""),
                "previewUrl": str(raw.get("preview_url") or raw.get("img_url") or ""),
            }
        )
    clean_points.sort(key=lambda point: (point["time"] is None, point["time"] or "", point["id"]))

    active_locale = locale or get_locale()
    tr = lambda key: t(key, locale=active_locale)
    config = {
        "journeyId": journey_id,
        "source": source,
        "entryApi": entry_api,
        "editable": bool(journey_id and source and entry_api),
        "title": title,
        "routeColors": ROUTE_COLORS,
        "locale": active_locale,
    }
    points_json = _script_json(clean_points)
    config_json = _script_json(config)
    safe_title = html.escape(title)

    document = _MAP_TEMPLATE.replace("__HTML_LANG__", html.escape(html_lang_for(active_locale), quote=True))
    document = document.replace("__TITLE__", safe_title)
    for token, key in (
        ("__PAGE_SUFFIX__", "journal.map_view.fallback_title"),
        ("__MAP_ARIA__", "journal.map_doc.map_aria"),
        ("__MAP_HINT__", "journal.map_doc.hint"),
        ("__MAP_LOADING__", "journal.map_doc.loading_tiles"),
        ("__SIDEBAR_ARIA__", "journal.map_doc.sidebar_aria"),
        ("__EDITOR_TITLE__", "journal.map_doc.editor_default_title"),
        ("__EDITOR_CLOSE__", "journal.map_doc.editor_close_aria"),
        ("__PHOTO_ALT__", "journal.map_doc.photo_alt"),
        ("__PHOTO_OPEN_ARIA__", "journal.map_doc.photo_open_aria"),
        ("__CAPTION_LABEL__", "journal.map_doc.caption_label"),
        ("__CAPTION_PLACEHOLDER__", "journal.map_doc.caption_placeholder"),
        ("__TIME_LABEL__", "journal.map_doc.time_label"),
        ("__DATA_NOTE__", "journal.map_doc.data_note"),
        ("__DELETE_BTN__", "journal.map_doc.delete_btn"),
        ("__CANCEL_BTN__", "journal.map_doc.cancel_btn"),
        ("__SAVE_BTN__", "journal.map_doc.save_btn"),
        ("__LIGHTBOX_CLOSE__", "journal.map_doc.lightbox_close_aria"),
        ("__LIGHTBOX_ALT__", "journal.map_doc.lightbox_alt"),
    ):
        document = document.replace(token, html.escape(tr(key), quote=True))
    document = document.replace(
        "__FONT_STYLESHEET__",
        '<link rel="stylesheet" href="' + html.escape(font_stylesheet, quote=True) + '">'
        if font_stylesheet else "",
    )
    document = document.replace("__POINTS_JSON__", points_json)
    document = document.replace("__CONFIG_JSON__", config_json)
    if output_path:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(document, encoding="utf-8")
        logger.info("地图已保存: %s", output_path)
    return document


def _script_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")


_MAP_TEMPLATE = r'''<!DOCTYPE html>
<html lang="__HTML_LANG__">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
  <title>__TITLE__ · __PAGE_SUFFIX__</title>
  <link rel="preconnect" href="https://unpkg.com">
  <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
  <link rel="stylesheet" href="https://unpkg.com/leaflet.markercluster@1.5.3/dist/MarkerCluster.css">
  <style>
    :root {
      --paper: #f2ecdf;
      --paper-deep: #e7ddca;
      --ink: #34362f;
      --muted: #766f63;
      --line: rgba(91, 75, 58, .22);
      --vermilion: #9c443b;
      --pine: #31594f;
      --shadow: 0 18px 48px rgba(39, 31, 22, .18);
      --font-journal: "Book Antiqua", "Palatino Linotype", "Garamond", "FangSong", "STFangsong", "Kaiti SC", "KaiTi", serif;
      --font-round: "Monotype Corsiva", "Gabriola", "French Script MT", "Garamond", "Palatino Linotype", "STKaiti", "KaiTi", serif;
      --font-numeral: "Monotype Corsiva", "French Script MT", "Gabriola", "Garamond", "Palatino Linotype", serif;
    }
    * { box-sizing: border-box; }
    html, body { width: 100%; height: 100%; margin: 0; color: var(--ink); }
    body {
      overflow: hidden;
      font-family: var(--font-journal);
      background: var(--paper);
    }
    button, textarea, input { font: inherit; }
    .shell { display: grid; grid-template-columns: minmax(0, 1fr) 356px; height: 100%; }
    #map { position: relative; min-width: 0; height: 100%; background: #d9d5ca; }
    #map::after {
      content: "";
      position: absolute;
      inset: 0;
      z-index: 400;
      pointer-events: none;
      box-shadow: inset -12px 0 28px rgba(50, 39, 27, .08);
    }
    .leaflet-tile { filter: grayscale(.18) saturate(.58) sepia(.06) contrast(.92) brightness(1.04); }
    .leaflet-control-zoom a {
      color: var(--ink) !important;
      background: rgba(246, 241, 231, .92) !important;
      border-color: var(--line) !important;
    }
    .leaflet-control-attribution { max-width: min(72vw, 520px); opacity: .72; background: rgba(247,242,232,.94) !important; font-size: 9px; }
    .map-hint {
      position: absolute;
      z-index: 700;
      left: 50%;
      top: 14px;
      transform: translateX(-50%);
      max-width: calc(100% - 32px);
      padding: 9px 15px;
      border: 1px solid rgba(91, 75, 58, .2);
      border-radius: 999px;
      color: var(--ink);
      background: rgba(247, 242, 232, .9);
      box-shadow: 0 8px 24px rgba(50, 42, 31, .12);
      backdrop-filter: blur(12px);
      font-size: 13px;
      letter-spacing: .06em;
      pointer-events: none;
      animation: hintIn .8s cubic-bezier(.2,.8,.2,1) both;
    }
    .map-network-state {
      position: absolute;
      z-index: 710;
      right: 14px;
      bottom: 14px;
      max-width: min(360px, calc(100% - 28px));
      padding: 9px 12px;
      border: 1px solid rgba(91,75,58,.2);
      border-radius: 3px;
      color: var(--muted);
      background: rgba(247,242,232,.94);
      box-shadow: 0 7px 20px rgba(50,42,31,.1);
      font: 12px/1.55 var(--font-journal);
      pointer-events: none;
      transition: opacity .45s ease;
    }
    .map-network-state.is-ready { opacity: 0; }
    .map-network-state.is-error {
      right: auto;
      bottom: auto;
      left: 50%;
      top: 50%;
      width: min(430px, calc(100% - 30px));
      padding: 18px 20px;
      border-left: 3px solid var(--vermilion);
      color: var(--ink);
      transform: translate(-50%,-50%);
      background: #f7f2e8;
      box-shadow: var(--shadow), inset 0 0 0 6px rgba(105,87,65,.025);
      font-family: "Iowan Old Style", "Songti SC", "SimSun", serif;
      font-size: 13px;
      line-height: 1.75;
    }
    .sidebar {
      min-width: 0;
      position: relative;
      z-index: 800;
      display: flex;
      flex-direction: column;
      height: 100%;
      overflow: hidden;
      border-left: 1px solid var(--line);
      background:
        radial-gradient(circle at 80% 4%, rgba(156, 68, 59, .055), transparent 28%),
        linear-gradient(112deg, rgba(255,255,255,.2), transparent 42%, rgba(111,82,51,.018)),
        var(--paper);
    }
    .sidebar::before {
      content: "";
      position: absolute;
      z-index: 0;
      top: 10px;
      bottom: 10px;
      left: 8px;
      width: 9px;
      pointer-events: none;
      opacity: .92;
      background:
        linear-gradient(135deg, transparent 42%, rgba(111,82,51,.13) 44% 55%, transparent 57%) 1px 22px / 4px 4px repeat-y,
        linear-gradient(45deg, transparent 42%, rgba(111,82,51,.13) 44% 55%, transparent 57%) 4px 22px / 4px 4px repeat-y,
        linear-gradient(45deg, transparent 42%, rgba(111,82,51,.13) 44% 55%, transparent 57%) 1px 26px / 4px 4px repeat-y,
        linear-gradient(135deg, transparent 42%, rgba(111,82,51,.13) 44% 55%, transparent 57%) 4px 26px / 4px 4px repeat-y,
        linear-gradient(90deg, rgba(111,82,51,.14) 0 1px, transparent 1px 6px, rgba(158,122,73,.085) 6px 7px, transparent 7px);
      -webkit-mask-image: linear-gradient(180deg, transparent, #000 3%, #000 97%, transparent);
      mask-image: linear-gradient(180deg, transparent, #000 3%, #000 97%, transparent);
    }
    .sidebar > * { position: relative; z-index: 1; }
    .sidebar-head { padding: 24px 25px 17px; border-bottom: 1px solid var(--line); }
    .eyebrow {
      display: flex;
      align-items: center;
      gap: 9px;
      margin-bottom: 9px;
      color: var(--vermilion);
      font: italic 600 11px/1.2 var(--font-journal);
      letter-spacing: .22em;
      text-transform: uppercase;
    }
    .eyebrow::before { content: ""; width: 20px; height: 1px; background: currentColor; }
    h1 { margin: 0; font-family: var(--font-round); font-size: clamp(25px, 2.5vw, 32px); font-weight: 500; letter-spacing: .045em; }
    .summary { margin: 9px 0 0; color: var(--muted); font-size: 14px; line-height: 1.65; }
    .entries { flex: 1; overflow: auto; padding: 12px 14px 120px 27px; scrollbar-width: thin; }
    .entry {
      width: 100%;
      display: grid;
      grid-template-columns: 38px minmax(0, 1fr) 54px;
      gap: 10px;
      align-items: center;
      margin: 0 0 7px;
      padding: 10px;
      border: 1px solid transparent;
      border-radius: 4px;
      color: inherit;
      background: rgba(255,255,255,.34);
      text-align: left;
      cursor: pointer;
      transition: transform .28s ease, background .28s ease, border-color .28s ease, box-shadow .28s ease;
      animation: entryIn .5s cubic-bezier(.2,.8,.2,1) both;
    }
    .entry:hover, .entry[aria-current="true"] {
      transform: translateX(-3px);
      border-color: rgba(156, 68, 59, .27);
      background: rgba(255,255,255,.74);
      box-shadow: 0 7px 20px rgba(53, 43, 30, .07);
    }
    .entry.is-unlocated { border-color: rgba(156,68,59,.2); border-style: dashed; }
    .entry.is-unlocated .entry-time { color: var(--vermilion); }
    .entry-index {
      width: 32px; height: 32px; display: grid; place-items: center;
      border: 1px solid rgba(156, 68, 59, .42); border-radius: 50%;
      color: var(--vermilion); font: italic 600 14px/1 var(--font-numeral);
    }
    .entry-copy { min-width: 0; }
    .entry-time { display: block; color: var(--muted); font-size: 12px; letter-spacing: .025em; }
    .entry-caption { display: block; overflow: hidden; margin-top: 3px; font-size: 15px; white-space: nowrap; text-overflow: ellipsis; }
    .entry-thumb { width: 54px; height: 42px; object-fit: cover; border-radius: 2px; background: var(--paper-deep); }
    .entry-seal { width: 36px; height: 36px; display: grid; place-items: center; justify-self: end; color: var(--vermilion); border: 1px solid currentColor; border-radius: 50%; font-size: 9px; transform: rotate(-8deg); }
    .empty {
      display: grid; place-items: center; min-height: 260px; padding: 32px; color: var(--muted);
      text-align: center; line-height: 1.9; font-size: 13px;
    }
    .editor {
      --editor-limit: calc(100dvh - 48px);
      position: absolute;
      z-index: 4;
      right: 12px;
      bottom: 12px;
      left: 12px;
      max-height: var(--editor-limit);
      overflow: visible;
      isolation: isolate;
      padding: 0;
      border: 0;
      background: transparent;
      transform: translate3d(0,calc(100% + 36px),0) scale(.975);
      visibility: hidden;
      will-change: transform;
      transition: transform .22s cubic-bezier(.22,.72,.22,1) 70ms, visibility 0s linear .29s;
      pointer-events: none;
    }
    .editor.open { transform: translate3d(0,0,0) scale(1); visibility: visible; transition-delay: 0ms; pointer-events: auto; }
    .editor.closing { visibility: visible; animation: postcardStackClose .24s cubic-bezier(.4,0,.7,.2) both; pointer-events: none; }
    .editor-stack-sheet {
      position: absolute;
      inset: -18px 2px 3px;
      z-index: 0;
      pointer-events: none;
      border: 1px solid rgba(101,78,53,.2);
      border-radius: 4px;
      opacity: 0;
      background:
        linear-gradient(90deg, transparent 0 61%, rgba(126,91,57,.07) 61% 61.4%, transparent 61.4%),
        repeating-linear-gradient(0deg, transparent 0 19px, rgba(99,75,50,.055) 20px, transparent 21px 39px),
        #e8dcc7;
      box-shadow: 0 9px 24px rgba(47,36,23,.13);
      transform: translate3d(0,15px,0) scale(.955);
      transform-origin: 62% 88%;
      transition: transform .18s cubic-bezier(.22,.72,.22,1), opacity .12s ease;
    }
    .editor-stack-sheet.back-left { background-color: #e8dcc7; }
    .editor-stack-sheet.back-right { background-color: #dde3da; }
    .editor-stack-sheet::after {
      content: "POST";
      position: absolute;
      top: 13px;
      right: 15px;
      padding: 3px 4px 2px;
      border: 1px solid rgba(121,81,55,.22);
      color: rgba(121,81,55,.34);
      font: italic 600 8px/1 var(--font-numeral);
      letter-spacing: .12em;
    }
    .editor.open .editor-stack-sheet.back-left { opacity: .9; transform: translate3d(-10px,7px,0) rotate(-2.6deg) scale(.984); }
    .editor.open .editor-stack-sheet.back-right { opacity: .8; transform: translate3d(10px,9px,0) rotate(2.05deg) scale(.98); }
    .editor-paper {
      position: relative;
      z-index: 2;
      max-height: var(--editor-limit);
      overflow-y: auto;
      overscroll-behavior: contain;
      scrollbar-gutter: stable;
      padding: 17px;
      border: 1px solid rgba(91,75,58,.25);
      border-radius: 5px;
      background:
        radial-gradient(circle at 91% 7%, rgba(156,68,59,.045), transparent 23%),
        linear-gradient(112deg, rgba(255,255,255,.28), transparent 42%),
        #f9f5ed;
      box-shadow: var(--shadow), inset 0 0 0 4px rgba(114,87,57,.025);
      transform: translate3d(0,6px,0);
      transition: transform .2s cubic-bezier(.22,.72,.22,1);
    }
    .editor.open .editor-paper { transform: translate3d(0,-5px,0); transition-delay: 55ms; }
    .editor-mark { margin-left: auto; display: inline-flex; align-items: center; gap: 7px; flex: none; pointer-events: none; }
    .editor-calligraphy { color: rgba(126,55,48,.7); font: 500 14px/1 var(--font-hand); letter-spacing: .13em; white-space: nowrap; }
    .editor-wax {
      position: relative;
      flex: none;
      width: 31px;
      height: 30px;
      display: grid;
      place-items: center;
      border-radius: 48% 52% 45% 55% / 55% 46% 54% 45%;
      color: rgba(255,239,215,.8);
      background:
        radial-gradient(circle at 38% 30%, rgba(255,255,255,.2), transparent 24%),
        radial-gradient(circle, #a84d3f 0 56%, #87382f 72%, #6f2d28 100%);
      box-shadow: 0 3px 7px rgba(78,40,31,.24), inset 0 0 0 2px rgba(91,38,32,.32);
      font: 500 14px/1 var(--font-hand);
      transform: rotate(-8deg);
      pointer-events: none;
    }
    .editor-wax::after { content: ""; position: absolute; inset: 5px; border: 1px solid rgba(255,224,191,.36); border-radius: 50%; }
    .editor-wax i { position: relative; z-index: 1; font: normal 500 14px/1 var(--font-hand); transform: rotate(8deg); }
    .editor-head {
      position: sticky; top: 0; z-index: 4;
      display: flex; justify-content: space-between; gap: 12px; align-items: flex-start;
      margin-bottom: 12px; padding: 7px 0 9px;
      border-bottom: 1px solid rgba(91,75,58,.1);
      background: rgba(249,245,237,.97);
    }
    .editor-head > div:first-child { min-width: 0; }
    .editor-title { margin: 0; font-family: var(--font-round); font-size: 20px; font-weight: 500; letter-spacing: .035em; }
    .coordinates { margin-top: 4px; color: var(--muted); font: 10px/1.4 ui-monospace, monospace; }
    .close {
      width: 30px; height: 30px; border: 0; border-radius: 50%; color: var(--muted);
      background: transparent; cursor: pointer; transition: background .2s, transform .2s;
    }
    .close:hover { background: var(--paper-deep); transform: rotate(8deg); }
    .editor-photo {
      display: none; width: 100%; max-height: 156px; object-fit: cover; margin-bottom: 11px;
      border-radius: 3px; cursor: zoom-in;
    }
    label { display: block; margin: 9px 0 5px; color: var(--muted); font-size: 13px; letter-spacing: .04em; }
    textarea, input[type="datetime-local"] {
      width: 100%; border: 0; border-bottom: 1px solid var(--line); border-radius: 0;
      outline: none; color: var(--ink); background: transparent;
    }
    textarea { min-height: 78px; padding: 8px 1px; resize: vertical; line-height: 1.7; }
    input[type="datetime-local"] { padding: 8px 1px; font-size: 12px; }
    textarea:focus, input:focus { border-color: var(--vermilion); }
    .editor-data-note { margin: 11px 0 0; padding: 9px 10px; border-left: 2px solid rgba(49,89,79,.5); color: var(--muted); background: rgba(49,89,79,.045); font: 12px/1.6 var(--font-journal); }
    .editor-actions { display: flex; align-items: center; gap: 8px; margin-top: 14px; }
    .action {
      min-height: 36px; padding: 8px 15px; border: 1px solid var(--line); border-radius: 3px;
      color: var(--ink); background: transparent; cursor: pointer; letter-spacing: .05em;
      transition: transform .2s, background .2s, border-color .2s;
    }
    .action:hover { transform: translateY(-1px); border-color: rgba(156,68,59,.5); }
    .action.primary { color: #fffaf0; border-color: var(--vermilion); background: var(--vermilion); }
    .action.danger { display: none; margin-right: auto; color: var(--vermilion); }
    .status { min-height: 16px; margin: 8px 0 0; color: var(--pine); font-size: 11px; }
    .marker-pin {
      position: relative; display: grid; place-items: center;
      animation: markerIn .42s cubic-bezier(.2,.9,.25,1.2) both;
    }
    .marker-pin.photo {
      width: 32px; height: 43px; padding-bottom: 5px;
      color: #173f3e;
      border: 1px solid rgba(42,101,97,.82);
      clip-path: polygon(12% 0,88% 0,98% 30%,83% 66%,50% 100%,17% 66%,2% 30%);
      background: linear-gradient(145deg, #91d7cf 0%, #69c0b9 42%, #4ca39f 78%, #347b79 100%);
      filter: drop-shadow(0 4px 5px rgba(36,75,73,.3));
    }
    .marker-pin.photo::before {
      content: ""; position: absolute; inset: 4px 6px 10px;
      border: 1px solid rgba(253,248,234,.68);
      border-radius: 50% 50% 38% 38% / 34% 34% 66% 66%;
    }
    .marker-pin.photo::after {
      content: ""; position: absolute; top: 5px; left: 50%; width: 7px; height: 12px;
      transform: translateX(-50%);
      background:
        radial-gradient(circle at 50% 3px, transparent 0 1.7px, rgba(255,250,237,.84) 1.9px 2.8px, transparent 3px),
        linear-gradient(rgba(255,250,237,.72),rgba(255,250,237,.72)) center 7px / 1px 6px no-repeat;
    }
    .marker-pin.photo span {
      position: relative; z-index: 1; margin-top: 13px;
      color: #173f3e; text-shadow: 0 1px rgba(255,255,255,.5);
      font: italic 600 13px/1 var(--font-numeral); letter-spacing: -.02em;
    }
    .marker-pin.manual {
      width: 28px; height: 28px; margin-top: 7px;
      color: #934a3e; background: #f7efdf;
      border: 1.5px solid rgba(147,74,62,.92); border-radius: 3px;
      box-shadow: inset 0 0 0 2px rgba(147,74,62,.14), 0 4px 9px rgba(65,45,30,.22);
      transform: rotate(-7deg);
    }
    .marker-pin.manual span { font: 600 12px/1 "Noto Serif SC", "Songti SC", serif; }
    .custom-marker {
      display: grid !important; place-items: start center;
      border: 0 !important; background: transparent !important;
    }
    .direction-arrow { border: 0 !important; background: transparent !important; }
    .route-arrow {
      display: block; width: 0; height: 0;
      border-right: 5px solid transparent; border-bottom: 13px solid var(--vermilion); border-left: 5px solid transparent;
      filter: drop-shadow(0 1px 1px rgba(255,255,255,.8));
      transform: rotate(var(--bearing)); transform-origin: 50% 55%; opacity: .88;
    }
    .cluster-mark {
      display: grid; grid-template-rows: 1fr auto; place-items: center;
      padding: 6px 3px 5px; border: 2px solid rgba(154,112,68,.74); border-radius: 50%;
      color: #624a31; background: rgba(246,237,216,.94);
      box-shadow: 0 0 0 3px rgba(246,237,216,.66), 0 5px 15px rgba(53,45,32,.24);
      font-family: var(--font-journal); line-height: 1;
    }
    .cluster-count { align-self: end; font: italic 600 17px/1 var(--font-numeral); }
    .cluster-unit { align-self: start; margin-top: 1px; font-size: 10px; font-weight: 600; letter-spacing: -.04em; }
    .cluster-small { width: 44px; height: 44px; }
    .cluster-medium { width: 52px; height: 52px; border-color: rgba(91,108,76,.76); color: #42533a; background: rgba(235,237,214,.95); }
    .cluster-large { width: 60px; height: 60px; border-color: rgba(55,91,80,.78); color: #294f46; background: rgba(225,235,216,.95); }
    .cluster-shell { border: 0 !important; background: transparent !important; }
    dialog {
      max-width: min(92vw, 1100px); max-height: 92vh; padding: 0; border: 0; border-radius: 4px;
      background: #171813; box-shadow: 0 30px 100px rgba(0,0,0,.55);
    }
    dialog::backdrop { background: rgba(22,21,18,.76); backdrop-filter: blur(6px); }
    dialog img { display: block; max-width: 92vw; max-height: 88vh; object-fit: contain; }
    .lightbox-close { position: absolute; top: 10px; right: 10px; color: white; background: rgba(0,0,0,.45); }
    @keyframes markerIn { from { opacity: 0; translate: 0 10px; scale: .7; } to { opacity: 1; translate: 0 0; scale: 1; } }
    @keyframes entryIn { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: translateY(0); } }
    @keyframes hintIn { from { opacity: 0; transform: translate(-50%,-10px); } to { opacity: 1; transform: translate(-50%,0); } }
    @keyframes postcardStackClose { from { transform: translate3d(0,0,0) scale(1); } to { transform: translate3d(0,calc(100% + 36px),0) scale(.975); } }
    @media (max-width: 760px) {
      .shell { grid-template-columns: 1fr; grid-template-rows: minmax(50%, 1fr) 42%; }
      .sidebar { border-top: 1px solid var(--line); border-left: 0; }
      .sidebar::before { display: none; }
      .sidebar-head { padding: 13px 18px 10px; }
      .summary { display: none; }
      .entries { padding: 12px 14px 105px; }
      .editor { position: fixed; z-index: 1200; right: 8px; bottom: 8px; left: 8px; }
      .editor.open .editor-stack-sheet.back-left { transform: translate3d(-4px,4px,0) rotate(-1deg) scale(.988); }
      .editor.open .editor-stack-sheet.back-right { transform: translate3d(4px,6px,0) rotate(.8deg) scale(.984); }
      .map-hint { top: 8px; }
      .map-network-state { right:8px; bottom:8px; max-width:calc(100% - 16px); }
      body.editor-active .leaflet-control-container,
      body.editor-active .map-hint,
      body.editor-active .map-network-state { visibility:hidden; }
    }
    @media (max-width: 760px) and (max-height: 520px) and (orientation: landscape) and (min-aspect-ratio: 4/3) {
      .shell { grid-template-rows: minmax(0, 54%) minmax(0, 46%); }
      .sidebar-head { flex: 0 0 auto; padding: 5px 12px 4px; }
      .sidebar-head .eyebrow { display: none; }
      .sidebar-head h1 { overflow: hidden; font-size: 16px; white-space: nowrap; text-overflow: ellipsis; }
      .entries { min-height: 0; padding: 5px 8px 12px; }
      .entry { margin-bottom: 4px; padding: 7px 8px; }
      .editor { --editor-limit: calc(100dvh - 28px); }
      .editor-paper { padding: 12px; }
      .editor-mark { display: none; }
      .editor-photo { max-height: 96px; }
      .map-hint { max-width: calc(100% - 112px); padding: 5px 10px; font-size: 10px; letter-spacing: .02em; white-space: nowrap; }
    }
    @media (max-width: 380px) {
      .editor-calligraphy { display: none; }
      .editor-actions { display: grid; grid-template-columns: 1fr 1fr; }
      .action.danger { grid-column: 1 / -1; margin-right: 0; }
    }
    @media (prefers-reduced-motion: reduce) {
      *, *::before, *::after { animation-duration: .01ms !important; transition-duration: .01ms !important; }
      .editor, .editor-paper, .editor-stack-sheet { transition: none !important; transition-delay: 0s !important; }
      .editor.closing { animation: none !important; }
    }
    @media (prefers-contrast: more), (forced-colors: active) {
      .sidebar::before { display: none; }
    }
    @media (forced-colors: active) {
      .editor-stack-sheet, .editor-mark { display: none; }
      .editor-paper { color: CanvasText; background: Canvas; border: 2px solid CanvasText; box-shadow: none; }
      .marker-pin.photo, .marker-pin.manual, .cluster-mark {
        color: ButtonText; background: ButtonFace; border-color: ButtonText;
        box-shadow: none; filter: none;
      }
      .route-arrow { border-bottom-color: CanvasText; filter: none; }
    }
  </style>
  __FONT_STYLESHEET__
</head>
<body>
  <div class="shell">
    <div id="map" aria-label="__MAP_ARIA__">
      <div class="map-hint" id="map-hint">__MAP_HINT__</div>
      <div class="map-network-state" id="map-network-state" role="status">__MAP_LOADING__</div>
    </div>
    <aside class="sidebar" aria-label="__SIDEBAR_ARIA__">
      <header class="sidebar-head">
        <div class="eyebrow">Travel journal</div>
        <h1>__TITLE__</h1>
        <p class="summary" id="summary"></p>
      </header>
      <div class="entries" id="entries"></div>
      <form class="editor" id="editor" inert aria-hidden="true">
        <span class="editor-stack-sheet back-left" aria-hidden="true"></span>
        <span class="editor-stack-sheet back-right" aria-hidden="true"></span>
        <div class="editor-paper">
          <div class="editor-head">
            <div><h2 class="editor-title" id="editor-title">__EDITOR_TITLE__</h2><div class="coordinates" id="coordinates"></div></div>
            <span class="editor-mark" aria-hidden="true"><span class="editor-calligraphy">旅笺</span><span class="editor-wax"><i>旅</i></span></span>
            <button class="close" id="editor-close" type="button" aria-label="__EDITOR_CLOSE__">×</button>
          </div>
          <img class="editor-photo" id="editor-photo" alt="__PHOTO_ALT__" role="button" tabindex="0" aria-label="__PHOTO_OPEN_ARIA__">
          <label for="caption">__CAPTION_LABEL__</label>
          <textarea id="caption" maxlength="10000" placeholder="__CAPTION_PLACEHOLDER__"></textarea>
          <label for="entry-time">__TIME_LABEL__</label>
          <input id="entry-time" type="datetime-local">
          <p class="editor-data-note">__DATA_NOTE__</p>
          <div class="editor-actions">
            <button class="action danger" id="delete-entry" type="button">__DELETE_BTN__</button>
            <button class="action" id="cancel-entry" type="button">__CANCEL_BTN__</button>
            <button class="action primary" id="save-entry" type="submit">__SAVE_BTN__</button>
          </div>
          <p class="status" id="status" role="status"></p>
        </div>
      </form>
    </aside>
  </div>
  <dialog id="lightbox"><button class="close lightbox-close" type="button" aria-label="__LIGHTBOX_CLOSE__">×</button><img alt="__LIGHTBOX_ALT__"></dialog>

  <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
  <script src="https://unpkg.com/leaflet.markercluster@1.5.3/dist/leaflet.markercluster.js"></script>
  <script>
    "use strict";
    let points = __POINTS_JSON__;
    const config = __CONFIG_JSON__;
    const mapNetworkState = document.getElementById("map-network-state");
    function setMapNetworkState(kind, message) {
      mapNetworkState.className = "map-network-state" + (kind ? " is-" + kind : "");
      mapNetworkState.textContent = message;
    }
    if (!window.L || typeof window.L.markerClusterGroup !== "function") {
      setMapNetworkState("error", "在线地图组件暂时没有加载。旅程索引与原始照片没有受到影响；联网后刷新本页，即可重新加载 unpkg 地图组件和 OpenStreetMap 底图。");
      document.getElementById("map-hint").textContent = "地图暂不可用 · 右侧仍可补写照片说明并预览大图";
      initializeOfflineJournal();
    } else {
      initializeJourneyMap();
    }

    function initializeOfflineJournal() {
      let activePoint = null;
      let entryLimit = 160;
      let editorFocusTimer = null;
      let editorCloseTimer = null;
      let editorTrigger = null;
      const entriesEl = document.getElementById("entries");
      const summaryEl = document.getElementById("summary");
      const editor = document.getElementById("editor");
      const editorTitle = document.getElementById("editor-title");
      const coordinates = document.getElementById("coordinates");
      const captionInput = document.getElementById("caption");
      const timeInput = document.getElementById("entry-time");
      const photoEl = document.getElementById("editor-photo");
      const deleteButton = document.getElementById("delete-entry");
      const statusEl = document.getElementById("status");
      const saveButton = document.getElementById("save-entry");
      const lightbox = document.getElementById("lightbox");
      const mapElement = document.getElementById("map");

      if (!config.editable) {
        captionInput.readOnly = true;
        timeInput.disabled = true;
        saveButton.hidden = true;
        document.getElementById("cancel-entry").textContent = "关闭";
      }

      function formatTime(value) {
        if (!value) return "时间未记";
        const date = new Date(value);
        if (Number.isNaN(date.getTime())) return String(value).replace("T", " ").slice(0, 16);
        return new Intl.DateTimeFormat("zh-CN", { year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }).format(date);
      }
      function toLocalInput(value) {
        if (!value) return "";
        const date = new Date(value);
        if (Number.isNaN(date.getTime())) return String(value).slice(0, 16);
        const local = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
        return local.toISOString().slice(0, 16);
      }
      function isLocated(point) {
        return Number.isFinite(point.lat) && Number.isFinite(point.lng)
          && point.lat >= -90 && point.lat <= 90
          && point.lng >= -180 && point.lng <= 180;
      }
      function makeSeal(text) {
        const seal = document.createElement("span");
        seal.className = "entry-seal";
        seal.textContent = text;
        return seal;
      }
      function renderEntries() {
        entriesEl.replaceChildren();
        const unlocatedCount = points.filter(function(point) { return !isLocated(point); }).length;
        summaryEl.textContent = points.length
          ? points.length + (config.editable ? " 页旅记 · 地图暂不可用，仍可补写文字" : " 个历史足迹 · 轻量只读")
            + (unlocatedCount ? " · " + unlocatedCount + " 张待定位" : "")
          : "这本旅记还是一张白纸";
        if (!points.length) {
          const empty = document.createElement("div");
          empty.className = "empty";
          empty.textContent = config.editable
            ? "地图组件暂时没有加载，现阶段不能新增地点。\n联网后刷新即可继续；已有旅记仍可在右侧翻阅。"
            : "这段旅程尚无可显示的足迹。";
          entriesEl.appendChild(empty);
          return;
        }
        const visiblePoints = points.slice(0, entryLimit);
        if (activePoint && !visiblePoints.some(function(point) { return point.id === activePoint.id; })) visiblePoints.unshift(activePoint);
        visiblePoints.forEach(function(point) {
          const index = points.findIndex(function(item) { return item.id === point.id; });
          const button = document.createElement("button");
          button.type = "button";
          button.className = "entry";
          button.dataset.pointId = String(point.id);
          if (!isLocated(point)) button.classList.add("is-unlocated");
          button.style.animationDelay = Math.min(index * 30, 360) + "ms";
          button.setAttribute("aria-current", activePoint && activePoint.id === point.id ? "true" : "false");
          const number = document.createElement("span");
          number.className = "entry-index";
          number.textContent = String(index + 1).padStart(2, "0");
          const copy = document.createElement("span");
          copy.className = "entry-copy";
          const time = document.createElement("span");
          time.className = "entry-time";
          time.textContent = (isLocated(point) ? "" : "待定位 · ") + formatTime(point.time);
          const caption = document.createElement("span");
          caption.className = "entry-caption";
          caption.textContent = point.caption || (point.kind === "manual" ? "一页未写完的手记" : "为这张照片写一句话");
          copy.append(time, caption);
          button.append(number, copy);
          if (point.imgUrl) {
            const image = document.createElement("img");
            image.className = "entry-thumb";
            image.src = point.imgUrl;
            image.alt = "";
            image.loading = "lazy";
            image.addEventListener("error", function() { image.replaceWith(makeSeal("影")); });
            button.appendChild(image);
          } else {
            button.appendChild(makeSeal(point.kind === "manual" ? "记" : "影"));
          }
          button.addEventListener("click", function() { openExisting(point); });
          entriesEl.appendChild(button);
        });
        if (entryLimit < points.length) {
          const more = document.createElement("button");
          more.type = "button";
          more.className = "action";
          more.style.cssText = "width:100%;margin:10px 0 20px";
          more.textContent = "再翻 " + Math.min(160, points.length - entryLimit) + " 个足迹";
          more.addEventListener("click", function() { entryLimit += 160; renderEntries(); });
          entriesEl.appendChild(more);
        }
      }
      function syncEntrySelection(point) {
        entriesEl.querySelectorAll('.entry[aria-current="true"]').forEach(function(button) { button.setAttribute("aria-current", "false"); });
        if (!point) return;
        const selected = Array.from(entriesEl.querySelectorAll(".entry")).find(function(button) { return button.dataset.pointId === String(point.id); });
        if (selected) selected.setAttribute("aria-current", "true");
      }
      function scheduleEditorFocus() {
        if (editorFocusTimer !== null) window.clearTimeout(editorFocusTimer);
        editorFocusTimer = window.setTimeout(function() {
          editorFocusTimer = null;
          if (editor.classList.contains("open") && !lightbox.open) captionInput.focus();
        }, 260);
      }
      function openExisting(point) {
        const located = isLocated(point);
        if (editorCloseTimer !== null) window.clearTimeout(editorCloseTimer);
        editorCloseTimer = null;
        editor.classList.remove("closing");
        if (!editor.classList.contains("open")) editorTrigger = document.activeElement;
        activePoint = point;
        editorTitle.textContent = point.kind === "manual" ? "重读这一页" : (config.editable ? "为照片补一行字" : "历史足迹");
        coordinates.textContent = located
          ? point.lat.toFixed(5) + ", " + point.lng.toFixed(5) + " · 地图暂不可用"
          : "尚未定位 · 联网后可在地图补点";
        captionInput.value = point.caption || "";
        timeInput.value = toLocalInput(point.time);
        deleteButton.style.display = config.editable && point.kind === "manual" ? "inline-flex" : "none";
        if (point.imgUrl) {
          photoEl.src = point.imgUrl;
          photoEl.dataset.preview = point.previewUrl || point.imgUrl;
          photoEl.style.display = "block";
        } else {
          photoEl.removeAttribute("src");
          photoEl.style.display = "none";
        }
        statusEl.textContent = config.editable
          ? (located ? "地图暂不可用；文字和时间仍可保存" : "地图暂不可用；可先补写文字，联网后再定位")
          : "轻量只读旅记 · 地图组件暂不可用";
        editor.removeAttribute("inert");
        editor.setAttribute("aria-hidden", "false");
        editor.classList.add("open");
        document.body.classList.add("editor-active");
        syncEntrySelection(point);
        scheduleEditorFocus();
      }
      function closeEditor() {
        if (editorFocusTimer !== null) window.clearTimeout(editorFocusTimer);
        editorFocusTimer = null;
        if (editorCloseTimer !== null) window.clearTimeout(editorCloseTimer);
        editor.classList.add("closing");
        editor.setAttribute("inert", "");
        editor.setAttribute("aria-hidden", "true");
        editor.classList.remove("open");
        document.body.classList.remove("editor-active");
        activePoint = null;
        statusEl.textContent = "";
        syncEntrySelection(null);
        if (editorTrigger && typeof editorTrigger.focus === "function") editorTrigger.focus({ preventScroll: true });
        editorTrigger = null;
        const closeDelay = window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 250;
        editorCloseTimer = window.setTimeout(function() { editor.classList.remove("closing"); editorCloseTimer = null; }, closeDelay);
      }
      async function saveExistingEntry(event) {
        event.preventDefault();
        if (!config.editable) return;
        if (!activePoint) {
          statusEl.textContent = "地图组件暂不可用，不能新增地点；请联网后刷新再试";
          return;
        }
        saveButton.disabled = true;
        statusEl.textContent = "正在把文字收好……";
        const payload = { source: config.source, caption: captionInput.value.trim(), timestamp: timeInput.value || null };
        try {
          const response = await fetch(config.entryApi + "/" + encodeURIComponent(activePoint.id), {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
          });
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || "保存失败");
          Object.assign(activePoint, { caption: data.entry.caption, time: data.entry.timestamp });
          points.sort(function(a, b) { return (a.time || "9999").localeCompare(b.time || "9999"); });
          renderEntries();
          statusEl.textContent = "文字已收进旅记";
          window.parent.postMessage({ type: "luminaire:journey-changed" }, window.location.origin);
          window.setTimeout(closeEditor, 650);
        } catch (error) {
          statusEl.textContent = error.message;
        } finally {
          saveButton.disabled = false;
        }
      }
      async function removeEntry() {
        if (!activePoint || activePoint.kind !== "manual" || !config.editable) return;
        deleteButton.disabled = true;
        statusEl.textContent = "正在移除这条注记……";
        try {
          const response = await fetch(config.entryApi + "/" + encodeURIComponent(activePoint.id), {
            method: "DELETE",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ source: config.source })
          });
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || "移除失败");
          points = points.filter(function(point) { return point.id !== activePoint.id; });
          closeEditor();
          window.parent.postMessage({ type: "luminaire:journey-changed" }, window.location.origin);
        } catch (error) {
          statusEl.textContent = error.message;
        } finally {
          deleteButton.disabled = false;
        }
      }

      mapElement.addEventListener("click", function(event) {
        if (event.target.closest(".map-network-state, .map-hint")) return;
        setMapNetworkState("error", "地图组件暂时没有加载，不能新增地点或补坐标；右侧已有照片和手记仍可编辑。联网后刷新本页再试。");
      });
      document.getElementById("editor-close").addEventListener("click", closeEditor);
      document.getElementById("cancel-entry").addEventListener("click", closeEditor);
      document.addEventListener("keydown", function(event) {
        if (event.key !== "Escape" || !editor.classList.contains("open") || lightbox.open) return;
        event.preventDefault(); closeEditor();
      });
      deleteButton.addEventListener("click", removeEntry);
      editor.addEventListener("submit", saveExistingEntry);
      function openOfflineLightbox() {
        lightbox.querySelector("img").src = photoEl.dataset.preview || photoEl.src;
        if (!lightbox.open) lightbox.showModal();
      }
      photoEl.addEventListener("click", openOfflineLightbox);
      photoEl.addEventListener("keydown", function(event) {
        if (event.key !== "Enter" && event.key !== " ") return;
        event.preventDefault();
        openOfflineLightbox();
      });
      lightbox.querySelector("button").addEventListener("click", function() { lightbox.close(); });
      lightbox.addEventListener("click", function(event) { if (event.target === lightbox) lightbox.close(); });
      renderEntries();
    }

    function initializeJourneyMap() {
    const map = L.map("map", { zoomControl: true, worldCopyJump: true, preferCanvas: true });
    map.createPane("routeArrowPane");
    map.getPane("routeArrowPane").style.zIndex = "420";
    map.getPane("routeArrowPane").style.pointerEvents = "none";
    let baseTilesReady = false;
    let baseTileErrors = 0;
    const baseTiles = L.tileLayer("https://{s}.tile.openstreetmap.fr/osmfr/{z}/{x}/{y}.png", {
      attribution: "&copy; OpenStreetMap contributors", subdomains: "abc", maxZoom: 20
    });
    baseTiles.on("load", function() {
      baseTilesReady = true;
      setMapNetworkState("ready", "在线底图已连接 · OpenStreetMap");
    });
    baseTiles.on("tileerror", function() {
      baseTileErrors += 1;
      if (!baseTilesReady && baseTileErrors >= 2) {
        setMapNetworkState("error", "在线底图暂时没有加载；足迹、路线和本地日志仍可使用。联网后刷新本页，可恢复 OpenStreetMap 底图。");
      }
    });
    baseTiles.addTo(map);
    window.setTimeout(function() {
      if (!baseTilesReady) {
        setMapNetworkState("error", "在线底图响应较慢；足迹、路线和本地日志仍保存在本机。请检查网络，稍后刷新以重试 OpenStreetMap 底图。");
      }
    }, 8000);

    const markerById = new Map();
    const markers = L.markerClusterGroup({
      maxClusterRadius: 54, showCoverageOnHover: false, spiderfyOnMaxZoom: true,
      disableClusteringAtZoom: 17, chunkedLoading: true, chunkInterval: 80, chunkDelay: 24,
      iconCreateFunction: function(cluster) {
        const count = cluster.getChildCount();
        const size = count < 10 ? "small" : count < 50 ? "medium" : "large";
        const px = size === "small" ? 44 : size === "medium" ? 52 : 60;
        const label = count + " 张照片，点击展开";
        return L.divIcon({ html: '<div class="cluster-mark cluster-' + size + '" title="' + label + '" aria-label="' + label + '"><span class="cluster-count">' + count + '</span><span class="cluster-unit">张照片</span></div>', className: "cluster-shell", iconSize: [px, px] });
      }
    });
    map.addLayer(markers);
    const manualMarkers = L.layerGroup().addTo(map);
    const routeLayer = L.layerGroup().addTo(map);
    const arrowLayer = L.layerGroup();
    let activePoint = null;
    let pendingLocation = null;
    let placementPending = false;
    let entryLimit = 160;
    let lastMarkerPointId = null;
    let editorFocusTimer = null;
    let editorCloseTimer = null;
    let editorTrigger = null;

    const entriesEl = document.getElementById("entries");
    const summaryEl = document.getElementById("summary");
    const editor = document.getElementById("editor");
    const editorTitle = document.getElementById("editor-title");
    const coordinates = document.getElementById("coordinates");
    const captionInput = document.getElementById("caption");
    const timeInput = document.getElementById("entry-time");
    const photoEl = document.getElementById("editor-photo");
    const deleteButton = document.getElementById("delete-entry");
    const statusEl = document.getElementById("status");
    const saveButton = document.getElementById("save-entry");
    const lightbox = document.getElementById("lightbox");
    if (!config.editable) {
      captionInput.readOnly = true;
      timeInput.disabled = true;
      saveButton.hidden = true;
      document.getElementById("cancel-entry").textContent = "关闭";
    }

    function formatTime(value) {
      if (!value) return "时间未记";
      const date = new Date(value);
      if (Number.isNaN(date.getTime())) return String(value).replace("T", " ").slice(0, 16);
      return new Intl.DateTimeFormat("zh-CN", { year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }).format(date);
    }
    function toLocalInput(value) {
      if (!value) return "";
      const date = new Date(value);
      if (Number.isNaN(date.getTime())) return String(value).slice(0, 16);
      const local = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
      return local.toISOString().slice(0, 16);
    }
    function isLocated(point) {
      return Number.isFinite(point.lat) && Number.isFinite(point.lng)
        && point.lat >= -90 && point.lat <= 90
        && point.lng >= -180 && point.lng <= 180;
    }
    function markerIcon(point, index) {
      const markerKind = point.kind === "manual" ? "manual" : "photo";
      return L.divIcon({
        html: '<div class="marker-pin ' + markerKind + '"><span>' + (point.kind === "manual" ? "记" : index) + '</span></div>',
        className: "custom-marker", iconSize: [44, 48],
        iconAnchor: point.kind === "manual" ? [22, 35] : [22, 43], popupAnchor: [0, -40]
      });
    }
    function markerLabel(point) {
      const description = point.caption || formatTime(point.time);
      return point.kind === "photo" && (point.previewUrl || point.imgUrl)
        ? description + " · 单击打开日志，再次点击或双击查看大图"
        : description + " · 单击打开手记";
    }
    function openLightbox(point) {
      const previewUrl = point && point.kind === "photo" && (point.previewUrl || point.imgUrl);
      if (!previewUrl) return false;
      const previewImage = lightbox.querySelector("img");
      previewImage.src = previewUrl;
      previewImage.alt = point.caption ? "照片大图：" + point.caption : "照片大图";
      if (!lightbox.open) lightbox.showModal();
      return true;
    }
    function activateMarker(point, event, forcePreview) {
      L.DomEvent.stopPropagation(event);
      if (forcePreview && event.originalEvent) L.DomEvent.preventDefault(event.originalEvent);
      const repeated = lastMarkerPointId === point.id
        || (activePoint && activePoint.id === point.id && editor.classList.contains("open"));
      if (forcePreview || repeated) {
        if (!activePoint || activePoint.id !== point.id || !editor.classList.contains("open")) openExisting(point, false);
        lastMarkerPointId = point.id;
        if (openLightbox(point)) return;
      }
      lastMarkerPointId = point.id;
      openExisting(point, false);
    }
    function renderMarkers() {
      markers.clearLayers();
      manualMarkers.clearLayers();
      markerById.clear();
      const photoBatch = [], manualBatch = [];
      points.forEach(function(point, index) {
        if (!isLocated(point)) return;
        const label = markerLabel(point);
        const marker = L.marker([point.lat, point.lng], {
          icon: markerIcon(point, index + 1), title: label, alt: label, keyboard: true
        });
        marker.on("add", function() {
          const markerElement = marker.getElement();
          if (markerElement) markerElement.setAttribute("aria-label", label);
        });
        marker.on("click", function(event) { activateMarker(point, event, false); });
        marker.on("dblclick", function(event) { activateMarker(point, event, true); });
        (point.kind === "manual" ? manualBatch : photoBatch).push(marker);
        markerById.set(point.id, marker);
      });
      markers.addLayers(photoBatch);
      manualMarkers.addLayer(L.layerGroup(manualBatch));
    }
    function routePoints() {
      const located = points.filter(isLocated);
      const photos = located.filter(function(point) { return point.kind !== "manual"; });
      return photos.length > 1 ? photos : located.filter(function(point) { return point.time; });
    }
    function bearing(a, b) {
      const toRad = Math.PI / 180;
      const p1 = a.lat * toRad, p2 = b.lat * toRad, dl = (b.lng - a.lng) * toRad;
      const x = Math.sin(dl) * Math.cos(p2);
      const y = Math.cos(p1) * Math.sin(p2) - Math.sin(p1) * Math.cos(p2) * Math.cos(dl);
      return (Math.atan2(x, y) / toRad + 360) % 360;
    }
    function renderRoute() {
      routeLayer.clearLayers(); arrowLayer.clearLayers();
      const route = routePoints();
      if (route.length < 2) return;
      const chunkSize = Math.max(2, Math.ceil(route.length / config.routeColors.length));
      for (let start = 0, colorIndex = 0; start < route.length - 1; start += chunkSize - 1, colorIndex += 1) {
        const section = route.slice(start, Math.min(route.length, start + chunkSize));
        L.polyline(section.map(function(point) { return [point.lat, point.lng]; }), { color: config.routeColors[colorIndex % config.routeColors.length], weight: 3, opacity: .74, lineCap: "round" }).addTo(routeLayer);
      }
      const step = Math.max(1, Math.ceil((route.length - 1) / 90));
      for (let index = 0; index < route.length - 1; index += step) {
        const first = route[index], second = route[index + 1];
        const midpoint = [(first.lat + second.lat) / 2, (first.lng + second.lng) / 2];
        const angle = bearing(first, second).toFixed(2) + "deg";
        L.marker(midpoint, { pane: "routeArrowPane", interactive: false, keyboard: false, icon: L.divIcon({ html: '<span class="route-arrow" style="--bearing:' + angle + '"></span>', className: "direction-arrow", iconSize: [12, 14], iconAnchor: [6, 7] }) }).addTo(arrowLayer);
      }
      syncArrowVisibility();
    }
    function syncArrowVisibility() {
      const shouldShow = map.getZoom() >= 17;
      if (shouldShow && !map.hasLayer(arrowLayer)) map.addLayer(arrowLayer);
      if (!shouldShow && map.hasLayer(arrowLayer)) map.removeLayer(arrowLayer);
    }
    function renderEntries() {
      entriesEl.replaceChildren();
      const unlocatedCount = points.filter(function(point) { return !isLocated(point); }).length;
      summaryEl.textContent = points.length
        ? points.length + (config.editable ? " 页旅记 · 点击照片或标记可以补写" : " 个历史足迹 · 轻量只读")
          + (unlocatedCount ? " · " + unlocatedCount + " 张待定位" : "")
        : "这本旅记还是一张白纸";
      if (config.editable) {
        document.getElementById("map-hint").textContent = unlocatedCount
          ? "先点右侧待定位照片，再点地图定位 · 笔尖为序号，圆章为照片数"
          : "蒂芙尼蓝笔尖是旅记序号 · 浅色圆章是照片数量 · 点击空白处写手记";
      }
      if (!points.length) {
        const empty = document.createElement("div");
        empty.className = "empty";
        empty.textContent = config.editable ? "这段旅程还没有照片或手记。\n先在地图上点一下，写下第一笔吧。" : "这段旅程尚无可显示的足迹。";
        entriesEl.appendChild(empty);
        return;
      }
      const visiblePoints = points.slice(0, entryLimit);
      if (activePoint && !visiblePoints.some(function(point) { return point.id === activePoint.id; })) visiblePoints.unshift(activePoint);
      visiblePoints.forEach(function(point) {
        const index = points.findIndex(function(item) { return item.id === point.id; });
        const button = document.createElement("button");
        button.type = "button"; button.className = "entry";
        button.dataset.pointId = String(point.id);
        if (!isLocated(point)) button.classList.add("is-unlocated");
        button.style.animationDelay = Math.min(index * 30, 360) + "ms";
        button.setAttribute("aria-current", activePoint && activePoint.id === point.id ? "true" : "false");
        const number = document.createElement("span"); number.className = "entry-index"; number.textContent = String(index + 1).padStart(2, "0");
        const copy = document.createElement("span"); copy.className = "entry-copy";
        const time = document.createElement("span"); time.className = "entry-time"; time.textContent = (isLocated(point) ? "" : "待定位 · ") + formatTime(point.time);
        const caption = document.createElement("span"); caption.className = "entry-caption"; caption.textContent = point.caption || (point.kind === "manual" ? "一页未写完的手记" : (config.editable ? (isLocated(point) ? "为这张照片写一句话" : "点开照片，再点地图补上位置") : "历史地图中的照片位置"));
        copy.append(time, caption);
        button.append(number, copy);
        if (point.imgUrl) {
          const image = document.createElement("img"); image.className = "entry-thumb"; image.src = point.imgUrl; image.alt = ""; image.loading = "lazy";
          image.addEventListener("error", function() { image.replaceWith(makeSeal("影")); });
          button.appendChild(image);
        } else button.appendChild(makeSeal(point.kind === "manual" ? "记" : "影"));
        button.addEventListener("click", function() {
          const repeated = activePoint && activePoint.id === point.id && editor.classList.contains("open");
          if (repeated && openLightbox(point)) return;
          focusPoint(point);
        });
        entriesEl.appendChild(button);
      });
      if (entryLimit < points.length) {
        const more = document.createElement("button");
        more.type = "button"; more.className = "action";
        more.style.cssText = "width:100%;margin:10px 0 20px";
        more.textContent = "再翻 " + Math.min(160, points.length - entryLimit) + " 个足迹";
        more.addEventListener("click", function() { entryLimit += 160; renderEntries(); });
        entriesEl.appendChild(more);
      }
    }
    function syncEntrySelection(point) {
      entriesEl.querySelectorAll('.entry[aria-current="true"]').forEach(function(button) { button.setAttribute("aria-current", "false"); });
      if (!point) return;
      const selected = Array.from(entriesEl.querySelectorAll(".entry")).find(function(button) { return button.dataset.pointId === String(point.id); });
      if (selected) selected.setAttribute("aria-current", "true");
    }
    function scheduleEditorFocus() {
      if (editorFocusTimer !== null) window.clearTimeout(editorFocusTimer);
      editorFocusTimer = window.setTimeout(function() {
        editorFocusTimer = null;
        if (editor.classList.contains("open") && !lightbox.open) captionInput.focus();
      }, 260);
    }
    function makeSeal(text) { const seal = document.createElement("span"); seal.className = "entry-seal"; seal.textContent = text; return seal; }
    function focusPoint(point) {
      lastMarkerPointId = null;
      const marker = markerById.get(point.id);
      openExisting(point);
      if (marker) {
        if (point.kind === "manual") map.flyTo([point.lat, point.lng], Math.max(map.getZoom(), 14), { duration: .58 });
        else markers.zoomToShowLayer(marker, function() { map.panTo([point.lat, point.lng], { animate: true, duration: .32 }); });
      }
    }
    function openExisting(point, focusEditor) {
      const located = isLocated(point);
      if (editorCloseTimer !== null) window.clearTimeout(editorCloseTimer);
      editorCloseTimer = null;
      editor.classList.remove("closing");
      if (!editor.classList.contains("open")) editorTrigger = document.activeElement;
      activePoint = point; pendingLocation = located ? { lat: point.lat, lng: point.lng } : null;
      editorTitle.textContent = point.kind === "manual" ? "重读这一页" : (config.editable ? (located ? "为照片补一行字" : "为照片补上地点") : "历史足迹");
      coordinates.textContent = located ? point.lat.toFixed(5) + ", " + point.lng.toFixed(5) : "尚未定位 · 下一次点击地图会保存位置";
      captionInput.value = point.caption || ""; timeInput.value = toLocalInput(point.time);
      deleteButton.style.display = point.kind === "manual" ? "inline-flex" : "none";
      if (point.imgUrl) { photoEl.src = point.imgUrl; photoEl.dataset.preview = point.previewUrl || point.imgUrl; photoEl.style.display = "block"; }
      else { photoEl.removeAttribute("src"); photoEl.style.display = "none"; }
      statusEl.textContent = config.editable ? (located ? "" : "看过照片后，在地图上点选拍摄地点") : "轻量只读地图 · 原始照片仍在历史备份中";
      editor.removeAttribute("inert"); editor.setAttribute("aria-hidden", "false"); editor.classList.add("open"); document.body.classList.add("editor-active"); syncEntrySelection(point);
      if (focusEditor !== false) scheduleEditorFocus();
    }
    function openNew(latlng) {
      if (!config.editable) return;
      if (editorCloseTimer !== null) window.clearTimeout(editorCloseTimer);
      editorCloseTimer = null;
      editor.classList.remove("closing");
      lastMarkerPointId = null;
      activePoint = null; pendingLocation = { lat: latlng.lat, lng: latlng.lng };
      editorTitle.textContent = "在这里写一笔";
      coordinates.textContent = latlng.lat.toFixed(5) + ", " + latlng.lng.toFixed(5);
      captionInput.value = ""; timeInput.value = toLocalInput(new Date().toISOString());
      deleteButton.style.display = "none"; photoEl.style.display = "none"; statusEl.textContent = "";
      if (!editor.classList.contains("open")) editorTrigger = document.activeElement;
      editor.removeAttribute("inert"); editor.setAttribute("aria-hidden", "false"); editor.classList.add("open"); document.body.classList.add("editor-active"); syncEntrySelection(null);
      scheduleEditorFocus();
    }
    function closeEditor() {
      if (editorFocusTimer !== null) window.clearTimeout(editorFocusTimer);
      editorFocusTimer = null;
      if (editorCloseTimer !== null) window.clearTimeout(editorCloseTimer);
      editor.classList.add("closing"); editor.setAttribute("inert", ""); editor.setAttribute("aria-hidden", "true"); editor.classList.remove("open"); document.body.classList.remove("editor-active");
      activePoint = null; pendingLocation = null; lastMarkerPointId = null; statusEl.textContent = ""; syncEntrySelection(null);
      if (editorTrigger && typeof editorTrigger.focus === "function") editorTrigger.focus({ preventScroll: true });
      editorTrigger = null;
      const closeDelay = window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 250;
      editorCloseTimer = window.setTimeout(function() { editor.classList.remove("closing"); editorCloseTimer = null; }, closeDelay);
    }
    async function placeUnlocatedPhoto(point, latlng) {
      if (!config.editable || placementPending || !point || isLocated(point)) return;
      placementPending = true;
      saveButton.disabled = true;
      statusEl.textContent = "正在把照片放到地图上……";
      try {
        const response = await fetch(config.entryApi + "/" + encodeURIComponent(point.id), {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ source: config.source, lat: latlng.lat, lng: latlng.lng })
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || "位置保存失败");
        Object.assign(point, { lat: data.entry.lat, lng: data.entry.lng });
        if (activePoint === point) {
          pendingLocation = { lat: point.lat, lng: point.lng };
          coordinates.textContent = point.lat.toFixed(5) + ", " + point.lng.toFixed(5);
          editorTitle.textContent = "为照片补一行字";
          statusEl.textContent = "位置已保存；还可以继续写下当时的话";
        }
        renderMarkers(); renderRoute(); renderEntries();
        window.parent.postMessage({ type: "luminaire:journey-changed" }, window.location.origin);
      } catch (error) {
        if (activePoint === point) statusEl.textContent = error.message;
      } finally {
        placementPending = false;
        saveButton.disabled = false;
      }
    }
    async function saveEntry(event) {
      event.preventDefault();
      if (!config.editable) return;
      if (placementPending) { statusEl.textContent = "正在保存照片位置，请稍候……"; return; }
      if (!pendingLocation) { statusEl.textContent = "请先在地图上点选这张照片的拍摄地点"; return; }
      saveButton.disabled = true; statusEl.textContent = "正在把这一页收好……";
      const payload = { source: config.source, lat: pendingLocation.lat, lng: pendingLocation.lng, caption: captionInput.value.trim(), timestamp: timeInput.value || null };
      const editing = activePoint;
      const endpoint = editing ? config.entryApi + "/" + encodeURIComponent(editing.id) : config.entryApi;
      try {
        const response = await fetch(endpoint, { method: editing ? "PATCH" : "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || "保存失败");
        if (editing) {
          Object.assign(editing, { caption: data.entry.caption, time: data.entry.timestamp, lat: data.entry.lat, lng: data.entry.lng });
        } else {
          points.push({ id: data.entry.id, lat: data.entry.lat, lng: data.entry.lng, time: data.entry.timestamp, caption: data.entry.caption, kind: "manual", imgUrl: "", previewUrl: "" });
          activePoint = points[points.length - 1];
        }
        points.sort(function(a, b) { return (a.time || "9999").localeCompare(b.time || "9999"); });
        renderMarkers(); renderRoute(); renderEntries();
        statusEl.textContent = "已收进旅记";
        window.parent.postMessage({ type: "luminaire:journey-changed" }, window.location.origin);
        window.setTimeout(closeEditor, 650);
      } catch (error) { statusEl.textContent = error.message; }
      finally { saveButton.disabled = false; }
    }
    async function removeEntry() {
      if (!activePoint || activePoint.kind !== "manual") return;
      deleteButton.disabled = true; statusEl.textContent = "正在移除这条注记……";
      try {
        const response = await fetch(config.entryApi + "/" + encodeURIComponent(activePoint.id), { method: "DELETE", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ source: config.source }) });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || "移除失败");
        points = points.filter(function(point) { return point.id !== activePoint.id; });
        renderMarkers(); renderRoute(); closeEditor();
        window.parent.postMessage({ type: "luminaire:journey-changed" }, window.location.origin);
      } catch (error) { statusEl.textContent = error.message; }
      finally { deleteButton.disabled = false; }
    }
    function fitJourney() {
      const located = points.filter(isLocated);
      if (!located.length) { map.setView([28, 118], 3); return; }
      if (located.length === 1) { map.setView([located[0].lat, located[0].lng], 13); return; }
      map.fitBounds(L.latLngBounds(located.map(function(point) { return [point.lat, point.lng]; })), { padding: [38, 38], maxZoom: 14 });
    }

    renderMarkers(); renderRoute(); renderEntries(); fitJourney();
    map.on("zoomend", syncArrowVisibility);
    map.on("click", function(event) {
      if (activePoint && !isLocated(activePoint)) placeUnlocatedPhoto(activePoint, event.latlng);
      else openNew(event.latlng);
    });
    document.getElementById("editor-close").addEventListener("click", closeEditor);
    document.getElementById("cancel-entry").addEventListener("click", closeEditor);
    document.addEventListener("keydown", function(event) {
      if (event.key !== "Escape" || !editor.classList.contains("open") || lightbox.open) return;
      event.preventDefault(); closeEditor();
    });
    document.getElementById("delete-entry").addEventListener("click", removeEntry);
    editor.addEventListener("submit", saveEntry);
    photoEl.addEventListener("click", function() { openLightbox(activePoint); });
    photoEl.addEventListener("keydown", function(event) {
      if (event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
      openLightbox(activePoint);
    });
    lightbox.querySelector("button").addEventListener("click", function() { lightbox.close(); });
    lightbox.addEventListener("click", function(event) { if (event.target === lightbox) lightbox.close(); });
    if (!config.editable) document.getElementById("map-hint").textContent = "点击标记，在右侧翻阅这段旅程";
    }
  </script>
</body>
</html>'''
