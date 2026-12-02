const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync('pdf-editor/index.html', 'utf8');
const start = html.indexOf('let pdfLayoutPreviewEpoch = 0;');
const end = html.indexOf('\nupdateActualSizeUi();', start);
assert(start >= 0 && end > start);
const elements = Object.fromEntries(['bookletCheck','previewBtn','downloadBtn','previewScroll','previewInfo','previewPages'].map(id => [id, {checked:false}]));
const pending = [];
const publications = [];
const context = {
  nup:2, parsedPages:[{excluded:false},{excluded:false},{excluded:false},{excluded:false}],
  previewCanvases:[], landscape:false, BOOKLET_STRIPS:{2:1,4:2},
  $:id=>elements[id], document:{getElementById:id=>elements[id]},
  showStatus(){}, hideStatus(){}, updateBookletPadInfo(){},
  showPreviewError(stage,error){throw error;},
  setTimeout(callback){queueMicrotask(callback);},
  workPreviewPixelsPerMm(){return 1;},
  buildAllPages(){const layout=context.nup;return new Promise(resolve=>pending.push({layout, resolve}));},
  displayPreview(canvases){publications.push(canvases.map(canvas=>canvas.layout));},
  groupByNup(){return [{n:context.nup,pages:context.parsedPages}]},
  getSettings(){return {pw:210,ph:297};},
};
context.window=context;
vm.createContext(context);
vm.runInContext(html.slice(start,end),context);
const waitFor=async predicate=>{for(let i=0;i<100;i++){if(predicate())return;await Promise.resolve();}throw Error('render did not start')};
(async()=>{
  const old=context.triggerPreview();
  await waitFor(()=>pending.length===1);
  assert.equal(pending[0].layout,2);
  context.nup=1;
  context.invalidatePdfLayoutPreview();
  const latest=context.triggerPreview();
  await waitFor(()=>pending.length===2);
  const single=Array.from({length:4},()=>({width:120,height:180,layout:1}));
  pending[1].resolve(single);
  await latest;
  assert.equal(context.previewCanvases.length,4);
  assert.equal(elements.previewPages.textContent,'총 4페이지');
  const stale=[{width:120,height:180,layout:2},{width:120,height:180,layout:2}];
  pending[0].resolve(stale);
  await old;
  assert.deepEqual(publications,[[1,1,1,1]],'old two-up result must never publish after one-up');
  assert.equal(context.previewCanvases[0],single[0]);
  assert.equal(stale[0].width,1);
  // A late, disabled repetition helper must not cancel a one-up preview.
  const last=context.triggerPreview();
  await waitFor(()=>pending.length===3);
  context.PdfEditorNupRepeat={enabled:()=>false,count:()=>2};
  pending[2].resolve(single);
  await last;
  assert.equal(publications.length,2);
  assert.equal(elements.downloadBtn.disabled,false);
  console.log('latest N-up preview behavior passed');
})().catch(error=>{console.error(error);process.exitCode=1;});
