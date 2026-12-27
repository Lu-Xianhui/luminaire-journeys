import pytest

from app.services.map_generator import _bearing, generate_map_html


@pytest.mark.parametrize(
    ("destination", "expected"),
    [((1, 0), 0), ((0, 1), 90), ((-1, 0), 180), ((0, -1), 270)],
)
def test_bearing_uses_north_as_zero(destination, expected):
    assert _bearing(0, 0, *destination) == pytest.approx(expected, abs=0.01)


def test_map_contains_editing_and_geometric_arrow():
    output = generate_map_html(
        [{"id": "a", "lat": 35, "lng": 135, "caption": "'</script><b>safe</b>"}],
        title="测试旅程",
        journey_id="journey",
        source="C:/photos",
        entry_api="/entries",
    )
    assert "map.on(\"click\"" in output
    assert "--bearing:" in output
    assert "chunkedLoading: true" in output
    assert "entryLimit = 160" in output
    assert 'id="map-network-state"' in output
    assert 'baseTiles.on("tileerror"' in output
    assert "在线底图已连接 · OpenStreetMap" in output
    assert "OSM France" not in output
    assert "OpenStreetMap France" not in output
    assert "body.editor-active .leaflet-control-container" in output
    assert 'map.createPane("routeArrowPane")' in output
    assert 'pane: "routeArrowPane"' in output
    assert 'const shouldShow = map.getZoom() >= 17;' in output
    assert 'map.getZoom() >= 5 ||' not in output
    assert "</script><b>safe</b>" not in output
    assert "\\u003c/script>" in output


def test_map_keeps_unlocated_photo_for_preview_and_click_placement():
    output = generate_map_html(
        [
            {
                "id": "unlocated-photo",
                "lat": None,
                "lng": None,
                "caption": "还没写地点",
                "img_url": "/photo/thumb",
                "preview_url": "/photo/preview",
            }
        ],
        journey_id="journey",
        source="C:/photos",
        entry_api="/entries",
    )

    assert '"id":"unlocated-photo","lat":null,"lng":null' in output
    assert '"imgUrl":"/photo/thumb","previewUrl":"/photo/preview"' in output
    assert "function isLocated(point)" in output
    assert "function placeUnlocatedPhoto(point, latlng)" in output
    assert 'method: "PATCH"' in output
    assert "if (activePoint && !isLocated(activePoint)) placeUnlocatedPhoto" in output
    assert "请先在地图上点选这张照片的拍摄地点" in output


def test_map_keeps_journal_editing_when_leaflet_is_unavailable():
    output = generate_map_html(
        [
            {
                "id": "photo",
                "lat": None,
                "lng": None,
                "caption": "先写下照片",
                "img_url": "/photo/thumb",
                "preview_url": "/photo/preview",
            }
        ],
        journey_id="journey",
        source="C:/photos",
        entry_api="/entries",
    )
    offline = output.split("function initializeOfflineJournal()", 1)[1].split(
        "function initializeJourneyMap()", 1
    )[0]

    assert "initializeOfflineJournal();" in output
    assert "地图暂不可用 · 右侧仍可补写照片说明并预览大图" in output
    assert "地图组件暂时没有加载，不能新增地点或补坐标" in offline
    assert 'method: "PATCH"' in offline
    assert 'photoEl.addEventListener("click"' in offline
    assert "lightbox.showModal()" in offline
    assert "可先补写文字，联网后再定位" in offline
    assert (
        "const payload = { source: config.source, caption: "
        "captionInput.value.trim(), timestamp: timeInput.value || null };"
        in offline
    )


def test_photo_marker_opens_journal_then_large_preview_and_stays_keyboard_accessible():
    output = generate_map_html(
        [
            {
                "id": "photo-with-gps",
                "lat": 48.8584,
                "lng": 2.2945,
                "caption": "铁塔旁的傍晚",
                "img_url": "/photo/thumb",
                "preview_url": "/photo/preview",
            }
        ],
        journey_id="journey",
        source="C:/photos",
        entry_api="/entries",
    )
    online = output.split("function initializeJourneyMap()", 1)[1]

    assert "let lastMarkerPointId = null;" in online
    assert "const repeated = lastMarkerPointId === point.id" in online
    assert 'activePoint.id === point.id && editor.classList.contains("open")' in online
    assert "if (forcePreview || repeated)" in online
    assert "if (openLightbox(point)) return;" in online
    assert "openExisting(point, false);" in online
    assert 'marker.on("click", function(event) { activateMarker(point, event, false); });' in online
    assert 'marker.on("dblclick", function(event) { activateMarker(point, event, true); });' in online
    assert "if (!lightbox.open) lightbox.showModal();" in online
    assert "openExisting(point);" in online

    # Leaflet markers remain native keyboard targets; cluster markers keep their
    # own click-to-expand behavior because no cluster click handler is replaced.
    assert "title: label, alt: label, keyboard: true" in online
    assert 'markerElement.setAttribute("aria-label", label)' in online
    assert "markers.zoomToShowLayer(marker" in online
    assert "L.markerClusterGroup({" in online

    # Photo pins use a miniature Polaroid photo frame with lazy thumbnail + Palette 3 badge,
    # unified with the continuous amber-to-lacquer postal-seal cluster scale.
    assert '<div class="polaroid-card">' in online
    assert 'thumb.className = "polaroid-thumb";' in online
    assert 'class="cluster-unit">张照片</span>' in online
    assert "font-variant-numeric: lining-nums tabular-nums;" in output
    assert "function applyVintagePaperStyle()" in online
    assert "拍立得相签为单张照片 · 邮戳圆章由浅至深代表照片数量 · 点击空白处写手记" in online
    assert "#91d7cf" not in output
    assert "clip-path: polygon(12% 0,88% 0,98% 30%" not in output
    assert "maxClusterRadius: clusterRadiusForZoom," in online
    assert "disableClusteringAtZoom: 17" not in online
    assert "spiderfyOnMaxZoom: true," in online
    assert "var(--font-numeral)" in output
    assert 'className: "custom-marker", iconSize: [40, 46]' in online
    assert 'const manualMarkers = L.layerGroup().addTo(map);' in online
    assert 'manualMarkers.clearLayers();' in online
    assert 'markers.addLayers(photoBatch);' in online
    assert 'manualMarkers.addLayer(L.layerGroup(manualBatch));' in online
    assert "openExisting(point);" in online
    assert 'else markers.zoomToShowLayer(marker, function() { map.panTo' in online

    assert 'role="button" tabindex="0" aria-label="打开照片大图"' in output
    assert 'photoEl.addEventListener("keydown"' in online
    assert 'event.key !== "Enter" && event.key !== " "' in online
    assert "event.preventDefault();" in online
    assert "if (focusEditor !== false) scheduleEditorFocus();" in online


def test_repeated_journal_entry_activation_opens_photo_preview():
    output = generate_map_html(
        [
            {
                "id": "photo-with-gps",
                "lat": 35.0116,
                "lng": 135.7681,
                "img_url": "/photo/thumb",
                "preview_url": "/photo/preview",
            }
        ],
        journey_id="journey",
        source="C:/photos",
        entry_api="/entries",
    )
    online = output.split("function initializeJourneyMap()", 1)[1]

    assert (
        'const repeated = activePoint && activePoint.id === point.id && '
        'editor.classList.contains("open");'
        in online
    )
    assert "if (repeated && openLightbox(point)) return;" in online
    assert "focusPoint(point);" in online


def test_short_landscape_map_keeps_the_journal_scrollable():
    output = generate_map_html([], title="横屏旅记")

    assert "--editor-limit: calc(100dvh - 48px);" in output
    assert "max-height: var(--editor-limit);" in output
    assert "overscroll-behavior: contain;" in output
    assert (
        "@media (max-width: 760px) and (max-height: 520px) and "
        "(orientation: landscape) and (min-aspect-ratio: 4/3)"
        in output
    )
    assert ".shell { grid-template-rows: minmax(0, 54%) minmax(0, 46%); }" in output
    assert ".sidebar-head { flex: 0 0 auto; padding: 5px 12px 4px; }" in output
    assert ".entries { min-height: 0; padding: 5px 8px 12px; }" in output
    assert ".editor { --editor-limit: calc(100dvh - 28px); }" in output
    assert ".editor-paper { padding: 12px; }" in output
    assert ".map-hint { max-width: calc(100% - 112px); padding: 5px 10px; font-size: 10px;" in output
    assert "body.editor-active .leaflet-control-container," in output


def test_journal_sidebar_uses_one_subtle_parchment_binding_strip():
    output = generate_map_html([], title="信纸边纹")

    assert ".sidebar::before {" in output
    assert "linear-gradient(135deg, transparent 42%, rgba(111,82,51,.13)" in output
    assert "1px 22px / 4px 4px repeat-y" in output
    assert "data:image" not in output
    assert ".sidebar > * { position: relative; z-index: 1; }" in output
    assert ".entries { flex: 1; overflow: auto; padding: 12px 14px 120px 27px;" in output
    assert "linear-gradient(90deg, rgba(132, 101, 66, .08) 1px" not in output
    assert ".sidebar::before { display: none; }" in output


def test_editor_uses_an_accessible_postcard_stack_without_rebuilding_entries_on_toggle():
    output = generate_map_html(
        [{"id": "photo", "lat": 35.0, "lng": 139.0, "img_url": "/thumb"}],
        journey_id="journey",
        source="C:/photos",
        entry_api="/entries",
    )
    online = output.split("function initializeJourneyMap()", 1)[1]
    open_existing = online.split("function openExisting(point, focusEditor)", 1)[1].split("function openNew", 1)[0]
    close_editor = online.split("function closeEditor()", 1)[1].split("async function placeUnlocatedPhoto", 1)[0]

    assert '<form class="editor" id="editor" inert aria-hidden="true">' in output
    assert 'class="editor-stack-sheet back-left" aria-hidden="true"' in output
    assert 'class="editor-stack-sheet back-right" aria-hidden="true"' in output
    assert 'class="editor-paper"' in output
    assert 'class="editor-calligraphy">旅笺</span>' in output
    assert 'class="editor-wax"><i>旅</i></span>' in output
    assert "@keyframes postcardStackClose" in output
    assert "backdrop-filter: blur(16px)" not in output
    assert "editor.removeAttribute(\"inert\")" in open_existing
    assert "syncEntrySelection(point)" in open_existing
    assert "renderEntries()" not in open_existing
    assert 'editor.setAttribute("inert", "")' in close_editor
    assert 'editor.classList.add("closing")' in close_editor
    assert "syncEntrySelection(null)" in close_editor
    assert "renderEntries()" not in close_editor
    assert 'event.key !== "Escape"' in online


def test_map_exposes_route_controls_only_when_routing_api_is_configured():
    editable = generate_map_html(
        [
            {"id": "p1", "lat": 35.0116, "lng": 135.7681},
            {"id": "p2", "lat": 34.9949, "lng": 135.7850},
        ],
        journey_id="j1",
        source="C:/photos",
        entry_api="/entries",
        route_api="/routes/resolve",
        route_preferences_api="/route-preferences",
        route_preferences={"default_mode": "walking", "segments": {"p1-->p2": "driving"}},
    )
    readonly = generate_map_html(
        [
            {"id": "p1", "lat": 35.0116, "lng": 135.7681},
            {"id": "p2", "lat": 34.9949, "lng": 135.7850},
        ],
        title="只读旧地图",
    )

    assert '"routingEnabled":true' in editable
    assert '"default_mode":"walking"' in editable
    assert '"p1-->p2":"driving"' in editable
    assert 'id="route-toolbar"' in editable
    assert 'id="segment-popover"' in editable
    assert 'id="segment-confirm"' in editable
    assert 'id="segment-waypoint-bar"' in editable
    assert 'id="segment-waypoint-toggle"' in editable
    assert 'map.createPane("routeWaypointPane")' in editable
    assert 'function insertWaypointSmart(' in editable
    assert 'data-route-mode="walking"' in editable
    assert 'data-route-mode="cycling"' in editable
    assert 'data-route-mode="transit"' in editable
    assert 'data-route-mode="driving"' in editable
    assert 'data-segment-mode="walking"' in editable
    assert 'data-segment-mode="cycling"' in editable
    assert 'data-segment-mode="transit"' in editable
    assert 'id="segment-plans"' in editable
    assert 'map.createPane("routeStopPane")' in editable
    assert "Transitous" in editable.split('id="route-privacy-note"', 1)[1].split("</p>", 1)[0]
    assert 'data-segment-mode="driving"' in editable
    assert "L.DomEvent.disableClickPropagation(routeToolbarEl)" in editable
    assert "polylineMidpointAndBearing" in editable
    assert "data:image" not in editable
    open_segment = editable.split("function openSegmentPopover(", 1)[1].split("function closeSegmentPopover", 1)[0]
    assert "hasRoadRoute" not in open_segment
    assert 'id="segment-overlap-bar"' in editable
    assert 'id="segment-prev"' in editable
    assert 'id="segment-next"' in editable
    assert 'function findOverlappingSegmentKeys(' in editable
    assert 'seg-endpoint-tag' in editable
    assert 'direction: "auto"' in editable
    assert "/osmfr/" not in editable
    assert "tiles.openfreemap.org/styles/liberty" in editable
    assert "localIdeographFontFamily" in editable
    assert "fitJourney(); mountVectorBasemap();" in editable
    assert "tile.openstreetmap.de/{z}/{x}/{y}.png" in editable
    assert ".leaflet-tooltip.route-tooltip" in editable
    assert "width: max-content;" in editable
    assert "white-space: nowrap;" in editable
    assert 'map.createPane("routeBasePane")' in editable
    assert 'map.createPane("routeActivePane")' in editable
    assert 'function drawActiveSegment(seg, isSelected)' in editable
    assert '.custom-marker.is-selected .polaroid-card' in editable
    assert 'layout("park_outline", "visibility", "none")' in editable
    assert 'vintage_path_casing' in editable
    assert 'vintage_building_2d' in editable
    assert 'vintage_footbridge_shadow' in editable
    assert 'vintage_steps' in editable
    assert 'function showDraftMarker(latlng)' in editable
    assert '@keyframes popoverSlideIn' in editable
    assert '@keyframes popoverSlideOut' in editable
    assert '@keyframes badgePop' in editable
    assert '@keyframes stopPop' in editable
    assert '.segment-popover.closing' in editable
    assert 'function slicePolylineByProgress(' in editable
    assert 'function sliceDisplayLegsByProgress(' in editable
    assert 'id="segment-note-input"' in editable
    assert 'segment_notes' in editable
    assert 'dashArray: "11 10"' in editable
    assert 'dashArray: "4 8"' in editable
    assert 'Google 地图公交' in editable
    assert 'id="segment-style-bar"' in editable
    assert 'function buildGreatCircleArc(' in editable
    assert 'function effectiveStraightStyle(' in editable
    assert 'flight-plane-icon' in editable
    assert 'id="segment-transit-road-bar"' in editable
    assert 'id="segment-transit-road-btn"' in editable
    assert '按公路贴合（公交车）' in editable
    assert 'function smoothRoadCorridorSegments(' in editable
    assert 'function computeSnappedMarkerPositions(' in editable
    assert 'const RAIL_TIME_RAMPS' in editable
    assert 'function railSegmentColor(' in editable
    assert '/static/css/typography.css' in editable
    assert 'Monotype Corsiva' not in editable

    assert '"routingEnabled":false' in readonly
