"""Small, explicit user-requested map snapshots; no background tile prefetch."""
from __future__ import annotations
import hashlib
import json
import math
import os
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path

import requests
from PIL import Image, ImageDraw

WIDTH, HEIGHT = 600, 360
TTL = 7 * 24 * 3600
MAP_ID = re.compile(r'^[0-9a-f]{64}$')


class MapSnapshotError(ValueError):
    pass


def world_pixel(lat, lng, zoom):
    lat = max(-85.05112878, min(85.05112878, lat))
    size = 256 * (2 ** zoom)
    sine = math.sin(math.radians(lat))
    return (lng + 180) / 360 * size, (0.5 - math.log((1+sine)/(1-sine)) / (4*math.pi)) * size


def _write_bytes(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        temporary.write_bytes(data)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _tile(cache, z, x, y, referer):
    count = 2 ** z
    x %= count
    if not 0 <= y < count:
        return Image.new('RGB', (256,256), '#e8e8e3')
    path = cache / f'{z}-{x}-{y}.png'
    cached = None
    if path.exists():
        try:
            with Image.open(path) as tile:
                if tile.size == (256,256): cached = tile.convert('RGB')
        except (OSError, ValueError):
            pass
    if cached is not None and time.time() - path.stat().st_mtime < TTL:
        return cached
    metadata_path = path.with_suffix('.meta.json')
    metadata = {}
    try:
        metadata = json.loads(metadata_path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        pass
    headers = {'User-Agent':'LuminaireJourneys-Scrapbook/1.0 (interactive personal travel journal)', 'Referer':referer}
    if metadata.get('etag') and cached is not None: headers['If-None-Match'] = metadata['etag']
    try:
        with requests.get(f'https://tile.openstreetmap.org/{z}/{x}/{y}.png', headers=headers, timeout=(4,8), stream=True) as response:
            if response.status_code == 304 and cached is not None:
                os.utime(path, None)
                return cached.copy()
            response.raise_for_status()
            pieces, total = [], 0
            for chunk in response.iter_content(65536):
                total += len(chunk)
                if total > 2 * 1024 * 1024: raise MapSnapshotError('底图响应过大')
                pieces.append(chunk)
            content = b''.join(pieces)
            with Image.open(BytesIO(content)) as tile:
                if tile.size != (256,256): raise MapSnapshotError('底图尺寸不正确')
                image = tile.convert('RGB')
            _write_bytes(path, content)
            _write_bytes(metadata_path, json.dumps({'etag':response.headers.get('ETag','')}).encode('utf-8'))
            return image
    finally:
        if cached is not None: cached.close()


def create_snapshot(data_dir: Path, lat, lng, zoom, referer='http://127.0.0.1:5000/') -> dict:
    if isinstance(lat, bool) or isinstance(lng, bool) or not isinstance(lat,(int,float)) or not isinstance(lng,(int,float)) or not math.isfinite(lat) or not math.isfinite(lng) or not -90 <= lat <= 90 or not -180 <= lng <= 180:
        raise MapSnapshotError('这个地点没有可用坐标')
    if type(zoom) is not int or not 3 <= zoom <= 17:
        raise MapSnapshotError('地图比例应在 3 至 17 之间')
    if abs(lat) > 85.05112878:
        raise MapSnapshotError('这个地点超出了当前底图的纬度范围。')
    descriptor = json.dumps([round(lat,7),round(lng,7),zoom,WIDTH,HEIGHT,'osm-1'],separators=(',',':'))
    key = hashlib.sha256(descriptor.encode()).hexdigest()
    folder = Path(data_dir) / 'scrapbooks' / 'maps'
    path = folder / (key + '.png')
    if path.exists(): return dict(id=key, zoom=zoom, width=WIDTH, height=HEIGHT)
    center_x, center_y = world_pixel(lat,lng,zoom)
    left, top = int(center_x-WIDTH/2), int(center_y-HEIGHT/2)
    coordinates = [(x,y) for y in range(top//256,(top+HEIGHT-1)//256+1) for x in range(left//256,(left+WIDTH-1)//256+1)]
    canvas = Image.new('RGB',(WIDTH,HEIGHT),'#e8e8e3')
    def fetch(pair):
        return pair, _tile(folder/'tile-cache',zoom,*pair,referer)
    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            for (x,y), tile in pool.map(fetch,coordinates):
                canvas.paste(tile,(x*256-left,y*256-top))
                tile.close()
        draw = ImageDraw.Draw(canvas)
        px, py = round(center_x-left), round(center_y-top)
        draw.ellipse((px-16,py-32,px+16,py),fill='#963f39',outline='white',width=2)
        draw.polygon([(px-12,py-10),(px+12,py-10),(px,py+9)],fill='#963f39')
        draw.ellipse((px-5,py-22,px+5,py-12),fill='white')
        credit = '(c) OpenStreetMap contributors'
        draw.rectangle((WIDTH-205,HEIGHT-19,WIDTH,HEIGHT),fill='white')
        draw.text((WIDTH-201,HEIGHT-16),credit,fill='#303630')
        output = BytesIO()
        canvas.save(output,format='PNG')
        _write_bytes(path,output.getvalue())
    except (requests.RequestException,OSError,ValueError) as error:
        raise MapSnapshotError('底图暂时无法加载，请联网后重试；已有手账仍可编辑。') from error
    finally:
        canvas.close()
    return dict(id=key,zoom=zoom,width=WIDTH,height=HEIGHT)
