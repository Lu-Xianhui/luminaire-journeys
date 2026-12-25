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
    { cwd: rootDir, encoding: 'utf8' },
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
      segmentKeyOf,
      normaliseRoutePreferences,
      requestedSegmentMode,
      routeCacheKey,
      haversineMeters,
      bearing,
      polylineMidpointAndBearing,
      formatDistance,
      formatDuration,
      providerDisplayName,
      chunkArray,
      summarizeRouteSegments,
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
        'p3-->p4': 'invalid',
        'badkey': 'driving',
      },
    }),
    {
      default_mode: 'walking',
      segments: { 'p2-->p3': 'driving' },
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
  assert.equal(summary.totalSegments, 3);
  assert.equal(summary.walkingCount, 1);
  assert.equal(summary.drivingCount, 1);
  assert.equal(summary.straightCount, 1);
  assert.equal(summary.fallbackCount, 1);
  assert.equal(summary.mixed, true);
  assert.equal(summary.totalDistanceM, 126700);
  assert.equal(summary.totalDurationS, 1500);
});
