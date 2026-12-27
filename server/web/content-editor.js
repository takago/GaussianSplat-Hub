/* Catalogue edit dialog and shared multipart request. No persistent credentials. */
export function editData(m, changes={}) {
  const values={revision:m.revision,target_kind:m.kind,name:m.name,description:m.description||'',tags:(m.tags||[]).join(','),...changes};
  const data=new FormData();
  for(const [k,v] of Object.entries(values)){
    if(v===undefined||v===null)continue;
    if(k==='thumbnail')data.append(k,v,'thumbnail.png');else data.append(k,String(v));
  }
  return data;
}
export function editError(err){
  const s=String(err?.message||err);
  if(s.includes('Duplicate content name'))return '同じ種別に同じ名称の作品が存在します．別の名称にしてください．';
  if(s.includes('Content revision changed')||s.startsWith('404 '))return '作品が変更または削除されました．閉じて一覧を更新してください．';
  if(s.includes('Enable signing'))return '署名付き作品の編集にはServerの署名機能を有効にしてください．';
  return s;
}
export async function submitEdit(api,m,changes,signal){
  if(!['scene','object'].includes(m.kind)||!/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(m.id)||!Number.isSafeInteger(m.revision)||m.revision<1)throw Error('作品IDまたはリビジョンが不正です．');
  return (await api('/v1/'+m.kind+'s/'+m.id+'/edit',{method:'POST',body:editData(m,changes),signal})).json();
}
export function openContentEditor(entry,api,onChanged){
  const m=entry.manifest, dialog=document.createElement('dialog'), form=document.createElement('form');
  dialog.style.cssText='width:min(540px,90vw);max-width:90vw;padding:18px;border:1px solid #888;border-radius:10px';
  const el=(tag,t)=>{const e=document.createElement(tag);if(t!==undefined)e.textContent=t;return e;};
  const field=(label,input)=>{const l=el('label',label);l.append(input);form.append(l);return input;};
  const name=field('名称',el('input'));name.value=m.name;name.required=true;name.maxLength=200;
  const kind=field('種別',el('select'));kind.append(new Option('Scene','scene'),new Option('Object','object'));kind.value=m.kind;
  const description=field('説明',el('textarea'));description.value=m.description||'';description.maxLength=2000;description.rows=3;
  const tags=field('タグ（カンマ区切り）',el('input'));tags.value=(m.tags||[]).join(',');tags.maxLength=500;
  const thumb=field('サムネイル変更（任意）',el('input'));thumb.type='file';thumb.accept='image/png,image/jpeg';
  const removal=el('input');removal.type='checkbox';const removeLabel=el('label');removeLabel.append(removal,' サムネイルを削除');removeLabel.hidden=!m.files.thumbnail;form.append(removeLabel);
  thumb.onchange=()=>{if(thumb.files.length)removal.checked=false;};removal.onchange=()=>{if(removal.checked)thumb.value='';};
  form.append(el('p','モデル本体とUUIDは変更しません．SceneをObjectにしても撮影カメラは内部に保存されます．'));
  const message=el('p','Revision '+m.revision);message.setAttribute('role','status');form.append(message);
  const row=el('div');row.className='row';const cancel=el('button','キャンセル'),save=el('button','変更を保存');cancel.type='button';save.type='submit';save.className='primary';row.append(cancel,save);form.append(row);
  dialog.append(el('h2','コンテンツ編集'),form);document.body.append(dialog);
  let busy=false;const finish=()=>{if(!busy)dialog.remove();};cancel.onclick=finish;dialog.addEventListener('cancel',e=>{e.preventDefault();finish();});
  form.onsubmit=async e=>{e.preventDefault();if(busy)return;busy=true;save.disabled=cancel.disabled=true;message.textContent='保存中…';message.className='';let result;
    try{if(thumb.files[0]?.size>8*1024*1024)throw Error('サムネイルは8 MiB以下にしてください．');result=await submitEdit(api,m,{name:name.value,target_kind:kind.value,description:description.value,tags:tags.value,thumbnail:thumb.files[0],remove_thumbnail:removal.checked});}
    catch(err){message.textContent=editError(err);message.className='error';return;}
    finally{busy=false;save.disabled=cancel.disabled=false;}
    dialog.remove();await onChanged(result);
  };
  dialog.showModal();
}
