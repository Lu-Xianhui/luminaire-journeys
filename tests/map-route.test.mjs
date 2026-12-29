import assert from 'node:assert/strict';
import test from 'node:test';
import vm from 'node:vm';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const pythonExe = process.platform === 'win32'
  ? path.join(rootDir, '.venv', 'Scripts', 'python.exe')
  : path.join(rootDir, '.venv', 'bin', 'python');

function renderGeneratedMapHtml() {
  return execFileSync(
    pythonExe,
    [
      '-c',
      [
        'from app.services.map_generator import generate_map_html',
        'print(generate_map_html(',
        '  [{"id": "p1", "lat": 35.0116, "lng": 135.7681}, {"id": "p2", "lat": 34.9949, "lng": 135.7850}],',
        '  title="路线测试", journey_id="j1", source="C:/photos",',
        '  entry_api="/journal/api/journey/j1/entries",',
        '  route_api="/journal/api/journey/j1/routes/resolve",',
        '  route_preferences_api="/journal/api/journey/j1/route-preferences"',
        '))',
      ].join('\n'),
    ],
    { cwd: rootDir, encoding: 'utf8', env: { ...process.env, PYTHONIOENCODING: 'utf-8' } },
  );
}

function loadRouteHelpers() {
  const html = renderGeneratedMapHtml();
  const scriptMatches = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)];
  assert.ok(scriptMatches.length >= 1, 'generated map HTML should contain inline script');
  const fullScript = scriptMatches[scriptMatches.length - 1][1];
  // 校验整个内联脚本语法无误
  new vm.Script(fullScript);

  const startMarker = '/* ROUTE_HELPERS_START */';
  const endMarker = '/* ROUTE_HELPERS_END */';
  const start = fullScript.indexOf(startMarker);
  const end = fullScript.indexOf(endMarker);
  assert.ok(start !== -1 && end > start, 'route helper markers should exist');

  const snippet = fullScript.slice(start, end) + `
    return {
      ROUTE_MODE_LABELS,
      PHOTO_SCALE_STOPS,
      clusterIntensity,
      photoScaleStyle,
      clusterRadiusForZoom,
      segmentKeyOf,
      normaliseRoutePreferences,
      selectTransitPlan,
      describeTransitPlan,
      transitDisplayLegs,
      requestedSegmentMode,
      segmentWaypointsOf,
      segmentNoteOf,
      segmentStyleOf,
      effectiveStraightStyle,
      buildGreatCircleArc,
      insertWaypointSmart,
      routeCacheKey,
      haversineMeters,
      bearing,
      polylineMidpointAndBearing,
      formatDistance,
      formatDuration,
      providerDisplayName,
      chunkArray,
      summarizeRouteSegments,
      routeSegmentColor,
      railSegmentColor,
      brightenHex,
      computeParallelDisplayCoords,
      slicePolylineByProgress,
      sliceDisplayLegsByProgress,
      smoothRoadCorridorSegments,
      computeSnappedMarkerPositions,
    };
  `;
  return new Function(snippet)();
}

const helpers = loadRouteHelpers();

test('normaliseRoutePreferences validates modes and strips redundant overrides', () => {
  assert.deepEqual(helpers.normaliseRoutePreferences(null), {
    default_mode: 'straight',
    segments: {},
  });
  assert.deepEqual(
    helpers.normaliseRoutePreferences({
      default_mode: 'walking',
      segments: {
        'p1-->p2': 'walking',
        'p2-->p3': 'driving',
        'p4-->p5': 'cycling',
        'p3-->p4': 'invalid',
        'badkey': 'driving',
      },
    }),
    {
      default_mode: 'walking',
      segments: { 'p2-->p3': 'driving', 'p4-->p5': 'cycling' },
    },
  );
  assert.equal(
    helpers.requestedSegmentMode('p2-->p3', { default_mode: 'straight', segments: { 'p2-->p3': 'driving' } }),
    'driving',
  );
  assert.equal(
    helpers.requestedSegmentMode('p1-->p2', { default_mode: 'walking', segments: {} }),
    'walking',
  );
  const withWps = helpers.normaliseRoutePreferences({
    default_mode: 'straight',
    segments: { 'p1-->p2': 'cycling' },
    segment_waypoints: {
      'p1-->p2': [[22.304, 114.170], [22.306, 114.172]],
      'p2-->p3': [[22.309, 114.175]], // p2-->p3 为直线，应自动剔除途经点
    },
  });
  assert.deepEqual(withWps.segment_waypoints, {
    'p1-->p2': [[22.304, 114.17], [22.306, 114.172]],
  });
  assert.deepEqual(helpers.segmentWaypointsOf('p1-->p2', withWps), [[22.304, 114.17], [22.306, 114.172]]);
  // 智能插入：点击靠前半段应插在第 0 位，点击靠后半段应插在后半段，不破坏原顺序
  const fromPt = { lat: 0, lng: 0 };
  const toPt = { lat: 0, lng: 3 };
  const afterMid = helpers.insertWaypointSmart(fromPt, toPt, [[0, 2]], { lat: 0.1, lng: 1 });
  assert.deepEqual(afterMid, [[0.1, 1], [0, 2]]);
  const afterEnd = helpers.insertWaypointSmart(fromPt, toPt, [[0, 1]], { lat: 0.1, lng: 2.2 });
  assert.deepEqual(afterEnd, [[0, 1], [0.1, 2.2]]);
  assert.notEqual(
    helpers.routeCacheKey('p1-->p2', 'cycling', fromPt, toPt, []),
    helpers.routeCacheKey('p1-->p2', 'cycling', fromPt, toPt, [[0.1, 1]]),
  );
});

test('polylineMidpointAndBearing tracks actual curve midpoint and local tangent direction', () => {
  // L 型折线：向北 1 度再向东 1 度（近似等长；总弧长一半落在靠近拐角处，切线沿路径）
  const lShape = [
    [0, 0],
    [1, 0],
    [1, 1],
  ];
  const { midpoint, bearing } = helpers.polylineMidpointAndBearing(lShape);
  // 拐点处总长的一半应紧邻 [1, 0]，绝不是直线弦中点 [0.5, 0.5]
  assert.ok(midpoint[0] > 0.95 && midpoint[1] < 0.05, `expected curve midpoint near corner, got ${midpoint}`);
  assert.ok(bearing < 5 || Math.abs(bearing - 90) < 5, `expected tangent along leg, got ${bearing}`);

  // 直线两段：向东行驶，方位角应接近 90°
  const east = helpers.polylineMidpointAndBearing([[0, 0], [0, 2]]);
  assert.deepEqual(east.midpoint, [0, 1]);
  assert.ok(Math.abs(east.bearing - 90) < 0.1);
});

test('formatting and summarization helpers reflect mixed modes and fallbacks', () => {
  assert.equal(helpers.formatDistance(420), '420 米');
  assert.equal(helpers.formatDistance(1850), '1.85 公里');
  assert.equal(helpers.formatDistance(14250), '14.3 公里');
  assert.equal(helpers.formatDuration(45), '不足 1 分钟');
  assert.equal(helpers.formatDuration(1260), '约 21 分钟');
  assert.equal(helpers.formatDuration(5400), '约 1 小时 30 分');
  assert.equal(helpers.providerDisplayName('amap'), '高德地图');
  assert.equal(helpers.providerDisplayName('osrm'), 'OpenStreetMap 路线');
  assert.deepEqual(helpers.chunkArray([1, 2, 3, 4, 5], 2), [[1, 2], [3, 4], [5]]);

  const summary = helpers.summarizeRouteSegments([
    {
      requestedMode: 'walking',
      straightDistanceM: 900,
      result: { effective_mode: 'walking', status: 'ok', distance_m: 1200, duration_s: 900 },
    },
    {
      requestedMode: 'cycling',
      straightDistanceM: 2200,
      result: { effective_mode: 'cycling', status: 'ok', distance_m: 2600, duration_s: 540 },
    },
    {
      requestedMode: 'driving',
      straightDistanceM: 4000,
      result: { effective_mode: 'driving', status: 'ok', distance_m: 5500, duration_s: 600 },
    },
    {
      requestedMode: 'walking',
      straightDistanceM: 120000,
      result: { effective_mode: 'straight', status: 'fallback', distance_m: 120000, duration_s: null },
    },
  ]);
  assert.equal(summary.totalSegments, 4);
  assert.equal(summary.walkingCount, 1);
  assert.equal(summary.cyclingCount, 1);
  assert.equal(summary.drivingCount, 1);
  assert.equal(summary.straightCount, 1);
  assert.equal(summary.fallbackCount, 1);
  assert.equal(summary.mixed, true);
  assert.equal(summary.totalDistanceM, 129300);
  assert.equal(summary.totalDurationS, 2040);
});

test('unified photo pigment scale deepens smoothly with count and preserves accessible contrast', () => {
  const s1 = helpers.photoScaleStyle(1);
  const s3 = helpers.photoScaleStyle(3);
  const s9 = helpers.photoScaleStyle(9);
  const s25 = helpers.photoScaleStyle(25);
  const s80 = helpers.photoScaleStyle(80);

  assert.equal(s1.t, 0);
  assert.ok(s1.t < s3.t && s3.t < s9.t && s9.t < s25.t && s25.t < s80.t);
  assert.ok(s3.diameter < s9.diameter && s9.diameter < s25.diameter && s25.diameter < s80.diameter);
  assert.equal(s80.diameter, 48);
  // 常见大圆章直径应小于等于对应高缩放聚类合并半径，避免相邻圆章压边
  assert.ok(helpers.photoScaleStyle(19).diameter <= helpers.clusterRadiusForZoom(16));
  assert.ok(helpers.photoScaleStyle(7).diameter <= helpers.clusterRadiusForZoom(19));
  assert.notEqual(s3.bg, s9.bg);
  assert.notEqual(s9.bg, s25.bg);

  // Every count from 1 to 200 must keep crisp foreground contrast (>= 4.0:1, AA+ for bold numerals)
  for (const count of [1, 2, 3, 5, 8, 12, 18, 25, 40, 60, 120, 200]) {
    const style = helpers.photoScaleStyle(count);
    assert.ok(
      style.contrast >= 4.0,
      `count=${count} bg=${style.bg} fg=${style.fg} contrast=${style.contrast.toFixed(2)} too low`,
    );
  }
});

test('clusterRadiusForZoom tightens progressively without a hard cliff and respects Polaroid pin width', () => {
  assert.equal(helpers.clusterRadiusForZoom(6), 84);
  assert.equal(helpers.clusterRadiusForZoom(9), 84);
  assert.equal(helpers.clusterRadiusForZoom(19), 44);
  assert.equal(helpers.clusterRadiusForZoom(20), 44);

  let prev = helpers.clusterRadiusForZoom(9);
  for (let z = 10; z <= 19; z += 1) {
    const cur = helpers.clusterRadiusForZoom(z);
    assert.ok(cur < prev, `expected radius to decrease at zoom ${z}: ${cur} vs ${prev}`);
    assert.ok(cur >= 44, `expected cluster/Polaroid-safe minimum radius at zoom ${z}: ${cur}`);
    prev = cur;
  }
});

test('computeParallelDisplayCoords separates overlapping forward/reverse corridors while preserving endpoints and crossings', () => {
  // 简化 1:1 平面投影（1 单位 = 1px）便于精确验证几何法线偏移
  const proj = (pair) => ({ x: pair[1], y: pair[0] });
  const unproj = (pt) => [pt.y, pt.x];

  // 同廊反向重合：seg0 自西向东 (0,0)->(0,160)，seg1 自东向西 (0,160)->(0,0)
  const seg0 = { index: 0, coords: [[0, 0], [0, 160]] };
  const seg1 = { index: 1, coords: [[0, 160], [0, 0]] };
  const [d0, d1] = helpers.computeParallelDisplayCoords([seg0, seg1], proj, unproj);
  // 首尾端点必须严格锚定原照片坐标
  assert.deepEqual(d0[0], [0, 0]);
  assert.deepEqual(d0[d0.length - 1], [0, 160]);
  assert.deepEqual(d1[0], [0, 160]);
  assert.deepEqual(d1[d1.length - 1], [0, 0]);
  // 中段应沿垂直法线左右并排错开（y 方向相反，总间距约 7.5px）
  const mid0 = d0[Math.floor(d0.length / 2)];
  const mid1 = d1[Math.floor(d1.length / 2)];
  assert.ok(mid0[0] * mid1[0] < 0, `expected opposite sides, got y0=${mid0[0]}, y1=${mid1[0]}`);
  assert.ok(Math.abs(mid0[0] - mid1[0]) >= 5.0, `expected visible separation >=5px, got ${Math.abs(mid0[0] - mid1[0])}`);

  // 十字交叉路段（90 度相交而非并行）不应被误错开
  const horiz = { index: 0, coords: [[80, 0], [80, 160]] };
  const vert = { index: 1, coords: [[0, 80], [160, 80]] };
  const [dh, dv] = helpers.computeParallelDisplayCoords([horiz, vert], proj, unproj);
  assert.deepEqual(dh, horiz.coords);
  assert.deepEqual(dv, vert.coords);

  // 锐角发卡弯（如花园小径急转折返）在弯心处应自动收敛偏移，不得甩出超过 4px 的尖角毛刺
  const hairpinA = { index: 0, coords: [[0, 0], [0, 120], [18, 0]] };
  const hairpinB = { index: 1, coords: [[18, 0], [0, 120], [0, 0]] };
  const [ha] = helpers.computeParallelDisplayCoords([hairpinA, hairpinB], proj, unproj);
  const apex = ha.reduce((best, pt) => (pt[1] > best[1] ? pt : best), ha[0]);
  assert.ok(Math.hypot(apex[0] - 0, apex[1] - 120) < 4.0, `hairpin apex should pinch cleanly, got ${apex}`);
});

test('routeSegmentColor provides distinct chronological light-to-deep progression per mode', () => {
  for (const mode of ['straight', 'walking', 'cycling', 'transit', 'driving']) {
    const early = helpers.routeSegmentColor(mode, 0);
    const mid = helpers.routeSegmentColor(mode, 0.5);
    const late = helpers.routeSegmentColor(mode, 1);
    assert.notEqual(early, mid);
    assert.notEqual(mid, late);
    assert.notEqual(early, late);
    assert.notEqual(helpers.brightenHex(mid, 0.2), mid);
  }
  // 不同交通方式的色系起点不应撞色
  assert.notEqual(helpers.routeSegmentColor('walking', 0.5), helpers.routeSegmentColor('cycling', 0.5));
  assert.notEqual(helpers.routeSegmentColor('cycling', 0.5), helpers.routeSegmentColor('driving', 0.5));

  // 经典炭墨黑白铁道色阶应从浅铁灰平滑加深至深炭黑，且明显区别于松绿公交车与朱红步行
  const r0 = helpers.railSegmentColor(0);
  const r5 = helpers.railSegmentColor(0.5);
  const r1 = helpers.railSegmentColor(1);
  assert.equal(r0, '#4e545c');
  assert.equal(r5, '#30353c');
  assert.equal(r1, '#181c21');
  assert.notEqual(r5, helpers.routeSegmentColor('transit', 0.5));
  assert.notEqual(r5, helpers.routeSegmentColor('walking', 0.5));
});

test('transit preferences omit default and stale choices, while retaining road waypoints', () => {
  const prefs = helpers.normaliseRoutePreferences({
    default_mode: 'transit',
    segments: { 'b-->c': 'walking', 'x-->y': 'driving', 'p-->q': 'transit' },
    segment_waypoints: { 'a-->b': [[1, 2]], 'b-->c': [[3, 4]] },
    segment_plans: {
      'a-->b': 2, 'b-->c': 1, 'c-->d': 0, 'd-->e': -1, 'e-->f': 3,
      'f-->g': '1', 'g-->h': true, 'h-->': 1, 'x-->y': 2, 'p-->q': 1,
    },
  });
  assert.deepEqual(prefs, {
    default_mode: 'transit', segments: { 'b-->c': 'walking', 'x-->y': 'driving' },
    segment_waypoints: { 'b-->c': [[3, 4]] }, segment_plans: { 'a-->b': 2, 'p-->q': 1 },
  });
  assert.deepEqual(helpers.normaliseRoutePreferences({ default_mode: 'transit', segment_plans: { 'a-->b': 0 } }),
    { default_mode: 'transit', segments: {} });
  assert.equal(helpers.providerDisplayName('transitous'), 'Transitous');
  assert.equal(helpers.routeSegmentColor('transit', .5), '#146c56');
});

test('time shading shows visible progression while keeping the five palettes clearly separated', () => {
  const rgb = hex => hex.slice(1).match(/../g).map(part => parseInt(part, 16));
  const gap = (a, b) => Math.hypot(...a.map((value, i) => value - b[i]));
  const palette = Object.keys(helpers.ROUTE_MODE_LABELS).map(mode => {
    const shades = Array.from({length: 11}, (_,i) => helpers.routeSegmentColor(mode, i / 10));
    const steps = shades.map(rgb);
    const extent = gap(steps[0], steps.at(-1));
    assert.ok(extent >= 72 && extent <= 105, mode + ' extent=' + extent);
    assert.ok(steps.slice(1).every((color, i) => color.every((v, c) => v <= steps[i][c])));
    return {mode, extent, mid: steps[5], colors: steps.concat(shades.map(hex => rgb(helpers.brightenHex(hex, .08))))};
  });
  for (const a of palette) for (const b of palette) {
    if (a === b) continue;
    const nearest = Math.min(...a.colors.flatMap(x => b.colors.map(y => gap(x,y))));
    assert.ok(nearest >= 60, a.mode + ' / ' + b.mode + ' nearest=' + nearest);
    assert.ok(gap(a.mid, b.mid) >= 90, a.mode + ' / ' + b.mode + ' mid gap');
  }
});

test('changing plans updates distances, transfer stations and totals without mutating cached choices', () => {
  const plans = [
    { lines: ['5A'], sub_legs: [{ kind:'bus', from_stop:'启德', to_stop:'尖沙咀' }],
      points:[[1, 1], [2, 2]], transfers:0, walking_distance_m:0, distance_m:5400, duration_s:1460 },
    { lines:['TML','KTL'], transfers:1, walking_distance_m:120, distance_m:4900, duration_s:960,
      points:[[1, 1], [1.8, 1.6], [2, 2]],
      sub_legs:[{kind:'walk'}, {kind:'subway',from_stop:'启德',to_stop:'何文田'},
                {kind:'walk'}, {kind:'subway',from_stop:'何文田',to_stop:'油麻地'}] },
  ];
  const cached = { effective_mode:'transit', selected_plan:0, status:'ok', plans };
  const chosen = helpers.selectTransitPlan(cached, 1);
  assert.equal(cached.selected_plan, 0);
  assert.deepEqual(chosen.points, plans[1].points);
  assert.equal(helpers.selectTransitPlan(chosen, 2).selected_plan, 0);
  assert.deepEqual(helpers.describeTransitPlan(plans[1]), {
    type:'地铁', lines:'TML → KTL', stops:'启德 → 何文田 → 油麻地',
    duration:'约 16 分钟', transfer:'换乘 1 次', distance:'4.90 公里', walking:'步行 120 米',
  });
  const summary = helpers.summarizeRouteSegments([{ requestedMode:'transit', result:chosen }]);
  assert.equal(summary.transitCount, 1);
  assert.equal(summary.totalDistanceM, 4900);
  assert.equal(summary.totalDurationS, 960);
});

test('transit interchange stays on the rendered parallel lane after line densification', () => {
  const a = [0, 0], b = [0, 64], c = [0, 168];
  const refs = [];
  const [lane] = helpers.computeParallelDisplayCoords([
    {index:0, requestedMode:'transit', coords:[a,b,c]}, {index:1, coords:[c,b,a]},
  ], p => ({x:p[1],y:p[0]}), p => [p.y,p.x], refs);
  const result = {effective_mode:'transit', selected_plan:0, plans:[{
    sub_legs:[{kind:'walk',points:[a,b]}, {kind:'rail',points:[b,c]}],
  }]};
  const [walk, ride] = helpers.transitDisplayLegs(result, lane, refs[0]);
  assert.deepEqual(walk.coords.at(-1), ride.coords[0]);
  assert.equal(ride.coords[0][1], 64);
  assert.notEqual(ride.coords[0][0], 0);
  assert.deepEqual([...walk.coords, ...ride.coords.slice(1)], lane);
});

test('slicePolylineByProgress and sliceDisplayLegsByProgress reveal paths proportionally', () => {
  const line = [[0, 0], [0, 10], [0, 20]];
  assert.deepEqual(helpers.slicePolylineByProgress(line, 1), line);
  const half = helpers.slicePolylineByProgress(line, 0.5);
  assert.equal(half.length, 2);
  assert.deepEqual(half[0], [0, 0]);
  assert.ok(Math.abs(half[1][1] - 10) < 1e-6);

  const quarter = helpers.slicePolylineByProgress(line, 0.25);
  assert.equal(quarter.length, 2);
  assert.ok(Math.abs(quarter[1][1] - 5) < 1e-6);

  const legs = [
    { leg: { kind: 'walk' }, coords: [[0, 0], [0, 10]] },
    { leg: { kind: 'rail' }, coords: [[0, 10], [0, 30]] },
  ];
  // Total length = 30. At progress 0.5 (target 15), full walk leg (10) + 1/4 of rail leg (to 15)
  const midLegs = helpers.sliceDisplayLegsByProgress(legs, 0.5);
  assert.equal(midLegs.length, 2);
  assert.deepEqual(midLegs[0].coords, [[0, 0], [0, 10]]);
  assert.ok(Math.abs(midLegs[1].coords.at(-1)[1] - 15) < 1e-6);
  // At progress 0.2 (target 6), still inside walk leg
  const earlyLegs = helpers.sliceDisplayLegsByProgress(legs, 0.2);
  assert.equal(earlyLegs.length, 1);
  assert.equal(earlyLegs[0].leg.kind, 'walk');
  assert.ok(Math.abs(earlyLegs[0].coords.at(-1)[1] - 6) < 1e-6);
});

test('normaliseRoutePreferences preserves segment_notes and maps google provider name', () => {
  const prefs = helpers.normaliseRoutePreferences({
    default_mode: 'walking',
    segments: { 'p1-->p2': 'straight' },
    segment_notes: {
      'p1-->p2': '  箱根海贼船  \n  芦之湖  ',
      'p2-->p3': '   ',
      'badkey': 'ignored',
    },
  });
  assert.deepEqual(prefs.segment_notes, { 'p1-->p2': '箱根海贼船 芦之湖' });
  assert.equal(helpers.segmentNoteOf('p1-->p2', prefs), '箱根海贼船 芦之湖');
  assert.equal(helpers.segmentNoteOf('p2-->p3', prefs), '');
  assert.equal(helpers.providerDisplayName('google'), 'Google 地图公交');
});

test('effectiveStraightStyle and buildGreatCircleArc classify flights/ferries and build smooth arcs', () => {
  const prefs = helpers.normaliseRoutePreferences({
    default_mode: 'walking',
    segments: { 'a-->b': 'straight', 'c-->d': 'straight', 'e-->f': 'straight' },
    segment_styles: { 'c-->d': 'ferry', 'x-->y': 'flight' },
  });
  // x-->y 不是 straight 模式，应被清理；transit 下的 bus_road 样式及其途经点应保留
  assert.deepEqual(prefs.segment_styles, { 'c-->d': 'ferry' });
  const busPrefs = helpers.normaliseRoutePreferences({
    default_mode: 'walking',
    segments: { 'k1-->k2': 'transit' },
    segment_styles: { 'k1-->k2': 'bus_road' },
    segment_waypoints: { 'k1-->k2': [[34.812, 138.934]] },
  });
  assert.deepEqual(busPrefs.segment_styles, { 'k1-->k2': 'bus_road' });
  assert.deepEqual(busPrefs.segment_waypoints, { 'k1-->k2': [[34.812, 138.934]] });
  assert.equal(helpers.providerDisplayName('bus_road'), '公路贴合（公交车）');
  assert.equal(helpers.effectiveStraightStyle('a-->b', 2884000, '', prefs), 'flight');
  assert.equal(helpers.effectiveStraightStyle('c-->d', 3600, '', prefs), 'ferry');
  assert.equal(helpers.effectiveStraightStyle('e-->f', 500, '箱根海贼船', prefs), 'ferry');
  assert.equal(helpers.effectiveStraightStyle('e-->f', 500, 'CZ385 航班', prefs), 'flight');
  assert.equal(helpers.effectiveStraightStyle('e-->f', 500, '箱根空中缆车', prefs), 'direct');

  const gzh = { lat: 23.3826, lng: 113.2999 };
  const hnd = { lat: 35.5491, lng: 139.7742 };
  const arc = helpers.buildGreatCircleArc(gzh, hnd, 32);
  assert.equal(arc.length, 33);
  assert.deepEqual(arc[0], [gzh.lat, gzh.lng]);
  assert.deepEqual(arc.at(-1), [hnd.lat, hnd.lng]);
  // 弧顶应向北优雅拱起高于简单中点纬度
  const midLat = (gzh.lat + hnd.lat) / 2;
  assert.ok(arc[16][0] > midLat + 1.0, 'flight arc should arch visibly above chord midpoint');
});

test('smoothRoadCorridorSegments trims GPS-drift road overshoots and hides stationary zigzag micro-hops', () => {
  // 模拟旧天城隧道南口：#642 出隧道首点漂移过冲 21m，随后短距回跳至路网上的 #646，
  // #646 又略过冲 #652 约 11m，平滑后应形成单向贴路连续线且折叠全部往返毛刺
  const segments = [
    {
      index: 0,
      key: 'p642-->p643',
      requestedMode: 'walking',
      from: { lat: 34.832206, lng: 138.932861 },
      to: { lat: 34.829631, lng: 138.937089 },
      result: { status: 'ok', effective_mode: 'walking', distance_m: 486 },
      coords: [
        [34.83217, 138.93288],
        [34.82965, 138.93677],
        [34.82952, 138.93693], // 过冲约 21m
      ],
      waypoints: [],
      note: '',
    },
    {
      index: 1,
      key: 'p643-->p646',
      requestedMode: 'walking',
      from: { lat: 34.829631, lng: 138.937089 },
      to: { lat: 34.829675, lng: 138.936753 },
      result: { status: 'short_distance', effective_mode: 'straight', distance_m: 22.5 },
      coords: [
        [34.829631, 138.937089],
        [34.829675, 138.936753],
      ],
      waypoints: [],
      note: '',
    },
    {
      index: 2,
      key: 'p646-->p647',
      requestedMode: 'walking',
      from: { lat: 34.829675, lng: 138.936753 },
      to: { lat: 34.829342, lng: 138.936967 },
      result: { status: 'ok', effective_mode: 'walking', distance_m: 40 },
      coords: [
        [34.82965, 138.93677],
        [34.82945, 138.93701],
        [34.82938, 138.93709], // 过冲约 11m
      ],
      waypoints: [],
      note: '',
    },
    {
      index: 3,
      key: 'p647-->p652',
      requestedMode: 'walking',
      from: { lat: 34.829342, lng: 138.936967 },
      to: { lat: 34.829433, lng: 138.936967 },
      result: { status: 'short_distance', effective_mode: 'straight', distance_m: 10 },
      coords: [
        [34.829342, 138.936967],
        [34.829433, 138.936967],
      ],
      waypoints: [],
      note: '',
    },
    {
      index: 4,
      key: 'p652-->p653',
      requestedMode: 'walking',
      from: { lat: 34.829433, lng: 138.936967 },
      to: { lat: 34.825711, lng: 138.938264 },
      result: { status: 'ok', effective_mode: 'walking', distance_m: 879 },
      coords: [
        [34.82945, 138.93701],
        [34.82880, 138.93805],
        [34.82571, 138.93826],
      ],
      waypoints: [],
      note: '',
    },
  ];

  helpers.smoothRoadCorridorSegments(segments);
  // 两个过冲微段均被收拢隐藏，且三段主路首尾严丝合缝衔接
  assert.equal(segments[1].hiddenJitter, true);
  assert.equal(segments[3].hiddenJitter, true);
  assert.equal(segments[0].hiddenJitter, false);
  assert.equal(segments[2].hiddenJitter, false);
  assert.equal(segments[4].hiddenJitter, false);
  assert.ok(helpers.haversineMeters(
    { lat: segments[0].coords.at(-1)[0], lng: segments[0].coords.at(-1)[1] },
    { lat: segments[2].coords[0][0], lng: segments[2].coords[0][1] },
  ) < 0.5, '#642 end should meet #646 start seamlessly on the road');
  assert.ok(helpers.haversineMeters(
    { lat: segments[2].coords.at(-1)[0], lng: segments[2].coords.at(-1)[1] },
    { lat: segments[4].coords[0][0], lng: segments[4].coords[0][1] },
  ) < 0.5, '#646 end should meet #652 start seamlessly on the road');

  // 展示层弱磁吸上路：漂移 <= 30m 的沿路照片（如 654 偏 19m、4张偏 12m）应轻吸到对应道路投影点，
  // 原始 EXIF 对象不变；超过 30m 的点、手记点、以及切回直线的路段都不应被吸附
  const routePts = [
    { id: 'p642', lat: 34.832206, lng: 138.932861, kind: 'photo' },
    { id: 'p643', lat: 34.829631, lng: 138.937089, kind: 'photo' }, // 距旧道约 19m
    { id: 'p646', lat: 34.829675, lng: 138.936753, kind: 'photo' }, // 距旧道约 4m
    { id: 'p647', lat: 34.829342, lng: 138.936967, kind: 'photo' }, // 距旧道约 12m
    { id: 'p652', lat: 34.829433, lng: 138.936967, kind: 'photo' },
    { id: 'p653', lat: 34.825711, lng: 138.938264, kind: 'photo' },
  ];
  const snapped = helpers.computeSnappedMarkerPositions(routePts, segments, 30.0);
  assert.ok(snapped.has('p643'), '19m off-road photo should magnetically snap onto road display');
  assert.ok(snapped.has('p647'), '12m off-road photo should magnetically snap onto road display');
  assert.equal(routePts[1].lat, 34.829631, 'raw EXIF latitude must never be mutated');
  const dist643 = helpers.haversineMeters(
    { lat: routePts[1].lat, lng: routePts[1].lng },
    { lat: snapped.get('p643')[0], lng: snapped.get('p643')[1] },
  );
  assert.ok(dist643 > 10 && dist643 <= 30, 'snapped offset should match actual ~19m road projection');

  // 切回直线后不再吸附，图钉自然复原回原始 EXIF 位置
  const straightOnly = segments.map((s) => ({
    ...s,
    requestedMode: 'straight',
    result: { status: 'straight', effective_mode: 'straight', distance_m: 100 },
  }));
  assert.equal(helpers.computeSnappedMarkerPositions(routePts, straightOnly, 30.0).size, 0);
});
