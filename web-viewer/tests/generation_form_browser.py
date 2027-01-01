#!/usr/bin/env python3
"""Actual management HTML/CSP, mocked HTTP APIs and simulated webcam; no GPU."""
import argparse
import base64
import io
import json
from pathlib import Path
import sys
import tempfile
from playwright.sync_api import sync_playwright
from PIL import Image
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from server.generator_protocol import art_schema, model_info
from server.main import create_app
from server.config import Config
from fastapi.testclient import TestClient


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--chromium');p.add_argument('--synthetic',action='store_true',help='Offline DOM test with synthetic video/clipboard event; no network or camera device access');args=p.parse_args()
    models=['idol','unisharp','gaussianart-animated','gaussianart-circle-animated','gaussianart-circle-static']
    items=[];services=[]
    for m in models:
        id='art' if m.startswith('gaussianart-') else m
        d=model_info(m);d.update(model=m,id=id,name=id,connection='online',available=True)
        d['parameters']=art_schema(m,llm=m!='gaussianart-circle-static') if id=='art' else None
        items.append(d)
    for id in ('idol','unisharp','art'):
        models=[dict(model_info(m['model']),parameters=m['parameters']) for m in items if m['id']==id]
        services.append({'id':id,'name':id,'url':'http://127.0.0.1:8103','connection':'online','model':None,'models':models,'available':True})
    registry={'items':[{'id':'image','name':'Image API','kind':'image','model':'fixture','base_url':'http://fixture/v1','has_api_key':True,'size':'1024x1024'},{'id':'llm','name':'Test LLM','kind':'llm','model':'fixture-llm','base_url':'http://fixture/v1','has_api_key':True,'reasoning_effort':'auto'}],'roles':{'object_image':'image','hub_llm':'llm'}}
    with tempfile.TemporaryDirectory() as tmp:
        with TestClient(create_app(Config(Path(tmp),'test-key-for-browser-123456789',signing=False))) as c:
            home=c.get('/');assert home.status_code==200
            html=home.text;csp=home.headers['content-security-policy']
    buf=io.BytesIO();Image.new('RGB',(40,30),'red').save(buf,format='PNG');png=buf.getvalue()
    calls=[];errors=[];dialogs=[];cache={"expired":False,"probed":set(),"offline":False}
    def route(r):
        req=r.request;path=req.url.split('://',1)[1].split('/',1)[1];path='/'+path.split('?',1)[0]
        if path=='/':return r.fulfill(status=200,content_type='text/html',body=html,headers={'Content-Security-Policy':csp})
        calls.append((path,req.method,req.post_data_buffer))
        if path.startswith('/v1/services/') and path.endswith('/test') and req.method=='POST' and not cache['offline']:
            cache['probed'].add(path.split('/')[3])
        visible=[dict(m,connection='offline' if cache['offline'] else 'unknown',model_info_stale=True) if cache['expired'] and m['id'] not in cache['probed'] else m for m in items]
        registered=[dict(s,connection='offline' if cache['offline'] else 'unknown',model_info_stale=True) if cache['expired'] and s['id'] not in cache['probed'] else s for s in services]
        body={'/v1/generators':{'enabled':bool(visible),'items':visible},'/v1/services':{'items':registered},'/v1/ai-services':registry,'/v1/jobs':{'items':[],'total':0,'id':'job-test'},'/v1/scenes':{'items':[],'total':0}}.get(path,{})
        if path in ('/v1/ai-services/image/playground/image','/v1/jobs/job-test/input-image'):return r.fulfill(status=200,content_type='image/png',body=png,headers={'X-Elapsed-Ms':'450'})
        if path=='/v1/ai-services/llm/playground/chat':body={'text':'<b>plain text</b>','model':'fixture-llm','reasoning_effort':'high','elapsed_ms':123}
        if path=='/v1/jobs/job-test':body={'id':'job-test','phase':'completed','status':'completed','source':{'prompt':'ラーメン','image_prompt':'ramen bowl','image_ready':True},'result':{'id':'job-test','kind':'object'}}
        if path.endswith('/test'):body={'status':'ok','elapsed_ms':123,'model_listed':True}
        if path=='/v1/ai-services/llm/effort':
            registry['items'][1]['reasoning_effort']=json.loads(req.post_data)['reasoning_effort'];body=registry['items'][1]
        r.fulfill(status=200,json=body)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=args.chromium,headless=True,args=['--no-sandbox','--use-fake-device-for-media-stream','--use-fake-ui-for-media-stream'])
        page=browser.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
        def unexpected_dialog(d):
            dialogs.append(d.message);d.dismiss()
        page.on('dialog',unexpected_dialog)
        if args.synthetic:
            page.evaluate("""fixture=>{window.fixture=fixture;window.calls=[];window.fetch=async(path,options)=>{
              let body=options?.body;let value=body instanceof FormData?Array.from(body,([k,v])=>[k,v instanceof File?{name:v.name,type:v.type,size:v.size}:v]):(typeof body==='string'?JSON.parse(body):null);
              window.calls.push([path,options?.method||'GET',value]);
              if(path.startsWith('/v1/services/')&&path.endsWith('/test')&&options?.method==='POST'&&!fixture.offline)(fixture.probed??=[]).push(path.split('/')[3]);
              const visible=fixture.items.map(m=>fixture.expired&&!fixture.probed?.includes(m.id)?{...m,connection:fixture.offline?'offline':'unknown',model_info_stale:true}:m);
              const registered=fixture.services.map(s=>fixture.expired&&!fixture.probed?.includes(s.id)?{...s,connection:fixture.offline?'offline':'unknown',model_info_stale:true}:s);
              let result=path==='/v1/generators'?{enabled:!!visible.length,items:visible}:path==='/v1/services'?{items:registered}:path==='/v1/ai-services'?fixture.registry:path==='/v1/jobs'?{items:[],total:0,id:'job-test'}:{};
              if(path==='/v1/ai-services/image/playground/image'||path==='/v1/jobs/job-test/input-image')return new Response(Uint8Array.from(atob(fixture.png),c=>c.charCodeAt(0)),{status:200,headers:{'Content-Type':'image/png','X-Elapsed-Ms':'450'}});
              if(path==='/v1/ai-services/llm/playground/chat')result={text:'<b>plain text</b>',model:'fixture-llm',reasoning_effort:'high',elapsed_ms:123};
              if(path==='/v1/jobs/job-test')result={id:'job-test',phase:'completed',status:'completed',source:{prompt:'ラーメン',image_prompt:'ramen bowl',image_ready:true},result:{id:'job-test',kind:'object'}};
              if(path.split('?')[0].endsWith('/test'))result={status:'ok',elapsed_ms:123,model_listed:true};
              if(path==='/v1/ai-services/llm/effort'){fixture.registry.items[1].reasoning_effort=value.reasoning_effort;result=fixture.registry.items[1]}
              return new Response(JSON.stringify(result),{status:200,headers:{'Content-Type':'application/json'}})
            };
            // Pure synthetic input: no hardware, network, permissions or browser policy changes.
            Object.defineProperty(window,'isSecureContext',{value:true,configurable:true});
            Object.defineProperty(navigator,'mediaDevices',{value:{getUserMedia:async()=>{const canvas=document.createElement('canvas');canvas.width=640;canvas.height=480;const ctx=canvas.getContext('2d');ctx.fillStyle='red';ctx.fillRect(0,0,640,480);const stream=canvas.captureStream(10);const timer=setInterval(()=>ctx.fillRect(0,0,640,480),100);const track=stream.getVideoTracks()[0];const stop=track.stop.bind(track);track.stop=()=>{clearInterval(timer);stop()};return stream}},configurable:true});
            }""",{'items':items,'services':services,'registry':registry,'png':base64.b64encode(png).decode()})
            page.set_content(html)
        else:
            page.route('**/*',route);page.goto('http://127.0.0.1:27752/');assert page.evaluate('isSecureContext')
        def recorded():
            return page.evaluate('window.calls') if args.synthetic else calls
        def clear_calls():
            if args.synthetic:page.evaluate('window.calls=[]')
            else:calls.clear()
        page.evaluate("changePage('generate');refreshGeneration()")
        assert page.locator('#generator option').count()==3
        page.select_option('#generator','art');assert page.locator('#generator-model option').count()==3
        page.select_option('#generator-model','gaussianart-circle-animated');assert page.locator('#art-text').is_visible();assert page.locator('#art-prompt').is_visible()
        assert page.locator('#art-quality').input_value()=='high';assert page.locator('#gen-image').is_disabled()
        page.fill('#art-text','南無阿弥陀仏');page.fill('#art-center_text','鷹合研究室');page.fill('#art-prompt','金色')
        page.select_option('#generator-model','gaussianart-circle-static');assert page.locator('#art-text').input_value()=='南無阿弥陀仏';assert page.locator('#art-prompt').is_disabled()
        form=page.evaluate("Object.fromEntries(new FormData(document.getElementById('generate')))")
        assert 'prompt' not in form and 'image' not in form and form['text']=='南無阿弥陀仏' and form['service_id']=='art' and form['model']=='gaussianart-circle-static'
        page.select_option('#generator-model','gaussianart-animated');assert page.locator('#art-text').is_disabled();assert page.locator('#art-prompt').get_attribute('required') is not None
        assert page.locator('#art-quality').input_value()=='standard'
        page.select_option('#generator','idol');assert page.locator('#gen-image').is_visible() and page.locator('#art-quality').is_disabled()
        page.select_option('#generator','unisharp');assert page.locator('#projection').is_visible() and page.locator('#gaussians').is_disabled()
        # File, synthetic paste event, actual browser getUserMedia with fake device.
        page.select_option('#generator','idol');page.fill('#gen-name','Example')
        page.locator('#generate-submit').click();page.wait_for_function("document.querySelector('#status').textContent.includes('入力画像')")
        page.locator('#gen-image').set_input_files({'name':'fixture.png','mimeType':'image/png','buffer':png})
        page.wait_for_function("document.querySelector('#image-preview').naturalWidth===40")
        page.locator('#gen-image').set_input_files({'name':'bad.txt','mimeType':'text/plain','buffer':b'bad'})
        assert page.evaluate('selectedImage.name')=='fixture.png'
        page.locator('#paste-zone').focus();page.evaluate('''b64=>{const dt=new DataTransfer();dt.items.add(new File([Uint8Array.from(atob(b64),c=>c.charCodeAt(0))],'pasted.png',{type:'image/png'}));document.querySelector('#paste-zone').dispatchEvent(new ClipboardEvent('paste',{clipboardData:dt,bubbles:true,cancelable:true}))}''',base64.b64encode(png).decode())
        assert page.evaluate('selectedImage.name')=='pasted.png'
        assert not any(p=='/v1/jobs' and m=='POST' for p,m,_ in recorded())
        page.locator('#camera-open').click();page.wait_for_function("!document.querySelector('#camera-capture').disabled && document.querySelector('#camera-video').videoWidth>0")
        page.locator('#camera-capture').click();page.wait_for_function("selectedImage?.name==='camera.jpg'");assert page.locator('#camera-panel').is_hidden() and page.evaluate('cameraStream===null')
        page.wait_for_function("document.querySelector('#image-preview').naturalWidth>0")
        assert not any(p=='/v1/jobs' and m=='POST' for p,m,_ in recorded())
        page.locator('#generate-submit').click();page.wait_for_function("document.querySelector('#status').textContent.includes('生成要求を受理')")
        post=next(b for p,m,b in recorded() if p=='/v1/jobs' and m=='POST')
        if args.synthetic:
            form=dict(post);assert __import__('re').fullmatch(r'Example_\d{8}_\d{6}_\d{3}',form['name']);assert form['image']['name']=='camera.jpg' and form['image']['type']=='image/jpeg' and form['image']['size']>0 and 'source_prompt' not in form
        else:assert __import__('re').search(rb'Example_\d{8}_\d{6}_\d{3}',post);assert b'name="image"; filename="camera.jpg"' in post and b'Content-Type: image/jpeg' in post and b'source_prompt' not in post
        assert page.evaluate('selectedImage===null')
        page.evaluate("changePage('generate');refreshGeneration()")
        page.locator('#camera-open').click();page.wait_for_function("cameraStream!==null")
        page.select_option('#source-mode','text');assert page.locator('#image-input-panel').is_hidden() and page.evaluate('cameraStream===null')
        assert page.locator('#refine-prompt').is_checked()
        page.uncheck('#refine-prompt');page.select_option('#source-mode','image');page.select_option('#source-mode','text')
        assert not page.locator('#refine-prompt').is_checked()
        clear_calls();page.fill('#source-prompt','A red sphere');page.fill('#gen-name','Raw object')
        page.locator('#generate-submit').click();page.wait_for_function("document.querySelector('#status').textContent.includes('生成要求を受理')")
        data=next(b for p,m,b in recorded() if p=='/v1/jobs' and m=='POST')
        if args.synthetic:assert dict(data)['refine_prompt']=='false' and 'image' not in dict(data)
        else:assert b'name="refine_prompt"\r\n\r\nfalse' in data and b'name="image"; filename=' not in data
        page.evaluate("changePage('generate');refreshGeneration()")
        page.select_option('#source-mode','image');page.locator('#image-clear').click();assert page.locator('#image-preview').is_hidden()
        # Independent navigation and no unrelated API call when listing services.
        clear_calls();page.locator('#tab-services').click();page.wait_for_function("document.querySelectorAll('#services-list article').length===3")
        assert page.locator('#page-ai').is_hidden() and not any(p=='/v1/ai-services' for p,_,_ in recorded())
        page.locator('#page-services summary').click()
        page.fill('#service-name','GaussianArt');page.fill('#service-url','http://darkmoon:8103');page.fill('#service-key','dummy-test-key-for-browser-12345');page.check('#service-http')
        page.locator('#service-form button[type=submit]').click();page.wait_for_function("document.querySelector('#status').textContent.includes('生成サービスを登録')")
        data=next(b for p,m,b in recorded() if p=='/v1/services' and m=='POST');data=data if args.synthetic else json.loads(data);assert data['url']=='http://darkmoon:8103' and 'model' not in data
        clear_calls();page.locator('#tab-ai').click();page.wait_for_function("document.querySelectorAll('#ai-list article').length===2")
        assert page.locator('#page-services').is_hidden() and not any(p=='/v1/services' for p,_,_ in recorded())
        assert page.locator('#ai-role-object_image').input_value()=='image'
        # Draft and saved connection tests: one click, no billing confirmation dialog.
        page.locator('#page-ai summary').click();page.select_option('#ai-kind','llm')
        assert page.locator('#ai-effort').is_visible() and page.locator('#ai-image-fields').is_hidden()
        page.fill('#ai-name','Draft');page.fill('#ai-url','https://fixture/v1');page.fill('#ai-model','fixture-llm');page.select_option('#ai-effort','medium')
        clear_calls();page.locator('#ai-draft-test').click();page.wait_for_function("document.querySelector('#ai-draft-result').textContent.includes('LLM応答正常')")
        assert '0.12' in page.locator('#ai-draft-result').inner_text()
        post=next(b for p,m,b in recorded() if '/v1/ai-services/test' in p and m=='POST');post=post if args.synthetic else json.loads(post);assert post['reasoning_effort']=='medium'
        card=page.locator('#ai-list article').filter(has_text='Test LLM');card.locator('select').select_option('high');card.get_by_role('button',name='保存').click();page.wait_for_function("document.querySelector('#status').textContent.includes('推論強度を保存')")
        assert card.locator('select').input_value()=='high'
        card.get_by_role('button',name='接続テスト').click();page.wait_for_function("Array.from(document.querySelectorAll('#ai-list article p')).some(p=>p.textContent.includes('LLM応答正常'))")
        # Independent AI Test: single tests do not create jobs or open dialogs.
        page.fill('#key','test-key-for-browser-123456789');clear_calls();page.locator('#tab-play').click()
        page.wait_for_function("!document.querySelector('#play-run').disabled")
        assert page.locator('#page-ai').is_hidden()
        page.fill('#play-prompt','Hello');page.locator('#play-run').click();page.wait_for_function("document.querySelector('#play-answer').textContent==='<b>plain text</b>'")
        assert page.locator('#play-answer b').count()==0
        page.select_option('#play-mode','image');page.fill('#play-prompt','red sphere');page.locator('#play-run').click()
        page.wait_for_function("document.querySelector('#play-image').naturalWidth===40")
        assert page.locator('#play-download').is_visible() and not any(p=='/v1/jobs' and m=='POST' for p,m,_ in recorded())
        page.locator('#play-clear').click();assert page.locator('#play-output').is_hidden()
        # Expired discovery / offline: retained choices stay selectable, with status.
        # Listing must not make diagnostic POSTs; the Hub validates on admission.
        clear_calls()
        if args.synthetic:page.evaluate('Object.assign(fixture,{expired:true,probed:[],offline:true})')
        else:cache.update(expired=True,probed=set(),offline=True)
        page.select_option('#play-mode','pipeline');page.wait_for_function('!playLoading')
        assert page.locator('#play-generator').is_enabled() and page.locator('#play-run').is_enabled()
        assert '未接続' in page.locator('#play-pipeline-info').inner_text()
        assert not any(p.startswith('/v1/services/') and m=='POST' for p,m,_ in recorded())
        if args.synthetic:page.evaluate('fixture.offline=false')
        else:cache['offline']=False
        clear_calls();page.locator('#play-refresh').click();page.wait_for_function('!playLoading && playGenerators.length===2')
        assert page.locator('#play-generator').input_value()=='idol|idol'
        assert page.locator('#play-run').is_enabled()
        assert not any(m=='POST' and not p.startswith('/v1/services/') for p,m,_ in recorded())
        page.select_option('#play-generator','unisharp|unisharp');assert page.locator('#play-run').is_disabled()
        assert 'Text-to-Scene用全天球画像生成' in page.locator('#play-pipeline-info').inner_text()
        # Refresh preserves an explicit selection and does not start inference.
        page.locator('#play-refresh').click();page.wait_for_function('!playLoading')
        assert page.locator('#play-generator').input_value()=='unisharp|unisharp'
        page.select_option('#play-generator','idol|idol');page.fill('#play-prompt','ラーメン');page.fill('#play-name','Ramen');assert page.locator('#play-refine').is_checked();assert page.locator('#play-timestamp').is_checked();page.uncheck('#play-timestamp')
        page.locator('#play-run').click();page.wait_for_function("document.querySelector('#play-job-image').naturalWidth===40")
        assert 'ramen bowl' in page.locator('#play-job-prompt').inner_text() and page.locator('#play-job-view').is_visible()
        data=next(b for p,m,b in recorded() if p=='/v1/jobs' and m=='POST')
        if args.synthetic:assert dict(data)=={'name':'Ramen','service_id':'idol','model':'idol','source_prompt':'ラーメン','refine_prompt':'true'}
        else:assert b'name="source_prompt"' in data and b'name="refine_prompt"' in data
        clear_calls();page.uncheck('#play-refine');page.fill('#play-name','Ramen raw')
        page.locator('#play-run').click();page.wait_for_function("!playBusy && document.querySelector('#play-job-image').naturalWidth===40")
        data=next(b for p,m,b in recorded() if p=='/v1/jobs' and m=='POST')
        if args.synthetic:assert dict(data)['refine_prompt']=='false'
        else:assert b'name="refine_prompt"\r\n\r\nfalse' in data
        page.fill('#key','another-key');assert page.locator('#play-job').is_hidden() and page.locator('#play-run').is_disabled()
        # Insecure HTTP should show camera help without requesting a device.
        if args.synthetic:page.evaluate("Object.defineProperty(window,'isSecureContext',{value:false,configurable:true})")
        else:page.goto('http://192.0.2.1:27750/');assert not page.evaluate('isSecureContext')
        page.evaluate("changePage('generate');refreshGeneration()")
        page.locator('#camera-open').click();assert 'HTTPS' in page.locator('#image-message').inner_text() and page.evaluate('cameraStream===null')
        page.locator('#gen-image').set_input_files({'name':'plain-http.png','mimeType':'image/png','buffer':png});assert page.evaluate('selectedImage.name')=='plain-http.png'
        items.clear();services.clear();
        if args.synthetic:page.evaluate("window.fixture.items=[];window.fixture.services=[]")
        page.evaluate("refreshGeneration()")
        assert page.locator('#generate-submit').is_disabled()
        assert not errors,errors
        assert not dialogs,dialogs
        browser.close();print('PASS browser: separate service pages, old art/model form, file/paste/preview, simulated camera, multipart submission, text-mode exclusion, insecure HTTP fallback, LLM effort save and draft/saved connection tests, AI Test chat/image/pipeline, persisted offline discovery and timestamp naming, missing role guidance and no billing dialogs (mock API)')

if __name__=='__main__':main()
