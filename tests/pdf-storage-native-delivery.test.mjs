import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
for(const [path,name,endMarker] of [
  ['js/pdf-suite/direct-tool-large-storage.js','deliveryBlob','\n  }'],
  ['js/pdf-large-output-tiling.js','readDelivery','\n\n  async function requestTiling']
]){
  test(path+' delivers stored results without cross-origin buffering',async()=>{
    const source=fs.readFileSync(new URL('../'+path,import.meta.url),'utf8');
    const start=source.indexOf('async function '+name+'(');
    const end=source.indexOf(endMarker,start)+(name==='deliveryBlob'?4:0);
    assert.ok(start>=0&&end>start);
    const context={URL,fetch:()=>{throw Error('cross-origin fetch must not be called');}};
    vm.createContext(context);vm.runInContext(source.slice(start,end),context);
    const response=url=>new Response(JSON.stringify({delivery:'storage',download_url:url,filename:'output.pdf'}),{headers:{'content-type':'application/json'}});
    const result=await context[name](response('https://storage.googleapis.com/bucket/result.pdf'));
    assert.equal(result.download_url,'https://storage.googleapis.com/bucket/result.pdf');
    await assert.rejects(()=>context[name](response('https://example.com/result.pdf')),/안전하지 않은/);
    await assert.rejects(()=>context[name](new Response(new Blob([]),{headers:{'content-type':'application/pdf'}})),/비어 있습니다/);
  });
}
