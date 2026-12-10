import test from 'node:test';
import assert from 'node:assert/strict';
import { readDelivery, processAdvancedPdf } from '../js/pdf-editor-advanced/api.js';

test('advanced PDF storage result uses its attachment URL without fetching it as a blob', async () => {
  const nativeFetch = globalThis.fetch;
  let fetchCalls = 0;
  globalThis.fetch = async () => { fetchCalls += 1; throw new Error('CORS-blocked fetch'); };
  try {
    const signedUrl = 'https://storage.googleapis.com/test-bucket/pdf_results%2Fexport.pdf?X-Goog-Signature=example';
    const response = new Response(JSON.stringify({
      delivery: 'storage',
      filename: 'advanced-edited.pdf',
      storage_path: 'pdf_results/test/export.pdf',
      download_url: signedUrl,
      size_bytes: 1024,
    }), { headers: { 'content-type': 'application/json' } });
    const result = await readDelivery(response);
    assert.equal(result.delivery, 'storage');
    assert.equal(result.download_url, signedUrl);
    assert.equal(result.filename, 'advanced-edited.pdf');
    assert.equal(fetchCalls, 0, 'cross-origin storage result must not be fetched as a blob');
  } finally {
    globalThis.fetch = nativeFetch;
  }
});

test('advanced PDF direct-response compatibility keeps binary downloads', async () => {
  const response = new Response(new Blob(['%PDF-1.4\n%%EOF'], { type: 'application/pdf' }), {
    headers: { 'content-type': 'application/pdf' },
  });
  const result = await readDelivery(response);
  assert.ok(result instanceof Blob);
  assert.ok(result.size > 0);
});

test('advanced PDF rejects unsafe or absent storage result URLs', async () => {
  const unsafe = new Response(JSON.stringify({
    delivery: 'storage',
    download_url: 'javascript:alert(1)',
  }), { headers: { 'content-type': 'application/json' } });
  await assert.rejects(() => readDelivery(unsafe), /안전한 PDF 다운로드 주소/);

  const missing = new Response(JSON.stringify({ delivery: 'storage' }), {
    headers: { 'content-type': 'application/json' },
  });
  await assert.rejects(() => readDelivery(missing), /다운로드 정보가 올바르지/);
});


test('advanced PDF rejects unrelated HTTPS origins and empty binary results', async () => {
  const response = new Response(JSON.stringify({delivery:'storage',download_url:'https://example.com/file.pdf'}),{headers:{'content-type':'application/json'}});
  await assert.rejects(()=>readDelivery(response),/안전한 PDF 다운로드 주소/);
  await assert.rejects(()=>readDelivery(new Response(new Blob([]),{headers:{'content-type':'application/pdf'}})),/비어 있습니다/);
});


test('advanced PDF retries an expired saved source once with current original and unchanged settings', async () => {
  const nativeFetch=globalThis.fetch, previousAuth=globalThis.auth, previousFirebase=globalThis.firebase, previousWindow=globalThis.window;
  const requests=[],uploads=[],deletes=[];
  const file=new Blob(['%PDF-1.4\n%%EOF'],{type:'application/pdf'});
  const user={uid:'retry-user',getIdToken:async()=> 'fresh-token'};
  globalThis.auth={currentUser:user};
  globalThis.window={PdfAdvancedSessionPersistence:{reusableSourcePaths:()=>({docId:'old',paths:['pdf_advanced_sessions/retry-user/old/source.pdf']})}};
  globalThis.firebase={app:()=>({options:{projectId:'program-tool'}}),storage:()=>({ref:path=>({
    put(){uploads.push(path);return {on(_name,_progress,_error,done){queueMicrotask(done);}};},
    async delete(){deletes.push(path);}
  })})};
  globalThis.fetch=async (_url,init)=>{
    requests.push(JSON.parse(init.body));
    if(requests.length===1)return new Response(JSON.stringify({code:'PDF_ADVANCED_STORAGE_NOT_FOUND',detail:'missing'}),{status:404,headers:{'content-type':'application/json'}});
    return new Response(JSON.stringify({delivery:'storage',download_url:'https://storage.googleapis.com/bucket/result.pdf'}),{headers:{'content-type':'application/json'}});
  };
  try{
    const settings={pages:[{page_index:0,rotation:90}]};
    const result=await processAdvancedPdf([file],settings);
    assert.equal(result.delivery,'storage');
    assert.equal(requests.length,2);
    assert.equal(requests[0].source_session_doc,'old');
    assert.equal(requests[1].source_session_doc,null);
    assert.deepEqual(requests[1].settings,settings);
    assert.equal(uploads.length,1);
    assert.equal(requests[1].storage_paths[0],uploads[0]);
    assert.deepEqual(deletes,[]);
  }finally{globalThis.fetch=nativeFetch;globalThis.auth=previousAuth;globalThis.firebase=previousFirebase;globalThis.window=previousWindow;}
});
