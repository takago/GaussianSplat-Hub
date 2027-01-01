/* Loaded on demand by the existing catalogue. Credentials stay in its fetch closure. */
const MAX_BYTES=256*1024*1024;
const origin=location.origin;
let current=null;
function require(ok,message){if(!ok)throw Error(message);}
const hex=bytes=>Array.from(new Uint8Array(bytes),b=>b.toString(16).padStart(2,'0')).join('');
const utf8=new TextDecoder('utf-8',{fatal:true});
async function asset(api,path,desc,limit,signal,onProgress){
  require(Number.isSafeInteger(desc?.bytes)&&desc.bytes>0&&desc.bytes<=limit&&/^[0-9a-f]{64}$/.test(desc.sha256),'不正なファイル情報');
  const r=await api(path,{signal});
  require(r.headers.get('content-length')===String(desc.bytes),'配信サイズ不一致');
  require(r.body,'ストリーミング取得非対応');const reader=r.body.getReader();const data=new Uint8Array(desc.bytes);let offset=0;
  try{while(true){const {done,value}=await reader.read();if(done)break;require(offset+value.length<=data.length,'配信サイズ超過');data.set(value,offset);offset+=value.length;onProgress?.(offset,data.length);}}catch(e){await reader.cancel().catch(()=>{});throw e;}finally{reader.releaseLock();}
  require(offset===data.length,'配信サイズ不一致');
  if(globalThis.crypto?.subtle)require(hex(await crypto.subtle.digest('SHA-256',data))===desc.sha256,'SHA-256不一致');
  return data.buffer;
}
export {asset};
export function closeCatalogViewer(){if(current){current.close();}}
export async function openCatalogViewer(entry,api,{canEdit=false,onChanged=()=>{}}={}){
  closeCatalogViewer();const m=entry.manifest;
  require(['scene','object'].includes(m.kind)&&/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(m.id),'不正な作品ID');
  const dialog=document.createElement('dialog'),head=document.createElement('div'),title=document.createElement('strong'),close=document.createElement('button'),message=document.createElement('p'),frame=document.createElement('iframe');
  dialog.style.cssText='width:min(1180px,96vw);max-width:96vw;padding:12px;border:1px solid #888;border-radius:10px';head.className='row';title.textContent=m.name;close.textContent='閉じる';close.type='button';head.append(title,close);message.textContent='Viewer準備中…';message.setAttribute('role','status');
  frame.title='3D Gaussian Viewer';frame.style.cssText='width:100%;height:75vh;border:0;display:block';frame.allowFullscreen=true;dialog.append(head,message);document.body.append(dialog);dialog.showModal();
  const abort=new AbortController();let dead=false,readyResolve,editManifest=null,saving=false;const ready=new Promise(resolve=>{readyResolve=resolve});let timer;
  const finish=()=>{if(dead)return;dead=true;abort.abort();clearTimeout(timer);window.removeEventListener('message',receive);readyResolve(false);frame.remove();dialog.remove();if(current?.dialog===dialog)current=null;};
  const receive=async e=>{
    if(e.origin!==origin||e.source!==frame.contentWindow)return;
    if(e.data?.type==='gs-viewer-ready')readyResolve(true);
    if(e.data?.type==='gs-viewer-error')readyResolve(false);
    if(e.data?.type==='gs-viewer-close')finish();
    if(e.data?.type!=='gs-viewer-thumbnail'||!canEdit||!editManifest||saving||dead)return;
    const blob=e.data.blob;
    if(!(blob instanceof Blob)||blob.type!=='image/png'||!blob.size||blob.size>8*1024*1024){message.textContent='サムネイル画像が不正です（PNG / 8 MiB以下）';return;}
    if(!confirm('現在の画像をカタログのサムネイルとして登録しますか？'))return;
    saving=true;message.textContent='サムネイル登録中…';
    try{const editor=await import('/viewer/content-editor.js');const result=await editor.submitEdit(api,editManifest,{thumbnail:blob});editManifest=result.manifest;if(!dead)message.textContent='サムネイルを登録しました · Revision '+editManifest.revision;await onChanged(result);}
    catch(err){if(!dead){const editor=await import('/viewer/content-editor.js');message.textContent='登録失敗：'+editor.editError(err);}}
    finally{saving=false;}
  };
  current={dialog,close:finish};close.onclick=finish;dialog.addEventListener('cancel',e=>{e.preventDefault();finish()});window.addEventListener('message',receive);
  try{
    const available=await (await fetch('/viewer/available',{signal:abort.signal,cache:'no-store',redirect:'error'})).json();require(available.available,'Web Viewer未ビルドです．管理者に確認してください．');
    frame.src='/viewer/?catalog=1';dialog.append(frame);timer=setTimeout(()=>readyResolve(false),30000);
    const base='/v1/'+m.kind+'s/'+m.id, e=await (await api(base,{signal:abort.signal})).json(), manifest=e.manifest;
    require(manifest?.schema==='gaussiansplat.manifest.v1'&&manifest.id===m.id&&manifest.kind===m.kind&&['spz','glb'].includes(manifest.format),'作品マニフェスト不一致');
    const trust=(crypto?.subtle?'SHA-256検証':'SHA-256未検証（非Secure Context）');
    message.textContent=trust+' · ダウンロード中…';
    const content=await asset(api,base+'/content',manifest.files.content,MAX_BYTES,abort.signal,(n,total)=>{message.textContent=trust+' · '+Math.floor(n*100/total)+'%';});
    let cameras=null,warning='';if(manifest.kind==='scene'&&manifest.files.camera){try{const data=await asset(api,base+'/camera',manifest.files.camera,4*1024*1024,abort.signal);cameras=JSON.parse(utf8.decode(data));}catch(err){if(abort.signal.aborted)throw err;if(crypto?.subtle)throw err;warning=' · カメラ取得失敗：'+err.message;}}
    require(await ready,'Viewer初期化の応答がありません');clearTimeout(timer);if(dead)return;
    editManifest=manifest;frame.contentWindow.postMessage({type:'gs-viewer-model',manifest,content,cameras,trust,canEdit},origin,[content]);message.textContent=trust+warning;
  }catch(err){if(!dead){message.textContent='閲覧できません：'+err.message;frame.remove();clearTimeout(timer);}}
}
