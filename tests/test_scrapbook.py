from copy import deepcopy
from io import BytesIO
import json
import os
from pathlib import Path
from urllib.parse import urlencode

import pytest
from PIL import Image
import requests

from app.services.index_manager import add_journey, load_index
from app.services.library_state import remember_source
from app.services.scrapbook_store import (blank_document,document_path,load_document,save_document,validate_document,ScrapbookConflict,ScrapbookValidationError)
from app.services import scrapbook_maps


def note(**changes):
    return dict(id='note-one',kind='note',x=120,y=180,w=400,h=200,rotation=-3,opacity=.9,locked=False,
                text='把今天留在这里。',font='brush',font_size=30,color='#3c4037',align='left',background='none',**changes)


@pytest.fixture
def journey_book(app,tmp_path):
    source=tmp_path/'photos';source.mkdir()
    Image.new('RGB',(80,60),'#8eaa99').save(source/'sample.jpg')
    jid=add_journey(source,'春日旅行',[dict(path='sample.jpg',lat=48.8566,lng=2.3522,timestamp='2026-10-20T10:30:00',caption='原始注记')])
    remember_source(Path(app.config['LIBRARY_STATE_FILE']),source)
    return source,jid,load_index(source)['journeys'][0]['photos'][0]['id']


def endpoint(jid,source,suffix='document'):
    return f'/scrapbook/api/journey/{jid}/{suffix}?'+urlencode({'source':str(source)})


def test_new_book_does_not_write_to_library_or_disk(tmp_path):
    path=document_path(tmp_path/'data',tmp_path/'photos','journey')
    book,warning=load_document(path,'旅行')
    assert not path.exists() and not warning and book['revision']==0
    assert len(book['pages'])==1 and not book['pages'][0]['items']


def test_atomic_roundtrip_and_stale_revision(tmp_path):
    path=document_path(tmp_path,tmp_path/'photos','one')
    book=blank_document('旅行');book['pages'][0]['items']=[note()]
    first=save_document(path,book,'旅行')
    assert first['revision']==1
    first['pages'][0]['items'][0]['text']='第二版'
    second=save_document(path,first,'旅行')
    assert second['revision']==2
    with pytest.raises(ScrapbookConflict): save_document(path,first,'旅行')
    assert load_document(path,'旅行')[0]['pages'][0]['items'][0]['text']=='第二版'
    assert path.with_suffix('.json.bak').exists()


def test_library_identity_does_not_collide(tmp_path):
    assert document_path(tmp_path,tmp_path/'one','same')!=document_path(tmp_path,tmp_path/'two','same')


@pytest.mark.parametrize('field,value', [('x',float('nan')),('y',float('inf')),('w',-1),('h',20000),('rotation',400),('opacity',0),('color','url(javascript:x)'),('font','unknown'),('text','x'*10001)])
def test_bad_item_values_are_rejected(field,value):
    book=blank_document('旅行');item=note();item[field]=value;book['pages'][0]['items']=[item]
    with pytest.raises(ScrapbookValidationError): validate_document(book)


def test_duplicate_item_ids_and_unknown_assets_are_rejected():
    book=blank_document('旅行');book['pages'][0]['items']=[note(),note()]
    with pytest.raises(ScrapbookValidationError): validate_document(book)
    book['pages'][0]['items']=[dict(id='x',kind='sticker',asset_id='../../private',x=0,y=0,w=200,h=100)]
    with pytest.raises(ScrapbookValidationError): validate_document(book)


def test_paper_styles_and_rulings_combine_and_preserve_legacy_defaults():
    legacy_grid=blank_document('旧手账');legacy_grid['pages']=[dict(id='p1',paper='grid',items=[])]
    assert validate_document(legacy_grid)['pages'][0]['ruling']=='grid'
    legacy_ivory=blank_document('旧手账');legacy_ivory['pages']=[dict(id='p1',paper='ivory',items=[])]
    assert validate_document(legacy_ivory)['pages'][0]['ruling']=='blank'
    combo=blank_document('组合');combo['pages']=[dict(id='p1',paper='parchment',ruling='lined',items=[]),dict(id='p2',paper='pure',ruling='dot',items=[]),dict(id='p3',paper='song',ruling='vertical',items=[]),dict(id='p4',paper='gilded',ruling='blank',items=[]),dict(id='p5',paper='victorian',ruling='grid',items=[])]
    validated=validate_document(combo)
    assert [(p['paper'],p['ruling']) for p in validated['pages']]==[('parchment','lined'),('pure','dot'),('song','vertical'),('gilded','blank'),('victorian','grid')]
    bad=blank_document('无效');bad['pages'][0]['ruling']='zigzag'
    with pytest.raises(ScrapbookValidationError): validate_document(bad)


def test_all_material_atlases_exist_with_valid_crops_and_saveable_stickers():
    from app.services.scrapbook_materials import MATERIALS, MATERIAL_IDS
    static_root=Path(__file__).resolve().parents[1]/'app'/'static'
    assert len(MATERIALS)==60 and len(MATERIAL_IDS)==60
    cache={}
    for item in MATERIALS:
        path=static_root/item['atlas']
        if path not in cache:
            with Image.open(path) as im:
                assert im.mode=='RGBA'
                cache[path]=im.size
        aw,ah=cache[path]
        assert (item['atlas_width'],item['atlas_height'])==(aw,ah)
        x,y,w,h=item['crop']
        assert x>=0 and y>=0 and w>0 and h>0 and x+w<=aw and y+h<=ah
    book=blank_document('新素材测试')
    book['pages'][0]['items']=[
        dict(id='s1',kind='sticker',asset_id='cn-plum',x=80,y=120,w=190,h=240),
        dict(id='s2',kind='sticker',asset_id='victorian-frame',x=320,y=120,w=300,h=360),
        dict(id='s3',kind='sticker',asset_id='travel-camera',x=120,y=520,w=190,h=118),
    ]
    assert len(validate_document(book)['pages'][0]['items'])==3


def test_corrupt_book_recovers_backup_and_advances_revision(tmp_path):
    path=document_path(tmp_path,tmp_path/'photos','one')
    first=save_document(path,blank_document('第一版'),'旅行')
    edited=deepcopy(first);edited['title']='第二版'
    second=save_document(path,edited,'旅行')
    path.write_text('{broken',encoding='utf-8')
    recovered,warning=load_document(path,'旅行')
    assert warning and recovered['title']=='第一版'
    assert recovered['revision']>second['revision']
    assert list(path.parent.glob('*.damaged-*.json'))
    with pytest.raises(ScrapbookConflict):save_document(path,second,'旅行')


def test_replace_failure_preserves_last_complete_save(tmp_path,monkeypatch):
    from app.services import scrapbook_store
    path=document_path(tmp_path,tmp_path/'photos','one')
    book=save_document(path,blank_document('完整的一页'),'旅行')
    original=path.read_bytes();book['title']='写入失败'
    def fail(*args):raise OSError('disk unavailable')
    monkeypatch.setattr(scrapbook_store.os,'replace',fail)
    with pytest.raises(OSError):save_document(path,book,'旅行')
    assert path.read_bytes()==original
    assert not list(path.parent.glob('*.tmp'))


def test_editor_save_reload_keeps_original_photos_and_index(client,app,journey_book):
    source,jid,eid=journey_book
    original=(source/'.travel_log_index.json').read_bytes();photo=(source/'sample.jpg').read_bytes()
    response=client.get(endpoint(jid,source));assert response.status_code==200
    doc=response.json['document'];doc['pages'][0]['items']=[note()]
    response=client.put(endpoint(jid,source),json=doc);assert response.status_code==200
    assert response.json['revision']==1
    loaded=client.get(endpoint(jid,source)).json['document']
    assert loaded['pages'][0]['items'][0]['text']=='把今天留在这里。'
    assert client.put(endpoint(jid,source),json=doc).status_code==409
    assert (source/'.travel_log_index.json').read_bytes()==original
    assert (source/'sample.jpg').read_bytes()==photo
    html=client.get(f'/scrapbook/journey/{jid}?'+urlencode({'source':str(source)})).get_data(as_text=True)
    assert 'scrapbook-core' not in html and 'scrapbook.js' in html
    assert 'data-tab="decor"' in html and '横向长卷' in html
    assert 'id="drag-trash-left"' in html and 'id="drag-trash-right"' in html
    assert 'id="ruling-list"' in html and 'id="paper-list-simple"' in html and 'id="paper-list-classic"' in html


def test_explicit_invalid_source_does_not_fall_back(client,journey_book):
    source,jid,eid=journey_book
    assert client.get(endpoint(jid,source/'missing')).status_code==400
    assert client.get(f'/scrapbook/api/journey/{jid}/document?source=').status_code==400


def test_external_write_request_rejected(client,journey_book):
    source,jid,eid=journey_book
    url=endpoint(jid,source)
    assert client.put(url,json=blank_document('x'),headers={'Origin':'https://elsewhere.example'}).status_code==403
    assert client.put(url,json=blank_document('x'),environ_overrides={'REMOTE_ADDR':'192.0.2.8'}).status_code==403
    assert client.put(url,json=blank_document('x'),headers={'Sec-Fetch-Site':'cross-site'}).status_code==403
    assert client.get(url,headers={'Host':'unrelated.example'}).status_code==403


def test_user_text_is_data_and_cannot_close_bootstrap_script(client,journey_book):
    source,jid,eid=journey_book
    doc=client.get(endpoint(jid,source)).json['document'];doc['title']='</script><img src=x onerror=alert(1)>'
    doc['pages'][0]['items']=[note()];doc['pages'][0]['items'][0]['text']='<script>bad()</script>'
    assert client.put(endpoint(jid,source),json=doc).status_code==200
    html=client.get(f'/scrapbook/journey/{jid}?'+urlencode({'source':str(source)})).get_data(as_text=True)
    assert '<script>bad()</script>' not in html
    assert '\\u003cscript\\u003e' in html


def test_map_stamp_uses_source_coordinates_not_client_overrides(client,journey_book,monkeypatch):
    source,jid,eid=journey_book;calls=[]
    def capture(data_dir,lat,lng,zoom,referer):
        calls.append((lat,lng,zoom,referer));return dict(id='a'*64,zoom=zoom,width=600,height=360)
    monkeypatch.setattr('app.routes.scrapbook.create_snapshot',capture)
    response=client.post(endpoint(jid,source,'map-stamp'),json={'entry_id':eid,'zoom':12,'lat':0,'lng':0})
    assert response.status_code==200
    assert calls==[(48.8566,2.3522,12,'http://localhost/')]
    assert client.post(endpoint(jid,source,'map-stamp'),json={'entry_id':'absent','zoom':12}).status_code==404


@pytest.mark.parametrize('lat,lng,zoom',[(None,0,12),(float('nan'),0,12),(90,0,12),(0,181,12),(0,0,True),(0,0,18)])
def test_invalid_snapshot_never_contacts_tiles(tmp_path,monkeypatch,lat,lng,zoom):
    def fail(*args,**kwargs):pytest.fail('Unexpected network request')
    monkeypatch.setattr(scrapbook_maps.requests,'get',fail)
    with pytest.raises(scrapbook_maps.MapSnapshotError):scrapbook_maps.create_snapshot(tmp_path,lat,lng,zoom)


class TileResponse:
    status_code=200
    headers={'ETag':'test-tile'}
    def __init__(self):
        output=BytesIO();Image.new('RGB',(256,256),'#d5e3da').save(output,format='PNG');self.content=output.getvalue()
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def raise_for_status(self):pass
    def iter_content(self,*args):yield self.content


def test_snapshot_is_bounded_attributed_and_cached(tmp_path,monkeypatch):
    calls=[]
    def tile(url,**kwargs):calls.append((url,kwargs));return TileResponse()
    monkeypatch.setattr(scrapbook_maps.requests,'get',tile)
    result=scrapbook_maps.create_snapshot(tmp_path,48.8566,2.3522,12)
    with Image.open(tmp_path/'scrapbooks/maps'/(result['id']+'.png')) as image:
        assert image.size==(600,360)
        assert image.getpixel((300,180))==(150,63,57)
        assert image.getpixel((599,359))==(255,255,255)
    count=len(calls);assert 1<=count<=12
    assert all('LuminaireJourneys' in item[1]['headers']['User-Agent'] for item in calls)
    assert scrapbook_maps.create_snapshot(tmp_path,48.8566,2.3522,12)==result
    assert len(calls)==count


def test_corrupt_tile_cache_fetches_fresh_data_without_conditional_header(tmp_path,monkeypatch):
    path=tmp_path/'2-1-1.png';path.write_bytes(b'broken')
    path.with_suffix('.meta.json').write_text('{"etag":"old"}')
    headers=[]
    def tile(url,**kwargs):headers.append(kwargs['headers']);return TileResponse()
    monkeypatch.setattr(scrapbook_maps.requests,'get',tile)
    image=scrapbook_maps._tile(tmp_path,2,1,1,'http://localhost/');image.close()
    assert 'If-None-Match' not in headers[0]
    with Image.open(path) as image:assert image.size==(256,256)


def test_tile_network_failure_does_not_publish_partial_map(tmp_path,monkeypatch):
    def fail(*args,**kwargs):raise requests.ConnectionError('offline')
    monkeypatch.setattr(scrapbook_maps.requests,'get',fail)
    with pytest.raises(scrapbook_maps.MapSnapshotError):scrapbook_maps.create_snapshot(tmp_path,48.8566,2.3522,12)
    assert not list((tmp_path/'scrapbooks/maps').glob('*.png'))
