// Narrow preflight for trusted local developer fixtures. Server's full validation
// remains authoritative for future catalogue integration.
export const MAX_BYTES=256*1024*1024;
export const EXT='KHR_gaussian_splatting';
const assert=(ok,msg)=>{if(!ok)throw new Error(msg);};
const integer=(x,min,max)=>Number.isSafeInteger(x)&&x>=min&&x<=max;
export function inspectSPZ(buffer){
  assert(buffer.byteLength>=32&&buffer.byteLength<=MAX_BYTES,'SPZ size outside limits');
  const v=new DataView(buffer); const n=v.getUint32(8,true),degree=v.getUint8(12),fraction=v.getUint8(13),flags=v.getUint8(14),streams=v.getUint8(15);
  assert(v.getUint32(0,true)===0x5053474e&&v.getUint32(4,true)===4,'Only SPZ v4 is supported');
  assert(integer(n,1,2097152)&&degree<=4&&fraction<=23&&!(flags&~1)&&streams===(degree?6:5)&&v.getUint32(16,true)===32,'Unsupported SPZ header');
  for(let i=20;i<32;i++)assert(v.getUint8(i)===0,'SPZ reserved fields');
  const sizes=[n*9,n,n*3,n*3,n*4,n*3*((degree+1)**2-1)];
  let offset=32+streams*16;assert(offset<=buffer.byteLength,'Truncated SPZ table');
  for(let i=0;i<streams;i++){
    const packed=v.getBigUint64(32+i*16,true),raw=v.getBigUint64(40+i*16,true);
    assert(raw===BigInt(sizes[i])&&packed>=4n&&packed<=BigInt(buffer.byteLength-offset),'Invalid SPZ stream length');
    assert(v.getUint32(offset,true)===0xfd2fb528,'Expected Zstandard frame');
    offset+=Number(packed);
  }
  assert(offset===buffer.byteLength,'Unexpected trailing SPZ data');
  return {format:'spz',count:n,degree,coordinates:'RUB (right/up/back)',clips:[],nodes:1,primitives:1};
}
function rejectURIs(value){
  // Iterative walk avoids recursion on hostile JSON. No GLB-initiated requests.
  const stack=[value];let visited=0;
  while(stack.length){const obj=stack.pop();if(!obj||typeof obj!=='object')continue;
    assert(++visited<=200000,'GLB JSON complexity limit');
    for(const [key,val] of Object.entries(obj)){assert(key!=='uri','External or embedded URI is not allowed');if(val&&typeof val==='object')stack.push(val);}
  }
}
export function inspectGLB(buffer){
  assert(buffer.byteLength>=28&&buffer.byteLength<=MAX_BYTES,'GLB size outside limits');
  const v=new DataView(buffer);const len=v.getUint32(12,true);
  assert(v.getUint32(0,true)===0x46546c67&&v.getUint32(4,true)===2&&v.getUint32(8,true)===buffer.byteLength,'Invalid GLB header');
  assert(len>0&&len<=4*1024*1024&&len%4===0&&20+len+8<=buffer.byteLength&&v.getUint32(16,true)===0x4e4f534a,'Invalid GLB JSON');
  const bin=20+len,binLen=v.getUint32(bin,true);assert(v.getUint32(bin+4,true)===0x004e4942&&binLen%4===0&&bin+8+binLen===buffer.byteLength,'Expected one BIN chunk');
  const j=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(new Uint8Array(buffer,20,len)));
  rejectURIs(j);
  assert(j.asset?.version==='2.0'&&j.extensionsUsed?.includes(EXT),'Expected Gaussian GLB');
  for(const list of [j.extensionsUsed,j.extensionsRequired??[]])assert(Array.isArray(list)&&list.every(e=>e===EXT),'Unsupported extension');
  for(const key of ['skins','images','textures','cameras','materials'])assert(!j[key]?.length,'Unsupported GLB resource');
  assert(j.buffers?.length===1&&integer(j.buffers[0].byteLength,binLen-3,binLen),'Invalid embedded buffer');
  const views=j.bufferViews,acc=j.accessors,nodes=j.nodes,meshes=j.meshes;
  for(const a of [views,acc,nodes,meshes])assert(Array.isArray(a)&&integer(a.length,1,4096),'GLB resource count limit');
  function get(a,i){assert(integer(i,0,a.length-1),'GLB index out of bounds');return a[i];}
  function accessor(i,type){const a=get(acc,i),b=get(views,a.bufferView),nc={SCALAR:1,VEC3:3,VEC4:4}[type];
    const off=b.byteOffset??0,local=a.byteOffset??0,stride=b.byteStride??nc*4;
    assert(a.componentType===5126&&a.type===type&&!a.normalized&&!a.sparse&&integer(a.count,1,1048576),'Unsupported GLB accessor');
    assert(b.buffer===0&&integer(off,0,binLen)&&integer(b.byteLength,1,binLen-off)&&integer(local,0,b.byteLength)&&integer(stride,nc*4,252)&&stride%4===0&&(off+local)%4===0&&local+(a.count-1)*stride+nc*4<=b.byteLength,'Invalid GLB accessor bounds');
    return a;
  }
  const seen=new Set(),parents=new Set();let count=0,primitives=0;const spaces=new Set();
  for(const n of nodes){assert(!('matrix' in n||'skin' in n||'weights' in n||'extensions' in n),'Only TRS nodes are supported');for(const child of n.children??[]){get(nodes,child);assert(!parents.has(child),'Multiple parents');parents.add(child);}}
  const visit=(id,depth)=>{const n=get(nodes,id);assert(!seen.has(id)&&depth<=64,'Invalid node hierarchy');seen.add(id);
    if(n.mesh!==undefined){const mesh=get(meshes,n.mesh);assert(Array.isArray(mesh.primitives)&&mesh.primitives.length,'Missing primitives');for(const p of mesh.primitives){
      const e=p.extensions?.[EXT];assert(p.mode===0&&e?.kernel==='ellipse'&&!('indices' in p||'targets' in p||'material' in p)&&Object.keys(p.extensions).length===1,'Only unindexed Gaussian POINTS are supported');
      assert(['lin_rec709_display','srgb_rec709_display'].includes(e.colorSpace)&&(e.projection??'perspective')==='perspective'&&(e.sortingMethod??'cameraDistance')==='cameraDistance','Unsupported Gaussian primitive settings');spaces.add(e.colorSpace);
      const types={POSITION:'VEC3',[EXT+':ROTATION']:'VEC4',[EXT+':SCALE']:'VEC3',[EXT+':OPACITY']:'SCALAR',[EXT+':SH_DEGREE_0_COEF_0']:'VEC3'};
      if('COLOR_0' in p.attributes)types.COLOR_0='VEC4';assert(Object.keys(p.attributes).every(k=>k in types),'Only SH0 attributes are supported');
      const a=Object.entries(types).map(([k,t])=>accessor(p.attributes[k],t));assert(a.every(x=>x.count===a[0].count),'Gaussian attribute count mismatch');count+=a[0].count;primitives++;assert(count<=1048576&&primitives<=4096,'Gaussian resource limit');
    }}for(const c of n.children??[])visit(c,depth+1);};
  const scene=get(j.scenes??[],j.scene??0);for(const r of scene.nodes??[]){assert(!parents.has(r),'Invalid scene root');visit(r,0);}
  assert(seen.size===nodes.length&&count>0&&spaces.size===1,'No supported Gaussian scene or mixed colors');
  const clips=[];let tracks=0;for(const animation of j.animations??[]){const used=new Set();let duration=0;
    for(const c of animation.channels??[]){const path=c.target?.path;get(nodes,c.target?.node);assert(['translation','rotation','scale'].includes(path),'Only TRS animation is supported');const key=c.target.node+':'+path;assert(!used.has(key),'Duplicate channel');used.add(key);
      const s=get(animation.samplers??[],c.sampler);assert(['LINEAR','STEP'].includes(s.interpolation??'LINEAR'),'Unsupported interpolation');const a=accessor(s.input,'SCALAR'),b=accessor(s.output,path==='rotation'?'VEC4':'VEC3');assert(a.count===b.count&&a.count<=4096&&++tracks<=4096,'Invalid animation keys');
      const view=get(views,a.bufferView);const start=bin+8+(view.byteOffset??0)+(a.byteOffset??0),stride=view.byteStride??4;let previous=-1;
      for(let i=0;i<a.count;i++){const t=v.getFloat32(start+i*stride,true);assert(Number.isFinite(t)&&t>=0&&t>previous&&t<=3600,'Invalid animation times');previous=t;}duration=Math.max(duration,previous);
    }clips.push({name:animation.name??'',tracks:used.size,duration});
  }
  return {format:'glb',count,degree:0,coordinates:'glTF Y-up',colorSpace:[...spaces][0],clips,nodes:nodes.length,primitives};
}
export function inspectModel(buffer,name){if(/\.spz$/i.test(name))return inspectSPZ(buffer);if(/\.glb$/i.test(name))return inspectGLB(buffer);throw new Error('SPZまたはGLBを選択してください．');}
