const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync('js/api.js','utf8');
const start=source.indexOf('async function _ensurePreflightStoragePath(');
const end=source.indexOf('async function _preflightDirectCheck',start);
assert.ok(start>=0&&end>start);
const file={name:'test.pdf',size:25*1024*1024};
const user={uid:'owner',getIdToken:async()=> 'owner-token'};
let count=0,deny=false,networkError=false,changeAccount=false;
const uploads=[],requests=[],deleted=[];
const recovered='preflight_temp/owner/'+'a'.repeat(32)+'/source.pdf';
const ctx={auth:{currentUser:user},crypto:{randomUUID:()=>String(++count).padStart(32,'0')},
  window:{recoverTemporaryPdfUpload:async(error,f,u,prefix)=>{
    assert.equal(error.code,'storage/unauthorized');assert.equal(f,file);
    assert.equal(u,user);assert.equal(prefix,'preflight_temp');return recovered;
  }},
  _ensureStorage:async()=>({ref:path=>({put:async()=>{
    uploads.push(path);if(deny)throw Object.assign(new Error('denied'),{code:'storage/unauthorized'});
    if(changeAccount)ctx.auth.currentUser={uid:'other'};
  },delete:async()=>{deleted.push(path);}})}),
  _fetchLongPdfApi:async(endpoint,options)=>{
    assert.equal(options.headers.Authorization,'Bearer owner-token');
    const path=JSON.parse(options.body).storage_path;requests.push(path);
    if(networkError)throw new Error('network');
    return {ok:true,json:async()=>({path})};
  }};
vm.createContext(ctx);vm.runInContext(source.slice(start,end),ctx);
(async()=>{
  const [a,b]=await Promise.all([ctx._preflightStorageRequest('check-storage',file),ctx._preflightStorageRequest('fix-storage',file)]);
  assert.notEqual(a.path,b.path);assert.equal(uploads.length,2);assert.equal(deleted.length,2);
  deny=true;
  const c=await ctx._preflightStorageRequest('check-storage',file);
  assert.equal(c.path,recovered);assert.equal(deleted.at(-1),recovered);
  networkError=true;
  await assert.rejects(ctx._preflightStorageRequest('check-storage',file),/network/);
  assert.equal(deleted.at(-1),recovered);
  deny=false;networkError=false;changeAccount=true;
  const before=requests.length;
  await assert.rejects(ctx._preflightStorageRequest('check-storage',file),/계정/);
  assert.equal(requests.length,before);assert.equal(deleted.at(-1),uploads.at(-1));
  console.log('preflight independent staging passed');
})().catch(error=>{console.error(error);process.exitCode=1;});
