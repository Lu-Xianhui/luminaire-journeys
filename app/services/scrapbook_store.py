"""Versioned, atomic scrapbook storage, independent of the read-only photo library."""
from __future__ import annotations
import copy
import hashlib
import json
import math
import os
import re
import shutil
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from app.services.scrapbook_materials import MATERIAL_IDS, PAPERS, RULINGS

PAGE_WIDTH, PAGE_HEIGHT = 960, 1280
MAX_DOCUMENT_BYTES = 4 * 1024 * 1024
MAX_PAGES, MAX_ITEMS = 500, 6000
_ID = re.compile(r'^[A-Za-z0-9_-]{1,64}$')
_COLOR = re.compile(r'^#[0-9a-fA-F]{6}$')
_HASH = re.compile(r'^[0-9a-f]{64}$')
_lock = threading.RLock()


class ScrapbookValidationError(ValueError):
    pass


class ScrapbookConflict(Exception):
    def __init__(self, revision):
        self.revision = revision
        super().__init__('手账已在另一个窗口更新，请先重新载入。')


def document_path(data_dir: Path, source: Path, journey_id: str) -> Path:
    # A renamed display title must not change identity. Different libraries may
    # legitimately contain the same journey id; they never share a document.
    identity = os.path.normcase(str(source.resolve())) + '\0' + journey_id
    key = hashlib.sha256(identity.encode('utf-8')).hexdigest()
    return Path(data_dir) / 'scrapbooks' / (key + '.json')


def blank_document(title: str) -> dict:
    return dict(version=1, revision=0, title=title[:120], view='book',
                pages=[dict(id=uuid.uuid4().hex, paper='ivory', ruling='blank', items=[])])


def _number(value, lower, upper, field):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ScrapbookValidationError(f'{field} 不是有效数字')
    if not lower <= value <= upper:
        raise ScrapbookValidationError(f'{field} 超出可用范围')
    return round(float(value), 3)


def _identifier(value, field='标识'):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ScrapbookValidationError(f'{field} 无效')
    return value


def _text(value, maximum, field):
    if not isinstance(value, str) or len(value) > maximum:
        raise ScrapbookValidationError(f'{field} 太长或格式不正确')
    return value


def validate_document(raw: dict) -> dict:
    if not isinstance(raw, dict) or raw.get('version') != 1:
        raise ScrapbookValidationError('手账版本或格式不正确')
    revision = raw.get('revision')
    if type(revision) is not int or not 0 <= revision <= 2**53 - 1:
        raise ScrapbookValidationError('手账版本号不正确')
    title = _text(raw.get('title', ''), 120, '手账标题').strip()
    if not title:
        raise ScrapbookValidationError('请保留一个手账标题')
    view = raw.get('view', 'book')
    if view not in ('book', 'scroll'):
        raise ScrapbookValidationError('浏览方式不正确')
    pages = raw.get('pages')
    if not isinstance(pages, list) or not 1 <= len(pages) <= MAX_PAGES:
        raise ScrapbookValidationError(f'手账需要保留 1 至 {MAX_PAGES} 页')
    cleaned, page_ids, item_ids = [], set(), set()
    for page in pages:
        if not isinstance(page, dict):
            raise ScrapbookValidationError('纸页格式不正确')
        pid = _identifier(page.get('id'), '纸页标识')
        if pid in page_ids:
            raise ScrapbookValidationError('出现重复的纸页')
        page_ids.add(pid)
        paper = page.get('paper', 'ivory')
        if paper not in PAPERS:
            raise ScrapbookValidationError('纸张类型不存在')
        default_ruling = 'grid' if paper == 'grid' else 'blank'
        ruling = page.get('ruling', default_ruling)
        if ruling not in RULINGS:
            raise ScrapbookValidationError('纸面格线类型不存在')
        items = page.get('items')
        if not isinstance(items, list):
            raise ScrapbookValidationError('纸页内容不正确')
        normalized = []
        for item in items:
            if not isinstance(item, dict):
                raise ScrapbookValidationError('贴片格式不正确')
            iid = _identifier(item.get('id'), '贴片标识')
            if iid in item_ids or len(item_ids) >= MAX_ITEMS:
                raise ScrapbookValidationError('贴片标识重复或手账内容过多')
            item_ids.add(iid)
            kind = item.get('kind')
            if kind not in ('photo', 'note', 'sticker', 'map'):
                raise ScrapbookValidationError('贴片类型不支持')
            clean = dict(id=iid, kind=kind,
                         x=_number(item.get('x'), -400, PAGE_WIDTH, '横向位置'),
                         y=_number(item.get('y'), -400, PAGE_HEIGHT, '纵向位置'),
                         w=_number(item.get('w'), 24, 1900, '宽度'),
                         h=_number(item.get('h'), 24, 1900, '高度'),
                         rotation=_number(item.get('rotation', 0), -180, 180, '角度'),
                         opacity=_number(item.get('opacity', 1), .15, 1, '透明度'),
                         locked=bool(item.get('locked', False)))
            if kind == 'sticker':
                asset = item.get('asset_id')
                if asset not in MATERIAL_IDS:
                    raise ScrapbookValidationError('装饰素材不存在')
                clean['asset_id'] = asset
            elif kind == 'note':
                clean['text'] = _text(item.get('text', ''), 10000, '笔记')
                clean['font'] = item.get('font', 'body')
                clean['align'] = item.get('align', 'left')
                clean['background'] = item.get('background', 'none')
                if clean['font'] not in ('body','brush','script') or clean['align'] not in ('left','center','right') or clean['background'] not in ('none','cream','pink','blue'):
                    raise ScrapbookValidationError('笔记样式不支持')
                clean['font_size'] = _number(item.get('font_size', 30), 16, 120, '字号')
                color = item.get('color', '#3c4037')
                if not isinstance(color, str) or not _COLOR.fullmatch(color):
                    raise ScrapbookValidationError('文字颜色不正确')
                clean['color'] = color
            else:
                clean['entry_id'] = _identifier(item.get('entry_id'), '照片或地点标识')
                clean['caption'] = _text(item.get('caption', ''), 300, '贴片标题')
                if kind == 'photo':
                    clean['frame'] = item.get('frame', 'paper')
                    clean['fit'] = item.get('fit', 'cover')
                    if clean['frame'] not in ('paper','plain','polaroid') or clean['fit'] not in ('cover','contain'):
                        raise ScrapbookValidationError('相片样式不支持')
                else:
                    map_id = item.get('map_id')
                    if not isinstance(map_id, str) or not _HASH.fullmatch(map_id):
                        raise ScrapbookValidationError('地图贴片不存在')
                    clean['map_id'] = map_id
                    clean['zoom'] = _number(item.get('zoom', 12), 3, 17, '地图比例')
            normalized.append(clean)
        cleaned.append(dict(id=pid, paper=paper, ruling=ruling, items=normalized))
    result = dict(version=1, revision=revision, title=title, view=view, pages=cleaned)
    if isinstance(raw.get('updated_at'), str):
        result['updated_at'] = raw['updated_at'][:80]
    return result


def _read(path):
    if path.stat().st_size > MAX_DOCUMENT_BYTES:
        raise ScrapbookValidationError('手账文件超出读取预算')
    with path.open('r', encoding='utf-8') as handle:
        return validate_document(json.load(handle))


def _atomic_write(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        with temporary.open('w', encoding='utf-8') as handle:
            json.dump(document, handle, ensure_ascii=False, separators=(',', ':'))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def load_document(path: Path, title: str) -> tuple[dict, str]:
    with _lock:
        if not path.exists():
            return blank_document(title), ''
        try:
            return _read(path), ''
        except (ValueError, UnicodeError) as error:
            # Permission / hardware errors must not turn into an empty book.
            corrupt = path.with_name(path.stem + '.damaged-' + uuid.uuid4().hex + '.json')
            shutil.copy2(path, corrupt)
            backup = path.with_suffix('.json.bak')
            if backup.exists():
                try:
                    recovered = _read(backup)
                    # The damaged primary was normally one revision ahead of
                    # this backup. Advance past both so a stale tab conflicts.
                    recovered['revision'] += 2
                    _atomic_write(path, recovered)
                    return recovered, '已保留损坏文件，并从上一次完整保存恢复手账。'
                except (ValueError, UnicodeError):
                    pass
            # Preserve the original corrupt file in the separate damaged copy.
            recovered = blank_document(title)
            _atomic_write(path, recovered)
            return recovered, '原手账文件无法读取，已单独保留备份；当前打开一张空白纸。'


def save_document(path: Path, raw: dict, title: str) -> dict:
    clean = validate_document(raw)
    encoded = json.dumps(clean, ensure_ascii=False).encode('utf-8')
    if len(encoded) > MAX_DOCUMENT_BYTES:
        raise ScrapbookValidationError('手账内容过大，请分成多本保存')
    with _lock:
        current, warning = load_document(path, title)
        if warning:
            raise ScrapbookConflict(current['revision'])
        if clean['revision'] != current['revision']:
            raise ScrapbookConflict(current['revision'])
        clean['revision'] += 1
        clean['updated_at'] = datetime.now(timezone.utc).isoformat()
        if path.exists():
            shutil.copy2(path, path.with_suffix('.json.bak'))
        _atomic_write(path, clean)
        return copy.deepcopy(clean)
