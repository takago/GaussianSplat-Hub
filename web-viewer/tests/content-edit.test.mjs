import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const src=readFileSync(new URL('../../server/web/content-editor.js',import.meta.url));
const {editData,submitEdit,editError}=await import('data:text/javascript;base64,'+src.toString('base64'));
const m={id:'12345678-1234-1234-1234-123456789abc',kind:'scene',revision:4,name:'作品',description:'説明',tags:['A','B']};
test('move and rename preserve revision; omit undefined thumbnail',()=>{
 const d=editData(m,{target_kind:'object',name:'新名称',thumbnail:undefined});
 assert.equal(d.get('revision'),'4');assert.equal(d.get('target_kind'),'object');assert.equal(d.get('name'),'新名称');assert.equal(d.get('tags'),'A,B');assert.equal(d.has('thumbnail'),false);
});
test('capture uses multipart and current collection; no credentials or URLs in body',async()=>{
 const blob=new Blob(['data'],{type:'image/png'});
 const result=await submitEdit(async(path,o)=>{assert.equal(path,'/v1/scenes/'+m.id+'/edit');assert.equal(o.method,'POST');assert.equal(o.body.get('thumbnail').name,'thumbnail.png');assert.equal(o.body.get('revision'),'4');assert.equal(o.body.has('api_key'),false);return Response.json({manifest:{...m,revision:5}});},m,{thumbnail:blob});assert.equal(result.manifest.revision,5);
});
test('localized duplicate and stale messages',()=>{
 assert.match(editError(new Error('409 {"detail":"Duplicate content name"}')), /同じ名称/);
 assert.match(editError(new Error('409 Content revision changed')), /一覧を更新/);
});
test('invalid identity rejected before request',async()=>await assert.rejects(submitEdit(async()=>{throw Error('unexpected fetch');},{...m,id:'../secret'},{}),/不正/));
