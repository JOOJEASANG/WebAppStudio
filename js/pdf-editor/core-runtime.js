// Canonical lightweight PDF editor core-module manifest.
// Keep the default editor close to the 21b36a9 runtime footprint. Advanced
// page transforms are loaded only when the dedicated advanced profile is used.
(function(){
  'use strict';
  if(window.__pdfEditorCoreRuntimeV1)return;
  window.__pdfEditorCoreRuntimeV1=true;

  const MODULES=Object.freeze([
    {id:'pdfEditorFontRenderFixScriptV1',src:'/js/pdf-editor/font-render-fix.js?v=20260618-1'},
    {id:'pdfEditorUploadFixScriptV1',src:'/js/pdf-editor/upload-fix.js?v=20260724-5'},
    {id:'pdfEditorLivePreviewScriptV1',src:'/js/pdf-editor/live-preview.js?v=20260724-4'},
    {id:'pdfEditorLayoutExportScriptV1',src:'/js/pdf-editor/layout-export.js?v=20261112-5'},
    {id:'pdfEditorPageCountHintScriptV1',src:'/js/pdf-editor/page-count-hint.js?v=20261112-4'},
    {id:'pdfEditorNupHelperScriptV1',src:'/js/pdf-editor/nup-helper.js?v=20261014-4'},
    {id:'pdfEditorPreviewRowDefaultScriptV1',src:'/js/pdf-editor/preview-row-default.js?v=20260831-1'},
    {id:'pdfEditorDividerHelperScriptV1',src:'/js/pdf-editor/divider-helper.js?v=20260914-5'}
  ]);

  // These helpers belong to the normal editor's N-UP/booklet/divider workflow.
  // The advanced profile is intentionally a minimal precision editor and does
  // not load them. Internal advanced `nup-*` modules are different: they power
  // single-page position/scale editing and remain loaded by advanced-runtime.
  const ADVANCED_UNUSED_CORE_IDS=new Set([
    'pdfEditorNupHelperScriptV1',
    'pdfEditorDividerHelperScriptV1'
  ]);

  const context=()=>window.ProgramStudioPdfEditorRuntimeContext||{};

  function isAdvancedProfile(){
    if(document.documentElement.dataset.pdfEditorProfile==='advanced')return true;
    const value=new URLSearchParams(String(location.search||'')).get('profile');
    return String(value||'').trim().toLowerCase()==='advanced';
  }

  function ensureBookletStylesheet(){
    if(document.getElementById('pdfBookletMenuSafeCssV1'))return;
    const link=document.createElement('link');
    link.id='pdfBookletMenuSafeCssV1';
    link.rel='stylesheet';
    link.href='/css/pdf-booklet-menu-safe.css?v=20260902-1';
    document.head.appendChild(link);
  }

  function installUploadOrderModeSafety(){
    if(window.__pdfUploadOrderModeSafetyV1)return;
    window.__pdfUploadOrderModeSafetyV1=true;
    document.addEventListener('click',event=>{
      if(!event.target?.closest?.('.mode-btn,#uploadZone'))return;
      window.__pdfUploadOrderRequestedMode='';
    },true);
  }

  function fallbackLoad(id,src){
    const existing=document.getElementById(id);
    if(existing&&existing.dataset.loaded==='true')return Promise.resolve(true);
    return new Promise((resolve,reject)=>{
      const script=existing||document.createElement('script');
      if(!existing){
        script.id=id;
        script.src=src;
        script.async=false;
        document.head.appendChild(script);
      }
      script.addEventListener('load',()=>{script.dataset.loaded='true';resolve(true);},{once:true});
      script.addEventListener('error',()=>reject(new Error(`PDF core runtime failed: ${id}`)),{once:true});
    });
  }

  function loadEntry(entry){
    const loader=context().load;
    return typeof loader==='function'?loader(entry.id,entry.src):fallbackLoad(entry.id,entry.src);
  }

  function loadUploadOrderUi(){
    const id='pdfUploadOrderUiScriptV1';
    const src='/js/pdf-editor/upload-order-ui.js?v=20260831-1';
    const loader=context().load;
    return typeof loader==='function'?loader(id,src):fallbackLoad(id,src);
  }

  function loadNupRepeat(){
    const id='pdfNupRepeatScriptV1';
    const src='/js/pdf-editor/nup-repeat.js?v=20261014-4';
    const loader=context().load;
    return typeof loader==='function'?loader(id,src):fallbackLoad(id,src);
  }

  function loadAdvancedProfileScope(){
    const id='pdfEditorAdvancedProfileScopeScriptV1';
    const src='/js/pdf-editor/advanced-profile-scope.js?v=20260908-2';
    const loader=context().load;
    return typeof loader==='function'?loader(id,src):fallbackLoad(id,src);
  }

  function loadAdvancedRuntime(){
    const id='pdfEditorAdvancedRuntimeScriptV1';
    const src='/js/pdf-editor/advanced-runtime.js?v=20260908-1';
    const loader=context().load;
    return loadAdvancedProfileScope().then(()=>{
      const pending=typeof loader==='function'?loader(id,src):fallbackLoad(id,src);
      return pending.then(()=>{
        const runtime=window.PdfEditorAdvancedRuntime;
        if(!runtime||typeof runtime.loadAll!=='function')throw new Error('PDF advanced runtime API is unavailable');
        return runtime.loadAll();
      });
    });
  }

  function loadAll(){
    const advanced=isAdvancedProfile();
    if(!advanced)ensureBookletStylesheet();
    installUploadOrderModeSafety();
    const seen=new Set();
    const pending=[];
    for(const entry of MODULES){
      if(!entry.id||!entry.src||seen.has(entry.id))continue;
      if(advanced&&ADVANCED_UNUSED_CORE_IDS.has(entry.id))continue;
      seen.add(entry.id);
      pending.push(loadEntry(entry));
    }
    pending.push(loadUploadOrderUi());
    document.documentElement.dataset.pdfEditorProfile=advanced?'advanced':'lightweight';
    return Promise.all(pending)
      .then(()=>advanced?loadAdvancedRuntime():(document.documentElement.dataset.pdfDedicatedApp==='booklet'?true:loadNupRepeat()))
      .then(()=>{
        document.documentElement.dataset.pdfCoreRuntime='1';
        return true;
      });
  }

  window.PdfEditorCoreRuntime={
    loadAll,
    isAdvancedProfile,
    modules:MODULES.map(({id,src})=>({id,src})),
    stage:'pdf-editor-core-runtime-manifest-v1',
    profileStage:'lightweight-default-advanced-query-v1'
  };
})();
