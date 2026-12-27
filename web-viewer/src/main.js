import * as THREE from 'three/webgpu';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';
import {SPZLoader} from 'three/addons/loaders/SPZLoader.js';
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';
import {GLTFGaussianSplatLoaderExtension} from 'three/addons/loaders/GLTFGaussianSplatLoaderExtension.js';
import {GaussianSplat} from 'three/addons/objects/GaussianSplat.js';
import {inspectModel,MAX_BYTES} from './formats.js';
const $=id=>document.getElementById(id);
const catalog=new URLSearchParams(location.search).get('catalog')==='1'&&window.parent!==window;
let cameras=[],catalogManifest=null,catalogTrust='',sceneLook=false,sceneHome=null,span=1,drag=null;
if(catalog){document.querySelector('header').hidden=true;document.querySelector('.file-label').hidden=true;$('kind').parentElement.hidden=true;$('backend-label').hidden=true;$('clear').textContent='閉じる';$('hint').textContent='モデル取得中…';}
const scene=new THREE.Scene();scene.background=new THREE.Color(0x080b13);
let renderer,controls,model,mixer,action,clips=[],meta,report={},playing=true,busy=false,epoch=0,last=0,frames=0,fpsStart=0;
const camera=new THREE.PerspectiveCamera(50,1,.001,1000);
let home=null;
let canvas=$('canvas');
function status(message,error=false){$('status').textContent=message;$('status').classList.toggle('error',error);}
function diagnostics(){const out={...report,backend:renderer?.backend?.isWebGLBackend?'WebGL2':renderer?'WebGPU':'none',secureContext:isSecureContext,three:THREE.REVISION,userAgent:navigator.userAgent,viewport:[canvas.width,canvas.height],fps:$('stats').textContent};$('diagnostics').textContent=JSON.stringify(out,null,2);return out;}
function enable(){const ready=!!renderer&&!busy;$('file').disabled=!ready;$('backend').disabled=busy;$('reset').disabled=!ready||!model;$('clear').disabled=catalog?false:!ready||!model;$('capture').disabled=!ready||!model;}
function size(){if(!renderer)return;const v=$('viewport');const w=Math.max(1,v.clientWidth),h=Math.max(1,v.clientHeight);camera.aspect=w/h;camera.updateProjectionMatrix();renderer.setSize(w,h,false);}
const observer=new ResizeObserver(size);observer.observe($('viewport'));
function release(root){if(!root)return;const objects=new Set(),geometries=new Set(),materials=new Set();root.traverse(o=>{if(o.isGaussianSplat){objects.add(o);if(o.splatGeometry)geometries.add(o.splatGeometry);}else{if(o.geometry)geometries.add(o.geometry);if(o.material)for(const m of [].concat(o.material))materials.add(m);}});for(const o of objects)o.dispose();for(const g of geometries)g.dispose();for(const m of materials)m.dispose();root.removeFromParent();}
function clear(){cameras=[];catalogManifest=null;sceneLook=false;sceneHome=null;drag=null;$('camera-choice').hidden=true;$('scene-choice').hidden=true;if(controls)controls.enabled=true;if(mixer&&model){mixer.stopAllAction();mixer.uncacheRoot(model);}mixer=action=null;clips=[];release(model);model=null;meta=null;home=null;report={};$('animation').hidden=true;$('hint').hidden=false;$('file').value='';$('stats').textContent='—';enable();diagnostics();}
function destroyRenderer(){if(renderer){try{renderer.setAnimationLoop(null);controls?.dispose();renderer.dispose();}catch(e){console.warn("Renderer cleanup:",e);}finally{renderer=null;controls=null;}}}
function replaceCanvas(){const next=document.createElement("canvas");next.id="canvas";canvas.replaceWith(next);canvas=next;installSceneInput(canvas);canvas.addEventListener("webglcontextlost",e=>{e.preventDefault();renderer?.setAnimationLoop(null);status("WebGLコンテキストが失われました．ページを再読み込みしてください．",true);});}
async function initialize(){busy=true;enable();clear();destroyRenderer();replaceCanvas();status('描画エンジン初期化中…');
  try{
    const preference=$('backend').value;
    if(preference==='webgpu'&&(!isSecureContext||!navigator.gpu))throw new Error('WebGPUを利用できない環境です．WebGL2を選択してください．');
    const forceWebGL=preference==='webgl'||(preference==='auto'&&(!isSecureContext||!navigator.gpu));
    renderer=new THREE.WebGPURenderer({canvas,antialias:false,forceWebGL});
    try{await renderer.init();}catch(err){if(preference!=='auto'||forceWebGL)throw err;destroyRenderer();replaceCanvas();renderer=new THREE.WebGPURenderer({canvas,antialias:false,forceWebGL:true});await renderer.init();}if(preference==='webgpu'&&renderer.backend.isWebGLBackend)throw new Error('WebGPU初期化失敗（WebGL2へフォールバックしました）');
    renderer.outputColorSpace=THREE.SRGBColorSpace;renderer.toneMapping=THREE.NoToneMapping;renderer.setPixelRatio(Math.min(devicePixelRatio||1,2));
    controls=new OrbitControls(camera,canvas);controls.enableDamping=true;controls.dampingFactor=.12;camera.position.set(0,0,3);controls.target.set(0,0,0);controls.update();size();last=0;fpsStart=0;frames=0;renderer.setAnimationLoop(tick);status(catalog?'モデル取得中…':'SPZ v4 または Gaussian GLB を選択してください．');
  }catch(e){destroyRenderer();status('初期化エラー：'+e.message+' 別の描画方式を選択してください．',true);}
  finally{busy=false;enable();diagnostics();}
}
function countAndBounds(root){let count=0,primitives=0;const box=new THREE.Box3();root.updateMatrixWorld(true);root.traverse(o=>{if(!o.isGaussianSplat){if(o.isMesh||o.isPoints)throw Error('Gaussian以外の描画オブジェクトが存在します');return;}
    const g=o.splatGeometry;const p=g?.getAttribute('position');if(!p)throw Error('Gaussian位置属性がありません');count+=p.count;primitives++;g.computeBoundingBox();box.union(g.boundingBox.clone().applyMatrix4(o.matrixWorld));});
  if(box.isEmpty()||![...box.min.toArray(),...box.max.toArray()].every(Number.isFinite))throw Error('無効なモデル境界');return {count,primitives,box};}
function fit(){if(!model||!controls)return;sceneLook=false;controls.enabled=true;camera.fov=50;camera.up.set(0,1,0);const {box}=countAndBounds(model);const center=box.getCenter(new THREE.Vector3());span=Math.max(box.getSize(new THREE.Vector3()).length(),.001);const vertical=THREE.MathUtils.degToRad(camera.fov),horizontal=2*Math.atan(Math.tan(vertical/2)*camera.aspect);const distance=span*.65/Math.sin(Math.min(vertical,horizontal)/2);const direction=$('kind').value==='scene'?new THREE.Vector3(1,.55,1):new THREE.Vector3(.12,.22,1);direction.normalize();camera.position.copy(center).addScaledVector(direction,distance);camera.near=Math.max(span*.0001,.000001);camera.far=Math.max(distance+span*20,camera.near*1000);camera.updateProjectionMatrix();controls.target.copy(center);controls.minDistance=span*.001;controls.maxDistance=span*100;controls.update();home={position:camera.position.clone(),target:controls.target.clone()};}
function reset(){if(sceneLook&&sceneHome){camera.position.copy(sceneHome.position);camera.quaternion.copy(sceneHome.quaternion);camera.fov=sceneHome.fov;camera.updateProjectionMatrix();return;}if(home){camera.position.copy(home.position);controls.target.copy(home.target);controls.update();}}
function chooseClip(index){if(!mixer)return;mixer.stopAllAction();action=mixer.clipAction(clips[index]);action.reset().setLoop(THREE.LoopRepeat,Infinity).play();mixer.update(0);$('seek').max=action.getClip().duration;$('seek').value=0;playing=true;$('play').textContent='一時停止';updateTime();}
function updateTime(){if(!action)return;const t=action.time,d=action.getClip().duration;$('seek').value=t;$('time').textContent=`${t.toFixed(2)} / ${d.toFixed(2)} s`;}
async function load(file,remote=null){if(!renderer||busy||!file)return;busy=true;clear();enable();const id=++epoch;let candidate=null;let start=performance.now();
  try{if(file.size>MAX_BYTES)throw Error('ファイル容量上限を超えています（256 MiB）');status('ファイル読み込み中…');const buffer=await file.arrayBuffer();const readMs=performance.now()-start;meta=inspectModel(buffer,file.name);if(remote){if(meta.format!==remote.manifest.format||meta.count!==remote.manifest.gaussian_count||Boolean(meta.clips.length)!==Boolean(remote.manifest.animated)||(meta.clips.length&&Math.abs(Math.max(...meta.clips.map(c=>c.duration))-remote.manifest.animation_duration)>1e-4))throw Error('マニフェストとモデルが不一致');catalogManifest=remote.manifest;catalogTrust=remote.trust;}status('Gaussianデコード中…');const decodeStart=performance.now();
    if(meta.format==='spz'){
      const g=await new SPZLoader().parse(buffer);try{for(let i=1;i<=3;i++)g.deleteAttribute('sphericalHarmonics'+i);candidate=new GaussianSplat(g);}catch(e){g.dispose();throw e;}
    }else{
      const manager=new THREE.LoadingManager();manager.setURLModifier(()=>{throw Error('GLBからの追加リソース取得を拒否しました');});
      const loader=new GLTFLoader(manager);loader.register(p=>new GLTFGaussianSplatLoaderExtension(p));const result=await loader.parseAsync(buffer,'');candidate=result.scene;clips=result.animations;
    }
    if(id!==epoch)throw Error('読み込み中断');const {count,primitives}=countAndBounds(candidate);if(count!==meta.count||primitives!==meta.primitives)throw Error('Gaussian数・プリミティブ数が不一致');
    if(clips.length!==meta.clips.length||clips.some((c,i)=>Math.abs(c.duration-meta.clips[i].duration)>1e-4||c.tracks.length!==meta.clips[i].tracks))throw Error('アニメーション構造が不一致');
    model=candidate;candidate=null;scene.add(model);if(clips.length){mixer=new THREE.AnimationMixer(model);$('clip').replaceChildren(...clips.map((c,i)=>new Option(c.name||`Clip ${i+1}`,i)));$('animation').hidden=false;chooseClip(0);}fit();if(remote&&remote.manifest.kind==='scene'){setupCameras(remote.cameras);}$('hint').hidden=true;
    report={file:file.name,bytes:file.size,metadata:meta,decodedCount:count,decodedPrimitives:primitives,readMs:Math.round(readMs),decodeAndSetupMs:Math.round(performance.now()-decodeStart),firstFrameMs:null,frames:0,scope:catalog?'catalogue; not image comparison or GPU timing':'local preview; not image comparison or GPU timing',trust:catalog?catalogTrust:undefined};start=performance.now();renderer.render(scene,camera);report.firstFrameMs=Math.round(performance.now()-start);report.frames=1;
    status(`${remote?remote.manifest.name:file.name} · ${count.toLocaleString()} Gaussian · ${clips.length?'アニメーションあり':'静的モデル'}${meta.colorSpace==='srgb_rec709_display'?'（sRGB色空間の一致は未検証）':''}`);
  }catch(e){release(candidate);clear();status('読み込みエラー：'+e.message,true);console.error(e);}
  finally{last=0;busy=false;enable();diagnostics();}
}
function tick(time){if(!renderer||busy)return;const dt=last?Math.max((time-last)/1000,0):0;last=time;
  try{if(action&&playing){mixer.update(dt);updateTime();}controls.autoRotate=!sceneLook&&!!model&&$('rotate').checked&&$('kind').value==='object';if(!sceneLook)controls.update(dt);renderer.render(scene,camera);if(model)report.frames=(report.frames||0)+1;frames++;if(!fpsStart)fpsStart=time;if(time-fpsStart>=1000){$('stats').textContent=`${renderer.backend.isWebGLBackend?'WebGL2':'WebGPU'} · ${(frames*1000/(time-fpsStart)).toFixed(1)} FPS · ${meta?meta.count.toLocaleString()+' Gaussian':'—'}`;frames=0;fpsStart=time;diagnostics();}}
  catch(e){renderer.setAnimationLoop(null);status('描画エラー：'+e.message+' 描画方式を変更して再試行してください．',true);console.error(e);}
}
$('file').addEventListener('change',e=>{const file=e.target.files[0];if(file)void load(file);});$('backend').addEventListener('change',()=>void initialize());$('kind').addEventListener('change',()=>{if(model)fit();});$('reset').onclick=reset;$('clear').onclick=()=>{if(catalog){window.parent.postMessage({type:'gs-viewer-close'},location.origin);return;}clear();status('モデルを閉じました．');};$('play').onclick=()=>{playing=!playing;$('play').textContent=playing?'一時停止':'再生';};$('clip').onchange=()=>chooseClip(Number($('clip').value));$('seek').oninput=()=>{if(action){action.time=Number($('seek').value);mixer.update(0);updateTime();}};$('fullscreen').onclick=async()=>{try{if(document.fullscreenElement)await document.exitFullscreen();else await $('viewport').requestFullscreen();}catch(e){status('全画面表示：'+e.message,true);}};$('report').onclick=async()=>{const text=JSON.stringify(diagnostics(),null,2);try{await navigator.clipboard.writeText(text);status('診断結果をコピーしました．');}catch{$('diagnostics').parentElement.open=true;status('試験情報から診断結果をコピーしてください．');}};
window.addEventListener('pagehide',()=>{epoch++;clear();destroyRenderer();observer.disconnect();});
function setupCameras(raw){
  $('scene-choice').hidden=false;
  cameras=Array.isArray(raw)?raw.filter(c=>c&&Array.isArray(c.position)&&c.position.length===3&&c.position.every(Number.isFinite)&&Array.isArray(c.rotation)&&c.rotation.length===3&&c.rotation.every(r=>Array.isArray(r)&&r.length===3&&r.every(Number.isFinite))&&Number.isFinite(c.fy)&&c.fy>0&&Number.isFinite(c.height)&&c.height>0):[];
  $('camera-select').replaceChildren(...cameras.map((c,i)=>new Option(String(c.img_name||`Camera ${i+1}`),i)));
  $('camera-choice').hidden=!cameras.length;$('scene-mode').value=cameras.length?'look':'orbit';if(cameras.length)selectCamera(0);
}
function selectCamera(index){const c=cameras[index];if(!c)return;const rub=v=>new THREE.Vector3(v[0],-v[1],-v[2]);const p=rub(c.position),forward=rub(c.rotation.map(r=>r[2])).normalize(),up=rub(c.rotation.map(r=>-r[1])).normalize();if(forward.lengthSq()<.9||up.lengthSq()<.9||Math.abs(forward.dot(up))>.99){status('無効な撮影カメラ',true);return;}
  sceneLook=true;controls.enabled=false;camera.position.copy(p);camera.up.copy(up);camera.lookAt(p.clone().add(forward));camera.fov=THREE.MathUtils.clamp(THREE.MathUtils.radToDeg(2*Math.atan(c.height/(2*c.fy))),1,175);camera.updateProjectionMatrix();sceneHome={position:p.clone(),quaternion:camera.quaternion.clone(),fov:camera.fov};$('scene-mode').value='look';$('camera-select').value=index;
}
function installSceneInput(el){el.addEventListener('contextmenu',e=>{if(sceneLook)e.preventDefault()});el.addEventListener('pointerdown',e=>{if(!sceneLook||![0,2].includes(e.button))return;drag={id:e.pointerId,x:e.clientX,y:e.clientY,button:e.button};el.setPointerCapture(e.pointerId);e.preventDefault();});el.addEventListener('pointermove',e=>{if(!sceneLook||drag?.id!==e.pointerId)return;const dx=e.clientX-drag.x,dy=e.clientY-drag.y;drag.x=e.clientX;drag.y=e.clientY;if(drag.button===0){const yaw=new THREE.Quaternion().setFromAxisAngle(camera.up,-dx*.003);camera.quaternion.premultiply(yaw);camera.rotateX(-dy*.003);}else{camera.translateX(-dx*span*.001);camera.translateY(dy*span*.001);}});for(const event of ['pointerup','pointercancel','lostpointercapture'])el.addEventListener(event,e=>{if(drag?.id===e.pointerId)drag=null;});el.addEventListener('wheel',e=>{if(sceneLook){e.preventDefault();camera.translateZ(Math.sign(e.deltaY)*span*.025);}},{passive:false});}
$('camera-select').onchange=()=>selectCamera(Number($('camera-select').value));$('scene-mode').onchange=()=>{if($('scene-mode').value==='orbit')fit();else if(cameras.length)selectCamera(Number($('camera-select').value));else{sceneLook=true;controls.enabled=false;sceneHome={position:camera.position.clone(),quaternion:camera.quaternion.clone(),fov:camera.fov};}};
$('capture').onclick=()=>{if(!renderer||!model)return;try{renderer.render(scene,camera);canvas.toBlob(blob=>{if(!blob){status('PNG撮影に失敗しました．',true);return;}const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='gaussian-preview.png';a.click();setTimeout(()=>URL.revokeObjectURL(url),10000);},'image/png');}catch(e){status('PNG撮影：'+e.message,true);}};
if(catalog){let accepted=false;window.addEventListener('message',e=>{if(e.source!==window.parent||e.origin!==location.origin||e.data?.type!=='gs-viewer-model'||accepted)return;const remote=e.data;if(!(remote.content instanceof ArrayBuffer)||!['spz','glb'].includes(remote.manifest?.format))return;accepted=true;$('kind').value=remote.manifest.kind;$('rotate').parentElement.hidden=remote.manifest.kind==='scene';void load({name:'model.'+remote.manifest.format,size:remote.content.byteLength,arrayBuffer:async()=>remote.content},remote);});}
void initialize().then(()=>{if(catalog)window.parent.postMessage({type:renderer?'gs-viewer-ready':'gs-viewer-error'},location.origin);});
