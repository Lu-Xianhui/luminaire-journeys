"""生成可缩放、可注记的 Leaflet 旅行日志地图。"""
from __future__ import annotations

import html
import json
import logging
import math
from pathlib import Path
from typing import Optional

from app.services.i18n import get_locale, html_lang_for, load_catalog, t

from app.services.index_manager import _normalise_route_preferences as _clean_route_preferences

logger = logging.getLogger(__name__)

ROUTE_COLORS = ["#b23c32", "#176957", "#1f4f82", "#a8561e", "#6e385c"]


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
    route_api: str = "",
    route_preferences_api: str = "",
    route_preferences: Optional[dict] = None,
    routing_providers: Optional[dict] = None,
    font_stylesheet: str = "/static/css/typography.css",
    locale: Optional[str] = None,
) -> str:
    """生成地图文档。

    ``entry_api`` 非空时，地图点击与现有标记都可以直接新增/编辑日志文字。
    ``route_api`` 与 ``route_preferences_api`` 非空时，用户可将照片间直线连线
    切换为步行、骑行、公交或驾车路线，并支持按单段调整与持久化。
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
    active_html_lang = html_lang_for(active_locale)
    catalog = load_catalog(active_locale)
    map_i18n = {
        key.removeprefix("journal."): val
        for key, val in catalog.items()
        if key.startswith(("journal.map_doc.", "journal.map_route."))
    }
    clean_route_prefs = _clean_route_preferences(route_preferences)
    clean_providers = routing_providers if isinstance(routing_providers, dict) else {}

    config = {
        "journeyId": journey_id,
        "source": source,
        "entryApi": entry_api,
        "routeApi": route_api,
        "routePreferencesApi": route_preferences_api,
        "editable": bool(journey_id and source and entry_api),
        "routingEnabled": bool(journey_id and source and route_api and route_preferences_api),
        "routePreferences": clean_route_prefs,
        "routingProviders": {
            "provider": str(clean_providers.get("provider") or "auto"),
            "amap": bool(clean_providers.get("amap")),
            "google": bool(clean_providers.get("google")),
            "osrm": bool(clean_providers.get("osrm", True)),
            "transitous": bool(clean_providers.get("transitous", True)),
        },
        "title": title,
        "routeColors": ROUTE_COLORS,
        "locale": active_locale,
    }
    points_json = _script_json(clean_points)
    config_json = _script_json(config)
    safe_title = html.escape(title)

    document = _MAP_TEMPLATE.replace("__HTML_LANG__", html.escape(active_html_lang, quote=True))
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
        ("__CLUSTER_UNIT_HTML__", "journal.map_doc.cluster_unit"),
        ("__SEG_POPOVER_ARIA__", "journal.map_route.popover_aria"),
        ("__SEG_PREV_ARIA__", "journal.map_route.prev_aria"),
        ("__SEG_TITLE_DEFAULT__", "journal.map_route.popover_title_default"),
        ("__SEG_NEXT_ARIA__", "journal.map_route.next_aria"),
        ("__SEG_CLOSE_ARIA__", "journal.map_route.close_aria"),
        ("__SEG_MODES_ARIA__", "journal.map_route.segment_modes_aria"),
        ("__MODE_STRAIGHT__", "journal.map_route.mode_straight"),
        ("__MODE_WALKING__", "journal.map_route.mode_walking"),
        ("__MODE_CYCLING__", "journal.map_route.mode_cycling"),
        ("__MODE_TRANSIT__", "journal.map_route.mode_transit"),
        ("__MODE_TRANSIT_TITLE__", "journal.map_route.mode_transit_title"),
        ("__MODE_DRIVING__", "journal.map_route.mode_driving"),
        ("__SEG_RETRY_BTN__", "journal.map_route.retry_btn"),
        ("__SEG_PLANS_ARIA__", "journal.map_route.plans_aria"),
        ("__SEG_STYLE_LABEL__", "journal.map_route.straight_style_label"),
        ("__SEG_STYLE_ARIA__", "journal.map_route.straight_style_aria"),
        ("__STYLE_DIRECT__", "journal.map_route.style_direct"),
        ("__STYLE_FLIGHT__", "journal.map_route.style_flight"),
        ("__STYLE_FERRY__", "journal.map_route.style_ferry"),
        ("__TRANSIT_ROAD_LABEL__", "journal.map_route.transit_road_label_default"),
        ("__TRANSIT_ROAD_BTN__", "journal.map_route.transit_road_btn_enable"),
        ("__WP_ADJUST__", "journal.map_route.waypoint_adjust"),
        ("__WP_DEFAULT_COUNT__", "journal.map_route.waypoint_default_count"),
        ("__WP_UNDO__", "journal.map_route.waypoint_undo"),
        ("__WP_CLEAR__", "journal.map_route.waypoint_clear"),
        ("__WP_HELP__", "journal.map_route.waypoint_help_edit"),
        ("__NOTE_LABEL__", "journal.map_route.note_label"),
        ("__NOTE_PLACEHOLDER__", "journal.map_route.note_placeholder_default"),
        ("__NOTE_CLEAR_ARIA__", "journal.map_route.note_clear_aria"),
        ("__NOTE_CLEAR_BTN__", "journal.map_route.note_clear_btn"),
        ("__SAVE_HINT__", "journal.map_route.save_hint_default"),
        ("__CONFIRM_BTN__", "journal.map_route.confirm_btn"),
        ("__ROUTE_TOOLBAR_ARIA__", "journal.map_route.toolbar_aria"),
        ("__ROUTE_TOOLBAR_LABEL__", "journal.map_route.toolbar_label"),
        ("__ROUTE_GLOBAL_MODES_ARIA__", "journal.map_route.global_modes_aria"),
        ("__ROUTE_CANCEL_BTN__", "journal.map_route.cancel_btn"),
        ("__ROUTE_INFO_BTN__", "journal.map_route.info_btn"),
        ("__ROUTE_PRIVACY_NOTE__", "journal.map_route.privacy_note"),
    ):
        document = document.replace(token, html.escape(tr(key), quote=True))
    document = document.replace(
        "__FONT_STYLESHEET__",
        '<link rel="stylesheet" href="' + html.escape(font_stylesheet, quote=True) + '">'
        if font_stylesheet else "",
    )
    document = document.replace("__POINTS_JSON__", points_json)
    document = document.replace("__CONFIG_JSON__", config_json)
    document = document.replace("__MAP_I18N_JSON__", _script_json(map_i18n))
    document = document.replace("__HTML_LANG_JSON__", _script_json(active_html_lang))
    document = document.replace("__OFFLINE_CLICK_ERR_JSON__", _script_json(tr("journal.map_doc.status_offline_click_error")))
    document = document.replace("__OFFLINE_UNLOCATED_STATUS_JSON__", _script_json(tr("journal.map_doc.status_offline_unlocated")))
    document = document.replace("__MAP_HINT_JSON__", _script_json(tr("journal.map_doc.hint")))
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
  <link rel="preconnect" href="https://tiles.openfreemap.org">
  <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
  <link rel="stylesheet" href="https://unpkg.com/leaflet.markercluster@1.5.3/dist/MarkerCluster.css">
  <link rel="stylesheet" href="https://unpkg.com/maplibre-gl@4.7.1/dist/maplibre-gl.css">
  __FONT_STYLESHEET__
  <style>
    :root {
      --paper: #f2ecdf;
      --paper-deep: #e7ddca;
      --ink: #34362f;
      --muted: #766f63;
      --line: rgba(91, 75, 58, .22);
      --vermilion: #9c443b;
      --pine: #31594f;
      --indigo: #496174;
      --route-straight: #74635a;
      --route-walk: #cc4048;
      --route-cycle: #c6860c;
      --route-transit: #146c56;
      --route-rail: #2f343b;
      --route-drive: #2660b8;
      --route-flight: #4a627d;
      --route-ferry: #2b7a8c;
      --shadow: 0 18px 48px rgba(39, 31, 22, .18);
      --font-display: "IM Fell English", "Huiwen Mincho", "Garamond", serif;
      --font-editorial: "IM Fell English", "Huiwen Mincho", "LXGW WenKai GB", serif;
      --font-journal: "IM Fell English", "LXGW WenKai GB", "Huiwen Mincho", serif;
      --font-round: "IM Fell English", "Huiwen Mincho", "LXGW WenKai GB", serif;
      --font-numeral: "Huiwen Mincho", "LXGW WenKai GB", "Georgia", serif;
      --font-badge-num: "Huiwen Mincho", "Georgia", "Palatino Linotype", serif;
      --font-hand: "Ma Shan Zheng", "LXGW WenKai GB", "Huiwen Mincho", serif;
    }
    * { box-sizing: border-box; }
    html, body { width: 100%; height: 100%; margin: 0; color: var(--ink); }
    body {
      overflow: hidden;
      font-family: var(--font-journal);
      font-synthesis: none;
      background: var(--paper);
    }
    button, textarea, input { font: inherit; }
    .shell { display: grid; grid-template-columns: minmax(0, 1fr) 356px; height: 100%; }
    #map { position: relative; min-width: 0; height: 100%; background: #f2ede3; }
    #map::after {
      content: "";
      position: absolute;
      inset: 0;
      z-index: 400;
      pointer-events: none;
      box-shadow: inset -12px 0 26px rgba(50, 39, 27, .07);
    }
    .map-paper-grain {
      position: absolute;
      inset: 0;
      z-index: 401;
      width: 100%;
      height: 100%;
      pointer-events: none;
      mix-blend-mode: multiply;
      opacity: .16;
    }
    .map-folio-frame {
      position: absolute;
      inset: 8px;
      z-index: 402;
      pointer-events: none;
      border: 1px solid rgba(94, 72, 46, .2);
    }
    .leaflet-top.leaflet-left { top: 10px; left: 10px; }
    .leaflet-tile { filter: grayscale(.16) saturate(.62) sepia(.12); transition: filter .35s ease; }
    body.has-active-route .leaflet-tile { filter: grayscale(.24) saturate(.52) sepia(.14); }
    .maplibregl-canvas { transition: filter .35s ease; }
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
      transition: opacity .22s ease;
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
      transition: opacity .45s ease, transform .35s ease;
    }
    .map-network-state.is-ready { opacity: 0; transform: translateY(4px); }
    @media (min-width: 761px) and (max-width: 1180px) {
      #map:has(.route-toolbar:not([hidden])) .map-network-state:not(.is-error) {
        left: 20px;
        right: auto;
        bottom: 102px;
      }
    }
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
      font-family: var(--font-journal);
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
      font: italic 400 11px/1.2 var(--font-display);
      letter-spacing: .22em;
      text-transform: uppercase;
    }
    .eyebrow::before { content: ""; width: 20px; height: 1px; background: currentColor; }
    h1 { margin: 0; font-family: var(--font-round); font-size: clamp(24px, 2.35vw, 30px); font-weight: 400; letter-spacing: .04em; line-height: 1.28; font-variant-numeric: lining-nums tabular-nums; }
    .summary { margin: 9px 0 0; color: var(--muted); font-family: var(--font-editorial); font-size: 13.5px; line-height: 1.65; font-variant-numeric: lining-nums tabular-nums; }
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
    .entry:hover {
      transform: translateX(-3px);
      border-color: rgba(156, 68, 59, .32);
      background: rgba(255, 253, 248, .82);
      box-shadow: 0 7px 20px rgba(53, 43, 30, .09);
    }
    .entry[aria-current="true"] {
      transform: translateX(-3px);
      border-color: rgba(176, 56, 44, .58);
      background: #fffdf8;
      box-shadow: inset 3px 0 0 var(--vermilion), 0 8px 22px rgba(53, 43, 30, .13);
    }
    .entry[aria-current="true"] .entry-index {
      border-color: var(--vermilion);
      background: var(--vermilion);
      color: #fffaf0;
      box-shadow: 0 2px 6px rgba(156, 68, 59, .3);
    }
    .entry[aria-current="true"] .entry-caption {
      color: var(--ink);
      font-weight: 600;
    }
    .entry.is-unlocated { border-color: rgba(156,68,59,.2); border-style: dashed; }
    .entry.is-unlocated .entry-time { color: var(--vermilion); }
    .entry-index {
      width: 32px; height: 32px; display: grid; place-items: center;
      border: 1px solid rgba(156, 68, 59, .42); border-radius: 50%;
      color: var(--vermilion);
      font: 400 13px/1 var(--font-numeral);
      font-variant-numeric: lining-nums tabular-nums;
      letter-spacing: .01em;
    }
    .entry-copy { min-width: 0; }
    .entry-time {
      display: block;
      color: var(--muted);
      font-family: var(--font-numeral);
      font-size: 12px;
      letter-spacing: .04em;
      font-variant-numeric: lining-nums tabular-nums;
    }
    .entry-caption { display: block; overflow: hidden; margin-top: 3px; font-family: var(--font-journal); font-size: 15px; white-space: nowrap; text-overflow: ellipsis; }
    .entry-thumb { width: 54px; height: 42px; object-fit: cover; border-radius: 2px; background: var(--paper-deep); }
    .entry-seal { width: 36px; height: 36px; display: grid; place-items: center; justify-self: end; color: var(--vermilion); border: 1px solid currentColor; border-radius: 50%; font-family: var(--font-hand); font-size: 11px; transform: rotate(-8deg); }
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
      font: italic 400 8px/1 var(--font-display);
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
      width: 40px; height: 46px;
      display: flex; flex-direction: column; align-items: center; justify-content: flex-start;
    }
    .polaroid-card {
      position: relative;
      width: 36px; height: 39px;
      padding: 3px 3px 8px;
      border: 1.4px solid var(--pin-border, #7c5321);
      border-radius: 2.5px;
      background: #fffdf8;
      box-shadow:
        0 0 0 1.5px rgba(255, 253, 247, .92),
        0 5px 12px rgba(42, 28, 16, .32);
      transform: rotate(-3.5deg);
      transition: transform .18s ease, box-shadow .18s ease;
    }
    .polaroid-window {
      position: relative;
      width: 100%; height: 100%;
      overflow: hidden;
      display: flex; align-items: center; justify-content: center;
      border-radius: 1px;
      background: var(--pin-bg, #c8924e);
      color: var(--pin-fg, #2b180a);
    }
    .polaroid-fallback {
      font-family: var(--font-badge-num);
      font-style: normal;
      font-weight: 700;
      font-size: 13px;
      line-height: 1;
      font-variant-numeric: lining-nums tabular-nums;
    }
    .polaroid-thumb {
      position: absolute; inset: 0;
      width: 100%; height: 100%;
      object-fit: cover;
      display: block;
    }
    .polaroid-window.has-thumb .polaroid-fallback { opacity: 0; }
    .polaroid-badge {
      position: absolute;
      right: -6px; bottom: -5px;
      min-width: 19px; height: 19px;
      padding: 0 4px;
      display: flex; align-items: center; justify-content: center;
      border: 1.5px solid #fffdf8;
      border-radius: 999px;
      background: var(--pin-bg, #c8924e);
      color: var(--pin-fg, #2b180a);
      box-shadow: 0 2px 6px rgba(42, 28, 16, .34);
      font-family: var(--font-badge-num);
      font-style: normal;
      font-weight: 700;
      font-size: 11px;
      line-height: 1;
      font-variant-numeric: lining-nums tabular-nums;
    }
    .polaroid-tip {
      width: 0; height: 0;
      margin-top: -1px;
      border-left: 4.5px solid transparent;
      border-right: 4.5px solid transparent;
      border-top: 7px solid var(--pin-border, #7c5321);
      filter: drop-shadow(0 1px 1px rgba(255, 253, 247, .92));
      transition: transform .18s ease;
    }
    .custom-marker:hover { z-index: 950 !important; }
    .custom-marker:hover .polaroid-card {
      transform: rotate(0deg) translateY(-3px) scale(1.12);
      filter: brightness(1.04);
      box-shadow:
        0 0 0 2px rgba(255, 253, 247, .98),
        0 9px 20px rgba(42, 28, 16, .42);
    }
    .custom-marker.is-selected { z-index: 980 !important; }
    .custom-marker.is-selected .polaroid-card {
      transform: rotate(0deg) translateY(-4px) scale(1.16);
      border-color: #9f3a2e;
      background: #ffffff;
      box-shadow:
        0 0 0 2.5px #fffdf8,
        0 0 0 4.5px rgba(179, 68, 54, .76),
        0 10px 22px rgba(42, 28, 16, .38);
    }
    .custom-marker.is-selected .polaroid-badge {
      background: #b34436;
      color: #fffaf0;
      border-color: #fffdf8;
    }
    .custom-marker.is-selected .polaroid-tip {
      border-top-color: #9f3a2e;
    }
    .marker-pin.manual {
      width: 28px; height: 28px; margin-top: 7px;
      color: #934a3e; background: #f7efdf;
      border: 1.5px solid rgba(147,74,62,.92); border-radius: 3px;
      box-shadow: 0 0 0 2px rgba(255,253,247,.88), inset 0 0 0 2px rgba(147,74,62,.14), 0 4px 9px rgba(65,45,30,.24);
      transform: rotate(-7deg);
      transition: transform .18s ease, box-shadow .18s ease, background .18s ease, color .18s ease;
    }
    .custom-marker:hover .marker-pin.manual {
      transform: rotate(0deg) translateY(-2px) scale(1.1);
      background: #fffdf8;
      box-shadow: 0 0 0 2.5px rgba(255,253,247,.98), 0 7px 16px rgba(65,45,30,.32);
    }
    .custom-marker.is-selected .marker-pin.manual {
      transform: rotate(0deg) translateY(-3px) scale(1.16);
      color: #fffaf0;
      background: #b34436;
      border-color: #892f25;
      box-shadow:
        0 0 0 2.5px #fffdf8,
        0 0 0 4.5px rgba(179, 68, 54, .74),
        0 9px 18px rgba(65,45,30,.34);
    }
    .draft-marker {
      display: grid !important; place-items: start center;
      border: 0 !important; background: transparent !important;
      z-index: 990 !important;
    }
    .marker-pin.draft {
      position: relative;
      width: 36px; height: 42px;
      display: flex; flex-direction: column; align-items: center; justify-content: flex-start;
      animation: markerIn .26s cubic-bezier(.2,.9,.25,1.2) both;
    }
    .draft-stamp {
      width: 28px; height: 28px;
      display: grid; place-items: center;
      border: 1.5px solid #892f25;
      border-radius: 4px;
      color: #fffaf0;
      background: linear-gradient(155deg, #bf4f40, #a83c2f);
      box-shadow:
        0 0 0 2px rgba(255, 253, 248, .96),
        inset 0 0 0 2px rgba(255, 239, 215, .20),
        0 5px 12px rgba(62, 36, 26, .30);
      font: 400 13px/1 var(--font-editorial);
      cursor: grab;
    }
    .draft-stamp:active { cursor: grabbing; }
    .draft-tip {
      width: 0; height: 0;
      margin-top: -1px;
      border-left: 5px solid transparent;
      border-right: 5px solid transparent;
      border-top: 8px solid #892f25;
      filter: drop-shadow(0 1px 1px rgba(255, 253, 248, .95));
    }
    .draft-anchor-dot {
      position: relative;
      width: 8px; height: 8px;
      margin-top: -2px;
      border: 1.5px solid #fffdf8;
      border-radius: 50%;
      background: #b34436;
      box-shadow: 0 1px 4px rgba(62, 36, 26, .32);
    }
    .draft-anchor-dot::after {
      content: "";
      position: absolute;
      inset: -5px;
      border: 1.5px solid rgba(179, 68, 54, .48);
      border-radius: 50%;
      animation: draftPulse 1.8s ease-out infinite;
    }
    @keyframes draftPulse {
      0% { transform: scale(.7); opacity: .9; }
      100% { transform: scale(1.9); opacity: 0; }
    }
    .marker-pin.manual span { font: 400 13px/1 var(--font-editorial); }
    .custom-marker {
      display: grid !important; place-items: start center;
      border: 0 !important; background: transparent !important;
    }
    .direction-arrow { border: 0 !important; background: transparent !important; }
    .route-arrow {
      display: block; width: 0; height: 0;
      border-right: 5px solid transparent; border-bottom: 13px solid var(--arrow-color, var(--vermilion)); border-left: 5px solid transparent;
      filter: drop-shadow(0 1px 1px rgba(255,255,255,.88));
      transform: rotate(var(--bearing)); transform-origin: 50% 55%; opacity: .94;
    }
    .cluster-mark {
      position: relative;
      display: flex; flex-direction: column; align-items: center; justify-content: center;
      gap: 2px; padding: 0;
      border: 2px solid var(--cluster-border, #76431a);
      border-radius: 50%;
      color: var(--cluster-fg, #fffbf2);
      background: var(--cluster-bg, #ba753c);
      box-shadow:
        0 0 0 2.5px rgba(255, 253, 247, .95),
        0 6px 16px rgba(42, 28, 16, .28);
      font-family: var(--font-journal); line-height: 1;
      transition: transform .18s ease, box-shadow .18s ease;
    }
    .cluster-mark::before {
      content: "";
      position: absolute;
      inset: 3px;
      border: 1px dashed var(--cluster-ring, rgba(255, 251, 242, .45));
      border-radius: 50%;
      pointer-events: none;
    }
    .cluster-shell:hover .cluster-mark {
      transform: scale(1.08);
      filter: brightness(1.08);
      box-shadow:
        0 0 0 3px rgba(255, 253, 247, .98),
        0 10px 24px rgba(42, 28, 16, .38);
    }
    .cluster-count {
      position: relative; z-index: 1;
      font-family: var(--font-badge-num);
      font-style: normal;
      font-weight: 700;
      font-size: var(--cluster-count-size, 16px);
      line-height: 1;
      font-variant-numeric: lining-nums tabular-nums;
    }
    .cluster-unit {
      position: relative; z-index: 1;
      font-size: var(--cluster-unit-size, 10px);
      font-weight: 600;
      line-height: 1;
      letter-spacing: -.02em;
      opacity: .94;
    }
    .cluster-shell { border: 0 !important; background: transparent !important; }
    .route-dock {
      position: absolute;
      z-index: 806;
      left: 20px;
      bottom: 22px;
      width: min(540px, calc(100% - 40px));
      max-height: calc(100% - 36px);
      display: flex;
      flex-direction: column;
      align-items: flex-start;
      gap: 9px;
      pointer-events: none;
    }
    .route-toolbar {
      position: relative;
      pointer-events: auto;
      flex: none;
      max-width: 100%;
      padding: 8px 11px;
      border: 1px solid rgba(91, 75, 58, .24);
      border-radius: 6px;
      color: var(--ink);
      background: rgba(247, 242, 232, .94);
      box-shadow: 0 10px 28px rgba(50, 42, 31, .14), inset 0 1px rgba(255, 255, 255, .65);
      backdrop-filter: blur(12px);
      font-family: var(--font-editorial);
      font-variant-numeric: lining-nums tabular-nums;
    }
    .route-toolbar[hidden] { display: none; }
    .route-toolbar-row {
      display: flex;
      align-items: center;
      flex-wrap: wrap;
      gap: 7px;
    }
    .route-toolbar-label {
      color: var(--muted);
      font-size: 12px;
      letter-spacing: .08em;
      white-space: nowrap;
    }
    .route-mode-group {
      display: inline-flex;
      min-width: 0;
      padding: 2px;
      border: 1px solid rgba(91, 75, 58, .22);
      border-radius: 4px;
      background: rgba(231, 221, 202, .52);
    }
    .route-btn {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      min-height: 27px;
      padding: 3px clamp(5px, .8vw, 10px);
      border: 0;
      border-radius: 3px;
      color: var(--ink);
      background: transparent;
      font-size: 12px;
      letter-spacing: .04em;
      cursor: pointer;
      white-space: nowrap;
      transition: transform .14s ease, background .18s ease, color .18s ease, box-shadow .18s ease;
    }
    .route-btn:active:not(:disabled) { transform: scale(.97); }
    .route-swatch {
      position: relative;
      display: inline-block;
      width: 17px;
      height: 5px;
      flex: none;
      --swatch-ink: var(--route-straight);
      --swatch-gap: #fffdf7;
      background: linear-gradient(transparent 1.6px, var(--swatch-ink) 1.6px 3.4px, transparent 3.4px);
      transition: background .18s ease, border-color .18s ease;
    }
    .route-swatch::before,
    .route-swatch::after {
      content: "";
      position: absolute;
      top: 50%;
      width: 4px;
      height: 4px;
      border-radius: 50%;
      background: var(--swatch-ink);
      transform: translateY(-50%);
      transition: background .18s ease;
    }
    .route-swatch::before { left: 0; }
    .route-swatch::after { right: 0; }
    .route-swatch.is-walk::before, .route-swatch.is-walk::after,
    .route-swatch.is-cycle::before, .route-swatch.is-cycle::after,
    .route-swatch.is-transit::before, .route-swatch.is-transit::after,
    .route-swatch.is-drive::before, .route-swatch.is-drive::after { display: none; }
    .route-swatch.is-walk {
      --swatch-ink: var(--route-walk);
      height: 3.2px;
      border-radius: 99px;
      background: repeating-linear-gradient(90deg, var(--swatch-ink) 0 4.5px, transparent 4.5px 7.5px);
    }
    .route-swatch.is-cycle {
      --swatch-ink: var(--route-cycle);
      height: 3.2px;
      border-radius: 99px;
      background: linear-gradient(90deg, var(--swatch-ink) 0 6px, transparent 6px 8.2px, var(--swatch-ink) 8.2px 10.6px, transparent 10.6px 12.8px, var(--swatch-ink) 12.8px 17px);
    }
    .route-swatch.is-transit {
      --swatch-ink: var(--route-rail);
      height: 5px;
      border: 1px solid var(--swatch-ink);
      border-radius: 1px;
      background: repeating-linear-gradient(90deg, var(--swatch-ink) 0 3.5px, var(--swatch-gap) 3.5px 6.5px);
    }
    .route-swatch.is-drive {
      --swatch-ink: var(--route-drive);
      height: 5px;
      border-radius: 1.5px;
      background: linear-gradient(180deg, var(--swatch-ink) 0 1.8px, var(--swatch-gap) 1.8px 3.2px, var(--swatch-ink) 3.2px 5px);
    }
    .route-btn:not([aria-pressed="true"]):hover {
      background: rgba(255, 253, 248, .88);
      box-shadow: 0 1px 4px rgba(50, 42, 31, .1);
    }
    .route-btn:focus-visible { outline: 2px solid var(--vermilion); outline-offset: 1px; }
    .route-btn[aria-pressed="true"] {
      color: #fffaf0;
      font-weight: 600;
      background: var(--route-straight);
      box-shadow: 0 2px 8px rgba(64, 34, 24, .28), inset 0 1px rgba(255, 255, 255, .24);
    }
    .route-btn[aria-pressed="true"]:hover {
      filter: brightness(1.09);
    }
    .route-btn[aria-pressed="true"] .route-swatch {
      --swatch-ink: #fffaf0;
      --swatch-gap: transparent;
    }
    .route-btn[data-route-mode="walking"][aria-pressed="true"],
    .route-btn[data-segment-mode="walking"][aria-pressed="true"] {
      background: #ba3742;
      box-shadow: 0 2px 8px rgba(190, 52, 43, .36), inset 0 1px rgba(255, 255, 255, .25);
    }
    .route-btn[data-route-mode="cycling"][aria-pressed="true"],
    .route-btn[data-segment-mode="cycling"][aria-pressed="true"] {
      background: #985f06;
      box-shadow: 0 2px 8px rgba(184, 98, 20, .34), inset 0 1px rgba(255, 255, 255, .25);
    }
    .route-btn[data-route-mode="transit"][aria-pressed="true"],
    .route-btn[data-segment-mode="transit"][aria-pressed="true"] {
      background: var(--route-rail);
      box-shadow: 0 2px 7px rgba(24, 28, 33, .28), inset 0 1px rgba(255, 255, 255, .24);
    }
    .route-btn[data-route-mode="driving"][aria-pressed="true"],
    .route-btn[data-segment-mode="driving"][aria-pressed="true"] {
      background: #205da3;
      box-shadow: 0 2px 8px rgba(20, 88, 179, .36), inset 0 1px rgba(255, 255, 255, .25);
    }
    .route-btn:disabled { opacity: .55; cursor: wait; }
    .route-mini-btn {
      min-height: 25px;
      padding: 2px 8px;
      border: 1px solid rgba(91, 75, 58, .24);
      border-radius: 3px;
      color: var(--muted);
      background: rgba(255, 255, 255, .45);
      font-size: 11px;
      cursor: pointer;
      white-space: nowrap;
      transition: transform .15s ease, border-color .18s ease, color .18s ease, background .18s ease, filter .18s ease;
    }
    .route-mini-btn:active { transform: scale(.96); }
    .route-mini-btn:hover {
      color: var(--ink);
      border-color: rgba(156, 68, 59, .45);
      background: rgba(255, 255, 255, .86);
    }
    .route-mini-btn[aria-expanded="true"] {
      color: #fffaf0;
      border-color: var(--pine);
      background: var(--pine);
      box-shadow: 0 2px 6px rgba(49, 89, 79, .28);
    }
    .route-mini-btn[aria-expanded="true"]:hover {
      color: #fffaf0;
      background: var(--pine);
      filter: brightness(1.09);
    }
    .route-mini-btn.danger { color: var(--vermilion); border-color: rgba(156, 68, 59, .38); }
    .route-mini-btn[hidden] { display: none; }
    .route-summary {
      margin: 6px 0 0;
      color: var(--muted);
      font-size: 11.5px;
      line-height: 1.5;
      letter-spacing: .02em;
      word-break: keep-all;
      overflow-wrap: break-word;
    }
    .route-summary.is-busy { color: var(--pine); }
    .route-summary.is-warn { color: var(--vermilion); }
    .route-privacy-note {
      margin: 6px 0 0;
      padding: 6px 8px;
      border-left: 2px solid rgba(49, 89, 79, .48);
      color: var(--muted);
      background: rgba(49, 89, 79, .055);
      font-size: 11px;
      line-height: 1.55;
      animation: entryIn .18s cubic-bezier(.22, .72, .22, 1) both;
    }
    .route-privacy-note[hidden] { display: none; }
    .segment-popover {
      position: relative;
      pointer-events: auto;
      width: min(448px, 100%);
      min-height: 0;
      overflow: auto;
      overscroll-behavior: contain;
      scrollbar-width: thin;
      scrollbar-color: #b3ad98 transparent;
      padding: 12px 13px;
      border: 1px solid rgba(91, 75, 58, .28);
      border-radius: 6px;
      color: var(--ink);
      background:
        radial-gradient(circle at 92% 6%, rgba(156, 68, 59, .035), transparent 28%),
        linear-gradient(112deg, rgba(255, 255, 255, .24), transparent 44%),
        #f9f5ed;
      box-shadow: var(--shadow), inset 0 0 0 3px rgba(114, 87, 57, .03);
      animation: popoverSlideIn .24s cubic-bezier(.22, .72, .22, 1) both;
    }
    .segment-popover.is-transit {
      background:
        radial-gradient(circle at 92% 6%, rgba(20, 108, 86, .048), transparent 30%),
        linear-gradient(112deg, rgba(255, 255, 255, .24), transparent 44%),
        #f9f5ed;
    }
    .segment-popover.closing {
      animation: popoverSlideOut .18s cubic-bezier(.4, 0, .7, .2) both;
      pointer-events: none;
    }
    .segment-popover[hidden] { display: none; }
    @media (min-width: 761px) {
      /* Dock all segment modes cleanly in the right sidebar slot so the map stays unobstructed and switching modes never jumps. */
      .segment-popover {
        position: fixed;
        right: 12px;
        bottom: 12px;
        width: 332px;
        max-height: calc(100dvh - 24px);
      }
      .segment-popover .route-mode-group { flex: 1 1 250px; width: 100%; }
      .segment-popover .route-btn {
        flex: 1;
        justify-content: center;
        padding-inline: 4px;
        gap: 4px;
      }
    }
    .segment-popover-head {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 6px;
      margin-bottom: 4px;
    }
    .segment-nav-group {
      display: inline-flex;
      align-items: center;
      gap: 5px;
      min-width: 0;
    }
    .segment-nav-btn {
      width: 24px;
      height: 24px;
      flex: none;
      display: grid;
      place-items: center;
      padding: 0;
      border: 1px solid rgba(91, 75, 58, .24);
      border-radius: 50%;
      color: var(--ink);
      background: rgba(255, 253, 248, .72);
      font: 600 15px/1 var(--font-badge-num);
      cursor: pointer;
      transition: transform .15s ease, background .16s ease, border-color .16s ease, color .16s ease;
    }
    .segment-nav-btn:hover:not(:disabled) {
      border-color: rgba(156, 68, 59, .5);
      background: #ffffff;
      color: var(--vermilion);
    }
    .segment-nav-btn:active:not(:disabled) { transform: scale(.93); }
    .segment-nav-btn:disabled { opacity: .35; cursor: default; }
    .segment-popover-title {
      margin: 0;
      font-family: var(--font-round);
      font-size: 17px;
      font-weight: 400;
      letter-spacing: .03em;
      white-space: nowrap;
      font-variant-numeric: lining-nums tabular-nums;
    }
    .segment-overlap-bar {
      display: flex;
      align-items: center;
      flex-wrap: wrap;
      gap: 5px;
      margin: 0 0 7px;
      padding: 6px 8px;
      border: 1px solid rgba(91, 75, 58, .18);
      border-radius: 4px;
      background: rgba(235, 226, 209, .45);
      animation: entryIn .18s cubic-bezier(.22, .72, .22, 1) both;
    }
    .segment-overlap-bar[hidden] { display: none; }
    .segment-overlap-label {
      color: var(--muted);
      font-size: 11px;
      white-space: nowrap;
    }
    .segment-overlap-pill {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      padding: 2px 7px;
      border: 1px solid rgba(91, 75, 58, .25);
      border-radius: 999px;
      color: var(--ink);
      background: rgba(255, 253, 248, .86);
      font-family: var(--font-badge-num);
      font-size: 11px;
      font-weight: 600;
      line-height: 1.35;
      cursor: pointer;
      transition: transform .15s ease, background .16s ease, border-color .16s ease, color .16s ease;
    }
    .segment-overlap-pill:hover {
      background: #ffffff;
      border-color: rgba(156, 68, 59, .5);
    }
    .segment-overlap-pill:active { transform: scale(.96); }
    .segment-overlap-pill[aria-pressed="true"] {
      color: #fffaf0;
      border-color: var(--vermilion);
      background: var(--vermilion);
    }
    .segment-overlap-dot {
      width: 6px;
      height: 6px;
      border-radius: 50%;
      flex: none;
      background: var(--pill-color, var(--route-straight));
    }
    .segment-overlap-pill[aria-pressed="true"] .segment-overlap-dot {
      background: #fffaf0;
    }
    .seg-endpoint-marker {
      border: 0 !important;
      background: transparent !important;
      pointer-events: none !important;
    }
    .seg-endpoint-tag {
      display: inline-flex;
      align-items: center;
      gap: 3px;
      padding: 2px 6px;
      border: 1.5px solid #fffdf8;
      border-radius: 999px;
      color: #fffdf8;
      background: var(--pine);
      box-shadow: 0 3px 9px rgba(42, 28, 16, .34);
      font-family: var(--font-badge-num);
      font-size: 10.5px;
      font-weight: 700;
      line-height: 1.15;
      white-space: nowrap;
      font-variant-numeric: lining-nums tabular-nums;
      animation: badgePop .22s cubic-bezier(.2, .9, .25, 1.2) both;
    }
    .seg-endpoint-tag.is-end {
      background: #b34436;
      animation-delay: 40ms;
    }
    .segment-popover-endpoints {
      margin: 0 0 9px;
      color: var(--muted);
      font-family: var(--font-numeral);
      font-size: 12px;
      line-height: 1.45;
      letter-spacing: .03em;
      font-variant-numeric: lining-nums tabular-nums;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .segment-popover-controls {
      display: flex;
      align-items: center;
      gap: 7px;
      flex-wrap: wrap;
    }
    .segment-popover-detail {
      margin: 8px 0 0;
      color: var(--ink);
      font-size: 12px;
      line-height: 1.55;
    }
    .segment-popover-detail.is-warn { color: var(--vermilion); }
    .transit-plans { display: grid; gap: 6px; margin-top: 8px; }
    .transit-plans[hidden] { display: none; }
    .segment-style-bar {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      margin-top: 8px;
      padding: 6px 8px;
      border: 1px solid rgba(91, 75, 58, .18);
      border-radius: 4px;
      background: rgba(235, 226, 209, .36);
    }
    .segment-style-bar[hidden] { display: none; }
    .segment-style-label {
      color: var(--muted);
      font-size: 11px;
      white-space: nowrap;
    }
    .segment-style-group {
      display: inline-flex;
      gap: 4px;
      flex-wrap: wrap;
    }
    .segment-style-btn {
      min-height: 24px;
      padding: 2px 8px;
      border: 1px solid rgba(91, 75, 58, .24);
      border-radius: 999px;
      color: var(--ink);
      background: rgba(255, 253, 248, .85);
      font-size: 11px;
      cursor: pointer;
      white-space: nowrap;
      transition: transform .14s ease, background .16s ease, border-color .16s ease, color .16s ease;
    }
    .segment-style-btn:hover {
      background: #ffffff;
      border-color: rgba(91, 75, 58, .48);
    }
    .segment-style-btn:active { transform: scale(.96); }
    .segment-style-btn[aria-pressed="true"] {
      color: #fffaf0;
      border-color: var(--route-straight);
      background: var(--route-straight);
      font-weight: 600;
    }
    .segment-style-btn[data-straight-style="flight"][aria-pressed="true"] {
      border-color: var(--route-flight);
      background: var(--route-flight);
    }
    .segment-style-btn[data-straight-style="ferry"][aria-pressed="true"] {
      border-color: var(--route-ferry);
      background: var(--route-ferry);
    }
    .flight-plane-marker {
      display: grid !important;
      place-items: center;
      border: 0 !important;
      background: transparent !important;
      pointer-events: none !important;
      transition: opacity .18s ease;
    }
    .flight-plane-icon {
      display: grid;
      place-items: center;
      width: var(--plane-box, 38px);
      height: var(--plane-box, 38px);
      color: var(--route-flight);
      transform: rotate(var(--bearing, 0deg));
      filter: drop-shadow(0 0 2.5px #fffdf7) drop-shadow(0 4px 6px rgba(24, 36, 52, .30));
      transition: transform .18s cubic-bezier(.2, .9, .25, 1.2), color .18s ease, filter .18s ease;
    }
    .flight-plane-icon svg {
      width: var(--plane-svg, 32px);
      height: var(--plane-svg, 32px);
      display: block;
    }
    .flight-plane-icon.is-active {
      color: #314b68;
      transform: rotate(var(--bearing, 0deg)) scale(1.12);
      filter: drop-shadow(0 0 3px #ffffff) drop-shadow(0 5px 9px rgba(24, 36, 52, .38));
    }
    .transit-plan {
      display: grid;
      grid-template-columns: 55px minmax(0, 1fr);
      align-items: stretch;
      width: 100%;
      min-width: 0;
      padding: 0;
      border: 1px solid #cfc6b2;
      border-radius: 3px;
      background: #fffdf7;
      color: var(--ink);
      text-align: left;
      font-family: var(--font-journal);
      cursor: pointer;
      transition: transform .18s cubic-bezier(.22, .72, .22, 1), border-color .18s ease, background .18s ease, box-shadow .18s ease;
      animation: entryIn .26s cubic-bezier(.22, .72, .22, 1) both;
    }
    .transit-plan:hover, .transit-plan:focus-visible {
      border-color: var(--route-transit);
      transform: translateY(-1px);
      box-shadow: 0 5px 14px rgba(20, 108, 86, .11);
    }
    .transit-plan:active { transform: translateY(0) scale(.992); }
    .transit-plan:focus-visible { outline: 2px solid var(--route-transit); outline-offset: 1px; }
    .transit-plan[aria-pressed="true"] {
      border-color: var(--route-transit);
      background: #edf3e9;
      box-shadow: 0 4px 12px rgba(20, 108, 86, .14), inset 0 0 0 1px rgba(20, 108, 86, .18);
    }
    .transit-stub {
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      gap: 4px;
      border-right: 1px dashed #b9b19d;
      color: var(--pine);
      font-size: 11px;
      line-height: 1.3;
      transition: background .18s ease, color .18s ease, border-color .18s ease;
    }
    .transit-stub strong { font: 600 12px/1.4 var(--font-journal); }
    .transit-plan[aria-pressed="true"] .transit-stub {
      background: var(--route-transit);
      color: white;
      border-color: #f8f3e8;
    }
    .transit-itinerary {
      min-width: 0;
      padding: 7px 10px;
      display: grid;
      grid-template-columns: minmax(0, 1fr) auto;
      align-items: baseline;
      gap: 3px 7px;
      line-height: 1.35;
      overflow-wrap: anywhere;
    }
    .transit-lines { color: var(--route-transit); font-size: 14px; font-weight: 600; }
    .transit-time { font-size: 12px; color: var(--pine); white-space: nowrap; }
    .transit-stops, .transit-meta { grid-column: 1 / -1; font-size: 12px; }
    .transit-meta { color: #6a6558; font-size: 11px; }
    .transit-stop {
      display: grid;
      place-items: center;
      background: transparent;
      border: 0;
      cursor: pointer;
      transition: opacity .18s ease;
    }
    .transit-stop::before {
      content: "";
      display: block;
      width: 10px;
      height: 10px;
      border: 2.5px solid var(--stop-ink, var(--route-transit));
      background: white;
      border-radius: 50%;
      outline: 1.5px solid white;
      transform: scale(1);
      transition: transform .18s cubic-bezier(.2, .9, .25, 1.2), border-color .18s ease, box-shadow .18s ease;
    }
    .transit-stop.is-entering::before {
      animation: stopPop .24s cubic-bezier(.2, .9, .25, 1.2) var(--stop-delay, 0ms) both;
    }
    .transit-stop:hover::before, .transit-stop:focus-visible::before {
      transform: scale(1.32);
      box-shadow: 0 2px 6px rgba(20, 48, 40, .28);
    }
    .leaflet-tooltip.transit-stop-tip {
      width: max-content;
      max-width: min(310px, 45vw);
      color: #164e41;
      background: #fffdf6;
      border-color: #92ad9c;
      font: 13px/1.55 var(--font-journal);
      white-space: pre-line;
      overflow-wrap: break-word;
    }
    .segment-waypoint-bar {
      display: flex;
      align-items: center;
      flex-wrap: wrap;
      gap: 6px;
      margin-top: 8px;
      padding: 7px 8px;
      border: 1px dashed rgba(91, 75, 58, .24);
      border-radius: 4px;
      background: rgba(235, 226, 209, .36);
      transition: background .2s ease, border-color .2s ease;
    }
    .segment-waypoint-bar[hidden] { display: none; }
    .segment-waypoint-bar.is-editing {
      border-style: solid;
      border-color: rgba(49, 89, 79, .45);
      background: rgba(49, 89, 79, .08);
    }
    .segment-waypoint-count {
      color: var(--muted);
      font-size: 11px;
      margin-right: auto;
    }
    .segment-waypoint-help {
      flex: 1 0 100%;
      margin: 2px 0 0;
      color: var(--pine);
      font-size: 11px;
      line-height: 1.45;
    }
    .segment-waypoint-help[hidden] { display: none; }
    #map.is-waypoint-editing,
    #map.is-waypoint-editing .leaflet-grab,
    #map.is-waypoint-editing .leaflet-interactive {
      cursor: crosshair !important;
    }
    .waypoint-marker {
      display: grid !important;
      place-items: center;
      border: 0 !important;
      background: transparent !important;
    }
    .waypoint-pin {
      width: 22px;
      height: 22px;
      display: flex;
      align-items: center;
      justify-content: center;
      border: 2.5px solid var(--wp-color, var(--pine));
      border-radius: 50%;
      background: #fffdf8;
      color: var(--wp-color, var(--pine));
      box-shadow: 0 0 0 1.5px rgba(255, 253, 248, .96), 0 3px 8px rgba(42, 28, 16, .3);
      font-family: var(--font-badge-num);
      font-size: 10px;
      font-weight: 700;
      line-height: 1;
      font-variant-numeric: lining-nums tabular-nums;
      cursor: grab;
      transition: transform .16s ease, box-shadow .16s ease;
      animation: badgePop .22s cubic-bezier(.2, .9, .25, 1.2) both;
    }
    .waypoint-marker:hover .waypoint-pin {
      transform: scale(1.16);
      box-shadow: 0 0 0 2px #ffffff, 0 5px 12px rgba(42, 28, 16, .38);
    }
    .waypoint-pin:active { cursor: grabbing; }
    .segment-note-bar {
      display: grid;
      gap: 4px;
      margin-top: 8px;
      padding: 7px 8px;
      border: 1px solid rgba(91, 75, 58, .18);
      border-radius: 4px;
      background: rgba(255, 253, 248, .66);
      transition: border-color .18s ease, background .18s ease;
    }
    .segment-note-bar[hidden] { display: none; }
    .segment-note-bar:focus-within {
      border-color: rgba(49, 89, 79, .48);
      background: rgba(255, 253, 248, .94);
    }
    .segment-note-label {
      color: var(--muted);
      font-size: 11px;
      letter-spacing: .04em;
    }
    .segment-note-field {
      display: flex;
      align-items: center;
      gap: 6px;
      min-width: 0;
    }
    .segment-note-input {
      flex: 1 1 auto;
      min-width: 0;
      padding: 4px 7px;
      border: 1px solid rgba(91, 75, 58, .22);
      border-radius: 3px;
      color: var(--ink);
      background: rgba(255, 255, 255, .82);
      font-size: 12px;
      line-height: 1.45;
      transition: border-color .16s ease, background .16s ease;
    }
    .segment-note-input:focus {
      outline: none;
      border-color: var(--pine);
      background: #ffffff;
    }
    .segment-note-input::placeholder { color: rgba(118, 111, 99, .76); }
    .segment-note-input[readonly] {
      border-color: transparent;
      background: transparent;
      padding-inline: 0;
      color: var(--ink);
    }
    .segment-note-clear { flex: none; }
    .segment-popover-actions {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      margin-top: 9px;
      padding-top: 8px;
      border-top: 1px solid rgba(91, 75, 58, .12);
    }
    .segment-popover-foot {
      margin: 0;
      color: var(--muted);
      font-size: 11px;
      line-height: 1.45;
    }
    .segment-confirm-btn {
      flex: none;
      min-height: 28px;
      padding: 4px 14px;
      border: 1px solid var(--vermilion);
      border-radius: 3px;
      color: #fffaf0;
      background: var(--vermilion);
      font-size: 12px;
      letter-spacing: .06em;
      cursor: pointer;
      white-space: nowrap;
      box-shadow: 0 2px 6px rgba(156, 68, 59, .22);
      transition: transform .16s ease, background .18s ease, border-color .18s ease, filter .18s ease;
    }
    .segment-confirm-btn:hover { filter: brightness(1.08); transform: translateY(-1px); }
    .segment-confirm-btn:focus-visible { outline: 2px solid var(--vermilion); outline-offset: 2px; }
    .segment-confirm-btn.is-confirmed {
      border-color: var(--pine);
      background: var(--pine);
      box-shadow: 0 2px 6px rgba(49, 89, 79, .26);
    }
    .leaflet-tooltip.route-tooltip {
      width: max-content;
      max-width: 340px;
      overflow: hidden;
      text-overflow: ellipsis;
      padding: 5px 10px;
      border: 1px solid rgba(91, 75, 58, .28);
      border-radius: 4px;
      color: var(--ink);
      background: rgba(249, 245, 237, .97);
      box-shadow: 0 6px 16px rgba(50, 42, 31, .16);
      font: 12px/1.45 var(--font-journal);
      white-space: nowrap;
    }
    dialog {
      max-width: min(92vw, 1100px); max-height: 92vh; padding: 0; border: 0; border-radius: 4px;
      background: #171813; box-shadow: 0 30px 100px rgba(0,0,0,.55);
    }
    dialog::backdrop { background: rgba(22,21,18,.76); backdrop-filter: blur(6px); }
    dialog img { display: block; max-width: 92vw; max-height: 88vh; object-fit: contain; }
    .lightbox-close { position: absolute; top: 10px; right: 10px; color: white; background: rgba(0,0,0,.45); }
    @keyframes markerIn { from { opacity: 0; translate: 0 10px; scale: .7; } to { opacity: 1; translate: 0 0; scale: 1; } }
    @keyframes entryIn { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: translateY(0); } }
    @keyframes popoverSlideIn { from { opacity: 0; transform: translate3d(0, 22px, 0) scale(.985); } to { opacity: 1; transform: translate3d(0, 0, 0) scale(1); } }
    @keyframes popoverSlideOut { from { opacity: 1; transform: translate3d(0, 0, 0) scale(1); } to { opacity: 0; transform: translate3d(0, 22px, 0) scale(.985); } }
    @keyframes badgePop { from { opacity: 0; transform: translateY(5px) scale(.84); } to { opacity: 1; transform: translateY(0) scale(1); } }
    @keyframes stopPop { from { opacity: 0; transform: scale(.45); } to { opacity: 1; transform: scale(1); } }
    @keyframes hintIn { from { opacity: 0; transform: translate(-50%,-10px); } to { opacity: 1; transform: translate(-50%,0); } }
    @keyframes postcardStackClose { from { transform: translate3d(0,0,0) scale(1); } to { transform: translate3d(0,calc(100% + 36px),0) scale(.975); } }
    @media (max-width: 760px) {
      #map:has(.segment-popover:not([hidden]):not(.closing)) .map-hint { visibility: hidden; }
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
      .map-folio-frame { inset: 5px; }
      .leaflet-top.leaflet-left { top: 4px; left: 4px; }
      .map-network-state { right:8px; bottom:8px; max-width:calc(100% - 16px); }
      .route-dock { left: 8px; bottom: 23px; max-width: calc(100% - 16px); gap: 7px; }
      .route-toolbar { padding: 7px 9px; }
      .segment-popover {
        position: fixed;
        left: 8px;
        right: 8px;
        bottom: 8px;
        width: auto;
        max-height: calc(42dvh - 14px);
        padding: 9px 11px;
      }
      .route-toolbar-label { display: none; }
      .route-btn { gap: 4px; padding-inline: 6px; min-height: 30px; }
      .transit-itinerary { padding: 6px 8px; }
      .transit-plan { grid-template-columns: 50px minmax(0, 1fr); }
      .segment-popover.is-transit .segment-popover-endpoints { margin: 0 0 5px; }
      .segment-popover.is-transit .segment-popover-detail { margin-top: 4px; font-size: 11px; }
      .segment-popover.is-transit .transit-plans { margin-top: 5px; gap: 4px; }
      .segment-popover .transit-plan { scroll-margin-bottom: 42px; }
      .segment-popover.is-transit .transit-itinerary { row-gap: 1px; padding-block: 4px; }
      .segment-popover.is-transit .segment-popover-actions { margin-top: 4px; padding-top: 4px; }
      .leaflet-control-attribution { max-width: calc(100vw - 8px); }
      .segment-popover-actions { position: sticky; bottom: -10px; padding-bottom: 6px; background: #f9f5ed; }
      body.editor-active .leaflet-control-container,
      body.editor-active .map-hint,
      body.editor-active .map-network-state,
      body.editor-active .route-dock { visibility:hidden; }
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
      .route-dock { left: 6px; bottom: 6px; gap: 5px; }
      .route-toolbar { padding: 5px 8px; }
      .route-summary { display: none; }
      .segment-popover { padding: 9px 10px; }
    }
    @media (max-width: 470px), (min-width: 761px) and (max-width: 862px) {
      .route-toolbar-row, .segment-popover-controls { gap: 4px; }
      .route-mode-group { flex: 1; }
      .route-btn { flex: 1; justify-content: center; gap: 3px; padding-inline: 3px; }
      .route-swatch { width: 13px; }
      .route-mini-btn { padding-inline: 5px; }
      .route-toolbar { width: 100%; }
      .route-toolbar-label { display: none; }
    }
    @media (max-width: 365px) {
      .route-swatch { display: none; }
      .route-btn { font-size: 11px; }
      .transit-itinerary { column-gap: 4px; }
    }
    @media (max-width: 380px) {
      .editor-calligraphy { display: none; }
      .editor-actions { display: grid; grid-template-columns: 1fr 1fr; }
      .action.danger { grid-column: 1 / -1; margin-right: 0; }
    }
    @media (prefers-reduced-motion: reduce) {
      *, *::before, *::after { animation-duration: .01ms !important; transition-duration: .01ms !important; }
      .editor, .editor-paper, .editor-stack-sheet { transition: none !important; transition-delay: 0s !important; }
      .editor.closing, .segment-popover.closing { animation: none !important; }
    }
    @media (prefers-contrast: more), (forced-colors: active) {
      .sidebar::before { display: none; }
    }
    @media (forced-colors: active) {
      .map-paper-grain, .map-folio-frame { display: none; }
      .editor-stack-sheet, .editor-mark { display: none; }
      .editor-paper { color: CanvasText; background: Canvas; border: 2px solid CanvasText; box-shadow: none; }
      .marker-pin.photo, .marker-pin.manual, .cluster-mark {
        color: ButtonText; background: ButtonFace; border-color: ButtonText;
        box-shadow: none; filter: none;
      }
      .route-arrow { border-bottom-color: CanvasText; filter: none; }
      .route-toolbar, .segment-popover { color: CanvasText; background: Canvas; border: 2px solid CanvasText; box-shadow: none; }
      .route-btn[aria-pressed="true"] { color: HighlightText; background: Highlight; }
    }
  </style>
</head>
<body>
  <div class="shell">
    <div id="map" aria-label="__MAP_ARIA__">
      <canvas class="map-paper-grain" id="map-paper-grain" aria-hidden="true"></canvas>
      <div class="map-folio-frame" aria-hidden="true"></div>
      <div class="map-hint" id="map-hint">__MAP_HINT__</div>
      <div class="route-dock" id="route-dock">
        <div class="segment-popover" id="segment-popover" role="dialog" aria-label="__SEG_POPOVER_ARIA__" hidden>
          <div class="segment-popover-head">
            <div class="segment-nav-group">
              <button class="segment-nav-btn" id="segment-prev" type="button" aria-label="__SEG_PREV_ARIA__" title="__SEG_PREV_ARIA__">‹</button>
              <h2 class="segment-popover-title" id="segment-title">__SEG_TITLE_DEFAULT__</h2>
              <button class="segment-nav-btn" id="segment-next" type="button" aria-label="__SEG_NEXT_ARIA__" title="__SEG_NEXT_ARIA__">›</button>
            </div>
            <button class="close" id="segment-close" type="button" aria-label="__SEG_CLOSE_ARIA__">×</button>
          </div>
          <div class="segment-overlap-bar" id="segment-overlap-bar" hidden></div>
          <p class="segment-popover-endpoints" id="segment-endpoints"></p>
          <div class="segment-popover-controls">
            <div class="route-mode-group" role="group" aria-label="__SEG_MODES_ARIA__">
              <button class="route-btn" type="button" data-segment-mode="straight" aria-pressed="true"><span class="route-swatch" aria-hidden="true"></span>__MODE_STRAIGHT__</button>
              <button class="route-btn" type="button" data-segment-mode="walking" aria-pressed="false"><span class="route-swatch is-walk" aria-hidden="true"></span>__MODE_WALKING__</button>
              <button class="route-btn" type="button" data-segment-mode="cycling" aria-pressed="false"><span class="route-swatch is-cycle" aria-hidden="true"></span>__MODE_CYCLING__</button>
              <button class="route-btn" type="button" data-segment-mode="transit" aria-pressed="false" title="__MODE_TRANSIT_TITLE__"><span class="route-swatch is-transit" aria-hidden="true"></span>__MODE_TRANSIT__</button>
              <button class="route-btn" type="button" data-segment-mode="driving" aria-pressed="false"><span class="route-swatch is-drive" aria-hidden="true"></span>__MODE_DRIVING__</button>
            </div>
            <button class="route-mini-btn" id="segment-retry" type="button" hidden>__SEG_RETRY_BTN__</button>
          </div>
          <p class="segment-popover-detail" id="segment-detail" role="status"></p>
          <div class="transit-plans" id="segment-plans" role="group" aria-label="__SEG_PLANS_ARIA__" hidden></div>
          <div class="segment-style-bar" id="segment-style-bar" hidden>
            <span class="segment-style-label">__SEG_STYLE_LABEL__</span>
            <div class="segment-style-group" role="group" aria-label="__SEG_STYLE_ARIA__">
              <button class="segment-style-btn" type="button" data-straight-style="direct" aria-pressed="true">__STYLE_DIRECT__</button>
              <button class="segment-style-btn" type="button" data-straight-style="flight" aria-pressed="false">__STYLE_FLIGHT__</button>
              <button class="segment-style-btn" type="button" data-straight-style="ferry" aria-pressed="false">__STYLE_FERRY__</button>
            </div>
          </div>
          <div class="segment-style-bar" id="segment-transit-road-bar" hidden>
            <span class="segment-style-label" id="segment-transit-road-label">__TRANSIT_ROAD_LABEL__</span>
            <button class="segment-style-btn" id="segment-transit-road-btn" type="button" aria-pressed="false">__TRANSIT_ROAD_BTN__</button>
          </div>
          <div class="segment-waypoint-bar" id="segment-waypoint-bar" hidden>
            <button class="route-mini-btn" id="segment-waypoint-toggle" type="button" aria-pressed="false">__WP_ADJUST__</button>
            <span class="segment-waypoint-count" id="segment-waypoint-count">__WP_DEFAULT_COUNT__</span>
            <button class="route-mini-btn" id="segment-waypoint-undo" type="button" hidden>__WP_UNDO__</button>
            <button class="route-mini-btn danger" id="segment-waypoint-clear" type="button" hidden>__WP_CLEAR__</button>
            <p class="segment-waypoint-help" id="segment-waypoint-help" hidden>__WP_HELP__</p>
          </div>
          <div class="segment-note-bar" id="segment-note-bar" hidden>
            <label class="segment-note-label" for="segment-note-input">__NOTE_LABEL__</label>
            <div class="segment-note-field">
              <input class="segment-note-input" id="segment-note-input" type="text" maxlength="120" placeholder="__NOTE_PLACEHOLDER__">
              <button class="route-mini-btn segment-note-clear" id="segment-note-clear" type="button" aria-label="__NOTE_CLEAR_ARIA__" hidden>__NOTE_CLEAR_BTN__</button>
            </div>
          </div>
          <div class="segment-popover-actions">
            <p class="segment-popover-foot" id="segment-save-hint">__SAVE_HINT__</p>
            <button class="segment-confirm-btn" id="segment-confirm" type="button">__CONFIRM_BTN__</button>
          </div>
        </div>
        <div class="route-toolbar" id="route-toolbar" role="region" aria-label="__ROUTE_TOOLBAR_ARIA__" hidden>
          <div class="route-toolbar-row">
            <span class="route-toolbar-label">__ROUTE_TOOLBAR_LABEL__</span>
            <div class="route-mode-group" role="group" aria-label="__ROUTE_GLOBAL_MODES_ARIA__">
              <button class="route-btn" type="button" data-route-mode="straight" aria-pressed="true"><span class="route-swatch" aria-hidden="true"></span>__MODE_STRAIGHT__</button>
              <button class="route-btn" type="button" data-route-mode="walking" aria-pressed="false"><span class="route-swatch is-walk" aria-hidden="true"></span>__MODE_WALKING__</button>
              <button class="route-btn" type="button" data-route-mode="cycling" aria-pressed="false"><span class="route-swatch is-cycle" aria-hidden="true"></span>__MODE_CYCLING__</button>
              <button class="route-btn" type="button" data-route-mode="transit" aria-pressed="false" title="__MODE_TRANSIT_TITLE__"><span class="route-swatch is-transit" aria-hidden="true"></span>__MODE_TRANSIT__</button>
              <button class="route-btn" type="button" data-route-mode="driving" aria-pressed="false"><span class="route-swatch is-drive" aria-hidden="true"></span>__MODE_DRIVING__</button>
            </div>
            <button class="route-mini-btn danger" id="route-cancel" type="button" hidden>__ROUTE_CANCEL_BTN__</button>
            <button class="route-mini-btn" id="route-info-toggle" type="button" aria-expanded="false" aria-controls="route-privacy-note">__ROUTE_INFO_BTN__</button>
          </div>
          <p class="route-summary" id="route-summary" role="status"></p>
          <p class="route-privacy-note" id="route-privacy-note" hidden>__ROUTE_PRIVACY_NOTE__</p>
        </div>
      </div>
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
  <script src="https://unpkg.com/maplibre-gl@4.7.1/dist/maplibre-gl.js"></script>
  <script src="https://unpkg.com/@maplibre/maplibre-gl-leaflet@0.0.22/leaflet-maplibre-gl.js"></script>
  <script>
    "use strict";
    let points = __POINTS_JSON__;
    const config = __CONFIG_JSON__;
    /* ROUTE_HELPERS_START */
    const MAP_I18N = __MAP_I18N_JSON__;
    const MAP_HTML_LANG = __HTML_LANG_JSON__;
    function mt(key, params) {
      let text = Object.prototype.hasOwnProperty.call(MAP_I18N, key) ? MAP_I18N[key] : key;
      if (params && typeof text === "string") {
        text = text.replace(/\{([A-Za-z0-9_]+)\}/g, function(match, name) {
          return Object.prototype.hasOwnProperty.call(params, name) ? String(params[name]) : match;
        });
      }
      return text;
    }
    const ROUTE_MODE_LABELS = {
      straight: mt("map_route.mode_straight"),
      walking: mt("map_route.mode_walking"),
      cycling: mt("map_route.mode_cycling"),
      transit: mt("map_route.mode_transit"),
      driving: mt("map_route.mode_driving")
    };
    const STRAIGHT_STYLE_LABELS = {
      direct: mt("map_route.style_direct_short"),
      flight: mt("map_route.style_flight"),
      ferry: mt("map_route.style_ferry")
    };
    const TRANSIT_KINDS = {
      bus: mt("map_route.transit_bus"),
      subway: mt("map_route.transit_subway"),
      rail: mt("map_route.transit_rail"),
      tram: mt("map_route.transit_tram"),
      ferry: mt("map_route.transit_ferry"),
      walk: mt("map_route.transit_walk")
    };
    // 色卡 3：暖麦赭金 → 焦糖金棕 → 秋柿赤陶 → 沉朱砂红 → 古漆枣红（1 张至 60+ 张统一连续渐变）
    const PHOTO_SCALE_STOPS = [
      { t: 0.00, bg: [200, 146, 78], border: [124, 83, 33] },
      { t: 0.28, bg: [186, 117, 60], border: [118, 67, 26] },
      { t: 0.52, bg: [171, 85, 54],  border: [109, 48, 27] },
      { t: 0.76, bg: [143, 55, 52],  border: [89, 28, 27] },
      { t: 1.00, bg: [92, 32, 38],   border: [56, 16, 20] }
    ];
    function clusterIntensity(count) {
      const safe = Math.max(1, Number(count) || 1);
      if (safe <= 1) return 0;
      return Math.min(1, Math.log(safe) / Math.log(60));
    }
    function rgbToHex(rgb) {
      return "#" + rgb.map(function(ch) {
        return Math.max(0, Math.min(255, Math.round(ch))).toString(16).padStart(2, "0");
      }).join("");
    }
    function relativeLuminance(rgb) {
      const linear = rgb.map(function(ch) {
        const s = ch / 255;
        return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
      });
      return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2];
    }
    function contrastRatio(rgbA, rgbB) {
      const l1 = relativeLuminance(rgbA);
      const l2 = relativeLuminance(rgbB);
      return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
    }
    function interpolateStopRgb(t, field) {
      const clamped = Math.max(0, Math.min(1, t));
      for (let i = 0; i < PHOTO_SCALE_STOPS.length - 1; i += 1) {
        const left = PHOTO_SCALE_STOPS[i], right = PHOTO_SCALE_STOPS[i + 1];
        if (clamped >= left.t && clamped <= right.t) {
          const span = right.t - left.t || 1;
          const ratio = (clamped - left.t) / span;
          return [
            left[field][0] + (right[field][0] - left[field][0]) * ratio,
            left[field][1] + (right[field][1] - left[field][1]) * ratio,
            left[field][2] + (right[field][2] - left[field][2]) * ratio
          ];
        }
      }
      return PHOTO_SCALE_STOPS[PHOTO_SCALE_STOPS.length - 1][field].slice();
    }
    function photoScaleStyle(count) {
      const safe = Math.max(1, Math.round(Number(count) || 1));
      const t = clusterIntensity(safe);
      const bgRgb = interpolateStopRgb(t, "bg");
      const borderRgb = interpolateStopRgb(t, "border");
      const darkInk = [32, 18, 8];
      const lightInk = [255, 252, 245];
      const useLight = contrastRatio(bgRgb, lightInk) > contrastRatio(bgRgb, darkInk);
      const fgRgb = useLight ? lightInk : darkInk;
      const diameter = safe === 1 ? 36 : Math.round(35 + 13 * t);
      return {
        t: t,
        bg: rgbToHex(bgRgb),
        border: rgbToHex(borderRgb),
        fg: rgbToHex(fgRgb),
        ring: useLight ? "rgba(255, 251, 242, .45)" : "rgba(74, 44, 18, .28)",
        diameter: diameter,
        countFontSize: Math.round(14 + 4 * t),
        unitFontSize: safe >= 100 ? 9 : 9.5,
        contrast: contrastRatio(bgRgb, fgRgb)
      };
    }
    function clusterRadiusForZoom(zoom) {
      const z = Number.isFinite(zoom) ? zoom : 13;
      if (z <= 9) return 84;
      if (z >= 19) return 44;
      // 下限与圆章/相签渲染直径严格对齐（44px），保证中低缩放下两个大圆章不再互相压边，
      // 放大至高缩放时仍能拆出互不遮挡的单张拍立得相签。
      const table = [84, 78, 72, 67, 62, 58, 54, 50, 47, 45, 44];
      const idx = z - 9;
      const lo = Math.floor(idx);
      const hi = Math.min(table.length - 1, lo + 1);
      return Math.round(table[lo] + (table[hi] - table[lo]) * (idx - lo));
    }
    function segmentKeyOf(fromId, toId) {
      return String(fromId) + "-->" + String(toId);
    }
    function supportsWaypoints(mode, style) {
      return mode === "walking" || mode === "cycling" || mode === "driving"
        || (mode === "transit" && style === "bus_road");
    }
    function normaliseRoutePreferences(raw) {
      const valid = mode => typeof mode === "string" && Object.prototype.hasOwnProperty.call(ROUTE_MODE_LABELS, mode);
      const validKey = key => {
        const endpoints = key.split("-->");
        return key.length <= 128 && endpoints.length === 2 && endpoints.every(part => part.trim());
      };
      const defaultMode = raw && valid(raw.default_mode)
        ? raw.default_mode
        : "straight";
      const cleanSegments = {};
      const rawSegments = raw && raw.segments && typeof raw.segments === "object" ? raw.segments : {};
      Object.keys(rawSegments).forEach(function(key) {
        const mode = rawSegments[key];
        if (validKey(key) && valid(mode) && mode !== defaultMode) {
          cleanSegments[key] = mode;
        }
      });
      const out = { default_mode: defaultMode, segments: cleanSegments };
      const styles = {};
      const rawStyles = raw && raw.segment_styles;
      if (rawStyles && typeof rawStyles === "object") {
        Object.keys(rawStyles).forEach(function(key) {
          const style = rawStyles[key];
          if (!validKey(key) || typeof style !== "string") return;
          const effMode = requestedSegmentMode(key, out);
          if (effMode === "straight" && Object.prototype.hasOwnProperty.call(STRAIGHT_STYLE_LABELS, style)) {
            styles[key] = style;
          } else if (effMode === "transit" && style === "bus_road") {
            styles[key] = style;
          }
        });
      }
      const cleanWaypoints = {};
      const rawWaypoints = raw && raw.segment_waypoints && typeof raw.segment_waypoints === "object"
        ? raw.segment_waypoints
        : {};
      Object.keys(rawWaypoints).forEach(function(key) {
        if (!validKey(key)) return;
        const effectiveMode = Object.prototype.hasOwnProperty.call(cleanSegments, key) ? cleanSegments[key] : defaultMode;
        if (!supportsWaypoints(effectiveMode, styles[key])) return;
        const list = rawWaypoints[key];
        if (!Array.isArray(list)) return;
        const pts = [];
        for (let i = 0; i < list.length && pts.length < 50; i += 1) {
          const pair = list[i];
          if (!Array.isArray(pair) || pair.length !== 2) continue;
          const lat = Number(pair[0]), lng = Number(pair[1]);
          if (Number.isFinite(lat) && Number.isFinite(lng) && lat >= -90 && lat <= 90 && lng >= -180 && lng <= 180) {
            pts.push([Number(lat.toFixed(6)), Number(lng.toFixed(6))]);
          }
        }
        if (pts.length) cleanWaypoints[key] = pts;
      });
      if (Object.keys(cleanWaypoints).length > 0) out.segment_waypoints = cleanWaypoints;
      const plans = {};
      const rawPlans = raw && raw.segment_plans;
      if (rawPlans && typeof rawPlans === "object") {
        Object.keys(rawPlans).forEach(function(key) {
          const index = rawPlans[key];
          if (validKey(key) && requestedSegmentMode(key, out) === "transit"
              && styles[key] !== "bus_road"
              && Number.isInteger(index) && index > 0 && index < 3) plans[key] = index;
        });
      }
      if (Object.keys(plans).length) out.segment_plans = plans;
      if (Object.keys(styles).length) out.segment_styles = styles;
      const notes = {};
      const rawNotes = raw && raw.segment_notes;
      if (rawNotes && typeof rawNotes === "object") {
        Object.keys(rawNotes).forEach(function(key) {
          const text = rawNotes[key];
          if (!validKey(key) || typeof text !== "string") return;
          const cleaned = text.replace(/\s+/g, " ").trim().slice(0, 120);
          if (cleaned) notes[key] = cleaned;
        });
      }
      if (Object.keys(notes).length) out.segment_notes = notes;
      return out;
    }
    function requestedSegmentMode(segKey, prefs) {
      if (prefs && prefs.segments && Object.prototype.hasOwnProperty.call(prefs.segments, segKey)) {
        return prefs.segments[segKey];
      }
      return prefs && prefs.default_mode ? prefs.default_mode : "straight";
    }
    function segmentWaypointsOf(segKey, prefs) {
      if (prefs && prefs.segment_waypoints && Array.isArray(prefs.segment_waypoints[segKey])) {
        return prefs.segment_waypoints[segKey].map(function(pair) { return [pair[0], pair[1]]; });
      }
      return [];
    }
    function segmentNoteOf(segKey, prefs) {
      if (prefs && prefs.segment_notes && typeof prefs.segment_notes[segKey] === "string") {
        return prefs.segment_notes[segKey];
      }
      return "";
    }
    function segmentStyleOf(segKey, prefs) {
      if (prefs && prefs.segment_styles && typeof prefs.segment_styles[segKey] === "string") {
        return prefs.segment_styles[segKey];
      }
      return "";
    }
    function effectiveStraightStyle(segKey, straightDistanceM, note, prefs) {
      const explicit = segmentStyleOf(segKey, prefs);
      if (explicit && Object.prototype.hasOwnProperty.call(STRAIGHT_STYLE_LABELS, explicit)) {
        return explicit;
      }
      const text = typeof note === "string" ? note : "";
      if ((Number.isFinite(straightDistanceM) && straightDistanceM >= 350000)
          || /航班|飞机|航空|飞行|\b[A-Z]{2}\d{3,4}\b/i.test(text)) {
        return "flight";
      }
      if (/轮渡|渡轮|海盗船|海贼船|游船|邮轮|客船|ferry/i.test(text)) {
        return "ferry";
      }
      return "direct";
    }
    function buildGreatCircleArc(from, to, steps) {
      const n = Math.max(8, Math.min(80, Number(steps) || 44));
      const lat1 = Number(from.lat), lng1 = Number(from.lng);
      const lat2 = Number(to.lat), lng2 = Number(to.lng);
      if (!Number.isFinite(lat1) || !Number.isFinite(lng1) || !Number.isFinite(lat2) || !Number.isFinite(lng2)) {
        return [[lat1 || 0, lng1 || 0], [lat2 || 0, lng2 || 0]];
      }
      const dLat = lat2 - lat1, dLng = lng2 - lng1;
      const chordDeg = Math.hypot(dLat, dLng);
      if (chordDeg < 1e-6) return [[lat1, lng1], [lat2, lng2]];
      const rad = Math.PI / 180;
      const phi1 = lat1 * rad, lam1 = lng1 * rad;
      const phi2 = lat2 * rad, lam2 = lng2 * rad;
      const x1 = Math.cos(phi1) * Math.cos(lam1), y1 = Math.cos(phi1) * Math.sin(lam1), z1 = Math.sin(phi1);
      const x2 = Math.cos(phi2) * Math.cos(lam2), y2 = Math.cos(phi2) * Math.sin(lam2), z2 = Math.sin(phi2);
      const dot = Math.max(-1, Math.min(1, x1 * x2 + y1 * y2 + z1 * z2));
      const omega = Math.acos(dot);
      const sinOmega = Math.sin(omega);
      // 给航线叠加柔和的向北优雅弯弧（短程/中远程皆一眼可辨为航线，且首尾严丝合缝贴合站点）
      const archAmp = Math.min(4.2, Math.max(0.012, chordDeg * 0.13));
      let nx = -dLat / chordDeg, ny = dLng / chordDeg;
      if (ny < 0) { nx = -nx; ny = -ny; }
      const pts = [];
      for (let i = 0; i <= n; i += 1) {
        if (i === 0) { pts.push([lat1, lng1]); continue; }
        if (i === n) { pts.push([lat2, lng2]); continue; }
        const u = i / n;
        let lat, lng;
        if (sinOmega > 1e-5 && omega < Math.PI - 1e-5) {
          const w1 = Math.sin((1 - u) * omega) / sinOmega;
          const w2 = Math.sin(u * omega) / sinOmega;
          const x = w1 * x1 + w2 * x2;
          const y = w1 * y1 + w2 * y2;
          const z = w1 * z1 + w2 * z2;
          lat = Math.atan2(z, Math.hypot(x, y)) / rad;
          lng = Math.atan2(y, x) / rad;
        } else {
          lat = lat1 + dLat * u;
          lng = lng1 + dLng * u;
        }
        const lift = Math.sin(Math.PI * u) * archAmp;
        lat = Math.max(-85, Math.min(85, lat + ny * lift));
        lng = lng + nx * lift;
        pts.push([Number(lat.toFixed(6)), Number(lng.toFixed(6))]);
      }
      return pts;
    }
    function selectTransitPlan(result, index) {
      if (!result || result.effective_mode !== "transit" || !Array.isArray(result.plans)) return result;
      const selected = Number.isInteger(index) && result.plans[index] ? index : 0;
      const plan = result.plans[selected];
      if (!plan) return result;
      return Object.assign({}, result, {
        selected_plan: selected, points: plan.points, distance_m: plan.distance_m, duration_s: plan.duration_s
      });
    }
    function describeTransitPlan(plan) {
      const rides = plan.sub_legs.filter(leg => leg.kind !== "walk");
      const kinds = Array.from(new Set(rides.map(leg => TRANSIT_KINDS[leg.kind] || mt("map_route.transit_bus"))));
      const stops = [];
      rides.forEach(function(leg) {
        for (const stop of [leg.from_stop, leg.to_stop]) {
          if (stop && stops[stops.length - 1] !== stop) stops.push(stop);
        }
      });
      return {
        type: kinds.join(" / "),
        lines: plan.lines.join(" → "),
        stops: stops.join(" → "),
        duration: formatDuration(plan.duration_s),
        transfer: plan.transfers ? mt("map_route.transfer_count", { count: plan.transfers }) : mt("map_route.transfer_direct"),
        distance: formatDistance(plan.distance_m),
        walking: plan.walking_distance_m > 0 ? mt("map_route.walking_dist", { dist: formatDistance(plan.walking_distance_m) }) : ""
      };
    }
    // The combined route keeps each leg boundary once. Use the same offsets for
    // the painted legs, station dots, shared hit line and the selected overlay.
    function transitDisplayLegs(result, displayCoords, vertexIndices) {
      if (!result || result.effective_mode !== "transit" || !result.plans) return [];
      const plan = result.plans[result.selected_plan];
      if (!plan) return [];
      const at = i => vertexIndices ? vertexIndices[i] : i;
      let cursor = 0;
      return plan.sub_legs.map(function(leg) {
        const first = cursor;
        cursor += leg.points.length - 1;
        return { leg: leg, coords: displayCoords.slice(at(first), at(cursor) + 1) };
      });
    }
    function insertWaypointSmart(fromPoint, toPoint, existingWaypoints, newLatLng) {
      const nextPt = [Number(Number(newLatLng.lat).toFixed(6)), Number(Number(newLatLng.lng).toFixed(6))];
      const current = Array.isArray(existingWaypoints)
        ? existingWaypoints.map(function(pair) { return [pair[0], pair[1]]; })
        : [];
      if (!current.length) return [nextPt];
      const chain = [[fromPoint.lat, fromPoint.lng]].concat(current, [[toPoint.lat, toPoint.lng]]);
      let bestIdx = current.length;
      let bestDistSq = Infinity;
      for (let i = 0; i < chain.length - 1; i += 1) {
        const a = chain[i], b = chain[i + 1];
        const cosLat = Math.cos(((a[0] + b[0]) / 2) * Math.PI / 180);
        const ax = a[1] * cosLat, ay = a[0];
        const bx = b[1] * cosLat, by = b[0];
        const px = nextPt[1] * cosLat, py = nextPt[0];
        const dx = bx - ax, dy = by - ay;
        const lenSq = dx * dx + dy * dy;
        let t = 0;
        if (lenSq > 0) t = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / lenSq));
        const projX = ax + t * dx, projY = ay + t * dy;
        const distSq = (px - projX) * (px - projX) + (py - projY) * (py - projY);
        if (distSq < bestDistSq) {
          bestDistSq = distSq;
          bestIdx = i;
        }
      }
      current.splice(bestIdx, 0, nextPt);
      return current;
    }
    function routeCacheKey(segKey, mode, fromPoint, toPoint, waypoints, transitStyle) {
      const parts = [
        segKey,
        mode === "transit" && transitStyle === "bus_road" ? "transit:bus_road" : mode,
        Number(fromPoint.lat).toFixed(5),
        Number(fromPoint.lng).toFixed(5),
        Number(toPoint.lat).toFixed(5),
        Number(toPoint.lng).toFixed(5)
      ];
      if (Array.isArray(waypoints) && waypoints.length > 0) {
        parts.push(waypoints.map(function(pair) {
          return Number(pair[0]).toFixed(5) + "," + Number(pair[1]).toFixed(5);
        }).join(";"));
      }
      return parts.join("|");
    }
    function haversineMeters(a, b) {
      const toRad = Math.PI / 180;
      const p1 = a.lat * toRad, p2 = b.lat * toRad;
      const dLat = (b.lat - a.lat) * toRad;
      const dLng = (b.lng - a.lng) * toRad;
      const value = Math.sin(dLat / 2) * Math.sin(dLat / 2)
        + Math.cos(p1) * Math.cos(p2) * Math.sin(dLng / 2) * Math.sin(dLng / 2);
      const clamped = Math.min(1, Math.max(0, value));
      return 6371000 * 2 * Math.atan2(Math.sqrt(clamped), Math.sqrt(1 - clamped));
    }
    function bearing(a, b) {
      const toRad = Math.PI / 180;
      const p1 = a.lat * toRad, p2 = b.lat * toRad, dl = (b.lng - a.lng) * toRad;
      const x = Math.sin(dl) * Math.cos(p2);
      const y = Math.cos(p1) * Math.sin(p2) - Math.sin(p1) * Math.cos(p2) * Math.cos(dl);
      return (Math.atan2(x, y) / toRad + 360) % 360;
    }
    function polylineMidpointAndBearing(coords) {
      if (!Array.isArray(coords) || coords.length < 2) {
        return { midpoint: [0, 0], bearing: 0 };
      }
      if (coords.length === 2) {
        const a = { lat: coords[0][0], lng: coords[0][1] };
        const b = { lat: coords[1][0], lng: coords[1][1] };
        return { midpoint: [(a.lat + b.lat) / 2, (a.lng + b.lng) / 2], bearing: bearing(a, b) };
      }
      const lengths = [];
      let total = 0;
      for (let i = 0; i < coords.length - 1; i += 1) {
        const a = coords[i], b = coords[i + 1];
        const cosLat = Math.cos(((a[0] + b[0]) / 2) * Math.PI / 180);
        const dLat = b[0] - a[0];
        const dLng = (b[1] - a[1]) * cosLat;
        const len = Math.sqrt(dLat * dLat + dLng * dLng);
        lengths.push(len);
        total += len;
      }
      if (total <= 0) {
        const first = { lat: coords[0][0], lng: coords[0][1] };
        const last = { lat: coords[coords.length - 1][0], lng: coords[coords.length - 1][1] };
        return { midpoint: [first.lat, first.lng], bearing: bearing(first, last) };
      }
      const target = total / 2;
      let acc = 0;
      for (let i = 0; i < lengths.length; i += 1) {
        const segLen = lengths[i];
        if (acc + segLen >= target && segLen > 0) {
          const ratio = (target - acc) / segLen;
          const a = coords[i], b = coords[i + 1];
          return {
            midpoint: [a[0] + (b[0] - a[0]) * ratio, a[1] + (b[1] - a[1]) * ratio],
            bearing: bearing({ lat: a[0], lng: a[1] }, { lat: b[0], lng: b[1] })
          };
        }
        acc += segLen;
      }
      const prev = coords[coords.length - 2], end = coords[coords.length - 1];
      return {
        midpoint: [end[0], end[1]],
        bearing: bearing({ lat: prev[0], lng: prev[1] }, { lat: end[0], lng: end[1] })
      };
    }
    function formatDistance(meters) {
      if (!Number.isFinite(meters) || meters < 0) return "";
      if (meters < 1000) return mt("map_route.dist_m", { value: Math.round(meters) });
      if (meters < 10000) return mt("map_route.dist_km", { value: (meters / 1000).toFixed(2) });
      return mt("map_route.dist_km", { value: (meters / 1000).toFixed(1) });
    }
    function formatDuration(seconds) {
      if (!Number.isFinite(seconds) || seconds <= 0) return "";
      if (seconds < 60) return mt("map_route.dur_under_min");
      const totalMinutes = Math.round(seconds / 60);
      if (totalMinutes < 60) return mt("map_route.dur_mins", { mins: totalMinutes });
      const hours = Math.floor(totalMinutes / 60);
      const mins = totalMinutes % 60;
      return mins
        ? mt("map_route.dur_hours_mins", { hours: hours, mins: mins })
        : mt("map_route.dur_hours", { hours: hours });
    }
    function providerDisplayName(provider) {
      if (provider === "amap") return mt("map_route.provider_amap");
      if (provider === "osrm") return mt("map_route.provider_osrm");
      if (provider === "transitous") return mt("map_route.provider_transitous");
      if (provider === "google") return mt("map_route.provider_google");
      if (provider === "bus_road") return mt("map_route.provider_bus_road");
      return mt("map_route.provider_direct");
    }
    function chunkArray(items, size) {
      const out = [];
      const step = Math.max(1, size || 10);
      for (let i = 0; i < items.length; i += step) out.push(items.slice(i, i + step));
      return out;
    }
    function summarizeRouteSegments(segments) {
      let walkingCount = 0, cyclingCount = 0, transitCount = 0, drivingCount = 0, straightCount = 0;
      let fallbackCount = 0, pendingCount = 0;
      let totalDistanceM = 0, totalDurationS = 0, hasDuration = false;
      const requestedModes = {};
      segments.forEach(function(seg) {
        requestedModes[seg.requestedMode] = true;
        const result = seg.result;
        const effective = result ? result.effective_mode : "straight";
        if (effective === "walking") walkingCount += 1;
        else if (effective === "cycling") cyclingCount += 1;
        else if (effective === "transit") transitCount += 1;
        else if (effective === "driving") drivingCount += 1;
        else straightCount += 1;
        if (result && result.status === "fallback") fallbackCount += 1;
        if (seg.requestedMode !== "straight" && (!result || result.status === "uncached")) pendingCount += 1;
        if (result && Number.isFinite(result.distance_m)) totalDistanceM += result.distance_m;
        else totalDistanceM += seg.straightDistanceM;
        if (result && Number.isFinite(result.duration_s) && result.duration_s > 0) {
          totalDurationS += result.duration_s;
          hasDuration = true;
        }
      });
      return {
        totalSegments: segments.length,
        walkingCount: walkingCount,
        cyclingCount: cyclingCount,
        transitCount: transitCount,
        drivingCount: drivingCount,
        straightCount: straightCount,
        fallbackCount: fallbackCount,
        pendingCount: pendingCount,
        totalDistanceM: totalDistanceM,
        totalDurationS: hasDuration ? totalDurationS : null,
        mixed: Object.keys(requestedModes).length > 1
      };
    }
    // 同种方式保持一眼可辨的由浅至深时间层次，同时维持五种交通色系彼此清晰分界。
    const ROUTE_MODE_RAMPS = {
      straight: [
        { t: 0.00, rgb: [142, 124, 114] },
        { t: 0.50, rgb: [116, 99, 90] },
        { t: 1.00, rgb: [94, 78, 70] }
      ],
      walking: [
        { t: 0.00, rgb: [234, 94, 94] },
        { t: 0.50, rgb: [204, 64, 72] },
        { t: 1.00, rgb: [172, 38, 50] }
      ],
      cycling: [
        { t: 0.00, rgb: [226, 162, 26] },
        { t: 0.50, rgb: [198, 134, 12] },
        { t: 1.00, rgb: [168, 106, 4] }
      ],
      transit: [
        { t: 0.00, rgb: [36, 142, 110] },
        { t: 0.50, rgb: [20, 108, 86] },
        { t: 1.00, rgb: [12, 80, 62] }
      ],
      driving: [
        { t: 0.00, rgb: [54, 120, 214] },
        { t: 0.50, rgb: [38, 96, 184] },
        { t: 1.00, rgb: [22, 74, 150] }
      ]
    };
    // 铁路/地铁/缆索铁道采用传统印刷铁道图的炭墨黑白交替枕木色阶（早段铁灰 → 晚段深炭墨）
    const RAIL_TIME_RAMPS = [
      { t: 0.00, rgb: [78, 84, 92] },
      { t: 0.50, rgb: [48, 53, 60] },
      { t: 1.00, rgb: [24, 28, 33] }
    ];
    function sampleColorRamp(stops, t) {
      const clamped = Math.max(0, Math.min(1, Number.isFinite(t) ? t : 0.5));
      for (let i = 0; i < stops.length - 1; i += 1) {
        const left = stops[i], right = stops[i + 1];
        if (clamped >= left.t && clamped <= right.t) {
          const span = right.t - left.t || 1;
          const r = (clamped - left.t) / span;
          return rgbToHex([
            left.rgb[0] + (right.rgb[0] - left.rgb[0]) * r,
            left.rgb[1] + (right.rgb[1] - left.rgb[1]) * r,
            left.rgb[2] + (right.rgb[2] - left.rgb[2]) * r
          ]);
        }
      }
      return rgbToHex(stops[stops.length - 1].rgb);
    }
    function routeSegmentColor(mode, t) {
      return sampleColorRamp(ROUTE_MODE_RAMPS[mode] || ROUTE_MODE_RAMPS.straight, t);
    }
    function railSegmentColor(t) {
      return sampleColorRamp(RAIL_TIME_RAMPS, t);
    }
    function brightenHex(hex, ratio) {
      const clean = String(hex || "").replace("#", "");
      if (clean.length !== 6) return hex;
      const r = parseInt(clean.slice(0, 2), 16);
      const g = parseInt(clean.slice(2, 4), 16);
      const b = parseInt(clean.slice(4, 6), 16);
      const k = Math.max(0, Math.min(0.45, Number(ratio) || 0.16));
      return rgbToHex([
        r + (255 - r) * k,
        g + (255 - g) * k,
        b + (255 - b) * k
      ]);
    }
    function densifyProjectedPoints(projPts, maxStepPx, maxPoints, vertexIndices) {
      if (!Array.isArray(projPts) || projPts.length < 2) return projPts || [];
      const out = [projPts[0]];
      const step = Math.max(8, maxStepPx || 24);
      const cap = Math.max(32, maxPoints || 220);
      for (let i = 1; i < projPts.length; i += 1) {
        const a = projPts[i - 1], b = projPts[i];
        const dist = Math.hypot(b.x - a.x, b.y - a.y);
        if (dist > step && out.length < cap) {
          const parts = Math.min(Math.ceil(dist / step), Math.max(1, cap - out.length));
          for (let k = 1; k < parts; k += 1) {
            const r = k / parts;
            out.push({ x: a.x + (b.x - a.x) * r, y: a.y + (b.y - a.y) * r });
          }
        }
        if (vertexIndices) vertexIndices.push(out.length);
        out.push(b);
      }
      return out;
    }
    function computeParallelDisplayCoords(segments, projectFn, unprojectFn, displayIndices) {
      if (!Array.isArray(segments) || segments.length < 2) {
        return (segments || []).map(function(seg) { return seg.coords; });
      }
      const CELL = 12;
      const MAX_DIST_SQ = 18 * 18;
      const ALIGN_COS = 0.78;
      const TAPER_PX = 24;
      const projectedList = segments.map(function(seg) {
        const raw = (seg.coords || []).map(projectFn);
        const vertexIndices = displayIndices && seg.requestedMode === "transit" ? [0] : null;
        const pts = densifyProjectedPoints(raw, 24, 220, vertexIndices);
        const tangents = new Array(pts.length);
        const cornerScale = new Array(pts.length).fill(1);
        const cumDist = new Array(pts.length);
        cumDist[0] = 0;
        for (let i = 1; i < pts.length; i += 1) {
          cumDist[i] = cumDist[i - 1] + Math.hypot(pts[i].x - pts[i - 1].x, pts[i].y - pts[i - 1].y);
        }
        for (let i = 0; i < pts.length; i += 1) {
          const prev = pts[Math.max(0, i - 1)];
          const next = pts[Math.min(pts.length - 1, i + 1)];
          const dx = next.x - prev.x, dy = next.y - prev.y;
          const len = Math.hypot(dx, dy) || 1;
          tangents[i] = { tx: dx / len, ty: dy / len };
          if (i > 0 && i < pts.length - 1) {
            const inX = pts[i].x - pts[i - 1].x, inY = pts[i].y - pts[i - 1].y;
            const outX = pts[i + 1].x - pts[i].x, outY = pts[i + 1].y - pts[i].y;
            const inLen = Math.hypot(inX, inY), outLen = Math.hypot(outX, outY);
            if (inLen > 0.5 && outLen > 0.5) {
              const turnCos = (inX * outX + inY * outY) / (inLen * outLen);
              // 急弯/发卡弯（夹角 < 75°）自动收敛偏移至 0，避免外侧并线甩出尖角毛刺或交叉打结
              if (turnCos < 0.25) cornerScale[i] = 0;
              else if (turnCos < 0.85) cornerScale[i] = (turnCos - 0.25) / 0.6;
            }
          }
        }
        return { segIndex: seg.index, pts: pts, tangents: tangents, cornerScale: cornerScale, cumDist: cumDist, totalLen: cumDist[pts.length - 1] || 0, vertexIndices: vertexIndices };
      });
      const grid = new Map();
      projectedList.forEach(function(item) {
        if (item.totalLen < 12) return;
        for (let i = 0; i < item.pts.length; i += 1) {
          const pt = item.pts[i], t = item.tangents[i];
          const gx = Math.floor(pt.x / CELL), gy = Math.floor(pt.y / CELL);
          const key = gx + "," + gy;
          let bucket = grid.get(key);
          if (!bucket) { bucket = []; grid.set(key, bucket); }
          bucket.push({ segIndex: item.segIndex, x: pt.x, y: pt.y, tx: t.tx, ty: t.ty });
        }
      });
      return projectedList.map(function(item, sIdx) {
        const pts = item.pts;
        if (pts.length < 2 || item.totalLen < 12) return segments[sIdx].coords;
        const ox = new Array(pts.length).fill(0);
        const oy = new Array(pts.length).fill(0);
        const segLenScale = Math.min(1, Math.max(0.45, item.totalLen / 85));
        let hasAnyOffset = false;
        let prevNx = 0, prevNy = 0, hasPrevNorm = false;
        for (let i = 1; i < pts.length - 1; i += 1) {
          const pt = pts[i], t = item.tangents[i];
          const cScale = item.cornerScale[i];
          if (cScale <= 0.01) {
            hasPrevNorm = false;
            continue;
          }
          const gx = Math.floor(pt.x / CELL), gy = Math.floor(pt.y / CELL);
          const alignedMap = new Map();
          alignedMap.set(item.segIndex, { segIndex: item.segIndex, tx: t.tx, ty: t.ty, distSq: 0 });
          for (let dx = -1; dx <= 1; dx += 1) {
            for (let dy = -1; dy <= 1; dy += 1) {
              const bucket = grid.get((gx + dx) + "," + (gy + dy));
              if (!bucket) continue;
              for (let b = 0; b < bucket.length; b += 1) {
                const cand = bucket[b];
                if (cand.segIndex === item.segIndex) continue;
                const d2 = (cand.x - pt.x) * (cand.x - pt.x) + (cand.y - pt.y) * (cand.y - pt.y);
                if (d2 > MAX_DIST_SQ) continue;
                const dot = Math.abs(t.tx * cand.tx + t.ty * cand.ty);
                if (dot < ALIGN_COS) continue;
                const existing = alignedMap.get(cand.segIndex);
                if (!existing || d2 < existing.distSq) {
                  alignedMap.set(cand.segIndex, { segIndex: cand.segIndex, tx: cand.tx, ty: cand.ty, distSq: d2 });
                }
              }
            }
          }
          if (alignedMap.size < 2) {
            hasPrevNorm = false;
            continue;
          }
          const groupIndices = Array.from(alignedMap.keys()).sort(function(a, b) { return a - b; });
          const leader = alignedMap.get(groupIndices[0]);
          const rank = groupIndices.indexOf(item.segIndex);
          const k = groupIndices.length;
          const spacing = Math.min(7.2, 20 / (k - 1));
          const distFromStart = item.cumDist[i];
          const distFromEnd = item.totalLen - distFromStart;
          const taper = Math.min(1, distFromStart / TAPER_PX, distFromEnd / TAPER_PX);
          const mag = (rank - (k - 1) / 2) * spacing * taper * cScale * segLenScale;
          if (Math.abs(mag) > 0.1) {
            // 统一将走廊主切线定向到旋转后的全局半平面，并沿连续片段做符号连贯锁定，
            // 避免多线交汇处最小序号路段离场时引发 180° 法线翻转打结
            let refTx = leader.tx, refTy = leader.ty;
            const projAxis = refTx * 0.9659 + refTy * 0.2588;
            if (projAxis < -1e-6 || (Math.abs(projAxis) <= 1e-6 && refTy < 0)) {
              refTx = -refTx;
              refTy = -refTy;
            }
            let nx = -refTy, ny = refTx;
            if (hasPrevNorm && (nx * prevNx + ny * prevNy) < 0) {
              nx = -nx;
              ny = -ny;
            }
            prevNx = nx;
            prevNy = ny;
            hasPrevNorm = true;
            ox[i] = nx * mag;
            oy[i] = ny * mag;
            hasAnyOffset = true;
          }
        }
        if (!hasAnyOffset) return segments[sIdx].coords;
        if (item.vertexIndices) displayIndices[sIdx] = item.vertexIndices;
        // 四轮局部平滑，使并线进入、弯道收敛与分岔自然柔顺且首尾严格归零贴合相签
        for (let pass = 0; pass < 4; pass += 1) {
          const nextOx = ox.slice(), nextOy = oy.slice();
          for (let i = 1; i < pts.length - 1; i += 1) {
            nextOx[i] = ox[i - 1] * 0.25 + ox[i] * 0.5 + ox[i + 1] * 0.25;
            nextOy[i] = oy[i - 1] * 0.25 + oy[i] * 0.5 + oy[i + 1] * 0.25;
          }
          for (let i = 1; i < pts.length - 1; i += 1) {
            ox[i] = nextOx[i];
            oy[i] = nextOy[i];
          }
        }
        return pts.map(function(pt, i) {
          if (i === 0) return segments[sIdx].coords[0];
          if (i === pts.length - 1) return segments[sIdx].coords[segments[sIdx].coords.length - 1];
          return unprojectFn({ x: pt.x + ox[i], y: pt.y + oy[i] });
        });
      });
    }
    function polylineSegmentWeight(a, b) {
      const cosLat = Math.cos(((a[0] + b[0]) * 0.5) * Math.PI / 180);
      return Math.hypot(b[0] - a[0], (b[1] - a[1]) * cosLat);
    }
    function slicePolylineByProgress(coords, progress) {
      if (!Array.isArray(coords) || coords.length < 2) return coords || [];
      const clamped = Math.max(0, Math.min(1, Number(progress)));
      if (clamped >= 1) return coords;
      const lengths = [];
      let total = 0;
      for (let i = 0; i < coords.length - 1; i += 1) {
        const len = polylineSegmentWeight(coords[i], coords[i + 1]);
        lengths.push(len);
        total += len;
      }
      if (total <= 0) return coords.slice(0, 2);
      const target = Math.max(total * clamped, 1e-12);
      const out = [coords[0]];
      let accum = 0;
      for (let i = 0; i < lengths.length; i += 1) {
        const len = lengths[i];
        const nextPt = coords[i + 1];
        if (accum + len >= target) {
          const ratio = len > 0 ? Math.max(0, Math.min(1, (target - accum) / len)) : 1;
          const prevPt = coords[i];
          out.push([
            prevPt[0] + (nextPt[0] - prevPt[0]) * ratio,
            prevPt[1] + (nextPt[1] - prevPt[1]) * ratio
          ]);
          return out;
        }
        out.push(nextPt);
        accum += len;
      }
      return coords;
    }
    function sliceDisplayLegsByProgress(displayLegs, progress) {
      if (!Array.isArray(displayLegs) || !displayLegs.length) return [];
      const clamped = Math.max(0, Math.min(1, Number(progress)));
      if (clamped >= 1) return displayLegs;
      const legTotals = displayLegs.map(function(entry) {
        const coords = entry && Array.isArray(entry.coords) ? entry.coords : [];
        let sum = 0;
        for (let i = 0; i < coords.length - 1; i += 1) {
          sum += polylineSegmentWeight(coords[i], coords[i + 1]);
        }
        return sum;
      });
      const grandTotal = legTotals.reduce(function(acc, value) { return acc + value; }, 0);
      if (grandTotal <= 0) return displayLegs.slice(0, 1);
      const target = Math.max(grandTotal * clamped, 1e-12);
      const sliced = [];
      let accum = 0;
      for (let i = 0; i < displayLegs.length; i += 1) {
        const entry = displayLegs[i];
        const len = legTotals[i];
        if (!entry || !Array.isArray(entry.coords) || entry.coords.length < 2) continue;
        if (accum + len >= target) {
          const localProgress = len > 0 ? Math.max(0.01, Math.min(1, (target - accum) / len)) : 1;
          sliced.push({ leg: entry.leg, coords: slicePolylineByProgress(entry.coords, localProgress) });
          break;
        }
        sliced.push(entry);
        accum += len;
      }
      return sliced.length ? sliced : displayLegs.slice(0, 1);
    }
    function pointToPolylineProjection(pt, polyline) {
      if (!pt || !Array.isArray(polyline) || polyline.length < 2) return null;
      const refLat = pt[0];
      const cosLat = Math.cos(refLat * Math.PI / 180);
      const mLat = 111320;
      const mLng = 111320 * cosLat;
      const px = pt[1] * mLng, py = pt[0] * mLat;
      let bestDistSq = Infinity;
      let bestEdge = 0, bestT = 0, bestAlong = 0, bestPt = polyline[0];
      let cumLen = 0;
      for (let i = 0; i < polyline.length - 1; i += 1) {
        const a = polyline[i], b = polyline[i + 1];
        const ax = a[1] * mLng, ay = a[0] * mLat;
        const bx = b[1] * mLng, by = b[0] * mLat;
        const dx = bx - ax, dy = by - ay;
        const segLenSq = dx * dx + dy * dy;
        const segLen = Math.sqrt(segLenSq);
        let t = segLenSq > 1e-9 ? ((px - ax) * dx + (py - ay) * dy) / segLenSq : 0;
        t = Math.max(0, Math.min(1, t));
        const qx = ax + dx * t, qy = ay + dy * t;
        const dSq = (px - qx) * (px - qx) + (py - qy) * (py - qy);
        if (dSq < bestDistSq) {
          bestDistSq = dSq;
          bestEdge = i;
          bestT = t;
          bestAlong = cumLen + segLen * t;
          bestPt = [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
        }
        cumLen += segLen;
      }
      return {
        point: bestPt,
        distM: Math.sqrt(bestDistSq),
        alongM: bestAlong,
        totalM: cumLen,
        edgeIndex: bestEdge,
        t: bestT
      };
    }
    function slicePolylinePrefix(polyline, edgeIndex, t, projPoint) {
      const out = polyline.slice(0, edgeIndex + 1).map(function(p) { return [p[0], p[1]]; });
      const last = out[out.length - 1];
      if (!last || Math.abs(last[0] - projPoint[0]) > 1e-7 || Math.abs(last[1] - projPoint[1]) > 1e-7) {
        out.push([projPoint[0], projPoint[1]]);
      }
      return out.length >= 2 ? out : [[polyline[0][0], polyline[0][1]], [projPoint[0], projPoint[1]]];
    }
    function slicePolylineSuffix(polyline, edgeIndex, t, projPoint) {
      const out = [[projPoint[0], projPoint[1]]];
      for (let i = edgeIndex + 1; i < polyline.length; i += 1) {
        const p = polyline[i];
        const prev = out[out.length - 1];
        if (Math.abs(prev[0] - p[0]) > 1e-7 || Math.abs(prev[1] - p[1]) > 1e-7) {
          out.push([p[0], p[1]]);
        }
      }
      return out.length >= 2 ? out : [[projPoint[0], projPoint[1]], [polyline[polyline.length - 1][0], polyline[polyline.length - 1][1]]];
    }
    function pairDistMeters(a, b) {
      return haversineMeters({ lat: a[0], lng: a[1] }, { lat: b[0], lng: b[1] });
    }
    function isRoadCorridorMode(mode) {
      return mode === "walking" || mode === "cycling" || mode === "driving";
    }
    function isRoutedRoadSegment(seg) {
      return Boolean(
        seg && isRoadCorridorMode(seg.requestedMode)
        && seg.result && seg.result.status === "ok"
        && seg.result.effective_mode === seg.requestedMode
        && Array.isArray(seg.coords) && seg.coords.length >= 2
      );
    }
    function isSmoothableMicroHop(seg) {
      return Boolean(
        seg && isRoadCorridorMode(seg.requestedMode)
        && (!seg.waypoints || !seg.waypoints.length)
        && !(seg.note && String(seg.note).trim())
        && seg.result && seg.result.status === "short_distance"
      );
    }
    function smoothRoadCorridorSegments(segments) {
      if (!Array.isArray(segments) || segments.length < 2) return segments;
      // 1. 克隆可调坐标，避免就地污染 routeCache 里的原始数组
      for (let i = 0; i < segments.length; i += 1) {
        segments[i].hiddenJitter = false;
        if (Array.isArray(segments[i].coords)) {
          segments[i].coords = segments[i].coords.map(function(p) { return [p[0], p[1]]; });
        }
      }
      // 2. 处理夹在路网路段之间（或单侧相邻）的短距 GPS 漂移/连拍微段：
      //    消除出隧道/山谷 GPS 漂移造成的折返三角与离路毛刺，保持单向顺滑沿路推进
      let idx = 0;
      while (idx < segments.length) {
        if (!isSmoothableMicroHop(segments[idx])) {
          idx += 1;
          continue;
        }
        const runStart = idx;
        const runMode = segments[idx].requestedMode;
        while (idx < segments.length && isSmoothableMicroHop(segments[idx]) && segments[idx].requestedMode === runMode) {
          idx += 1;
        }
        const runEnd = idx - 1;
        const prevSeg = runStart > 0 ? segments[runStart - 1] : null;
        const nextSeg = runEnd + 1 < segments.length ? segments[runEnd + 1] : null;
        const prevOk = Boolean(prevSeg && isRoutedRoadSegment(prevSeg) && prevSeg.requestedMode === runMode);
        const nextOk = Boolean(nextSeg && isRoutedRoadSegment(nextSeg) && nextSeg.requestedMode === runMode);

        if (prevOk && nextOk) {
          const E = prevSeg.coords[prevSeg.coords.length - 1];
          const S = nextSeg.coords[0];
          const pS = pointToPolylineProjection(S, prevSeg.coords);
          const pE = pointToPolylineProjection(E, nextSeg.coords);
          // 情形 A：前段因出隧道/林间 GPS 漂移稍微过冲，后段起点已落在前段同一条路上
          if (pS && pS.distM <= 14 && (pS.totalM - pS.alongM) <= 60 && pS.alongM >= 4) {
            prevSeg.coords = slicePolylinePrefix(prevSeg.coords, pS.edgeIndex, pS.t, pS.point);
            nextSeg.coords[0] = [pS.point[0], pS.point[1]];
            for (let k = runStart; k <= runEnd; k += 1) {
              segments[k].coords = [[pS.point[0], pS.point[1]], [pS.point[0], pS.point[1]]];
              segments[k].hiddenJitter = true;
            }
            continue;
          }
          // 情形 B：后段起点向后漂移回前段之前，前段终点已落在后段同一条路上
          if (pE && pE.distM <= 14 && pE.alongM <= 60 && (pE.totalM - pE.alongM) >= 4) {
            nextSeg.coords = slicePolylineSuffix(nextSeg.coords, pE.edgeIndex, pE.t, pE.point);
            prevSeg.coords[prevSeg.coords.length - 1] = [pE.point[0], pE.point[1]];
            for (let k = runStart; k <= runEnd; k += 1) {
              segments[k].coords = [[pE.point[0], pE.point[1]], [pE.point[0], pE.point[1]]];
              segments[k].hiddenJitter = true;
            }
            continue;
          }
          // 情形 C：两段路网之间有少量顺向短距连拍，沿路端点 E -> S 单调顺滑衔接，避免横向锯齿
          const gapM = pairDistMeters(E, S);
          if (gapM <= 3.0) {
            nextSeg.coords[0] = [E[0], E[1]];
            for (let k = runStart; k <= runEnd; k += 1) {
              segments[k].coords = [[E[0], E[1]], [E[0], E[1]]];
              segments[k].hiddenJitter = true;
            }
            continue;
          }
          if (gapM <= 55.0) {
            const cosLat = Math.cos(((E[0] + S[0]) * 0.5) * Math.PI / 180);
            const vx = (S[1] - E[1]) * cosLat, vy = S[0] - E[0];
            const vLenSq = vx * vx + vy * vy || 1e-12;
            let prevT = 0;
            for (let k = runStart; k <= runEnd; k += 1) {
              let nextT = 1;
              if (k < runEnd) {
                const rawTo = segments[k].to;
                const rx = (rawTo.lng - E[1]) * cosLat, ry = rawTo.lat - E[0];
                const projT = (rx * vx + ry * vy) / vLenSq;
                nextT = Math.max(prevT, Math.min(1, projT));
              }
              const p0 = [E[0] + (S[0] - E[0]) * prevT, E[1] + (S[1] - E[1]) * prevT];
              const p1 = [E[0] + (S[0] - E[0]) * nextT, E[1] + (S[1] - E[1]) * nextT];
              segments[k].coords = [p0, p1];
              if (pairDistMeters(p0, p1) < 1.2) segments[k].hiddenJitter = true;
              prevT = nextT;
            }
            continue;
          }
        }
        // 单侧邻接路网的短距驻留连拍：将路端无缝衔接并折叠 <= 16m 原地抖动
        if (prevOk || nextOk) {
          const anchorPt = prevOk ? prevSeg.coords[prevSeg.coords.length - 1] : nextSeg.coords[0];
          let maxDev = 0;
          for (let k = runStart; k <= runEnd; k += 1) {
            maxDev = Math.max(
              maxDev,
              pairDistMeters(anchorPt, [segments[k].from.lat, segments[k].from.lng]),
              pairDistMeters(anchorPt, [segments[k].to.lat, segments[k].to.lng])
            );
          }
          if (maxDev <= 18.0) {
            for (let k = runStart; k <= runEnd; k += 1) {
              segments[k].coords = [[anchorPt[0], anchorPt[1]], [anchorPt[0], anchorPt[1]]];
              segments[k].hiddenJitter = true;
            }
          } else if (prevOk && pairDistMeters(anchorPt, segments[runStart].coords[0]) <= 38.0) {
            segments[runStart].coords[0] = [anchorPt[0], anchorPt[1]];
          } else if (nextOk && pairDistMeters(anchorPt, segments[runEnd].coords[segments[runEnd].coords.length - 1]) <= 38.0) {
            segments[runEnd].coords[segments[runEnd].coords.length - 1] = [anchorPt[0], anchorPt[1]];
          }
        }
      }
      // 3. 直接相邻的两段路网之间若有微小接缝（<= 25m，如步行道衔接乡村公路兜底段），无缝缝合
      for (let i = 0; i < segments.length - 1; i += 1) {
        const a = segments[i], b = segments[i + 1];
        if (!isRoutedRoadSegment(a) || !isRoutedRoadSegment(b) || a.requestedMode !== b.requestedMode) continue;
        const E = a.coords[a.coords.length - 1];
        const S = b.coords[0];
        const seam = pairDistMeters(E, S);
        if (seam > 0.5 && seam <= 25.0) {
          const mid = [(E[0] + S[0]) * 0.5, (E[1] + S[1]) * 0.5];
          a.coords[a.coords.length - 1] = mid;
          b.coords[0] = [mid[0], mid[1]];
        }
      }
      return segments;
    }
    function isSnapTargetRoad(seg) {
      if (isRoutedRoadSegment(seg)) return true;
      return Boolean(
        seg && seg.requestedMode === "transit" && seg.transitStyle === "bus_road"
        && seg.result && seg.result.status === "ok"
        && Array.isArray(seg.coords) && seg.coords.length >= 2
      );
    }
    function computeSnappedMarkerPositions(route, segments, maxSnapMeters) {
      const limit = Number.isFinite(maxSnapMeters) ? maxSnapMeters : 30.0;
      const snapped = new Map();
      if (!Array.isArray(route) || !route.length || !Array.isArray(segments) || !segments.length) return snapped;
      const candidatesByVertex = route.map(function() { return []; });
      function pushCandidate(vertexIdx, seg) {
        if (vertexIdx < 0 || vertexIdx >= candidatesByVertex.length || !seg) return;
        const list = candidatesByVertex[vertexIdx];
        if (list.indexOf(seg) === -1) list.push(seg);
      }
      for (let i = 0; i < segments.length; i += 1) {
        if (isSnapTargetRoad(segments[i])) {
          pushCandidate(i, segments[i]);
          pushCandidate(i + 1, segments[i]);
        }
      }
      let idx = 0;
      while (idx < segments.length) {
        if (!isSmoothableMicroHop(segments[idx])) {
          idx += 1;
          continue;
        }
        const runStart = idx;
        while (idx < segments.length && isSmoothableMicroHop(segments[idx])) idx += 1;
        const runEnd = idx - 1;
        const prevSeg = runStart > 0 && isSnapTargetRoad(segments[runStart - 1]) ? segments[runStart - 1] : null;
        const nextSeg = runEnd + 1 < segments.length && isSnapTargetRoad(segments[runEnd + 1]) ? segments[runEnd + 1] : null;
        if (prevSeg || nextSeg) {
          for (let v = runStart; v <= runEnd + 1; v += 1) {
            if (prevSeg) pushCandidate(v, prevSeg);
            if (nextSeg) pushCandidate(v, nextSeg);
          }
        }
      }
      for (let v = 0; v < route.length; v += 1) {
        const point = route[v];
        if (!point || point.kind === "manual" || !Number.isFinite(point.lat) || !Number.isFinite(point.lng)) continue;
        const cands = candidatesByVertex[v];
        if (!cands.length) continue;
        let best = null;
        for (let c = 0; c < cands.length; c += 1) {
          const proj = pointToPolylineProjection([point.lat, point.lng], cands[c].coords);
          if (proj && (!best || proj.distM < best.distM)) best = proj;
        }
        if (best && best.distM <= limit && best.distM >= 0.5) {
          snapped.set(point.id, [Number(best.point[0].toFixed(6)), Number(best.point[1].toFixed(6))]);
        }
      }
      return snapped;
    }
    /* ROUTE_HELPERS_END */
    const mapNetworkState = document.getElementById("map-network-state");
    function setMapNetworkState(kind, message) {
      mapNetworkState.className = "map-network-state" + (kind ? " is-" + kind : "");
      mapNetworkState.textContent = message;
    }
    if (!window.L || typeof window.L.markerClusterGroup !== "function") {
      setMapNetworkState("error", mt("map_doc.offline_error"));
      document.getElementById("map-hint").textContent = mt("map_doc.hint_offline");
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
        document.getElementById("cancel-entry").textContent = mt("map_doc.close_btn");
      }

      function formatTime(value) {
        if (!value) return mt("map_doc.time_unknown");
        const date = new Date(value);
        if (Number.isNaN(date.getTime())) return String(value).replace("T", " ").slice(0, 16);
        return new Intl.DateTimeFormat(MAP_HTML_LANG, { year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }).format(date);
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
          ? mt(config.editable ? "map_doc.summary_offline_editable" : "map_doc.summary_readonly", { count: points.length })
            + (unlocatedCount ? mt("map_doc.summary_unlocated_suffix", { count: unlocatedCount }) : "")
          : mt("map_doc.summary_empty");
        if (!points.length) {
          const empty = document.createElement("div");
          empty.className = "empty";
          empty.textContent = config.editable
            ? mt("map_doc.empty_offline")
            : mt("map_doc.empty_readonly");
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
          time.textContent = (isLocated(point) ? "" : mt("map_doc.unlocated_prefix")) + formatTime(point.time);
          const caption = document.createElement("span");
          caption.className = "entry-caption";
          caption.textContent = point.caption || (point.kind === "manual" ? mt("map_doc.caption_manual_empty") : mt("map_doc.caption_photo_empty"));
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
          more.textContent = mt("map_doc.load_more", { count: Math.min(160, points.length - entryLimit) });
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
        editorTitle.textContent = point.kind === "manual" ? mt("map_doc.editor_title_manual") : (config.editable ? mt("map_doc.editor_title_photo") : mt("map_doc.editor_title_legacy"));
        coordinates.textContent = located
          ? mt("map_doc.coords_offline", { lat: point.lat.toFixed(5), lng: point.lng.toFixed(5) })
          : mt("map_doc.coords_unlocated_offline");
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
          ? (located ? mt("map_doc.status_offline_located") : __OFFLINE_UNLOCATED_STATUS_JSON__)
          : mt("map_doc.status_offline_readonly");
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
          statusEl.textContent = mt("map_doc.status_offline_cannot_add");
          return;
        }
        saveButton.disabled = true;
        statusEl.textContent = mt("map_doc.status_saving_text");
        const payload = { source: config.source, caption: captionInput.value.trim(), timestamp: timeInput.value || null };
        try {
          const response = await fetch(config.entryApi + "/" + encodeURIComponent(activePoint.id), {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
          });
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || mt("map_doc.status_save_failed"));
          Object.assign(activePoint, { caption: data.entry.caption, time: data.entry.timestamp });
          points.sort(function(a, b) { return (a.time || "9999").localeCompare(b.time || "9999"); });
          renderEntries();
          statusEl.textContent = mt("map_doc.status_saved_text");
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
        statusEl.textContent = mt("map_doc.status_deleting");
        try {
          const response = await fetch(config.entryApi + "/" + encodeURIComponent(activePoint.id), {
            method: "DELETE",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ source: config.source })
          });
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || mt("map_doc.status_delete_failed"));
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
        if (event.target.closest(".map-network-state, .map-hint, .route-toolbar, .segment-popover")) return;
        setMapNetworkState("error", __OFFLINE_CLICK_ERR_JSON__);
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
    const map = L.map("map", { zoomControl: true, worldCopyJump: true, preferCanvas: true, maxZoom: 20 });
    map.createPane("routeBasePane");
    map.getPane("routeBasePane").style.zIndex = "408";
    map.getPane("routeBasePane").style.pointerEvents = "none";
    map.getPane("routeBasePane").style.transition = "opacity .18s ease";
    map.createPane("routeActivePane");
    map.getPane("routeActivePane").style.zIndex = "414";
    map.getPane("routeActivePane").style.pointerEvents = "none";
    map.getPane("routeActivePane").style.transition = "opacity .16s ease";
    map.createPane("routeHitPane");
    map.getPane("routeHitPane").style.zIndex = "418";
    map.createPane("routeStopPane");
    map.getPane("routeStopPane").style.zIndex = "625";
    map.createPane("routeArrowPane");
    map.getPane("routeArrowPane").style.zIndex = "420";
    map.getPane("routeArrowPane").style.pointerEvents = "none";
    map.createPane("routeWaypointPane");
    map.getPane("routeWaypointPane").style.zIndex = "560";
    map.createPane("routeEndpointPane");
    map.getPane("routeEndpointPane").style.zIndex = "640";
    map.getPane("routeEndpointPane").style.pointerEvents = "none";
    const routeBaseRenderer = L.canvas({ pane: "routeBasePane" });
    const routeActiveRenderer = L.canvas({ pane: "routeActivePane" });
    const routeHitRenderer = L.canvas({ pane: "routeHitPane" });
    let baseTilesReady = false;
    let baseTileErrors = 0;
    let baseTileProviderIndex = 0;
    let vectorLayer = null;
    let vectorFallbackTimer = null;
    const baseTileSources = [
      {
        url: "https://tile.openstreetmap.de/{z}/{x}/{y}.png",
        options: { attribution: "&copy; OpenStreetMap contributors", maxNativeZoom: 19, maxZoom: 19 }
      },
      {
        url: "https://{s}.tile.openstreetmap.fr/hot/{z}/{x}/{y}.png",
        options: { attribution: "&copy; OpenStreetMap contributors", subdomains: "abc", maxNativeZoom: 18, maxZoom: 19 }
      }
    ];
    let baseTiles = null;
    function canUseWebGL() {
      try {
        const probe = document.createElement("canvas");
        return Boolean(window.WebGLRenderingContext && (probe.getContext("webgl2") || probe.getContext("webgl")));
      } catch (_err) {
        return false;
      }
    }
    function mountBaseTiles(index) {
      if (vectorFallbackTimer !== null) {
        window.clearTimeout(vectorFallbackTimer);
        vectorFallbackTimer = null;
      }
      if (vectorLayer) {
        try { map.removeLayer(vectorLayer); } catch (_err) {}
        vectorLayer = null;
      }
      if (baseTiles) map.removeLayer(baseTiles);
      const spec = baseTileSources[index];
      baseTiles = L.tileLayer(spec.url, spec.options);
      baseTiles.on("load", function() {
        baseTilesReady = true;
        setMapNetworkState("ready", mt("map_doc.tiles_connected"));
      });
      baseTiles.on("tileerror", function() {
        baseTileErrors += 1;
        if (!baseTilesReady && baseTileErrors >= 2) {
          if (baseTileProviderIndex + 1 < baseTileSources.length) {
            baseTileProviderIndex += 1;
            baseTileErrors = 0;
            setMapNetworkState("", mt("map_doc.tiles_switching_backup"));
            mountBaseTiles(baseTileProviderIndex);
          } else {
            setMapNetworkState("error", mt("map_doc.tiles_unavailable"));
          }
        }
      });
      baseTiles.addTo(map);
    }
    function renderPaperGrain() {
      const grainCanvas = document.getElementById("map-paper-grain");
      if (!grainCanvas || !grainCanvas.getContext) return;
      const rect = grainCanvas.getBoundingClientRect();
      const width = Math.max(1, Math.round(rect.width));
      const height = Math.max(1, Math.round(rect.height));
      if (grainCanvas.width === width && grainCanvas.height === height) return;
      grainCanvas.width = width;
      grainCanvas.height = height;
      const ctx = grainCanvas.getContext("2d");
      if (!ctx) return;

      // 在小瓦片上绘制可无缝平铺的手工和纸长纤维与微颗粒肌理（纯 Canvas 2D 程序化纹理）
      const tile = document.createElement("canvas");
      const tileSize = 180;
      tile.width = tileSize;
      tile.height = tileSize;
      const tctx = tile.getContext("2d");
      if (!tctx) return;
      tctx.fillStyle = "#fbf7ed";
      tctx.fillRect(0, 0, tileSize, tileSize);

      let seed = 20261226;
      function rand() {
        seed = (seed * 1664525 + 1013904223) >>> 0;
        return seed / 4294967296;
      }
      // 柔和纸浆云纹斑驳
      for (let i = 0; i < 420; i += 1) {
        const x = rand() * tileSize;
        const y = rand() * tileSize;
        const r = 0.6 + rand() * 1.4;
        const warm = rand() > 0.35;
        tctx.fillStyle = warm ? "rgba(132, 102, 64, .065)" : "rgba(86, 68, 46, .048)";
        tctx.fillRect(x, y, r, r);
      }
      // 手工抄纸桑皮长纤维细丝（横斜交织）
      tctx.lineCap = "round";
      for (let i = 0; i < 34; i += 1) {
        const x0 = rand() * tileSize;
        const y0 = rand() * tileSize;
        const len = 10 + rand() * 24;
        const angle = (rand() - 0.5) * 0.9 + (i % 3 === 0 ? Math.PI / 2 : 0);
        const cx = x0 + Math.cos(angle) * len * 0.5 + (rand() - 0.5) * 4;
        const cy = y0 + Math.sin(angle) * len * 0.5 + (rand() - 0.5) * 4;
        const x1 = x0 + Math.cos(angle) * len;
        const y1 = y0 + Math.sin(angle) * len;
        tctx.strokeStyle = i % 2 === 0 ? "rgba(138, 104, 62, .08)" : "rgba(96, 74, 48, .055)";
        tctx.lineWidth = 0.55 + rand() * 0.45;
        tctx.beginPath();
        tctx.moveTo(x0, y0);
        tctx.quadraticCurveTo(cx, cy, x1, y1);
        tctx.stroke();
      }
      const pattern = ctx.createPattern(tile, "repeat");
      if (pattern) {
        ctx.fillStyle = pattern;
        ctx.fillRect(0, 0, width, height);
      }
    }
    renderPaperGrain();
    window.addEventListener("resize", renderPaperGrain);

    function mountVectorBasemap() {
      if (!window.maplibregl || typeof L.maplibreGL !== "function" || !canUseWebGL()) {
        mountBaseTiles(0);
        return;
      }
      let fellBack = false;
      function fallbackToRaster() {
        if (fellBack || baseTilesReady) return;
        fellBack = true;
        setMapNetworkState("", mt("map_doc.tiles_switching_raster"));
        mountBaseTiles(0);
      }
      try {
        vectorLayer = L.maplibreGL({
          style: "https://tiles.openfreemap.org/styles/liberty",
          localIdeographFontFamily: '"Noto Serif SC", "Songti SC", "STSong", "SimSun", "PMingLiU", serif',
          attribution: "&copy; OpenFreeMap &copy; OpenMapTiles &copy; OpenStreetMap contributors",
          interactive: false
        }).addTo(map);
        const glMap = vectorLayer.getMaplibreMap();
        let vintageApplied = false;
        function applyVintagePaperStyle() {
          if (vintageApplied) return;
          if (!glMap.getLayer("background")) return;
          vintageApplied = true;
          function paint(id, prop, val) {
            if (glMap.getLayer(id)) glMap.setPaintProperty(id, prop, val);
          }
          function layout(id, prop, val) {
            if (glMap.getLayer(id)) glMap.setLayoutProperty(id, prop, val);
          }
          // 1. 仅隐藏 3D 建筑挤出；完整保留商业/餐馆/地标/车站，柔和协调入复古纸面
          layout("building-3d", "visibility", "none");
          ["poi_r1", "poi_r7"].forEach(function(id) {
            paint(id, "icon-opacity", 0.72);
            paint(id, "text-color", "#55483b");
            paint(id, "text-halo-color", "#fbf8f1");
            paint(id, "text-halo-width", 1.5);
          });
          paint("poi_r20", "icon-opacity", 0.8);
          paint("poi_r20", "text-color", "#3e3328");
          paint("poi_r20", "text-halo-color", "#fbf8f1");
          paint("poi_r20", "text-halo-width", 1.6);
          paint("poi_transit", "icon-opacity", 0.84);
          paint("poi_transit", "text-color", "#2f4742");
          paint("poi_transit", "text-halo-color", "#fbf8f1");
          paint("poi_transit", "text-halo-width", 1.6);

          // 2. 明亮通透的浅宣纸基底，保留水系、绿地、建筑、人行道与车行道之间清晰自然的冷暖与明度层次
          paint("background", "background-color", "#f7f3eb");
          paint("landuse_residential", "fill-color", "#f3eee4");
          paint("landcover_wood", "fill-color", "#a9ca92");
          paint("landcover_wood", "fill-opacity", 0.75);
          paint("landcover_grass", "fill-color", "#bed8a5");
          paint("landcover_grass", "fill-opacity", 0.68);
          paint("park", "fill-color", "#b5d39d");
          paint("park", "fill-opacity", 0.75);
          paint("park", "fill-outline-color", "#72965c");
          // 隐藏自带粗虚线公园边框，改用上面柔和实线轮廓避免全图虚线框杂乱感
          layout("park_outline", "visibility", "none");
          paint("landuse_hospital", "fill-color", "#f4e6df");
          paint("landuse_school", "fill-color", "#f1ead9");
          paint("landcover_sand", "fill-color", "#f2e6cc");
          paint("water", "fill-color", "#b6d6df");
          paint("waterway_river", "line-color", "#92bbc8");
          paint("waterway_other", "line-color", "#a1c6d2");
          if (!glMap.getLayer("vintage_water_shoreline") && glMap.getLayer("water")) {
            try {
              glMap.addLayer({
                id: "vintage_water_shoreline",
                type: "line",
                source: "openmaptiles",
                "source-layer": "water",
                paint: {
                  "line-color": "#7fa5b2",
                  "line-width": 1.1,
                  "line-opacity": 0.68
                }
              }, "waterway_line_label");
            } catch (_err) {}
          }
          // OpenFreeMap liberty 原生 building 图层位于所有道路与桥梁之上（z14 截断，z14+ 依赖已隐藏的 building-3d）。
          // 这里把全缩放 2D 建筑层插在 tunnel_* 之上、road_* 与 bridge_* 之下（road_area_pattern 之前），
          // 既让地下车道/通道自然钻入建筑下方，又不遮挡地面道路、人行道与天桥。
          layout("building", "visibility", "none");
          const buildingAnchor = glMap.getLayer("road_area_pattern")
            ? "road_area_pattern"
            : (glMap.getLayer("road_motorway_link_casing") ? "road_motorway_link_casing" : "building");
          if (!glMap.getLayer("vintage_building_2d") && glMap.getLayer(buildingAnchor)) {
            try {
              glMap.addLayer({
                id: "vintage_building_2d",
                type: "fill",
                source: "openmaptiles",
                "source-layer": "building",
                minzoom: 13,
                paint: {
                  "fill-color": "#ede7da",
                  "fill-opacity": ["interpolate", ["linear"], ["zoom"], 13, 0.55, 14.5, 0.9]
                }
              }, buildingAnchor);
              glMap.addLayer({
                id: "vintage_building_outline",
                type: "line",
                source: "openmaptiles",
                "source-layer": "building",
                minzoom: 14,
                paint: {
                  "line-color": "#d1c5b1",
                  "line-width": ["interpolate", ["linear"], ["zoom"], 14, 0.45, 17, 0.72, 20, 0.95],
                  "line-opacity": 0.76
                }
              }, buildingAnchor);
            } catch (_err) {}
          }

          // 3. 道路保留明确主次色阶对比（快速路柔和琥珀 / 主干道浅金 / 支路清亮白）
          ["road_motorway", "bridge_motorway", "tunnel_motorway", "road_motorway_link", "bridge_motorway_link"].forEach(function(id) {
            paint(id, "line-color", "#eab972");
          });
          ["road_trunk_primary", "bridge_trunk_primary", "tunnel_trunk_primary"].forEach(function(id) {
            paint(id, "line-color", "#f4d898");
          });
          ["road_secondary_tertiary", "bridge_secondary_tertiary", "tunnel_secondary_tertiary"].forEach(function(id) {
            paint(id, "line-color", "#fcf6e6");
          });
          ["road_minor", "bridge_street", "tunnel_minor", "road_service_track", "road_link"].forEach(function(id) {
            paint(id, "line-color", "#ffffff");
          });
          // 步行基础设施分层区分，且保持人行道与天桥接壤等宽顺滑：
          // 普通人行道/步行街(石青细边+浅石白带) / 公园自然步道(榄绿细虚线) / 台阶(梯级横格) / 天桥(置于车行桥之上，同宽亮面+古铜细桥栏+克制微影) / 地下通道(石板灰虚线)
          const groundWalkFilter = [
            "all",
            ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false],
            ["match", ["get", "brunnel"], ["bridge", "tunnel"], false, true],
            ["match", ["get", "class"], ["path", "pedestrian"], true, false],
            ["!=", ["get", "subclass"], "steps"],
            ["!=", ["get", "subclass"], "path"]
          ];
          if (glMap.getLayer("road_path_pedestrian")) {
            try { glMap.setFilter("road_path_pedestrian", groundWalkFilter); } catch (_err) {}
            layout("road_path_pedestrian", "line-cap", "round");
            layout("road_path_pedestrian", "line-join", "round");
            if (!glMap.getLayer("vintage_path_casing")) {
              try {
                glMap.addLayer({
                  id: "vintage_path_casing",
                  type: "line",
                  source: "openmaptiles",
                  "source-layer": "transportation",
                  filter: groundWalkFilter,
                  layout: { "line-cap": "round", "line-join": "round" },
                  paint: {
                    "line-color": ["match", ["get", "class"], "pedestrian", "#c8b08c", "#b6b0a4"],
                    "line-width": ["interpolate", ["linear"], ["zoom"], 14, 1.4, 16, 2.5, 18, 3.9, 20, 5.8],
                    "line-opacity": 0.88
                  }
                }, "road_path_pedestrian");
              } catch (_err) {}
            }
          }
          paint("road_path_pedestrian", "line-color", ["match", ["get", "class"], "pedestrian", "#f8edd6", "#f6f4ef"]);
          paint("road_path_pedestrian", "line-opacity", 0.98);
          paint("road_path_pedestrian", "line-dasharray", undefined);
          paint("road_path_pedestrian", "line-width", ["interpolate", ["linear"], ["zoom"], 14, 0.6, 16, 1.3, 18, 2.3, 20, 3.6]);
          if (!glMap.getLayer("vintage_park_trail") && glMap.getLayer("road_path_pedestrian")) {
            try {
              glMap.addLayer({
                id: "vintage_park_trail",
                type: "line",
                source: "openmaptiles",
                "source-layer": "transportation",
                filter: [
                  "all",
                  ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false],
                  ["match", ["get", "brunnel"], ["bridge", "tunnel"], false, true],
                  ["==", ["get", "subclass"], "path"]
                ],
                layout: { "line-cap": "round", "line-join": "round" },
                paint: {
                  "line-color": "#6a8154",
                  "line-dasharray": [2.6, 2.1],
                  "line-width": ["interpolate", ["linear"], ["zoom"], 14, 0.9, 17, 1.7, 20, 2.8],
                  "line-opacity": 0.85
                }
              }, "road_path_pedestrian");
            } catch (_err) {}
          }
          // 将人行天桥提升至所有车行高架桥之上（boundary_3 之前），避免跨线天桥被下方行车高架桥截断
          const footbridgeAnchor = glMap.getLayer("boundary_3") ? "boundary_3" : undefined;
          if (footbridgeAnchor) {
            try {
              if (glMap.getLayer("bridge_path_pedestrian_casing")) glMap.moveLayer("bridge_path_pedestrian_casing", footbridgeAnchor);
              if (glMap.getLayer("bridge_path_pedestrian")) glMap.moveLayer("bridge_path_pedestrian", footbridgeAnchor);
            } catch (_err) {}
          }
          if (!glMap.getLayer("vintage_steps") && glMap.getLayer("bridge_path_pedestrian_casing")) {
            try {
              glMap.addLayer({
                id: "vintage_steps",
                type: "line",
                source: "openmaptiles",
                "source-layer": "transportation",
                filter: [
                  "all",
                  ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false],
                  ["match", ["get", "brunnel"], ["bridge", "tunnel"], false, true],
                  ["==", ["get", "subclass"], "steps"]
                ],
                paint: {
                  "line-color": "#7f6a52",
                  "line-dasharray": [0.55, 0.75],
                  "line-width": ["interpolate", ["linear"], ["zoom"], 15, 1.8, 17, 3.4, 20, 5.6],
                  "line-opacity": 0.9
                }
              }, "bridge_path_pedestrian_casing");
            } catch (_err) {}
          }
          if (!glMap.getLayer("vintage_footbridge_shadow") && glMap.getLayer("bridge_path_pedestrian_casing")) {
            try {
              glMap.addLayer({
                id: "vintage_footbridge_shadow",
                type: "line",
                source: "openmaptiles",
                "source-layer": "transportation",
                filter: [
                  "all",
                  ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false],
                  ["==", ["get", "brunnel"], "bridge"],
                  ["match", ["get", "class"], ["path", "pedestrian"], true, false]
                ],
                layout: { "line-cap": "round", "line-join": "round" },
                paint: {
                  "line-color": "#5e503f",
                  "line-opacity": 0.14,
                  "line-blur": 1.6,
                  "line-translate": [0, 0.7],
                  "line-width": ["interpolate", ["linear"], ["zoom"], 14, 2.0, 16, 3.6, 18, 5.5, 20, 7.8]
                }
              }, "bridge_path_pedestrian_casing");
            } catch (_err) {}
          }
          layout("bridge_path_pedestrian_casing", "line-cap", "butt");
          layout("bridge_path_pedestrian_casing", "line-join", "round");
          paint("bridge_path_pedestrian_casing", "line-color", "#8a7052");
          paint("bridge_path_pedestrian_casing", "line-opacity", 0.95);
          paint("bridge_path_pedestrian_casing", "line-dasharray", undefined);
          paint("bridge_path_pedestrian_casing", "line-width", ["interpolate", ["linear"], ["zoom"], 14, 1.4, 16, 2.5, 18, 3.9, 20, 5.8]);
          layout("bridge_path_pedestrian", "line-cap", "round");
          layout("bridge_path_pedestrian", "line-join", "round");
          paint("bridge_path_pedestrian", "line-color", "#fdfaf2");
          paint("bridge_path_pedestrian", "line-opacity", 1);
          paint("bridge_path_pedestrian", "line-dasharray", undefined);
          // 与人行道保持外宽完全一致，内桥面略微往内收，让古铜桥栏向内显出清晰厚度、外轮廓零台阶
          paint("bridge_path_pedestrian", "line-width", ["interpolate", ["linear"], ["zoom"], 14, 0.45, 16, 0.9, 18, 1.55, 20, 2.4]);
          if (!glMap.getLayer("vintage_underpass_backing") && glMap.getLayer("tunnel_path_pedestrian")) {
            try {
              glMap.addLayer({
                id: "vintage_underpass_backing",
                type: "line",
                source: "openmaptiles",
                "source-layer": "transportation",
                filter: [
                  "all",
                  ["match", ["geometry-type"], ["LineString", "MultiLineString"], true, false],
                  ["==", ["get", "brunnel"], "tunnel"],
                  ["match", ["get", "class"], ["path", "pedestrian"], true, false]
                ],
                paint: {
                  "line-color": "#e6e1d7",
                  "line-opacity": 0.65,
                  "line-width": ["interpolate", ["linear"], ["zoom"], 14, 1.5, 17, 3.4, 20, 6.0]
                }
              }, "tunnel_path_pedestrian");
            } catch (_err) {}
          }
          paint("tunnel_path_pedestrian", "line-color", "#667884");
          paint("tunnel_path_pedestrian", "line-opacity", 0.82);
          paint("tunnel_path_pedestrian", "line-dasharray", [2.4, 1.8]);
          paint("tunnel_path_pedestrian", "line-width", ["interpolate", ["linear"], ["zoom"], 14, 0.9, 17, 2.0, 20, 3.6]);
          ["tunnel_motorway_casing", "tunnel_motorway_link_casing", "tunnel_service_track_casing"].forEach(function(id) {
            paint(id, "line-opacity", 0.55);
          });
          ["road_motorway_casing", "bridge_motorway_casing", "tunnel_motorway_casing"].forEach(function(id) {
            paint(id, "line-color", "#be8e49");
          });
          ["road_trunk_primary_casing", "bridge_trunk_primary_casing", "tunnel_trunk_primary_casing"].forEach(function(id) {
            paint(id, "line-color", "#c9aa6c");
          });
          ["road_secondary_tertiary_casing", "bridge_secondary_tertiary_casing", "tunnel_secondary_tertiary_casing"].forEach(function(id) {
            paint(id, "line-color", "#c9bea9");
          });
          ["road_minor_casing", "bridge_street_casing", "tunnel_street_casing", "road_service_track_casing", "road_link_casing"].forEach(function(id) {
            paint(id, "line-color", "#cfc4b3");
          });
          ["road_major_rail", "bridge_major_rail", "tunnel_major_rail", "road_transit_rail", "bridge_transit_rail", "tunnel_transit_rail"].forEach(function(id) {
            paint(id, "line-color", "#77695b");
          });
          ["road_major_rail_hatching", "bridge_major_rail_hatching", "tunnel_major_rail_hatching",
           "road_transit_rail_hatching", "bridge_transit_rail_hatching", "tunnel_transit_rail_hatching"].forEach(function(id) {
            paint(id, "line-color", "#faf6ed");
          });
          ["boundary_2", "boundary_3"].forEach(function(id) {
            paint(id, "line-color", "#a57c6c");
          });

          // 4. 宋体深墨字配清亮宣白光晕，锐利清晰
          ["highway-name-path", "highway-name-minor", "highway-name-major"].forEach(function(id) {
            paint(id, "text-color", "#383028");
            paint(id, "text-halo-color", "#fcf9f2");
            paint(id, "text-halo-width", 1.7);
          });
          ["label_other", "label_village", "label_town", "label_city", "label_city_capital", "label_state",
           "label_country_1", "label_country_2", "label_country_3"].forEach(function(id) {
            paint(id, "text-color", "#2e261f");
            paint(id, "text-halo-color", "#fcf9f2");
            paint(id, "text-halo-width", 1.8);
          });
          ["water_name_point_label", "water_name_line_label", "waterway_line_label"].forEach(function(id) {
            paint(id, "text-color", "#466973");
            paint(id, "text-halo-color", "#e4f0f3");
            paint(id, "text-halo-width", 1.5);
          });
        }
        glMap.on("styledata", applyVintagePaperStyle);
        glMap.on("load", function() {
          if (fellBack) return;
          applyVintagePaperStyle();
          baseTilesReady = true;
          if (vectorFallbackTimer !== null) {
            window.clearTimeout(vectorFallbackTimer);
            vectorFallbackTimer = null;
          }
          setMapNetworkState("ready", mt("map_doc.tiles_connected"));
        });
        glMap.on("error", function() {
          if (!baseTilesReady) fallbackToRaster();
        });
        vectorFallbackTimer = window.setTimeout(function() {
          if (!baseTilesReady) fallbackToRaster();
        }, 6500);
      } catch (_err) {
        fallbackToRaster();
      }
    }
    window.setTimeout(function() {
      if (!baseTilesReady) {
        setMapNetworkState("error", mt("map_doc.tiles_slow"));
      }
    }, 8000);

    const markerById = new Map();
    let snappedMarkerCoords = new Map();
    const markers = L.markerClusterGroup({
      maxClusterRadius: clusterRadiusForZoom,
      showCoverageOnHover: true,
      polygonOptions: {
        color: "#8c5c32",
        weight: 1.5,
        opacity: .72,
        dashArray: "5 5",
        fillColor: "#d49c62",
        fillOpacity: .14
      },
      spiderfyOnMaxZoom: true,
      spiderfyDistanceMultiplier: 2.35,
      spiderLegPolylineOptions: { weight: 1.5, color: "#7a5b3e", opacity: .65, dashArray: "3 4" },
      zoomToBoundsOnClick: true,
      animate: true,
      chunkedLoading: true, chunkInterval: 80, chunkDelay: 24,
      iconCreateFunction: function(cluster) {
        const count = cluster.getChildCount();
        const style = photoScaleStyle(count);
        const px = style.diameter;
        const children = cluster.getAllChildMarkers ? cluster.getAllChildMarkers() : [];
        const indices = children
          .map(function(item) { return item._pointIndex; })
          .filter(function(num) { return Number.isFinite(num); })
          .sort(function(a, b) { return a - b; });
        const spanText = indices.length >= 2
          ? mt("map_doc.cluster_span", { start: String(indices[0]).padStart(2, "0"), end: String(indices[indices.length - 1]).padStart(2, "0") })
          : "";
        let spreadText = "";
        if (cluster.getBounds) {
          const bounds = cluster.getBounds();
          const sw = bounds.getSouthWest(), ne = bounds.getNorthEast();
          const diag = haversineMeters({ lat: sw.lat, lng: sw.lng }, { lat: ne.lat, lng: ne.lng });
          spreadText = diag < 20 ? mt("map_doc.cluster_same_spot") : mt("map_doc.cluster_spread", { dist: formatDistance(diag) });
        }
        const metaParts = [spanText, spreadText].filter(Boolean);
        const metaWrap = metaParts.length ? mt("map_doc.cluster_meta_wrap", { meta: metaParts.join(" · ") }) : "";
        const label = mt("map_doc.cluster_label", { count: count, meta: metaWrap });
        const cssVars = [
          "width:" + px + "px",
          "height:" + px + "px",
          "--cluster-bg:" + style.bg,
          "--cluster-border:" + style.border,
          "--cluster-fg:" + style.fg,
          "--cluster-ring:" + style.ring,
          "--cluster-count-size:" + style.countFontSize + "px",
          "--cluster-unit-size:" + style.unitFontSize + "px"
        ].join(";");
        return L.divIcon({
          html: '<div class="cluster-mark" style="' + cssVars + '" title="' + label + '" aria-label="' + label + '"><span class="cluster-count">' + count + '</span><span class="cluster-unit">__CLUSTER_UNIT_HTML__</span></div>',
          className: "cluster-shell",
          iconSize: [px, px]
        });
      }
    });
    map.addLayer(markers);
    const manualMarkers = L.layerGroup().addTo(map);
    const highlightLayer = L.layerGroup().addTo(map);
    const routeLayer = L.layerGroup().addTo(map);
    const routeHitLayer = L.layerGroup().addTo(map);
    const transitStopLayer = L.layerGroup().addTo(map);
    const flightIconLayer = L.layerGroup().addTo(map);
    const waypointLayer = L.layerGroup().addTo(map);
    const endpointLayer = L.layerGroup().addTo(map);
    const arrowLayer = L.layerGroup();
    let activePoint = null;
    let pendingLocation = null;
    let placementPending = false;
    let entryLimit = 160;
    let lastMarkerPointId = null;
    let editorFocusTimer = null;
    let editorCloseTimer = null;
    let editorTrigger = null;

    let routePreferences = normaliseRoutePreferences(config.routePreferences);
    const routeCache = new Map();
    let selectedSegmentKey = null;
    let hoveredSegmentKey = null;
    let overlappingSegmentKeys = [];
    let waypointEditMode = false;
    let routeJobId = 0;
    let activeRouteAbort = null;
    let routeProgressState = null;
    let routeNotice = "";
    let routeNoticeWarn = false;
    let routeNoticeKind = "";
    const pendingPreferenceWrites = [];
    let savingPreferences = null;

    const routeToolbarEl = document.getElementById("route-toolbar");
    const routeSummaryEl = document.getElementById("route-summary");
    const routeCancelBtn = document.getElementById("route-cancel");
    const routeInfoToggle = document.getElementById("route-info-toggle");
    const routePrivacyNote = document.getElementById("route-privacy-note");
    const segmentPopoverEl = document.getElementById("segment-popover");
    const segmentTitleEl = document.getElementById("segment-title");
    const segmentPrevBtn = document.getElementById("segment-prev");
    const segmentNextBtn = document.getElementById("segment-next");
    const segmentOverlapBarEl = document.getElementById("segment-overlap-bar");
    const segmentEndpointsEl = document.getElementById("segment-endpoints");
    const segmentDetailEl = document.getElementById("segment-detail");
    const segmentPlansEl = document.getElementById("segment-plans");
    const segmentStyleBarEl = document.getElementById("segment-style-bar");
    const segmentTransitRoadBarEl = document.getElementById("segment-transit-road-bar");
    const segmentTransitRoadLabelEl = document.getElementById("segment-transit-road-label");
    const segmentTransitRoadBtn = document.getElementById("segment-transit-road-btn");
    const segmentCloseBtn = document.getElementById("segment-close");
    const segmentRetryBtn = document.getElementById("segment-retry");
    const segmentConfirmBtn = document.getElementById("segment-confirm");
    const segmentSaveHintEl = document.getElementById("segment-save-hint");
    const segmentWaypointBarEl = document.getElementById("segment-waypoint-bar");
    const segmentWaypointToggleBtn = document.getElementById("segment-waypoint-toggle");
    const segmentWaypointCountEl = document.getElementById("segment-waypoint-count");
    const segmentWaypointUndoBtn = document.getElementById("segment-waypoint-undo");
    const segmentWaypointClearBtn = document.getElementById("segment-waypoint-clear");
    const segmentWaypointHelpEl = document.getElementById("segment-waypoint-help");
    const segmentNoteBarEl = document.getElementById("segment-note-bar");
    const segmentNoteInput = document.getElementById("segment-note-input");
    const segmentNoteClearBtn = document.getElementById("segment-note-clear");
    const SEGMENT_NOTE_PLACEHOLDERS = {
      straight: mt("map_route.note_placeholder_straight"),
      walking: mt("map_route.note_placeholder_walking"),
      cycling: mt("map_route.note_placeholder_cycling"),
      transit: mt("map_route.note_placeholder_transit"),
      driving: mt("map_route.note_placeholder_driving")
    };
    let segmentConfirmTimer = null;
    let segmentConfirmVersion = 0;
    let segmentCloseTimer = null;
    let routeRevealRaf = null;
    let routeRevealToken = 0;
    function prefersReducedMotion() {
      return Boolean(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
    }
    L.DomEvent.disableClickPropagation(routeToolbarEl);
    L.DomEvent.disableScrollPropagation(routeToolbarEl);
    L.DomEvent.disableClickPropagation(segmentPopoverEl);
    L.DomEvent.disableScrollPropagation(segmentPopoverEl);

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
      document.getElementById("cancel-entry").textContent = mt("map_doc.close_btn");
    }

    function formatTime(value) {
      if (!value) return mt("map_doc.time_unknown");
      const date = new Date(value);
      if (Number.isNaN(date.getTime())) return String(value).replace("T", " ").slice(0, 16);
      return new Intl.DateTimeFormat(MAP_HTML_LANG, { year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }).format(date);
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
      if (markerKind === "manual") {
        return L.divIcon({
          html: '<div class="marker-pin manual"><span>记</span></div>',
          className: "custom-marker", iconSize: [38, 42],
          iconAnchor: [19, 34], popupAnchor: [0, -34]
        });
      }
      const baseStyle = photoScaleStyle(1);
      const pinVars = "--pin-bg:" + baseStyle.bg + ";--pin-border:" + baseStyle.border + ";--pin-fg:" + baseStyle.fg;
      return L.divIcon({
        html: '<div class="marker-pin ' + markerKind + '" style="' + pinVars + '"><div class="polaroid-card"><div class="polaroid-window"><span class="polaroid-fallback">' + index + '</span></div><span class="polaroid-badge">' + index + '</span></div><span class="polaroid-tip" aria-hidden="true"></span></div>',
        className: "custom-marker", iconSize: [40, 46],
        iconAnchor: [20, 45], popupAnchor: [0, -42]
      });
    }
    function markerLabel(point) {
      const description = point.caption || formatTime(point.time);
      return point.kind === "photo" && (point.previewUrl || point.imgUrl)
        ? mt("map_doc.marker_photo_hint", { desc: description })
        : mt("map_doc.marker_note_hint", { desc: description });
    }
    function openLightbox(point) {
      const previewUrl = point && point.kind === "photo" && (point.previewUrl || point.imgUrl);
      if (!previewUrl) return false;
      const previewImage = lightbox.querySelector("img");
      previewImage.src = previewUrl;
      previewImage.alt = point.caption ? mt("map_doc.lightbox_alt_caption", { caption: point.caption }) : mt("map_doc.lightbox_alt");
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
    let activeMarkerId = null;
    function syncMarkerSelection(point) {
      const nextId = point ? point.id : null;
      if (activeMarkerId !== null && activeMarkerId !== nextId) {
        const prevMarker = markerById.get(activeMarkerId);
        if (prevMarker) {
          prevMarker.setZIndexOffset(0);
          const prevEl = prevMarker.getElement();
          if (prevEl) prevEl.classList.remove("is-selected");
        }
      }
      activeMarkerId = nextId;
      if (nextId !== null) {
        const nextMarker = markerById.get(nextId);
        if (nextMarker) {
          nextMarker.setZIndexOffset(900);
          const nextEl = nextMarker.getElement();
          if (nextEl) nextEl.classList.add("is-selected");
        }
      }
    }
    function markerDisplayPosition(point) {
      if (point && point.kind !== "manual") {
        const snapped = snappedMarkerCoords.get(point.id);
        if (snapped) return snapped;
      }
      return [point.lat, point.lng];
    }
    function syncSnappedMarkerPositions(segments) {
      const route = routePoints();
      const nextSnapped = config.routingEnabled
        ? computeSnappedMarkerPositions(route, segments, 30.0)
        : new Map();
      const changed = [];
      points.forEach(function(point) {
        if (!isLocated(point) || point.kind === "manual") return;
        const marker = markerById.get(point.id);
        if (!marker) return;
        const target = nextSnapped.get(point.id) || [point.lat, point.lng];
        const cur = marker.getLatLng();
        if (Math.abs(cur.lat - target[0]) > 1e-6 || Math.abs(cur.lng - target[1]) > 1e-6) {
          changed.push({ marker: marker, target: target });
        }
      });
      snappedMarkerCoords = nextSnapped;
      if (!changed.length) return;
      const layersToMove = changed.map(function(item) { return item.marker; });
      markers.removeLayers(layersToMove);
      changed.forEach(function(item) { item.marker.setLatLng(item.target); });
      markers.addLayers(layersToMove);
    }
    function renderMarkers() {
      markers.clearLayers();
      manualMarkers.clearLayers();
      markerById.clear();
      const photoBatch = [], manualBatch = [];
      points.forEach(function(point, index) {
        if (!isLocated(point)) return;
        const label = markerLabel(point);
        const marker = L.marker(markerDisplayPosition(point), {
          icon: markerIcon(point, index + 1), title: label, alt: label, keyboard: true
        });
        marker._pointIndex = index + 1;
        marker.on("add", function() {
          const markerElement = marker.getElement();
          if (!markerElement) return;
          markerElement.setAttribute("aria-label", label);
          const isCurrent = Boolean(activePoint && activePoint.id === point.id);
          markerElement.classList.toggle("is-selected", isCurrent);
          if (isCurrent) marker.setZIndexOffset(900);
          if (point.kind !== "manual" && point.imgUrl) {
            const win = markerElement.querySelector(".polaroid-window");
            if (win && !win.querySelector(".polaroid-thumb")) {
              const thumb = document.createElement("img");
              thumb.className = "polaroid-thumb";
              thumb.src = point.imgUrl;
              thumb.alt = "";
              thumb.loading = "lazy";
              thumb.decoding = "async";
              thumb.addEventListener("load", function() { win.classList.add("has-thumb"); });
              thumb.addEventListener("error", function() { thumb.remove(); win.classList.remove("has-thumb"); });
              win.appendChild(thumb);
              if (thumb.complete && thumb.naturalWidth > 0) win.classList.add("has-thumb");
            }
          }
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
    function buildSegments() {
      const route = routePoints();
      if (route.length < 2) return [];
      const chunkSize = Math.max(2, Math.ceil(route.length / config.routeColors.length));
      const segments = [];
      for (let index = 0; index < route.length - 1; index += 1) {
        const first = route[index], second = route[index + 1];
        const key = segmentKeyOf(first.id, second.id);
        const requestedMode = config.routingEnabled ? requestedSegmentMode(key, routePreferences) : "straight";
        const transitStyle = (config.routingEnabled && requestedMode === "transit"
          && segmentStyleOf(key, routePreferences) === "bus_road") ? "bus_road" : "";
        const waypoints = (config.routingEnabled && supportsWaypoints(requestedMode, transitStyle))
          ? segmentWaypointsOf(key, routePreferences)
          : [];
        const cKey = routeCacheKey(key, requestedMode, first, second, waypoints, transitStyle);
        const straightDistanceM = haversineMeters(first, second);
        const note = config.routingEnabled ? segmentNoteOf(key, routePreferences) : "";
        const straightStyle = requestedMode === "straight"
          ? (config.routingEnabled
              ? effectiveStraightStyle(key, straightDistanceM, note, routePreferences)
              : (straightDistanceM >= 350000 ? "flight" : "direct"))
          : "direct";
        const planIndex = (routePreferences.segment_plans || {})[key] || 0;
        const straightPoints = straightStyle === "flight"
          ? buildGreatCircleArc(first, second, 44)
          : [[first.lat, first.lng], [second.lat, second.lng]];
        const cachedResult = requestedMode === "straight"
          ? {
              segment_key: key,
              mode: "straight",
              effective_mode: "straight",
              status: "straight",
              provider: "direct",
              points: straightPoints,
              distance_m: straightDistanceM,
              duration_s: null,
              cached: false,
              needs_fetch: false,
              fallback_reason: ""
            }
          : selectTransitPlan(routeCache.get(cKey) || null, planIndex);
        const fallbackCoords = waypoints.length
          ? [[first.lat, first.lng]].concat(waypoints, [[second.lat, second.lng]])
          : [[first.lat, first.lng], [second.lat, second.lng]];
        const coords = cachedResult && Array.isArray(cachedResult.points) && cachedResult.points.length >= 2
          ? cachedResult.points
          : fallbackCoords;
        const colorIndex = Math.floor(index / (chunkSize - 1));
        segments.push({
          index: index,
          key: key,
          from: first,
          to: second,
          color: config.routeColors[colorIndex % config.routeColors.length],
          requestedMode: requestedMode,
          straightStyle: straightStyle,
          transitStyle: transitStyle,
          planIndex: planIndex,
          waypoints: waypoints,
          note: note,
          cacheKey: cKey,
          straightDistanceM: straightDistanceM,
          result: cachedResult,
          coords: coords,
          displayCoords: coords,
          routeColor: config.routeColors[colorIndex % config.routeColors.length]
        });
      }
      // 按同交通方式的先后次序分配由浅至深的同色系渐变，清晰区分早晚路段与折返去回程
      const byModeBucket = {};
      segments.forEach(function(seg) {
        const res = seg.result;
        const bucketMode = (res && res.status === "ok")
          ? res.effective_mode
          : (res && res.status === "short_distance" ? seg.requestedMode : (seg.requestedMode || "straight"));
        if (!byModeBucket[bucketMode]) byModeBucket[bucketMode] = [];
        byModeBucket[bucketMode].push(seg);
      });
      Object.keys(byModeBucket).forEach(function(bucketMode) {
        const list = byModeBucket[bucketMode];
        const count = list.length;
        list.forEach(function(seg, rank) {
          const t = count > 1 ? rank / (count - 1) : 0.42;
          seg.chronologyT = t;
          seg.routeColor = routeSegmentColor(bucketMode, t);
        });
      });
      // 为铁路/地铁/电车段单独按先后顺序分配炭墨铁道色阶，与松绿双车道公交车清晰分层
      const railSegments = [];
      segments.forEach(function(seg) {
        seg.isRailTransit = false;
        seg.railColor = null;
        if (seg.requestedMode !== "transit" || seg.transitStyle === "bus_road") return;
        const res = seg.result;
        if (!res || res.effective_mode !== "transit" || !Array.isArray(res.plans)) return;
        const plan = res.plans[res.selected_plan || 0] || res.plans[0];
        const subLegs = plan && Array.isArray(plan.sub_legs) ? plan.sub_legs : [];
        const hasRail = subLegs.some(function(leg) {
          return leg && (leg.kind === "rail" || leg.kind === "subway" || leg.kind === "tram");
        });
        if (hasRail) {
          seg.isRailTransit = true;
          railSegments.push(seg);
        }
      });
      railSegments.forEach(function(seg, rank) {
        const t = railSegments.length > 1 ? rank / (railSegments.length - 1) : 0.45;
        seg.railColor = railSegmentColor(t);
      });
      smoothRoadCorridorSegments(segments);
      segments.forEach(function(seg) { seg.displayCoords = seg.coords; });
      const displayIndices = [];
      if (segments.length >= 2 && map && typeof map.getZoom === "function") {
        const zoom = map.getZoom();
        const displayList = computeParallelDisplayCoords(
          segments,
          function(pair) { return map.project(L.latLng(pair[0], pair[1]), zoom); },
          function(pt) {
            const ll = map.unproject(L.point(pt.x, pt.y), zoom);
            return [ll.lat, ll.lng];
          },
          displayIndices
        );
        for (let i = 0; i < segments.length; i += 1) {
          segments[i].displayCoords = displayList[i] || segments[i].coords;
        }
      }
      segments.forEach(function(seg) {
        if (seg.requestedMode === "transit") {
          seg.displayLegs = transitDisplayLegs(seg.result, seg.displayCoords, displayIndices[seg.index]);
        }
      });
      return segments;
    }
    function segmentLabelShort(point, fallbackIndex) {
      const text = (point.caption || "").trim();
      if (text) return text.length > 14 ? text.slice(0, 14) + "…" : text;
      if (point.time) return formatTime(point.time);
      return mt("map_route.stop_single", { index: String(fallbackIndex).padStart(2, "0") });
    }
    function buildSegmentTooltip(seg) {
      const header = mt("map_route.stop_range", { start: String(seg.index + 1).padStart(2, "0"), end: String(seg.index + 2).padStart(2, "0") });
      const res = seg.result;
      const noteText = (seg.note || "").trim();
      if (res && res.status === "ok") {
        const parts = [header, ROUTE_MODE_LABELS[res.effective_mode] + " " + formatDistance(res.distance_m)];
        const dur = formatDuration(res.duration_s);
        if (dur) parts.push(dur);
        if (noteText) parts.push(noteText);
        return parts.join(" · ");
      }
      if (seg.requestedMode !== "straight" && (!res || res.status === "uncached")) {
        return header + " · " + mt("map_route.tooltip_planning", { mode: ROUTE_MODE_LABELS[seg.requestedMode] }) + (noteText ? " · " + noteText : "");
      }
      const fallbackLabel = STRAIGHT_STYLE_LABELS[seg.straightStyle] || mt("map_route.style_direct_short");
      const fallbackParts = [header, fallbackLabel + " " + formatDistance(seg.straightDistanceM)];
      if (noteText) fallbackParts.push(noteText);
      else fallbackParts.push(mt("map_route.tooltip_click_switch"));
      return fallbackParts.join(" · ");
    }
    const FLIGHT_PLANE_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" stroke="#fffdf7" stroke-width="1.35" stroke-linejoin="round" d="M12 1.8c.92 0 1.58.78 1.58 1.85v5.05l7.52 4.4v2.15l-7.52-2.2v4.65l2.55 1.85v1.7L12 20.05l-4.13 1.2v-1.7l2.55-1.85v-4.65l-7.52 2.2V13.1l7.52-4.4V3.65c0-1.07.66-1.85 1.58-1.85z"/></svg>';
    function addFlightPlaneMarker(seg, targetLayer, isActive) {
      const spec = polylineMidpointAndBearing(seg.displayCoords || seg.coords);
      if (!spec || !spec.midpoint) return null;
      const isLongHaul = Number.isFinite(seg.straightDistanceM) && seg.straightDistanceM >= 800000;
      const box = isLongHaul ? 40 : 32;
      const svgPx = isLongHaul ? 34 : 26;
      const cls = isActive ? "flight-plane-icon is-active" : "flight-plane-icon";
      const marker = L.marker(spec.midpoint, {
        pane: isActive ? "routeEndpointPane" : "routeStopPane",
        interactive: false,
        keyboard: false,
        icon: L.divIcon({
          html: '<span class="' + cls + '" style="--bearing:' + spec.bearing.toFixed(1) + 'deg;--plane-box:' + box + 'px;--plane-svg:' + svgPx + 'px">' + FLIGHT_PLANE_SVG + '</span>',
          className: "flight-plane-marker",
          iconSize: [box, box],
          iconAnchor: [box / 2, box / 2]
        })
      }).addTo(targetLayer);
      marker.segmentKey = seg.key;
      return marker;
    }
    function drawTransitLines(seg, group, options, tone, active) {
      const baseRailTone = seg.railColor || railSegmentColor(seg.chronologyT);
      const railInk = active ? brightenHex(baseRailTone, .14) : baseRailTone;
      for (const { leg, coords } of seg.displayLegs) {
        const walk = leg.kind === "walk";
        const ferry = leg.kind === "ferry";
        const rail = ["subway", "rail", "tram"].includes(leg.kind);
        if (walk) {
          const walkBase = seg.isRailTransit ? railInk : tone;
          const ink = brightenHex(walkBase, .24);
          const weight = 3.6 + (active ? .6 : 0);
          L.polyline(coords, Object.assign({}, options, {
            color: active ? "#ffffff" : "#fffdf7", weight: weight + 2.0, opacity: active ? .94 : .86, dashArray: "6 8"
          })).addTo(group);
          L.polyline(coords, Object.assign({}, options, {
            color: ink, weight: weight, opacity: .98, dashArray: "6 8"
          })).addTo(group);
        } else if (ferry) {
          const waterInk = active ? "#3792a6" : "#2b7a8c";
          const weight = 3.8 + (active ? .6 : 0);
          L.polyline(coords, Object.assign({}, options, {
            color: active ? "#ffffff" : "#fffdf7", weight: weight + 2.0, opacity: active ? .94 : .86, dashArray: "8 7"
          })).addTo(group);
          L.polyline(coords, Object.assign({}, options, {
            color: waterInk, weight: weight, opacity: .96, dashArray: "8 7"
          })).addTo(group);
        } else if (rail) {
          // 经典黑白铁道枕木线：柔影 + 暖白外描边 + 炭墨黑轨底 + 纯白交替轨格
          const weight = 5.6 + (active ? .8 : 0);
          L.polyline(coords, Object.assign({}, options, {
            color: "#141619", weight: weight + 5.2, opacity: active ? .28 : .22
          })).addTo(group);
          L.polyline(coords, Object.assign({}, options, {
            color: active ? "#ffffff" : "#fffdf7", weight: weight + 3.0, opacity: 1
          })).addTo(group);
          L.polyline(coords, Object.assign({}, options, {
            color: railInk, weight: weight, opacity: .99
          })).addTo(group);
          L.polyline(coords, Object.assign({}, options, {
            color: "#ffffff", weight: active ? 2.8 : 2.4, lineCap: "butt", dashArray: "6.5 5.5", opacity: .98
          })).addTo(group);
        } else {
          // 公交/巴士：采用与驾车完全对称的双车道公路实线（松绿底 + 细连续白中线），一眼区分于黑白铁道与蓝色驾车
          const weight = 5.0 + (active ? .8 : 0);
          L.polyline(coords, Object.assign({}, options, {
            color: "#13241e", weight: weight + 6.4, opacity: active ? .28 : .24
          })).addTo(group);
          L.polyline(coords, Object.assign({}, options, {
            color: active ? "#ffffff" : "#fffdf7", weight: weight + 3.6, opacity: active ? 1 : .97
          })).addTo(group);
          L.polyline(coords, Object.assign({}, options, {
            color: tone, weight: weight, opacity: .99
          })).addTo(group);
          L.polyline(coords, Object.assign({}, options, {
            color: active ? "#ffffff" : "#fff8eb", weight: active ? 1.5 : 1.3, opacity: active ? .90 : .74
          })).addTo(group);
        }
      }
    }
    function drawTransitStops(seg, segments, animateStops) {
      const stops = [];
      const railTone = seg.railColor || railSegmentColor(seg.chronologyT);
      for (const { leg, coords } of seg.displayLegs) {
        if (leg.kind === "walk") continue;
        const isRail = ["subway", "rail", "tram"].includes(leg.kind);
        const legTone = isRail ? railTone : (leg.kind === "ferry" ? "#2b7a8c" : seg.routeColor);
        const endpoints = [
          [coords[0], leg.from_stop, mt("map_route.stop_board")],
          [coords[coords.length - 1], leg.to_stop, mt("map_route.stop_alight")]
        ];
        for (const [coord, name, action] of endpoints) {
          const label = mt("map_route.stop_label", { action: action, name: name || mt("map_route.stop_unnamed"), line: leg.line });
          const previous = stops[stops.length - 1];
          const pixel = map.latLngToLayerPoint(coord);
          if (previous && previous.name === name && pixel.distanceTo(previous.pixel) < 10) {
            previous.labels.push(label);
            if (isRail) previous.tone = railTone;
          } else {
            stops.push({ coord: coord, name: name, pixel: pixel, labels: [label], tone: legTone });
          }
        }
      }
      const shouldPop = Boolean(animateStops && !prefersReducedMotion());
      stops.forEach(function(stop, stopIndex) {
        const tip = document.createElement("span");
        tip.textContent = stop.labels.join("\n");
        const marker = L.marker(stop.coord, {
          pane: "routeStopPane", keyboard: true, riseOnHover: true, bubblingMouseEvents: false,
          icon: L.divIcon({ className: shouldPop ? "transit-stop is-entering" : "transit-stop", iconSize: [16, 16], iconAnchor: [8, 8] })
        }).addTo(transitStopLayer);
        marker.segmentKey = seg.key;
        marker.routeTone = stop.tone || seg.routeColor;
        const el = marker.getElement();
        if (el) {
          el.setAttribute("aria-label", tip.textContent);
          el.style.setProperty("--stop-ink", marker.routeTone);
          if (shouldPop) el.style.setProperty("--stop-delay", Math.min(stopIndex * 28, 168) + "ms");
        }
        marker.bindTooltip(tip, { direction: "auto", opacity: 1, className: "transit-stop-tip" });
        marker.on("click", function(evt) {
          L.DomEvent.stopPropagation(evt);
          openSegmentPopover(seg.key, { overlapKeys: findOverlappingSegmentKeys(segments, evt.latlng, 18) });
        });
        marker.on("mouseover", function() {
          hoveredSegmentKey = seg.key;
          drawSegmentHighlight(segments);
        });
        marker.on("mouseout", function() {
          if (hoveredSegmentKey === seg.key) hoveredSegmentKey = null;
          drawSegmentHighlight(segments);
        });
      });
    }
    function drawActiveSegment(seg, isSelected) {
      const res = seg.result;
      const effectiveMode = res ? res.effective_mode : "straight";
      const lineCoords = seg.displayCoords || seg.coords;
      const activeTone = brightenHex(seg.routeColor || routeSegmentColor(effectiveMode, 0.45), isSelected ? .08 : .05);
      const opts = { pane: "routeActivePane", renderer: routeActiveRenderer, lineCap: "round", lineJoin: "round", interactive: false };
      // 克制的纸面墨线提亮：不加霓虹外发光，只保持细影+白边并沿原色阶提亮
      if (effectiveMode === "transit") {
        drawTransitLines(seg, highlightLayer, opts, activeTone, true);
      } else if (effectiveMode === "driving") {
        L.polyline(lineCoords, Object.assign({}, opts, { color: "#161d26", weight: isSelected ? 12.8 : 12.2, opacity: isSelected ? .30 : .26 })).addTo(highlightLayer);
        L.polyline(lineCoords, Object.assign({}, opts, { color: "#ffffff", weight: isSelected ? 9.8 : 9.4, opacity: 1 })).addTo(highlightLayer);
        L.polyline(lineCoords, Object.assign({}, opts, { color: activeTone, weight: isSelected ? 6.0 : 5.6, opacity: 1 })).addTo(highlightLayer);
        L.polyline(lineCoords, Object.assign({}, opts, { color: "#ffffff", weight: isSelected ? 1.5 : 1.4, opacity: isSelected ? .90 : .82 })).addTo(highlightLayer);
      } else if (effectiveMode === "cycling") {
        L.polyline(lineCoords, Object.assign({}, opts, { color: "#1d1711", weight: isSelected ? 8.0 : 7.4, opacity: isSelected ? .20 : .16, dashArray: "12 8 2.5 8" })).addTo(highlightLayer);
        L.polyline(lineCoords, Object.assign({}, opts, { color: "#ffffff", weight: isSelected ? 6.8 : 6.4, opacity: .96, dashArray: "12 8 2.5 8" })).addTo(highlightLayer);
        L.polyline(lineCoords, Object.assign({}, opts, { color: activeTone, weight: isSelected ? 4.6 : 4.2, opacity: 1, dashArray: "12 8 2.5 8" })).addTo(highlightLayer);
      } else if (effectiveMode === "walking") {
        L.polyline(lineCoords, Object.assign({}, opts, { color: "#1d1815", weight: isSelected ? 7.6 : 7.0, opacity: isSelected ? .20 : .16, dashArray: "11 10" })).addTo(highlightLayer);
        L.polyline(lineCoords, Object.assign({}, opts, { color: "#ffffff", weight: isSelected ? 6.6 : 6.2, opacity: .96, dashArray: "11 10" })).addTo(highlightLayer);
        L.polyline(lineCoords, Object.assign({}, opts, { color: activeTone, weight: isSelected ? 4.4 : 4.0, opacity: 1, dashArray: "11 10" })).addTo(highlightLayer);
      } else if (res && res.status === "short_distance" && seg.requestedMode !== "straight") {
        L.polyline(lineCoords, Object.assign({}, opts, { color: "#1d1815", weight: isSelected ? 7.4 : 6.8, opacity: isSelected ? .18 : .14, dashArray: "4 8" })).addTo(highlightLayer);
        L.polyline(lineCoords, Object.assign({}, opts, { color: "#ffffff", weight: isSelected ? 6.6 : 6.2, opacity: .94, dashArray: "4 8" })).addTo(highlightLayer);
        L.polyline(lineCoords, Object.assign({}, opts, { color: activeTone, weight: isSelected ? 4.4 : 4.0, opacity: 1, dashArray: "4 8" })).addTo(highlightLayer);
      } else if (res && res.status === "fallback") {
        L.polyline(lineCoords, Object.assign({}, opts, { color: "#1d1815", weight: isSelected ? 7.2 : 6.6, opacity: isSelected ? .16 : .12, dashArray: "2.5 10" })).addTo(highlightLayer);
        L.polyline(lineCoords, Object.assign({}, opts, { color: "#ffffff", weight: isSelected ? 6.6 : 6.2, opacity: .90, dashArray: "2.5 10" })).addTo(highlightLayer);
        L.polyline(lineCoords, Object.assign({}, opts, { color: activeTone, weight: isSelected ? 4.4 : 4.0, opacity: .94, dashArray: "2.5 10" })).addTo(highlightLayer);
      } else if (seg.requestedMode !== "straight" && (!res || res.status === "uncached")) {
        L.polyline(lineCoords, Object.assign({}, opts, { color: "#ffffff", weight: isSelected ? 6.6 : 6.2, opacity: .88, dashArray: "6 9" })).addTo(highlightLayer);
        L.polyline(lineCoords, Object.assign({}, opts, { color: activeTone, weight: isSelected ? 4.4 : 4.0, opacity: .94, dashArray: "6 9" })).addTo(highlightLayer);
      } else if (seg.straightStyle === "flight") {
        const flightInk = isSelected ? "#5b7898" : "#516c8a";
        L.polyline(lineCoords, Object.assign({}, opts, { color: "#ffffff", weight: isSelected ? 6.0 : 5.6, opacity: .94, dashArray: "7 8" })).addTo(highlightLayer);
        L.polyline(lineCoords, Object.assign({}, opts, { color: flightInk, weight: isSelected ? 3.8 : 3.5, opacity: 1, dashArray: "7 8" })).addTo(highlightLayer);
      } else if (seg.straightStyle === "ferry") {
        const ferryInk = isSelected ? "#3792a6" : "#318598";
        L.polyline(lineCoords, Object.assign({}, opts, { color: "#ffffff", weight: isSelected ? 6.6 : 6.2, opacity: .94, dashArray: "8 7" })).addTo(highlightLayer);
        L.polyline(lineCoords, Object.assign({}, opts, { color: ferryInk, weight: isSelected ? 4.4 : 4.0, opacity: 1, dashArray: "8 7" })).addTo(highlightLayer);
      } else {
        L.polyline(lineCoords, Object.assign({}, opts, { color: "#1d1815", weight: isSelected ? 7.6 : 7.0, opacity: .20 })).addTo(highlightLayer);
        L.polyline(lineCoords, Object.assign({}, opts, { color: "#ffffff", weight: isSelected ? 6.6 : 6.2, opacity: .96 })).addTo(highlightLayer);
        L.polyline(lineCoords, Object.assign({}, opts, { color: activeTone, weight: isSelected ? 4.4 : 4.0, opacity: 1 })).addTo(highlightLayer);
      }
    }
    function slicedSegmentForProgress(seg, progress) {
      if (progress >= 1) return seg;
      const effectiveMode = seg.result ? seg.result.effective_mode : "straight";
      if (effectiveMode === "transit" && Array.isArray(seg.displayLegs) && seg.displayLegs.length) {
        return Object.assign({}, seg, { displayLegs: sliceDisplayLegsByProgress(seg.displayLegs, progress) });
      }
      const lineCoords = seg.displayCoords || seg.coords;
      return Object.assign({}, seg, { displayCoords: slicePolylineByProgress(lineCoords, progress) });
    }
    function cancelRouteRevealAnimation() {
      routeRevealToken += 1;
      if (routeRevealRaf !== null && typeof window.cancelAnimationFrame === "function") {
        window.cancelAnimationFrame(routeRevealRaf);
        routeRevealRaf = null;
      }
    }
    function drawSegmentHighlight(segments, options) {
      cancelRouteRevealAnimation();
      highlightLayer.clearLayers();
      endpointLayer.clearLayers();
      const basePane = map.getPane("routeBasePane");
      const faded = Boolean(selectedSegmentKey || hoveredSegmentKey);
      if (basePane) basePane.style.opacity = faded ? "0.32" : "1";
      transitStopLayer.eachLayer(function(marker) {
        const active = marker.segmentKey === selectedSegmentKey || marker.segmentKey === hoveredSegmentKey;
        marker.setOpacity(faded && !active ? .32 : 1);
        const el = marker.getElement();
        if (el) el.style.setProperty("--stop-ink", active ? brightenHex(marker.routeTone, .08) : marker.routeTone);
      });
      flightIconLayer.eachLayer(function(marker) {
        if (marker.segmentKey === selectedSegmentKey) {
          marker.setOpacity(0);
          return;
        }
        const active = marker.segmentKey === hoveredSegmentKey;
        marker.setOpacity(faded && !active ? .32 : 1);
      });
      let hoveredSeg = null;
      let selectedSeg = null;
      segments.forEach(function(seg) {
        if (seg.key === selectedSegmentKey) selectedSeg = seg;
        else if (seg.key === hoveredSegmentKey) hoveredSeg = seg;
      });
      if (hoveredSeg) drawActiveSegment(hoveredSeg, false);
      if (selectedSeg) {
        const shouldAnimate = Boolean(
          options && options.animate
          && !prefersReducedMotion()
          && typeof window.requestAnimationFrame === "function"
          && !(selectedSeg.requestedMode !== "straight" && (!selectedSeg.result || selectedSeg.result.status === "uncached"))
        );
        if (shouldAnimate) {
          const token = routeRevealToken;
          const duration = (selectedSeg.result && selectedSeg.result.effective_mode === "transit") ? 310 : 250;
          const startedAt = (window.performance && typeof window.performance.now === "function") ? window.performance.now() : Date.now();
          function step(now) {
            if (token !== routeRevealToken) return;
            const elapsed = Math.max(0, now - startedAt);
            const t = Math.min(1, elapsed / duration);
            const eased = Math.max(0.08, 1 - Math.pow(1 - t, 3));
            highlightLayer.clearLayers();
            if (hoveredSeg) drawActiveSegment(hoveredSeg, false);
            drawActiveSegment(slicedSegmentForProgress(selectedSeg, eased), true);
            if (t < 1) {
              routeRevealRaf = window.requestAnimationFrame(step);
            } else {
              routeRevealRaf = null;
            }
          }
          step(startedAt);
        } else {
          drawActiveSegment(selectedSeg, true);
        }
        const startNo = String(selectedSeg.index + 1).padStart(2, "0");
        const endNo = String(selectedSeg.index + 2).padStart(2, "0");
        L.marker([selectedSeg.from.lat, selectedSeg.from.lng], {
          pane: "routeEndpointPane",
          interactive: false,
          keyboard: false,
          icon: L.divIcon({
            html: '<span class="seg-endpoint-tag is-start">' + mt("map_route.endpoint_start", { num: startNo }) + '</span>',
            className: "seg-endpoint-marker",
            iconSize: [44, 20],
            iconAnchor: [22, 66]
          })
        }).addTo(endpointLayer);
        L.marker([selectedSeg.to.lat, selectedSeg.to.lng], {
          pane: "routeEndpointPane",
          interactive: false,
          keyboard: false,
          icon: L.divIcon({
            html: '<span class="seg-endpoint-tag is-end">' + mt("map_route.endpoint_end", { num: endNo }) + '</span>',
            className: "seg-endpoint-marker",
            iconSize: [44, 20],
            iconAnchor: [22, 66]
          })
        }).addTo(endpointLayer);
        if (selectedSeg.requestedMode === "straight" && selectedSeg.straightStyle === "flight") {
          addFlightPlaneMarker(selectedSeg, endpointLayer, true);
        } else {
          const activeArrow = polylineMidpointAndBearing(selectedSeg.displayCoords || selectedSeg.coords);
          const arrowColor = selectedSeg.straightStyle === "ferry"
            ? "#2b7a8c"
            : (selectedSeg.routeColor || "var(--vermilion)");
          L.marker(activeArrow.midpoint, {
            pane: "routeArrowPane",
            interactive: false,
            keyboard: false,
            icon: L.divIcon({
              html: '<span class="route-arrow" style="--bearing:' + activeArrow.bearing.toFixed(2) + 'deg;--arrow-color:' + arrowColor + '"></span>',
              className: "direction-arrow",
              iconSize: [12, 14],
              iconAnchor: [6, 7]
            })
          }).addTo(endpointLayer);
        }
      }
    }
    function pointToSegmentDistPx(px, py, ax, ay, bx, by) {
      const dx = bx - ax, dy = by - ay;
      const lenSq = dx * dx + dy * dy;
      if (lenSq <= 0) return Math.hypot(px - ax, py - ay);
      const t = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / lenSq));
      return Math.hypot(px - (ax + t * dx), py - (ay + t * dy));
    }
    function findOverlappingSegmentKeys(segments, latlng, tolerancePx) {
      const clickPt = map.latLngToContainerPoint(latlng);
      const limit = Number.isFinite(tolerancePx) ? tolerancePx : 18;
      const matched = [];
      segments.forEach(function(seg) {
        const coords = seg.displayCoords || seg.coords;
        if (!Array.isArray(coords) || coords.length < 2) return;
        let minDist = Infinity;
        let prevPt = map.latLngToContainerPoint(coords[0]);
        for (let i = 1; i < coords.length; i += 1) {
          const curPt = map.latLngToContainerPoint(coords[i]);
          const dist = pointToSegmentDistPx(clickPt.x, clickPt.y, prevPt.x, prevPt.y, curPt.x, curPt.y);
          if (dist < minDist) minDist = dist;
          prevPt = curPt;
          if (minDist <= 4) break;
        }
        if (minDist <= limit) matched.push(seg.key);
      });
      return matched;
    }
    function updateRouteToolbar(segments) {
      const visible = config.routingEnabled && segments.length > 0;
      routeToolbarEl.hidden = !visible;
      if (!visible) return;
      const summary = summarizeRouteSegments(segments);
      const uniformMode = summary.mixed ? null : segments[0].requestedMode;
      routeToolbarEl.querySelectorAll("[data-route-mode]").forEach(function(btn) {
        const mode = btn.getAttribute("data-route-mode");
        btn.setAttribute("aria-pressed", uniformMode === mode ? "true" : "false");
      });
      routeCancelBtn.hidden = !routeProgressState;
      routeSummaryEl.className = "route-summary";
      if (routeProgressState) {
        routeSummaryEl.classList.add("is-busy");
        routeSummaryEl.textContent = mt("map_route.progress_planning", {
          mode: ROUTE_MODE_LABELS[routeProgressState.mode] || "",
          done: routeProgressState.done,
          total: routeProgressState.total
        });
        return;
      }
      if (routeNotice) {
        if (routeNoticeWarn) routeSummaryEl.classList.add("is-warn");
        routeSummaryEl.textContent = routeNotice;
        return;
      }
      if (summary.walkingCount === 0 && summary.cyclingCount === 0 && summary.transitCount === 0 && summary.drivingCount === 0 && summary.fallbackCount === 0) {
        routeSummaryEl.textContent = mt("map_route.summary_all_straight", { total: summary.totalSegments });
        return;
      }
      const parts = [];
      if (summary.mixed) {
        const modeCounts = [];
        if (summary.walkingCount) modeCounts.push(mt("map_route.summary_seg_walking", { count: summary.walkingCount }));
        if (summary.cyclingCount) modeCounts.push(mt("map_route.summary_seg_cycling", { count: summary.cyclingCount }));
        if (summary.transitCount) modeCounts.push(mt("map_route.summary_seg_transit", { count: summary.transitCount }));
        if (summary.drivingCount) modeCounts.push(mt("map_route.summary_seg_driving", { count: summary.drivingCount }));
        if (summary.straightCount) modeCounts.push(mt("map_route.summary_seg_straight", { count: summary.straightCount }));
        parts.push(mt("map_route.summary_mixed", { details: modeCounts.join(" / ") }));
      } else {
        parts.push(mt("map_route.summary_uniform", { mode: ROUTE_MODE_LABELS[uniformMode] }));
      }
      if (summary.totalDistanceM > 0) parts.push(formatDistance(summary.totalDistanceM));
      const totalDur = formatDuration(summary.totalDurationS);
      if (totalDur) parts.push(totalDur);
      if (summary.fallbackCount > 0) parts.push(mt("map_route.summary_fallback", { count: summary.fallbackCount }));
      routeSummaryEl.textContent = parts.join(" · ");
    }
    function chooseTransitPlan(key, index) {
      const seg = buildSegments().find(item => item.key === key);
      if (selectedSegmentKey !== key || !seg || seg.requestedMode !== "transit") return;
      if (!seg.result || !seg.result.plans || !seg.result.plans[index]) return;
      if (seg.planIndex === index) return;
      resetSegmentConfirmState();
      const plans = Object.assign({}, routePreferences.segment_plans, { [key]: index });
      routePreferences = normaliseRoutePreferences(Object.assign({}, routePreferences, { segment_plans: plans }));
      routeNotice = "";
      routeNoticeWarn = false;
      // The browser already holds all the alternatives. Only the index needs saving.
      renderRoute({ animateSegmentKey: key });
      saveRoutePreferences({ segment_plans: { [key]: index } });
    }
    function transitCardSpan(className, text) {
      const span = document.createElement("span");
      span.className = className;
      span.textContent = text;
      return span;
    }
    function refreshTransitPlans(seg) {
      const result = seg.result;
      const plans = (result && result.effective_mode === "transit" && seg.transitStyle !== "bus_road")
        ? result.plans
        : null;
      segmentPlansEl.hidden = !plans || !plans.length;
      if (segmentPlansEl.hidden) {
        segmentPlansEl.replaceChildren();
        segmentPlansEl.renderedPlans = null;
        return;
      }
      // Keep focused cards and scroll position across selections, zoom and batch refreshes.
      const newList = segmentPlansEl.renderedPlans !== plans || segmentPlansEl.dataset.segment !== seg.key;
      if (newList) {
        segmentPlansEl.replaceChildren();
        segmentPlansEl.dataset.segment = seg.key;
        segmentPlansEl.renderedPlans = plans;
        plans.forEach(function(plan, index) {
          const card = document.createElement("button");
          card.type = "button";
          card.className = "transit-plan";
          card.dataset.planIndex = String(index);
          card.style.animationDelay = Math.min(index * 45, 180) + "ms";
          const view = describeTransitPlan(plan);
          const stub = transitCardSpan("transit-stub", "");
          const number = document.createElement("strong");
          number.textContent = mt("map_route.plan_number", { index: index + 1 });
          stub.append(number, transitCardSpan("transit-kind", view.type));
          const itinerary = transitCardSpan("transit-itinerary", "");
          itinerary.append(
            transitCardSpan("transit-lines", view.lines),
            transitCardSpan("transit-time", view.duration),
            transitCardSpan("transit-stops", view.stops),
            transitCardSpan("transit-meta", [view.transfer, view.distance, view.walking].filter(Boolean).join(" · "))
          );
          card.append(stub, itinerary);
          card.addEventListener("click", function(evt) {
            L.DomEvent.stopPropagation(evt);
            chooseTransitPlan(seg.key, index);
          });
          segmentPlansEl.appendChild(card);
        });
      }
      Array.from(segmentPlansEl.children).forEach(function(card, index) {
        card.setAttribute("aria-pressed", String(index === result.selected_plan));
      });
      if (newList) {
        requestAnimationFrame(function() {
          if (segmentPlansEl.renderedPlans !== plans || selectedSegmentKey !== seg.key) return;
          const active = segmentPlansEl.querySelector('[aria-pressed="true"]');
          if (active) active.scrollIntoView({ block: "nearest", inline: "nearest" });
        });
      }
    }
    function refreshSegmentPopover(segments) {
      if (!config.routingEnabled || !selectedSegmentKey) {
        if (segmentCloseTimer === null) {
          segmentPopoverEl.classList.remove("closing");
          segmentPopoverEl.hidden = true;
        }
        return;
      }
      const seg = segments.find(function(item) { return item.key === selectedSegmentKey; });
      if (!seg) {
        selectedSegmentKey = null;
        if (segmentCloseTimer !== null) {
          window.clearTimeout(segmentCloseTimer);
          segmentCloseTimer = null;
        }
        segmentPopoverEl.classList.remove("closing");
        segmentPopoverEl.hidden = true;
        return;
      }
      if (segmentCloseTimer !== null) {
        window.clearTimeout(segmentCloseTimer);
        segmentCloseTimer = null;
      }
      segmentPopoverEl.classList.remove("closing");
      segmentPopoverEl.removeAttribute("aria-hidden");
      segmentTitleEl.textContent = mt("map_route.stop_range", { start: String(seg.index + 1).padStart(2, "0"), end: String(seg.index + 2).padStart(2, "0") });
      segmentPopoverEl.classList.toggle("is-transit", seg.requestedMode === "transit");
      segmentPrevBtn.disabled = seg.index <= 0;
      segmentNextBtn.disabled = seg.index >= segments.length - 1;
      const validOverlaps = overlappingSegmentKeys
        .map(function(key) { return segments.find(function(item) { return item.key === key; }); })
        .filter(Boolean);
      if (validOverlaps.length >= 2 && validOverlaps.some(function(item) { return item.key === seg.key; })) {
        segmentOverlapBarEl.replaceChildren();
        const label = document.createElement("span");
        label.className = "segment-overlap-label";
        label.textContent = mt("map_route.overlap_label", { count: validOverlaps.length });
        segmentOverlapBarEl.appendChild(label);
        validOverlaps.forEach(function(item) {
          const pill = document.createElement("button");
          pill.type = "button";
          pill.className = "segment-overlap-pill";
          pill.setAttribute("aria-pressed", item.key === seg.key ? "true" : "false");
          const dot = document.createElement("span");
          dot.className = "segment-overlap-dot";
          dot.style.setProperty("--pill-color", item.routeColor || waypointAccentForMode(item.requestedMode));
          const text = document.createTextNode(
            String(item.index + 1).padStart(2, "0") + "→" + String(item.index + 2).padStart(2, "0")
            + " " + (ROUTE_MODE_LABELS[item.requestedMode] || "")
          );
          pill.append(dot, text);
          pill.addEventListener("mouseenter", function() {
            if (item.key !== selectedSegmentKey) {
              hoveredSegmentKey = item.key;
              drawSegmentHighlight(buildSegments());
            }
          });
          pill.addEventListener("mouseleave", function() {
            if (hoveredSegmentKey === item.key) {
              hoveredSegmentKey = null;
              drawSegmentHighlight(buildSegments());
            }
          });
          pill.addEventListener("mousedown", function(evt) {
            L.DomEvent.stopPropagation(evt);
          });
          pill.addEventListener("click", function(evt) {
            L.DomEvent.stopPropagation(evt);
            openSegmentPopover(item.key, { keepOverlaps: true });
          });
          segmentOverlapBarEl.appendChild(pill);
        });
        segmentOverlapBarEl.hidden = false;
      } else {
        segmentOverlapBarEl.hidden = true;
      }
      segmentEndpointsEl.textContent = segmentLabelShort(seg.from, seg.index + 1) + " → " + segmentLabelShort(seg.to, seg.index + 2);
      segmentPopoverEl.querySelectorAll("[data-segment-mode]").forEach(function(btn) {
        btn.setAttribute("aria-pressed", btn.getAttribute("data-segment-mode") === seg.requestedMode ? "true" : "false");
      });
      segmentDetailEl.className = "segment-popover-detail";
      segmentRetryBtn.hidden = true;
      const res = seg.result;
      refreshTransitPlans(seg);
      const isStraightMode = seg.requestedMode === "straight";
      segmentStyleBarEl.hidden = !isStraightMode || !config.editable;
      if (isStraightMode) {
        segmentStyleBarEl.querySelectorAll("[data-straight-style]").forEach(function(btn) {
          btn.setAttribute("aria-pressed", btn.getAttribute("data-straight-style") === seg.straightStyle ? "true" : "false");
        });
      }
      const isBusRoad = seg.requestedMode === "transit" && seg.transitStyle === "bus_road";
      const showTransitRoadBar = Boolean(
        config.editable && seg.requestedMode === "transit"
        && (isBusRoad || (res && res.status === "fallback"))
      );
      segmentTransitRoadBarEl.hidden = !showTransitRoadBar;
      if (showTransitRoadBar) {
        segmentTransitRoadLabelEl.textContent = isBusRoad ? mt("map_route.transit_road_label_active") : mt("map_route.transit_road_label_fallback");
        segmentTransitRoadBtn.setAttribute("aria-pressed", isBusRoad ? "true" : "false");
        segmentTransitRoadBtn.textContent = isBusRoad ? mt("map_route.transit_road_btn_disable") : mt("map_route.transit_road_btn_enable");
      }
      if (seg.requestedMode === "straight") {
        if (seg.straightStyle === "flight") {
          segmentDetailEl.textContent = mt("map_route.detail_flight", { dist: formatDistance(seg.straightDistanceM) });
        } else if (seg.straightStyle === "ferry") {
          segmentDetailEl.textContent = mt("map_route.detail_ferry", { dist: formatDistance(seg.straightDistanceM) });
        } else {
          segmentDetailEl.textContent = mt("map_route.detail_straight", { dist: formatDistance(seg.straightDistanceM) });
        }
      } else if (!res || res.status === "uncached") {
        segmentDetailEl.textContent = mt("map_route.detail_requesting", { mode: ROUTE_MODE_LABELS[seg.requestedMode] });
      } else if (res.status === "ok" && res.effective_mode === "transit" && isBusRoad) {
        const meta = [mt("map_route.detail_bus_road"), formatDistance(res.distance_m)];
        const dur = formatDuration(res.duration_s);
        if (dur) meta.push(dur);
        if (seg.waypoints && seg.waypoints.length) meta.push(mt("map_route.detail_waypoints", { count: seg.waypoints.length }));
        meta.push(providerDisplayName(res.provider) + (res.cached ? mt("map_route.detail_cached") : ""));
        segmentDetailEl.textContent = meta.join(" · ");
      } else if (res.status === "ok" && res.effective_mode === "transit") {
        const source = providerDisplayName(res.provider);
        const overview = res.plans.length > 1 ? mt("map_route.detail_transit_multi") : mt("map_route.detail_transit_single");
        segmentDetailEl.textContent = overview + " · " + source + (res.cached ? mt("map_route.detail_cached") : "");
      } else if (res.status === "ok") {
        const meta = [
          mt("map_route.detail_mode_route", { mode: ROUTE_MODE_LABELS[res.effective_mode] }),
          formatDistance(res.distance_m)
        ];
        const dur = formatDuration(res.duration_s);
        if (dur) meta.push(dur);
        if (seg.waypoints && seg.waypoints.length) meta.push(mt("map_route.detail_waypoints", { count: seg.waypoints.length }));
        meta.push(providerDisplayName(res.provider) + (res.cached ? mt("map_route.detail_cached") : ""));
        segmentDetailEl.textContent = meta.join(" · ");
      } else if (res.status === "short_distance") {
        segmentDetailEl.textContent = res.fallback_reason || mt("map_route.detail_short_fallback", { dist: formatDistance(res.distance_m) });
      } else {
        segmentDetailEl.classList.add("is-warn");
        segmentDetailEl.textContent = res.fallback_reason || mt("map_route.detail_unavailable");
        if (res.fallback_reason && /重试|retry|再試行/i.test(res.fallback_reason)) {
          segmentRetryBtn.hidden = false;
        }
      }
      const canEditWaypoints = config.editable && supportsWaypoints(seg.requestedMode, seg.transitStyle);
      if (!canEditWaypoints && waypointEditMode) setWaypointEditMode(false);
      segmentWaypointBarEl.hidden = !canEditWaypoints;
      if (canEditWaypoints) {
        const wpCount = seg.waypoints ? seg.waypoints.length : 0;
        segmentWaypointBarEl.classList.toggle("is-editing", waypointEditMode);
        segmentWaypointToggleBtn.setAttribute("aria-pressed", waypointEditMode ? "true" : "false");
        segmentWaypointToggleBtn.setAttribute("aria-expanded", waypointEditMode ? "true" : "false");
        segmentWaypointToggleBtn.textContent = waypointEditMode ? mt("map_route.waypoint_done") : mt("map_route.waypoint_adjust");
        segmentWaypointCountEl.textContent = wpCount ? mt("map_route.waypoint_set_count", { count: wpCount }) : mt("map_route.waypoint_default_count");
        segmentWaypointUndoBtn.hidden = wpCount === 0;
        segmentWaypointClearBtn.hidden = wpCount === 0;
        segmentWaypointHelpEl.hidden = !waypointEditMode && wpCount === 0;
        segmentWaypointHelpEl.textContent = waypointEditMode
          ? mt("map_route.waypoint_help_insert")
          : mt("map_route.waypoint_help_drag");
      }
      const savedNote = seg.note || "";
      const showNoteBar = Boolean(config.editable || savedNote);
      segmentNoteBarEl.hidden = !showNoteBar;
      if (showNoteBar) {
        segmentNoteInput.readOnly = !config.editable;
        segmentNoteInput.placeholder = SEGMENT_NOTE_PLACEHOLDERS[seg.requestedMode] || mt("map_route.note_placeholder_short");
        const sameSegFocused = document.activeElement === segmentNoteInput && segmentNoteInput.dataset.segmentKey === seg.key;
        if (!sameSegFocused) {
          segmentNoteInput.dataset.segmentKey = seg.key;
          segmentNoteInput.value = savedNote;
        }
        segmentNoteClearBtn.hidden = !config.editable || !segmentNoteInput.value.trim();
      }
      segmentPopoverEl.hidden = false;
    }
    function commitSegmentNote(segKey, rawValue, options) {
      if (!config.routingEnabled || !config.editable || !segKey) return false;
      const cleaned = typeof rawValue === "string" ? rawValue.replace(/\s+/g, " ").trim().slice(0, 120) : "";
      const existing = segmentNoteOf(segKey, routePreferences);
      if (cleaned === existing) return false;
      resetSegmentConfirmState();
      const nextNotes = Object.assign({}, routePreferences.segment_notes || {});
      if (cleaned) nextNotes[segKey] = cleaned;
      else delete nextNotes[segKey];
      routePreferences = normaliseRoutePreferences(Object.assign({}, routePreferences, { segment_notes: nextNotes }));
      saveRoutePreferences({ segment_notes: { [segKey]: cleaned } });
      if (segmentNoteInput && segmentNoteInput.dataset.segmentKey === segKey) {
        segmentNoteInput.value = cleaned;
        segmentNoteClearBtn.hidden = !cleaned;
      }
      if (!(options && options.skipRender)) renderRoute();
      return true;
    }
    function flushActiveSegmentNote(options) {
      if (!selectedSegmentKey || !segmentNoteInput || segmentNoteInput.dataset.segmentKey !== selectedSegmentKey) return false;
      return commitSegmentNote(selectedSegmentKey, segmentNoteInput.value, options);
    }
    function setWaypointEditMode(enabled) {
      waypointEditMode = Boolean(enabled);
      const mapEl = map.getContainer();
      if (mapEl) mapEl.classList.toggle("is-waypoint-editing", waypointEditMode);
    }
    function waypointAccentForMode(mode) {
      return routeSegmentColor(mode, .5);
    }
    function renderSegmentWaypoints(segments) {
      waypointLayer.clearLayers();
      if (!config.routingEnabled || !selectedSegmentKey) return;
      const seg = segments.find(function(item) { return item.key === selectedSegmentKey; });
      if (!seg || !supportsWaypoints(seg.requestedMode, seg.transitStyle) || !seg.waypoints.length) return;
      const accent = waypointAccentForMode(seg.requestedMode);
      seg.waypoints.forEach(function(pair, wpIdx) {
        const wpTip = mt("map_route.waypoint_marker_tooltip", { index: wpIdx + 1 });
        const marker = L.marker([pair[0], pair[1]], {
          pane: "routeWaypointPane",
          draggable: Boolean(config.editable),
          keyboard: true,
          title: wpTip,
          icon: L.divIcon({
            html: '<span class="waypoint-pin" style="--wp-color:' + accent + '">' + (wpIdx + 1) + '</span>',
            className: "waypoint-marker",
            iconSize: [22, 22],
            iconAnchor: [11, 11]
          })
        }).addTo(waypointLayer);
        marker.bindTooltip(wpTip, {
          direction: "top",
          offset: [0, -12],
          className: "route-tooltip"
        });
        marker.on("click", function(evt) {
          L.DomEvent.stopPropagation(evt);
        });
        marker.on("dragend", function(evt) {
          const ll = evt.target.getLatLng();
          const current = segmentWaypointsOf(seg.key, routePreferences);
          if (wpIdx < 0 || wpIdx >= current.length) return;
          current[wpIdx] = [Number(ll.lat.toFixed(6)), Number(ll.lng.toFixed(6))];
          updateSegmentWaypoints(seg.key, current);
        });
        marker.on("contextmenu", function(evt) {
          L.DomEvent.stopPropagation(evt);
          if (evt.originalEvent) L.DomEvent.preventDefault(evt.originalEvent);
          const current = segmentWaypointsOf(seg.key, routePreferences);
          if (wpIdx < 0 || wpIdx >= current.length) return;
          current.splice(wpIdx, 1);
          updateSegmentWaypoints(seg.key, current);
        });
      });
    }
    function updateSegmentWaypoints(segKey, nextWaypoints) {
      if (!config.routingEnabled || !segKey) return;
      if (!supportsWaypoints(requestedSegmentMode(segKey, routePreferences), segmentStyleOf(segKey, routePreferences))) return;
      resetSegmentConfirmState();
      const cleanList = Array.isArray(nextWaypoints)
        ? nextWaypoints.slice(0, 50).map(function(pair) {
            return [Number(Number(pair[0]).toFixed(6)), Number(Number(pair[1]).toFixed(6))];
          })
        : [];
      const nextMap = Object.assign({}, routePreferences.segment_waypoints || {});
      if (cleanList.length) nextMap[segKey] = cleanList;
      else delete nextMap[segKey];
      routePreferences = normaliseRoutePreferences(Object.assign({}, routePreferences, { segment_waypoints: nextMap }));
      routeNotice = "";
      routeNoticeWarn = false;
      saveRoutePreferences({ segment_waypoints: { [segKey]: cleanList } });
      const previewSegments = buildSegments();
      const target = previewSegments.find(function(seg) { return seg.key === segKey; });
      const readyNow = Boolean(target && (target.requestedMode === "straight" || target.result));
      renderRoute(readyNow ? { animateSegmentKey: segKey } : undefined);
      if (target && target.requestedMode !== "straight" && !target.result) {
        resolveSegmentsAsync([target], { cacheOnly: false, labelMode: target.requestedMode });
      }
    }
    function addWaypointToSelectedSegment(latlng) {
      if (!selectedSegmentKey || !latlng) return;
      const seg = buildSegments().find(function(item) { return item.key === selectedSegmentKey; });
      if (!seg || !supportsWaypoints(seg.requestedMode, seg.transitStyle)) return;
      if (seg.waypoints.length >= 50) {
        routeNotice = mt("map_route.waypoint_max_notice");
        routeNoticeWarn = true;
        routeNoticeKind = "";
        updateRouteToolbar(buildSegments());
        return;
      }
      const nextList = insertWaypointSmart(seg.from, seg.to, seg.waypoints, latlng);
      updateSegmentWaypoints(seg.key, nextList);
    }
    function resetSegmentConfirmState() {
      segmentConfirmVersion += 1;
      if (segmentConfirmTimer !== null) {
        window.clearTimeout(segmentConfirmTimer);
        segmentConfirmTimer = null;
      }
      if (segmentConfirmBtn) {
        segmentConfirmBtn.classList.remove("is-confirmed");
        segmentConfirmBtn.textContent = mt("map_route.confirm_btn");
      }
      if (segmentSaveHintEl) {
        segmentSaveHintEl.textContent = mt("map_route.save_hint_default");
      }
    }
    function openSegmentPopover(segKey, options) {
      if (selectedSegmentKey && selectedSegmentKey !== segKey) {
        if (flushActiveSegmentNote({ skipRender: true })) renderRoute();
      }
      resetSegmentConfirmState();
      if (segmentCloseTimer !== null) {
        window.clearTimeout(segmentCloseTimer);
        segmentCloseTimer = null;
      }
      segmentPopoverEl.classList.remove("closing");
      segmentPopoverEl.removeAttribute("aria-hidden");
      if (editor.classList.contains("open")) closeEditor();
      const switched = selectedSegmentKey !== segKey;
      if (switched) setWaypointEditMode(false);
      selectedSegmentKey = segKey;
      const segments = buildSegments();
      if (options && Array.isArray(options.overlapKeys)) {
        overlappingSegmentKeys = options.overlapKeys.length >= 2 ? options.overlapKeys : [];
      } else if (!(options && options.keepOverlaps)) {
        overlappingSegmentKeys = [];
      }
      drawSegmentHighlight(segments, { animate: switched });
      renderSegmentWaypoints(segments);
      refreshSegmentPopover(segments);
    }
    function stepSelectedSegment(delta) {
      const segments = buildSegments();
      if (!segments.length || !selectedSegmentKey) return;
      const idx = segments.findIndex(function(item) { return item.key === selectedSegmentKey; });
      if (idx === -1) return;
      const nextIdx = idx + delta;
      if (nextIdx < 0 || nextIdx >= segments.length) return;
      const nextSeg = segments[nextIdx];
      openSegmentPopover(nextSeg.key, { keepOverlaps: overlappingSegmentKeys.indexOf(nextSeg.key) !== -1 });
      const arrowSpec = polylineMidpointAndBearing(nextSeg.coords);
      if (arrowSpec && arrowSpec.midpoint && !map.getBounds().contains(arrowSpec.midpoint)) {
        map.panTo(arrowSpec.midpoint, { animate: true, duration: .32 });
      }
    }
    function closeSegmentPopover() {
      const noteChanged = flushActiveSegmentNote({ skipRender: true });
      resetSegmentConfirmState();
      setWaypointEditMode(false);
      overlappingSegmentKeys = [];
      if (!selectedSegmentKey && segmentPopoverEl.hidden) return;
      selectedSegmentKey = null;
      if (segmentCloseTimer !== null) {
        window.clearTimeout(segmentCloseTimer);
        segmentCloseTimer = null;
      }
      if (noteChanged) {
        renderRoute();
      } else {
        const segments = buildSegments();
        drawSegmentHighlight(segments);
        renderSegmentWaypoints(segments);
      }
      if (segmentPopoverEl.hidden) return;
      if (prefersReducedMotion()) {
        segmentPopoverEl.classList.remove("closing");
        segmentPopoverEl.hidden = true;
        return;
      }
      segmentPopoverEl.classList.add("closing");
      segmentPopoverEl.setAttribute("aria-hidden", "true");
      segmentCloseTimer = window.setTimeout(function() {
        segmentCloseTimer = null;
        if (!selectedSegmentKey) {
          segmentPopoverEl.classList.remove("closing");
          segmentPopoverEl.hidden = true;
        }
      }, 185);
    }
    async function confirmSegmentPopover() {
      if (!selectedSegmentKey) return;
      if (flushActiveSegmentNote({ skipRender: true })) renderRoute();
      setWaypointEditMode(false);
      const version = ++segmentConfirmVersion;
      const saved = await saveRoutePreferences();
      if (version !== segmentConfirmVersion) return;
      if (!saved) {
        segmentSaveHintEl.textContent = mt("map_route.save_hint_failed");
        return;
      }
      if (segmentConfirmBtn) {
        segmentConfirmBtn.classList.add("is-confirmed");
        segmentConfirmBtn.textContent = mt("map_route.confirmed_btn");
      }
      if (segmentSaveHintEl) {
        segmentSaveHintEl.textContent = mt("map_route.save_hint_saved");
      }
      if (segmentConfirmTimer !== null) window.clearTimeout(segmentConfirmTimer);
      const delay = window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 320;
      segmentConfirmTimer = window.setTimeout(function() {
        segmentConfirmTimer = null;
        closeSegmentPopover();
      }, delay);
    }
    function renderRoute(options) {
      const animateSegmentKey = options && options.animateSegmentKey ? options.animateSegmentKey : null;
      routeLayer.clearLayers();
      routeHitLayer.clearLayers();
      transitStopLayer.clearLayers();
      flightIconLayer.clearLayers();
      highlightLayer.clearLayers();
      arrowLayer.clearLayers();
      const segments = buildSegments();
      syncSnappedMarkerPositions(segments);
      if (!segments.length) {
        document.body.classList.remove("has-active-route");
        routeToolbarEl.hidden = true;
        if (segmentCloseTimer !== null) {
          window.clearTimeout(segmentCloseTimer);
          segmentCloseTimer = null;
        }
        segmentPopoverEl.classList.remove("closing");
        segmentPopoverEl.hidden = true;
        selectedSegmentKey = null;
        overlappingSegmentKeys = [];
        setWaypointEditMode(false);
        waypointLayer.clearLayers();
        endpointLayer.clearLayers();
        return;
      }
      let hasRoadRoute = false;
      const baseOpts = { pane: "routeBasePane", renderer: routeBaseRenderer, lineCap: "round", lineJoin: "round", interactive: false };
      segments.forEach(function(seg) {
        if (seg.hiddenJitter && seg.key !== selectedSegmentKey) return;
        const res = seg.result;
        const effectiveMode = res ? res.effective_mode : "straight";
        const lineCoords = seg.displayCoords || seg.coords;
        const segTone = seg.routeColor || seg.color;
        if (effectiveMode === "transit") {
          hasRoadRoute = true;
          drawTransitLines(seg, routeLayer, baseOpts, segTone, false);
          drawTransitStops(seg, segments, animateSegmentKey === seg.key);
        } else if (effectiveMode === "walking") {
          hasRoadRoute = true;
          // 描边随虚线同步镂空断开，不在缝隙里铺连续白底带，避免与底图人行道混淆或像凭空画路
          L.polyline(lineCoords, Object.assign({}, baseOpts, { color: "#1d1815", weight: 6.8, opacity: .15, dashArray: "11 10" })).addTo(routeLayer);
          L.polyline(lineCoords, Object.assign({}, baseOpts, { color: "#fffdf7", weight: 5.8, opacity: .88, dashArray: "11 10" })).addTo(routeLayer);
          L.polyline(lineCoords, Object.assign({}, baseOpts, { color: segTone, weight: 3.8, opacity: .98, dashArray: "11 10" })).addTo(routeLayer);
        } else if (effectiveMode === "cycling") {
          hasRoadRoute = true;
          L.polyline(lineCoords, Object.assign({}, baseOpts, { color: "#1d1711", weight: 7.2, opacity: .17, dashArray: "12 8 2.5 8" })).addTo(routeLayer);
          L.polyline(lineCoords, Object.assign({}, baseOpts, { color: "#fffdf7", weight: 6.2, opacity: .90, dashArray: "12 8 2.5 8" })).addTo(routeLayer);
          L.polyline(lineCoords, Object.assign({}, baseOpts, { color: segTone, weight: 4.0, opacity: .98, dashArray: "12 8 2.5 8" })).addTo(routeLayer);
        } else if (effectiveMode === "driving") {
          hasRoadRoute = true;
          L.polyline(lineCoords, Object.assign({}, baseOpts, { color: "#161d26", weight: 12.0, opacity: .26 })).addTo(routeLayer);
          L.polyline(lineCoords, Object.assign({}, baseOpts, { color: "#fffdf7", weight: 9.0, opacity: .97 })).addTo(routeLayer);
          L.polyline(lineCoords, Object.assign({}, baseOpts, { color: segTone, weight: 5.2, opacity: .98 })).addTo(routeLayer);
          L.polyline(lineCoords, Object.assign({}, baseOpts, { color: "#fff8eb", weight: 1.4, opacity: .72 })).addTo(routeLayer);
        } else if (res && res.status === "short_distance" && seg.requestedMode !== "straight") {
          // 短距/同节点直连与路网步行保持相同 3.8px 粗细，仅以更短镂空步点作轻柔区分，衔接不突兀
          L.polyline(lineCoords, Object.assign({}, baseOpts, { color: "#fffdf7", weight: 5.8, opacity: .82, dashArray: "4 8" })).addTo(routeLayer);
          L.polyline(lineCoords, Object.assign({}, baseOpts, { color: segTone, weight: 3.8, opacity: .88, dashArray: "4 8" })).addTo(routeLayer);
        } else if (res && res.status === "fallback") {
          L.polyline(lineCoords, Object.assign({}, baseOpts, { color: "#fffdf7", weight: 5.8, opacity: .74, dashArray: "2.5 10" })).addTo(routeLayer);
          L.polyline(lineCoords, Object.assign({}, baseOpts, { color: segTone, weight: 3.8, opacity: .78, dashArray: "2.5 10" })).addTo(routeLayer);
        } else if (seg.requestedMode !== "straight" && (!res || res.status === "uncached")) {
          L.polyline(lineCoords, Object.assign({}, baseOpts, { color: "#fffdf7", weight: 5.8, opacity: .72, dashArray: "6 9" })).addTo(routeLayer);
          L.polyline(lineCoords, Object.assign({}, baseOpts, { color: segTone, weight: 3.8, opacity: .62, dashArray: "6 9" })).addTo(routeLayer);
        } else if (seg.straightStyle === "flight") {
          // 飞机航线：大圆弧 + 镂空靛灰虚线 + 弧顶小飞机图标
          L.polyline(lineCoords, Object.assign({}, baseOpts, { color: "#fffdf7", weight: 5.2, opacity: .82, dashArray: "7 8" })).addTo(routeLayer);
          L.polyline(lineCoords, Object.assign({}, baseOpts, { color: "#4a627d", weight: 3.2, opacity: .94, dashArray: "7 8" })).addTo(routeLayer);
          addFlightPlaneMarker(seg, flightIconLayer, false);
        } else if (seg.straightStyle === "ferry") {
          // 水路轮渡：海蓝青绿镂空水路虚线，干净掠过湖面/海面
          L.polyline(lineCoords, Object.assign({}, baseOpts, { color: "#fffdf7", weight: 5.8, opacity: .86, dashArray: "8 7" })).addTo(routeLayer);
          L.polyline(lineCoords, Object.assign({}, baseOpts, { color: "#2b7a8c", weight: 3.8, opacity: .94, dashArray: "8 7" })).addTo(routeLayer);
        } else {
          L.polyline(lineCoords, Object.assign({}, baseOpts, { color: "#fffdf7", weight: 5.8, opacity: .82 })).addTo(routeLayer);
          L.polyline(lineCoords, Object.assign({}, baseOpts, { color: segTone, weight: 3.8, opacity: .90 })).addTo(routeLayer);
        }
        if (config.routingEnabled) {
          const hitLine = L.polyline(lineCoords, { pane: "routeHitPane", renderer: routeHitRenderer, color: seg.color, weight: 16, opacity: 0, interactive: true }).addTo(routeHitLayer);
          hitLine.bindTooltip(buildSegmentTooltip(seg), { sticky: true, direction: "auto", opacity: .96, className: "route-tooltip" });
          hitLine.on("mouseover", function() {
            hoveredSegmentKey = seg.key;
            if (!waypointEditMode) map.getContainer().style.cursor = "pointer";
            drawSegmentHighlight(segments);
          });
          hitLine.on("mouseout", function() {
            if (hoveredSegmentKey === seg.key) hoveredSegmentKey = null;
            if (!waypointEditMode) map.getContainer().style.cursor = "";
            drawSegmentHighlight(segments);
          });
          hitLine.on("click", function(event) {
            L.DomEvent.stopPropagation(event);
            if (activePoint && !isLocated(activePoint)) {
              placeUnlocatedPhoto(activePoint, event.latlng);
              return;
            }
            if (waypointEditMode && selectedSegmentKey === seg.key) {
              addWaypointToSelectedSegment(event.latlng);
              return;
            }
            const overlaps = findOverlappingSegmentKeys(segments, event.latlng, 18);
            if (overlaps.indexOf(seg.key) === -1) overlaps.push(seg.key);
            openSegmentPopover(seg.key, { overlapKeys: overlaps });
          });
        }
      });
      document.body.classList.toggle("has-active-route", hasRoadRoute);
      drawSegmentHighlight(segments, { animate: Boolean(animateSegmentKey && animateSegmentKey === selectedSegmentKey) });
      renderSegmentWaypoints(segments);
      const step = Math.max(1, Math.ceil(segments.length / 90));
      for (let index = 0; index < segments.length; index += step) {
        const seg = segments[index];
        if (seg.hiddenJitter) continue;
        const arrowSpec = polylineMidpointAndBearing(seg.displayCoords || seg.coords);
        const angle = arrowSpec.bearing.toFixed(2) + "deg";
        const arrowTone = (seg.isRailTransit ? seg.railColor : seg.routeColor) || "var(--vermilion)";
        L.marker(arrowSpec.midpoint, { pane: "routeArrowPane", interactive: false, keyboard: false, icon: L.divIcon({ html: '<span class="route-arrow" style="--bearing:' + angle + ';--arrow-color:' + arrowTone + '"></span>', className: "direction-arrow", iconSize: [12, 14], iconAnchor: [6, 7] }) }).addTo(arrowLayer);
      }
      syncArrowVisibility();
      updateRouteToolbar(segments);
      refreshSegmentPopover(segments);
    }
    function cancelActiveRouteFetch(noticeText) {
      routeJobId += 1;
      if (activeRouteAbort) {
        activeRouteAbort.abort();
        activeRouteAbort = null;
      }
      routeProgressState = null;
      if (noticeText) {
        routeNotice = noticeText;
        routeNoticeWarn = false;
      }
      renderRoute();
    }
    function saveRoutePreferences(payload) {
      if (!config.routingEnabled) return Promise.resolve(false);
      if (payload) pendingPreferenceWrites.push(payload);
      if (!pendingPreferenceWrites.length) return Promise.resolve(true);
      if (!savingPreferences) {
        savingPreferences = flushRoutePreferences().finally(function() { savingPreferences = null; });
      }
      return savingPreferences;
    }
    async function flushRoutePreferences() {
      // Send mode and plan PATCHes in order. If one fails, retry it before later choices.
      try {
        while (pendingPreferenceWrites.length) {
          const response = await fetch(config.routePreferencesApi, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(Object.assign({ source: config.source }, pendingPreferenceWrites[0]))
          });
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || mt("map_route.pref_save_failed"));
          pendingPreferenceWrites.shift();
        }
        if (routeNoticeKind === "pref_save_error") {
          routeNotice = "";
          routeNoticeWarn = false;
          routeNoticeKind = "";
          updateRouteToolbar(buildSegments());
        }
        window.parent.postMessage({ type: "luminaire:journey-changed" }, window.location.origin);
        return true;
      } catch (error) {
        routeNotice = mt("map_route.pref_save_notice", { msg: error.message });
        routeNoticeWarn = true;
        routeNoticeKind = "pref_save_error";
        updateRouteToolbar(buildSegments());
        return false;
      }
    }
    async function resolveSegmentsAsync(segmentsToResolve, options) {
      if (!config.routingEnabled || !segmentsToResolve.length) return;
      const cacheOnly = Boolean(options && options.cacheOnly);
      const labelMode = options && options.labelMode ? options.labelMode : segmentsToResolve[0].requestedMode;
      const jobId = ++routeJobId;
      if (activeRouteAbort) activeRouteAbort.abort();
      const controller = typeof AbortController === "function" ? new AbortController() : null;
      activeRouteAbort = controller;
      routeNotice = "";
      routeNoticeWarn = false;

      const chunks = chunkArray(segmentsToResolve, cacheOnly ? 25 : 10);
      let completed = 0;
      const uncachedFollowUp = [];
      if (!cacheOnly) {
        routeProgressState = { done: 0, total: segmentsToResolve.length, mode: labelMode };
        updateRouteToolbar(buildSegments());
      }
      try {
        for (let c = 0; c < chunks.length; c += 1) {
          if (jobId !== routeJobId) return;
          const chunk = chunks[c];
          const body = {
            source: config.source,
            cache_only: cacheOnly,
            segments: chunk.map(function(seg) {
              const item = { from_id: seg.from.id, to_id: seg.to.id, mode: seg.requestedMode };
              if (seg.requestedMode === "transit") {
                item.plan_index = seg.planIndex;
                if (seg.transitStyle === "bus_road") item.transit_style = "bus_road";
              }
              if (seg.waypoints && seg.waypoints.length) item.waypoints = seg.waypoints;
              return item;
            })
          };
          const response = await fetch(config.routeApi, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            signal: controller ? controller.signal : undefined,
            body: JSON.stringify(body)
          });
          const data = await response.json();
          if (jobId !== routeJobId) return;
          if (!response.ok) throw new Error(data.error || mt("map_route.resolve_failed"));
          const results = Array.isArray(data.results) ? data.results : [];
          let resolvedSelected = false;
          for (let i = 0; i < chunk.length; i += 1) {
            const seg = chunk[i];
            const res = results[i];
            if (!res) continue;
            if (cacheOnly && res.needs_fetch) {
              uncachedFollowUp.push(seg);
            } else {
              routeCache.set(seg.cacheKey, res);
              if (seg.key === selectedSegmentKey) resolvedSelected = true;
            }
          }
          completed += chunk.length;
          const isLastChunk = c === chunks.length - 1;
          if (isLastChunk) {
            routeProgressState = null;
            if (activeRouteAbort === controller) activeRouteAbort = null;
          } else if (!cacheOnly) {
            routeProgressState = { done: completed, total: segmentsToResolve.length, mode: labelMode };
          }
          renderRoute(resolvedSelected ? { animateSegmentKey: selectedSegmentKey } : undefined);
        }
        if (jobId !== routeJobId) return;
        if (cacheOnly && uncachedFollowUp.length > 0) {
          resolveSegmentsAsync(uncachedFollowUp, { cacheOnly: false, labelMode: uncachedFollowUp[0].requestedMode });
        }
      } catch (error) {
        if (error && error.name === "AbortError") return;
        if (jobId !== routeJobId) return;
        routeProgressState = null;
        if (activeRouteAbort === controller) activeRouteAbort = null;
        routeNotice = mt("map_route.resolve_interrupted", { msg: (error && error.message) ? error.message : mt("map_route.check_network_retry") });
        routeNoticeWarn = true;
        routeNoticeKind = "";
        renderRoute();
      }
    }
    function hydrateActiveRoutes(preferCacheFirst) {
      if (!config.routingEnabled) return;
      const needed = buildSegments().filter(function(seg) {
        return seg.requestedMode !== "straight" && !seg.result;
      });
      if (!needed.length) return;
      resolveSegmentsAsync(needed, { cacheOnly: Boolean(preferCacheFirst), labelMode: needed[0].requestedMode });
    }
    function setGlobalRouteMode(mode) {
      if (!config.routingEnabled) return;
      resetSegmentConfirmState();
      routeJobId += 1;
      if (activeRouteAbort) {
        activeRouteAbort.abort();
        activeRouteAbort = null;
      }
      routeProgressState = null;
      routeNotice = "";
      routeNoticeWarn = false;
      const preservedWaypoints = supportsWaypoints(mode) ? routePreferences.segment_waypoints : {};
      const preservedStyles = mode === "straight" ? (routePreferences.segment_styles || {}) : {};
      const preservedNotes = routePreferences.segment_notes || {};
      routePreferences = normaliseRoutePreferences({
        default_mode: mode,
        segments: {},
        segment_waypoints: preservedWaypoints,
        segment_styles: preservedStyles,
        segment_notes: preservedNotes
      });
      saveRoutePreferences({ default_mode: mode, reset_segments: true });
      renderRoute();
      if (mode !== "straight") {
        const needed = buildSegments().filter(function(seg) { return !seg.result; });
        if (needed.length) resolveSegmentsAsync(needed, { cacheOnly: false, labelMode: mode });
      }
    }
    function setSegmentStraightStyle(segKey, style) {
      if (!config.routingEnabled || !config.editable || !segKey) return;
      if (!Object.prototype.hasOwnProperty.call(STRAIGHT_STYLE_LABELS, style)) return;
      if (requestedSegmentMode(segKey, routePreferences) !== "straight") return;
      resetSegmentConfirmState();
      const nextStyles = Object.assign({}, routePreferences.segment_styles || {});
      nextStyles[segKey] = style;
      routePreferences = normaliseRoutePreferences(Object.assign({}, routePreferences, { segment_styles: nextStyles }));
      saveRoutePreferences({ segment_styles: { [segKey]: style } });
      renderRoute({ animateSegmentKey: segKey });
    }
    function setSegmentTransitRoad(segKey, useBusRoad) {
      if (!config.routingEnabled || !config.editable || !segKey) return;
      if (requestedSegmentMode(segKey, routePreferences) !== "transit") return;
      resetSegmentConfirmState();
      const nextStyles = Object.assign({}, routePreferences.segment_styles || {});
      if (useBusRoad) nextStyles[segKey] = "bus_road";
      else delete nextStyles[segKey];
      routePreferences = normaliseRoutePreferences(Object.assign({}, routePreferences, { segment_styles: nextStyles }));
      saveRoutePreferences({ segment_styles: { [segKey]: useBusRoad ? "bus_road" : "auto" } });
      const allSegments = buildSegments();
      const target = allSegments.find(function(seg) { return seg.key === segKey; });
      const readyNow = Boolean(target && target.result);
      renderRoute(readyNow ? { animateSegmentKey: segKey } : undefined);
      if (target && !target.result) {
        resolveSegmentsAsync([target], { cacheOnly: false, labelMode: "transit" });
      }
    }
    function setSingleSegmentMode(segKey, mode, forceRetry) {
      if (!config.routingEnabled || !segKey) return;
      resetSegmentConfirmState();
      const nextSegments = Object.assign({}, routePreferences.segments);
      if (mode === routePreferences.default_mode) delete nextSegments[segKey];
      else nextSegments[segKey] = mode;
      routePreferences = normaliseRoutePreferences(Object.assign({}, routePreferences, { segments: nextSegments }));
      routeNotice = "";
      routeNoticeWarn = false;
      if (forceRetry) {
        const current = buildSegments().find(function(seg) { return seg.key === segKey; });
        if (current) routeCache.delete(current.cacheKey);
      }
      saveRoutePreferences({ segments: { [segKey]: mode } });
      const allSegments = buildSegments();
      const target = allSegments.find(function(seg) { return seg.key === segKey; });
      const readyNow = Boolean(mode === "straight" || (target && target.result && !forceRetry));
      renderRoute(readyNow ? { animateSegmentKey: segKey } : undefined);
      if (mode !== "straight") {
        const pendingOthers = allSegments.filter(function(seg) {
          return seg.key !== segKey && seg.requestedMode !== "straight" && !seg.result;
        });
        const queue = [];
        if (target && (!target.result || forceRetry)) queue.push(target);
        pendingOthers.forEach(function(seg) { queue.push(seg); });
        if (queue.length) {
          resolveSegmentsAsync(queue, { cacheOnly: false, labelMode: mode });
        }
      }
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
        ? mt(config.editable ? "map_doc.summary_editable" : "map_doc.summary_readonly", { count: points.length })
          + (unlocatedCount ? mt("map_doc.summary_unlocated_suffix", { count: unlocatedCount }) : "")
        : mt("map_doc.summary_empty");
      if (config.editable) {
        document.getElementById("map-hint").textContent = unlocatedCount
          ? mt("map_doc.hint_unlocated")
          : __MAP_HINT_JSON__;
      }
      if (!points.length) {
        const empty = document.createElement("div");
        empty.className = "empty";
        empty.textContent = config.editable ? mt("map_doc.empty_editable") : mt("map_doc.empty_readonly");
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
        const time = document.createElement("span"); time.className = "entry-time"; time.textContent = (isLocated(point) ? "" : mt("map_doc.unlocated_prefix")) + formatTime(point.time);
        const caption = document.createElement("span"); caption.className = "entry-caption"; caption.textContent = point.caption || (point.kind === "manual" ? mt("map_doc.caption_manual_empty") : (config.editable ? (isLocated(point) ? mt("map_doc.caption_photo_empty") : mt("map_doc.caption_photo_unlocated")) : mt("map_doc.caption_legacy_photo")));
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
        more.textContent = mt("map_doc.load_more", { count: Math.min(160, points.length - entryLimit) });
        more.addEventListener("click", function() { entryLimit += 160; renderEntries(); });
        entriesEl.appendChild(more);
      }
    }
    function syncEntrySelection(point) {
      entriesEl.querySelectorAll('.entry[aria-current="true"]').forEach(function(button) { button.setAttribute("aria-current", "false"); });
      syncMarkerSelection(point);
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
        const displayPos = marker.getLatLng ? marker.getLatLng() : [point.lat, point.lng];
        if (point.kind === "manual") map.flyTo(displayPos, Math.max(map.getZoom(), 14), { duration: .58 });
        else markers.zoomToShowLayer(marker, function() { map.panTo(displayPos, { animate: true, duration: .32 }); });
      }
    }
    let draftMarker = null;
    function clearDraftMarker() {
      if (draftMarker) {
        map.removeLayer(draftMarker);
        draftMarker = null;
      }
    }
    function showDraftMarker(latlng) {
      if (!latlng) { clearDraftMarker(); return; }
      const pos = [latlng.lat, latlng.lng];
      if (!draftMarker) {
        draftMarker = L.marker(pos, {
          draggable: true,
          zIndexOffset: 990,
          title: mt("map_doc.draft_marker_title"),
          icon: L.divIcon({
            html: '<div class="marker-pin draft"><span class="draft-stamp">新</span><span class="draft-tip" aria-hidden="true"></span><span class="draft-anchor-dot" aria-hidden="true"></span></div>',
            className: "draft-marker",
            iconSize: [36, 42],
            iconAnchor: [18, 39]
          })
        }).addTo(map);
        draftMarker.bindTooltip(mt("map_doc.draft_marker_tooltip"), { direction: "top", offset: [0, -38], className: "route-tooltip" });
        draftMarker.on("drag", function(evt) {
          const ll = evt.target.getLatLng();
          pendingLocation = { lat: ll.lat, lng: ll.lng };
          coordinates.textContent = ll.lat.toFixed(5) + ", " + ll.lng.toFixed(5);
        });
        draftMarker.on("dragend", function(evt) {
          const ll = evt.target.getLatLng();
          pendingLocation = { lat: ll.lat, lng: ll.lng };
          coordinates.textContent = ll.lat.toFixed(5) + ", " + ll.lng.toFixed(5);
        });
      } else {
        draftMarker.setLatLng(pos);
      }
    }
    function openExisting(point, focusEditor) {
      const located = isLocated(point);
      if (editorCloseTimer !== null) window.clearTimeout(editorCloseTimer);
      editorCloseTimer = null;
      clearDraftMarker();
      closeSegmentPopover();
      setWaypointEditMode(false);
      editor.classList.remove("closing");
      if (!editor.classList.contains("open")) editorTrigger = document.activeElement;
      activePoint = point; pendingLocation = located ? { lat: point.lat, lng: point.lng } : null;
      editorTitle.textContent = point.kind === "manual" ? mt("map_doc.editor_title_manual") : (config.editable ? (located ? mt("map_doc.editor_title_photo") : mt("map_doc.editor_title_photo_unlocated")) : mt("map_doc.editor_title_legacy"));
      coordinates.textContent = located ? point.lat.toFixed(5) + ", " + point.lng.toFixed(5) : mt("map_doc.coords_unlocated");
      captionInput.value = point.caption || ""; timeInput.value = toLocalInput(point.time);
      deleteButton.style.display = point.kind === "manual" ? "inline-flex" : "none";
      if (point.imgUrl) { photoEl.src = point.imgUrl; photoEl.dataset.preview = point.previewUrl || point.imgUrl; photoEl.style.display = "block"; }
      else { photoEl.removeAttribute("src"); photoEl.style.display = "none"; }
      statusEl.textContent = config.editable ? (located ? "" : mt("map_doc.status_unlocated_prompt")) : mt("map_doc.status_readonly");
      editor.removeAttribute("inert"); editor.setAttribute("aria-hidden", "false"); editor.classList.add("open"); document.body.classList.add("editor-active"); syncEntrySelection(point);
      if (focusEditor !== false) scheduleEditorFocus();
    }
    function openNew(latlng) {
      if (!config.editable) return;
      if (editorCloseTimer !== null) window.clearTimeout(editorCloseTimer);
      editorCloseTimer = null;
      closeSegmentPopover();
      editor.classList.remove("closing");
      lastMarkerPointId = null;
      activePoint = null; pendingLocation = { lat: latlng.lat, lng: latlng.lng };
      showDraftMarker(latlng);
      editorTitle.textContent = mt("map_doc.editor_default_title");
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
      clearDraftMarker();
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
      statusEl.textContent = mt("map_doc.status_placing");
      try {
        const response = await fetch(config.entryApi + "/" + encodeURIComponent(point.id), {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ source: config.source, lat: latlng.lat, lng: latlng.lng })
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || mt("map_doc.status_place_failed"));
        Object.assign(point, { lat: data.entry.lat, lng: data.entry.lng });
        if (activePoint === point) {
          pendingLocation = { lat: point.lat, lng: point.lng };
          coordinates.textContent = point.lat.toFixed(5) + ", " + point.lng.toFixed(5);
          editorTitle.textContent = mt("map_doc.editor_title_photo");
          statusEl.textContent = mt("map_doc.status_placed");
        }
        renderMarkers(); renderRoute(); renderEntries(); hydrateActiveRoutes(true);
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
      if (placementPending) { statusEl.textContent = mt("map_doc.status_place_wait"); return; }
      if (!pendingLocation) { statusEl.textContent = mt("map_doc.status_pick_location_first"); return; }
      saveButton.disabled = true; statusEl.textContent = mt("map_doc.status_saving_entry");
      const payload = { source: config.source, lat: pendingLocation.lat, lng: pendingLocation.lng, caption: captionInput.value.trim(), timestamp: timeInput.value || null };
      const editing = activePoint;
      const endpoint = editing ? config.entryApi + "/" + encodeURIComponent(editing.id) : config.entryApi;
      try {
        const response = await fetch(endpoint, { method: editing ? "PATCH" : "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || mt("map_doc.status_save_failed"));
        if (editing) {
          Object.assign(editing, { caption: data.entry.caption, time: data.entry.timestamp, lat: data.entry.lat, lng: data.entry.lng });
        } else {
          points.push({ id: data.entry.id, lat: data.entry.lat, lng: data.entry.lng, time: data.entry.timestamp, caption: data.entry.caption, kind: "manual", imgUrl: "", previewUrl: "" });
          activePoint = points[points.length - 1];
        }
        points.sort(function(a, b) { return (a.time || "9999").localeCompare(b.time || "9999"); });
        clearDraftMarker();
        renderMarkers(); renderRoute(); renderEntries(); hydrateActiveRoutes(true);
        statusEl.textContent = mt("map_doc.status_saved_entry");
        window.parent.postMessage({ type: "luminaire:journey-changed" }, window.location.origin);
        window.setTimeout(closeEditor, 650);
      } catch (error) { statusEl.textContent = error.message; }
      finally { saveButton.disabled = false; }
    }
    async function removeEntry() {
      if (!activePoint || activePoint.kind !== "manual") return;
      deleteButton.disabled = true; statusEl.textContent = mt("map_doc.status_deleting");
      try {
        const response = await fetch(config.entryApi + "/" + encodeURIComponent(activePoint.id), { method: "DELETE", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ source: config.source }) });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || mt("map_doc.status_delete_failed"));
        points = points.filter(function(point) { return point.id !== activePoint.id; });
        renderMarkers(); renderRoute(); closeEditor(); hydrateActiveRoutes(true);
        window.parent.postMessage({ type: "luminaire:journey-changed" }, window.location.origin);
      } catch (error) { statusEl.textContent = error.message; }
      finally { deleteButton.disabled = false; }
    }
    function fitJourney() {
      const located = points.filter(isLocated);
      if (!located.length) { map.setView([28, 118], 3); return; }
      if (located.length === 1) { map.setView([located[0].lat, located[0].lng], 13); return; }
      const height = map.getSize().y;
      const top = Math.min(84, Math.round(height * .17));
      const bottom = config.routingEnabled ? Math.min(114, Math.round(height * .31)) : 38;
      map.fitBounds(L.latLngBounds(located.map(function(point) { return [point.lat, point.lng]; })), {
        paddingTopLeft: [38, top], paddingBottomRight: [38, bottom], maxZoom: 14
      });
    }

    fitJourney(); mountVectorBasemap(); renderMarkers(); renderRoute(); renderEntries(); hydrateActiveRoutes(true);
    map.on("zoomend", function() {
      renderRoute();
    });
    // 分层取消选择状态机：在任何点击事件触发前先捕获当前是否处于圆章蜘蛛网展开态，
    // 确保点击空白处优先逐层收起（收起蜘蛛网 / 取消选中路段 / 关闭当前详情），无选中态时才弹出「新」手记
    let clusterWasSpiderfiedOnClick = false;
    map.on("preclick", function() {
      clusterWasSpiderfiedOnClick = Boolean(markers._spiderfied);
    });
    map.on("click", function(event) {
      if (activePoint && !isLocated(activePoint)) placeUnlocatedPhoto(activePoint, event.latlng);
      else if (config.editable && waypointEditMode && selectedSegmentKey) {
        clusterWasSpiderfiedOnClick = false;
        addWaypointToSelectedSegment(event.latlng);
      } else if (clusterWasSpiderfiedOnClick || markers._spiderfied) {
        clusterWasSpiderfiedOnClick = false;
        if (markers._spiderfied && typeof markers.unspiderfy === "function") markers.unspiderfy();
      } else if (selectedSegmentKey) {
        closeSegmentPopover();
      } else if (editor.classList.contains("open")) {
        if (config.editable && !activePoint && captionInput.value.trim()) {
          pendingLocation = { lat: event.latlng.lat, lng: event.latlng.lng };
          coordinates.textContent = event.latlng.lat.toFixed(5) + ", " + event.latlng.lng.toFixed(5);
          showDraftMarker(event.latlng);
        } else {
          closeEditor();
        }
      } else {
        openNew(event.latlng);
      }
    });
    routeToolbarEl.querySelectorAll("[data-route-mode]").forEach(function(btn) {
      btn.addEventListener("click", function() {
        setGlobalRouteMode(btn.getAttribute("data-route-mode"));
      });
    });
    routeCancelBtn.addEventListener("click", function() {
      cancelActiveRouteFetch(mt("map_route.cancelled_notice"));
    });
    routeInfoToggle.addEventListener("click", function() {
      const nextHidden = !routePrivacyNote.hidden;
      routePrivacyNote.hidden = nextHidden;
      routeInfoToggle.setAttribute("aria-expanded", nextHidden ? "false" : "true");
    });
    segmentPopoverEl.querySelectorAll("[data-segment-mode]").forEach(function(btn) {
      btn.addEventListener("click", function() {
        if (selectedSegmentKey) setSingleSegmentMode(selectedSegmentKey, btn.getAttribute("data-segment-mode"), false);
      });
    });
    segmentStyleBarEl.querySelectorAll("[data-straight-style]").forEach(function(btn) {
      btn.addEventListener("click", function() {
        if (selectedSegmentKey) setSegmentStraightStyle(selectedSegmentKey, btn.getAttribute("data-straight-style"));
      });
    });
    segmentTransitRoadBtn.addEventListener("click", function() {
      if (!selectedSegmentKey) return;
      const active = segmentStyleOf(selectedSegmentKey, routePreferences) === "bus_road";
      setSegmentTransitRoad(selectedSegmentKey, !active);
    });
    segmentRetryBtn.addEventListener("click", function() {
      if (!selectedSegmentKey) return;
      const current = buildSegments().find(function(seg) { return seg.key === selectedSegmentKey; });
      if (current && current.requestedMode !== "straight") {
        setSingleSegmentMode(selectedSegmentKey, current.requestedMode, true);
      }
    });
    segmentCloseBtn.addEventListener("click", closeSegmentPopover);
    segmentConfirmBtn.addEventListener("click", confirmSegmentPopover);
    segmentPrevBtn.addEventListener("click", function() { stepSelectedSegment(-1); });
    segmentNextBtn.addEventListener("click", function() { stepSelectedSegment(1); });
    segmentWaypointToggleBtn.addEventListener("click", function() {
      if (!selectedSegmentKey || !config.editable) return;
      setWaypointEditMode(!waypointEditMode);
      refreshSegmentPopover(buildSegments());
    });
    segmentWaypointUndoBtn.addEventListener("click", function() {
      if (!selectedSegmentKey) return;
      const current = segmentWaypointsOf(selectedSegmentKey, routePreferences);
      if (!current.length) return;
      current.pop();
      updateSegmentWaypoints(selectedSegmentKey, current);
    });
    segmentWaypointClearBtn.addEventListener("click", function() {
      if (!selectedSegmentKey) return;
      updateSegmentWaypoints(selectedSegmentKey, []);
    });
    segmentNoteInput.addEventListener("input", function() {
      segmentNoteClearBtn.hidden = !config.editable || !segmentNoteInput.value.trim();
    });
    segmentNoteInput.addEventListener("blur", function() {
      flushActiveSegmentNote();
    });
    segmentNoteInput.addEventListener("keydown", function(event) {
      event.stopPropagation();
      if (event.key === "Enter") {
        event.preventDefault();
        flushActiveSegmentNote();
        segmentNoteInput.blur();
      } else if (event.key === "Escape") {
        event.preventDefault();
        segmentNoteInput.blur();
      }
    });
    segmentNoteClearBtn.addEventListener("click", function(evt) {
      L.DomEvent.stopPropagation(evt);
      if (!selectedSegmentKey) return;
      segmentNoteInput.value = "";
      segmentNoteClearBtn.hidden = true;
      commitSegmentNote(selectedSegmentKey, "");
    });
    document.getElementById("editor-close").addEventListener("click", closeEditor);
    document.getElementById("cancel-entry").addEventListener("click", closeEditor);
    document.addEventListener("keydown", function(event) {
      if (event.key !== "Escape" || lightbox.open) return;
      if (editor.classList.contains("open")) {
        event.preventDefault(); closeEditor();
        return;
      }
      if (selectedSegmentKey || (!segmentPopoverEl.hidden && !segmentPopoverEl.classList.contains("closing"))) {
        event.preventDefault(); closeSegmentPopover();
        return;
      }
      if (markers._spiderfied && typeof markers.unspiderfy === "function") {
        event.preventDefault(); markers.unspiderfy();
      }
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
    if (!config.editable) document.getElementById("map-hint").textContent = mt("map_doc.hint_readonly");
    }
  </script>
</body>
</html>'''
