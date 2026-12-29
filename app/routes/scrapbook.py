"""Travel scrapbooks: existing journey sources, independent persistent layouts."""
from __future__ import annotations
import logging
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit
from flask import Blueprint, abort, current_app, jsonify, render_template, request, send_file, url_for
from app.services.i18n import t
from app.services.index_manager import get_entry, get_journey, list_journeys
from app.services.library_state import choose_source, remember_source, valid_recent_sources
from app.services.scrapbook_materials import MATERIALS
from app.services.scrapbook_maps import MAP_ID, MapSnapshotError, create_snapshot
from app.services.scrapbook_store import (MAX_DOCUMENT_BYTES, ScrapbookConflict, ScrapbookValidationError, document_path, load_document, save_document)

scrapbook_bp = Blueprint('scrapbook', __name__)
logger = logging.getLogger(__name__)

def _loopback(host):
    if host == 'localhost': return True
    try: return ip_address(host or '').is_loopback
    except ValueError: return False

@scrapbook_bp.before_request
def local_mutations_only():
    if not _loopback(request.remote_addr) or not _loopback(urlsplit(request.host_url).hostname):
        return jsonify(error=t('error.scrapbook_local_only')), 403
    if request.method in ('GET','HEAD','OPTIONS'): return None
    origin = request.headers.get('Origin')
    if (origin and origin.rstrip('/') != request.host_url.rstrip('/')) or request.headers.get('Sec-Fetch-Site') == 'cross-site':
        return jsonify(error=t('error.scrapbook_origin')), 403
    if request.content_length and request.content_length > MAX_DOCUMENT_BYTES:
        return jsonify(error=t('error.scrapbook_too_large')), 413

def _source(required=True):
    source = choose_source(Path(current_app.config['LIBRARY_STATE_FILE']), request.args.get('source'))
    if source is None and (required or 'source' in request.args): abort(400, description=t('error.scrapbook_no_source'))
    return source

def _context(journey_id):
    source = _source()
    journey = get_journey(source, journey_id)
    if journey is None: abort(404, description=t('error.scrapbook_no_journey'))
    return source, journey, document_path(Path(current_app.config['DATA_DIR']), source, journey_id)

def _materials():
    return [{**item, 'label': t(f"scrapbook.material.{item['id']}"), 'url':url_for('static',filename=item['atlas'])} for item in MATERIALS]

def _body():
    raw = request.get_json(silent=True)
    if not isinstance(raw, dict): raise ScrapbookValidationError(t('error.scrapbook_bad_body'))
    return raw

@scrapbook_bp.route('/')
def home():
    source = _source(required=False)
    journeys = list_journeys(source) if source else []
    cards = []
    for journey in journeys:
        path = document_path(Path(current_app.config['DATA_DIR']), source, journey['id'])
        cover = next((entry for entry in journey.get('photos',[]) if entry.get('path')), None)
        cards.append(dict(journey=journey, saved=path.exists(), cover=cover))
    return render_template('scrapbook/index.html', cards=cards, source_root=str(source) if source else '', recent_sources=valid_recent_sources(Path(current_app.config['LIBRARY_STATE_FILE'])))

@scrapbook_bp.route('/journey/<journey_id>')
def editor(journey_id):
    source, journey, path = _context(journey_id)
    remember_source(Path(current_app.config['LIBRARY_STATE_FILE']), source)
    document, warning = load_document(path, journey['name'])
    entries = []
    for entry in journey.get('photos',[]):
        caption = entry.get('caption') or ''
        entries.append(dict(id=entry['id'], kind=entry.get('kind','photo'), timestamp=entry.get('timestamp'), caption=caption[:2000], full_caption=len(caption)>2000, lat=entry.get('lat'), lng=entry.get('lng'), has_photo=bool(entry.get('path')), filename=Path(entry.get('path') or '').name))
    source_text = str(source)
    bootstrap = dict(document=document, document_key=path.stem, warning=warning, entries=entries, materials=_materials(), journey_id=journey_id, journey_title=journey['name'],
        save_url=url_for('scrapbook.document', journey_id=journey_id, source=source_text),
        map_create_url=url_for('scrapbook.map_stamp', journey_id=journey_id, source=source_text),
        map_url_pattern=url_for('scrapbook.map_image',map_id='__MAP__'),
        entry_url_pattern=url_for('scrapbook.entry_detail',journey_id=journey_id,entry_id='__ENTRY__',source=source_text),
        photo_url_pattern=url_for('journal.journey_photo',journey_id=journey_id,entry_id='__ENTRY__',source=source_text,variant='thumb'),
        preview_url_pattern=url_for('journal.journey_photo',journey_id=journey_id,entry_id='__ENTRY__',source=source_text,variant='preview'))
    response = current_app.make_response(render_template('scrapbook/editor.html',journey=journey,source_root=source_text,bootstrap=bootstrap))
    response.headers['Cache-Control'] = 'private, no-store'
    return response

@scrapbook_bp.route('/api/journey/<journey_id>/document', methods=['GET','PUT'])
def document(journey_id):
    source, journey, path = _context(journey_id)
    try:
        if request.method == 'GET':
            book, warning = load_document(path,journey['name'])
            response = jsonify(document=book,warning=warning)
        else:
            book = save_document(path,_body(),journey['name'])
            response = jsonify(revision=book['revision'],updated_at=book['updated_at'])
        response.headers['Cache-Control'] = 'private, no-store'
        return response
    except ScrapbookConflict as error:
        return jsonify(error=str(error),revision=error.revision,conflict=True),409
    except OSError:
        logger.exception('手账文件读写失败')
        return jsonify(error=t('error.scrapbook_io')),503

@scrapbook_bp.route('/api/journey/<journey_id>/entry/<entry_id>')
def entry_detail(journey_id, entry_id):
    source, journey, path = _context(journey_id)
    entry = get_entry(source,journey_id,entry_id)
    if not entry: abort(404)
    return jsonify(caption=entry.get('caption') or '')

@scrapbook_bp.route('/api/journey/<journey_id>/map-stamp', methods=['POST'])
def map_stamp(journey_id):
    source, journey, path = _context(journey_id)
    data = _body()
    entry = next((e for e in journey.get('photos',[]) if e['id']==data.get('entry_id')),None)
    if not entry: return jsonify(error=t('error.scrapbook_no_place')),404
    try:
        snapshot = create_snapshot(Path(current_app.config['DATA_DIR']),entry.get('lat'),entry.get('lng'),data.get('zoom',12),referer=request.host_url)
    except MapSnapshotError as error:
        return jsonify(error=str(error)),422
    return jsonify(**snapshot,url=url_for('scrapbook.map_image',map_id=snapshot['id']),entry_id=entry['id'])

@scrapbook_bp.route('/maps/<map_id>.png')
def map_image(map_id):
    if not MAP_ID.fullmatch(map_id): abort(404)
    path = Path(current_app.config['DATA_DIR'])/'scrapbooks'/'maps'/(map_id+'.png')
    if not path.is_file(): abort(404)
    response = send_file(path,mimetype='image/png',conditional=True,max_age=86400)
    response.headers['Cache-Control'] = 'private, max-age=86400'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response

@scrapbook_bp.errorhandler(ScrapbookValidationError)
def validation_error(error):
    return jsonify(error=str(error)),400
