#!/usr/bin/env python3
"""Actual management DOM and mocked HTTP discovery; no renderer/GPU required."""
import argparse
from pathlib import Path
import sys
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from server.generator_protocol import art_schema, model_info


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--chromium');args=p.parse_args()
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
    html=(ROOT/'server/web/index.html').read_text();errors=[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=args.chromium,headless=True,args=['--no-sandbox'])
        page=browser.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
        page.evaluate('''fixture=>{window.fixture=fixture;window.calls=[];window.fetch=async(path,options)=>{
          window.calls.push([path,options?.method,typeof options?.body==='string'?JSON.parse(options.body):null]);
          let body=path==='/v1/generators'?{enabled:!!window.fixture.items.length,items:window.fixture.items}:
            path==='/v1/services'?{items:window.fixture.services}:{};
          return new Response(JSON.stringify(body),{status:200,headers:{'Content-Type':'application/json'}});
        }}''',{'items':items,'services':services})
        page.set_content(html);page.evaluate("changePage('generate');refreshGeneration()")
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
        page.evaluate("changePage('services');refreshServices()")
        assert page.locator('#services-list article').count()==3 and page.locator('#service-model').count()==0
        page.fill('#service-name','GaussianArt');page.fill('#service-url','http://darkmoon:8103');page.fill('#service-key','dummy-test-key-for-browser-12345');page.check('#service-http')
        page.locator('#service-form button[type=submit]').click();page.wait_for_function("window.calls.some(([p,m])=>p==='/v1/services'&&m==='POST')")
        data=page.evaluate("window.calls.find(([p,m])=>p==='/v1/services'&&m==='POST')[2]");assert data['url']=='http://darkmoon:8103' and 'model' not in data
        page.evaluate("window.fixture.items=[];window.fixture.services=[];changePage('generate');refreshGeneration()")
        assert page.locator('#generate-submit').is_disabled()
        assert not errors,errors
        browser.close();print('PASS generation form: one service registration, model selection, form fields/defaults, optional LLM and input preservation (mock HTTP)')

if __name__=='__main__':main()
