#!/usr/bin/env python3
"""Optional browser test with real Three.js; run preview server separately.
Requires Python playwright and installed Chromium. Does not certify visual parity.
"""
import argparse
import json
from pathlib import Path
from playwright.sync_api import sync_playwright


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('fixtures',type=Path,help='DotNet v0.2.2 samples/GLB directory')
    p.add_argument('--spz',type=Path,required=True,help='generated demo.spz')
    p.add_argument('--url',default='http://127.0.0.1:8765/')
    p.add_argument('--backend',choices=['auto','webgl','webgpu'],default='webgl')
    p.add_argument('--chromium',default=None,help='path to system Chromium, otherwise Playwright browser')
    p.add_argument('--output',type=Path,default=Path('web-viewer-results'))
    a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    entries=[(a.spz,None,0),(a.fixtures/'torus-static.glb',5000,0),(a.fixtures/'torus-animated.glb',5000,4),(a.fixtures/'robot-animated.glb',6000,2),(a.fixtures/'magic-circle.glb',9648,12),(a.fixtures/'magic-circle-namuamidabutsu.glb',16434,12)]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=a.chromium,headless=False)
        page=browser.new_page(viewport={'width':1200,'height':900});errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto(a.url);page.locator('#file').wait_for();page.wait_for_function('!document.querySelector("#file").disabled',timeout=30000)
        if a.backend!='auto':page.locator('#backend').select_option(a.backend);page.wait_for_function('!document.querySelector("#file").disabled',timeout=30000)
        for path,count,seconds in entries:
            page.locator('#file').set_input_files(str(path));page.wait_for_function('!document.querySelector("#file").disabled && (document.querySelector("#status").classList.contains("error") || document.querySelector("#hint").hidden)',timeout=120000)
            status=page.locator('#status').inner_text();assert 'エラー' not in status,status
            page.wait_for_timeout(2000)
            report=json.loads(page.locator('#diagnostics').text_content());assert report['file']==path.name,report;assert report['frames']>1,report
            if count is not None:assert report['decodedCount']==count,report
            if seconds:
                assert abs(report['metadata']['clips'][0]['duration']-seconds)<1e-4,report
                page.locator('#play').click();page.locator('#seek').evaluate('(el) => {el.value=1.5;el.dispatchEvent(new Event("input"));}');page.wait_for_timeout(300)
                assert page.locator('#time').inner_text().startswith('1.50'),page.locator('#time').inner_text()
            page.locator('#viewport').screenshot(path=str(a.output/(path.stem+'.png')))
            (a.output/(path.stem+'.json')).write_text(json.dumps(report,indent=2,ensure_ascii=False))
            page.locator('#clear').click();assert page.locator('#hint').is_visible();print('STRUCTURAL/FRAME SMOKE PASS:',path.name)
        assert not errors,errors
        browser.close()

if __name__=='__main__':main()
