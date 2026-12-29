// Node.js 22+ REST sample, native fetch/FormData. Never use browser-embedded API keys.
import {readFile, open, link, unlink, stat} from 'node:fs/promises';
import {createHash, randomUUID} from 'node:crypto';
const base = new URL(process.env.GS_HUB_URL || 'http://127.0.0.1:27750');
const key = process.env.GS_API_KEY;
if (!key || !['http:','https:'].includes(base.protocol) || base.username || base.password || base.pathname !== '/' || base.search || base.hash) throw Error('Configure GS_HUB_URL / GS_API_KEY');
const id = s => { if(!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(s)) throw Error('Expected UUID'); return s; };
const kind = s => {if(!['scenes','objects'].includes(s)) throw Error('Expected scenes/objects'); return s;};
async function request(path,body) {
  const r = await fetch(new URL(path,base), {method:body===undefined?'GET':'POST',body,headers:{Authorization:`Bearer ${key}`,'Accept-Encoding':'identity',...(typeof body==='string'?{'Content-Type':'application/json'}:{})},redirect:'error',signal:AbortSignal.timeout(120000)});
  if(!r.ok) throw Error(`Hub HTTP ${r.status}; inspect jobs before retrying a submission`);
  return r;
}
const json=async(path,body)=>(await request(path,body)).json();
const asset=(k,u)=>`/v1/${kind(k)}/${id(u)}`;
async function download(k,u,dest){
  const path=asset(k,u), m=(await json(path)).manifest, d=m.files.content;
  if(m.id!==u || m.kind!==k.slice(0,-1) || !Number.isSafeInteger(d.bytes) || d.bytes<=0 || d.bytes>268435456 || !/^[0-9a-f]{64}$/.test(d.sha256)) throw Error('Invalid manifest');
  const r=await request(path+'/content');
  if((r.headers.get('content-encoding')||'identity')!=='identity'||r.headers.get('content-length')!==String(d.bytes))throw Error('Invalid asset headers');
  const tmp=dest+'.part-'+randomUUID();let f, n=0;const hash=createHash('sha256');
  try {f=await open(tmp,'wx',0o600);for await(const chunk of r.body){n+=chunk.length;if(n>d.bytes)throw Error('Oversize asset');hash.update(chunk);await f.writeFile(chunk);}await f.close();f=null;if(n!==d.bytes||hash.digest('hex')!==d.sha256)throw Error('Hash mismatch');await link(tmp,dest);return {path:dest,bytes:n,signature_verified:false};}
  finally {if(f)await f.close();await unlink(tmp).catch(()=>{});}
}
async function main([cmd,...a]){
  switch(cmd){
    case 'info':case 'services':case 'generators':return json('/v1/'+cmd);
    case 'list':return json('/v1/'+kind(a[0])+'?'+new URLSearchParams({q:a[1]||'',limit:'20'}));
    case 'get':return json(asset(a[0],a[1]));
    case 'refresh':return json('/v1/services/'+id(a[0])+'/test','{}');
    case 'job':return json('/v1/jobs/'+id(a[0]));
    case 'text':{if(!['text','prompt'].includes(a[3]))throw Error('Choose text or prompt');return json('/v1/jobs',new URLSearchParams({service_id:id(a[0]),model:a[1],name:a[2],[a[3]]:a[4]}));}
    case 'image':{const size=(await stat(a[3])).size;if(size<1||size>32*1024**2)throw Error('Invalid image size');const f=new FormData();f.set('service_id',id(a[0]));f.set('model',a[1]);f.set('name',a[2]);f.set('image',new Blob([await readFile(a[3])]),'input.image');return json('/v1/jobs',f);}
    case 'download':return download(a[0],a[1],a[2]);
    default:throw Error('See examples/README.md for commands');
  }
}
try{console.log(JSON.stringify(await main(process.argv.slice(2)),null,2));}catch(e){console.error(e.message);process.exitCode=1;}
