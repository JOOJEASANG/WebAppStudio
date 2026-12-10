const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('js/firebase-config.js','utf8');
const start = source.indexOf('window.recoverTemporaryPdfUpload =');
const end = source.indexOf('// Recover a rejected Firebase Storage SDK',start);
assert.ok(start>=0 && end>start);
const user={uid:'approved',getIdToken:async()=> 'id-token'};
const path='pdf_temp/approved/'+'a'.repeat(32)+'/source.pdf';
const body={storage_path:path,upload_url:'https://storage.googleapis.com/upload/session'};
const file={size:25*1024*1024};
const denied=Object.assign(new Error('denied'),{code:'storage/unauthorized'});
const calls=[];
let reply=body, ok=true, changeAccount=false;
const ctx={window:{},auth:{currentUser:user},firebase:{app:()=>({options:{projectId:'program-tool'}})},URL,
  fetch:async(url,options)=>{
    calls.push([url,options]);
    if(options.method==='POST'){
      if(changeAccount)ctx.auth.currentUser={uid:'other'};
      return {ok,status:ok?200:403,json:async()=>reply};
    }
    assert.equal(options.credentials,'omit');assert.equal(options.redirect,'error');
    assert.equal(options.headers.Authorization,undefined);assert.equal(options.body,file);
    return {ok:true,status:200};
  }};
vm.createContext(ctx);vm.runInContext(source.slice(start,end),ctx);
const recover=ctx.window.recoverTemporaryPdfUpload;
(async()=>{
  assert.equal(await recover(denied,file,user),path);
  assert.equal(calls.length,2);
  assert.equal(JSON.parse(calls[0][1].body).size_bytes,file.size);
  assert.equal(calls[0][1].headers.Authorization,'Bearer id-token');
  calls.length=0;
  await assert.rejects(recover(new Error('network'),file,user),/network/);
  assert.equal(calls.length,0);
  reply={...body,storage_path:'pdf_temp/other/'+'a'.repeat(32)+'/source.pdf'};
  await assert.rejects(recover(denied,file,user),/주소/);assert.equal(calls.length,1);
  calls.length=0;reply={...body,upload_url:'https://storage.googleapis.com.evil.example/session'};
  await assert.rejects(recover(denied,file,user),/주소/);assert.equal(calls.length,1);
  calls.length=0;
  const preflightPath=path.replace('pdf_temp/','preflight_temp/');
  reply={...body,storage_path:preflightPath};
  assert.equal(await recover(denied,file,user,'preflight_temp'),preflightPath);
  assert.equal(JSON.parse(calls[0][1].body).prefix,'preflight_temp');
  calls.length=0;
  await assert.rejects(recover(denied,file,user),/주소/);assert.equal(calls.length,1);
  calls.length=0;
  await assert.rejects(recover(denied,file,user,'pdf_sessions'),/영역/);assert.equal(calls.length,0);
  calls.length=0;reply=body;ok=false;
  await assert.rejects(recover(denied,file,user),/403/);assert.equal(calls.length,1);
  calls.length=0;ok=true;changeAccount=true;
  await assert.rejects(recover(denied,file,user),/계정/);assert.equal(calls.length,1);
  console.log('temporary PDF upload recovery passed');
})().catch(error=>{console.error(error);process.exitCode=1;});
