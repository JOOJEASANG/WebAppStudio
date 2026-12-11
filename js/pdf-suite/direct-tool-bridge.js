// Connect PDF Utility menu items straight to their actual workflow in the right stage.
(function(){
  'use strict';
  if(window.__programStudioPdfUtilityDirectBridgeV1)return;
  window.__programStudioPdfUtilityDirectBridgeV1=true;

  const TYPES=new Map([
    ['시각적 페이지 정리','visual'],
    ['빈 페이지 자동 제거','remove-blank'],
    ['스캔 빈 페이지 정리','remove-blank'],
    ['이미지 → PDF','image-to-pdf'],
    ['PDF 이미지 변환','pdf-to-image'],
    ['여백·크롭·배경','background-crop'],
    ['AES-256 암호 설정','encrypt'],
    ['암호 해제','decrypt'],
    ['PDF 프리플라이트','preflight'],
    ['문서 구조·인쇄 진단','preflight'],
    ['안전 자동 수정','auto-fix'],
    ['PDF 압축','compress'],
    ['스캔 PDF 압축','compress']
  ]);
  const PUBLIC_TYPES=new Set(['visual','image-to-pdf','pdf-to-image']);
  const LIBS={
    pdfLib:'https://cdn.jsdelivr.net/npm/pdf-lib@1.17.1/dist/pdf-lib.min.js',
    pdfjs:'https://cdn.jsdelivr.net/npm/pdfjs-dist@3.11.174/build/pdf.min.js',
    pdfWorker:'https://cdn.jsdelivr.net/npm/pdfjs-dist@3.11.174/build/pdf.worker.min.js',
    jszip:'https://cdn.jsdelivr.net/npm/jszip@3.10.1/dist/jszip.min.js'
  };
  let visualState=null,visualLoadId=0;
  const $=id=>document.getElementById(id);
  const esc=value=>String(value??'').replace(/[&<>"']/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));

  function installStyle(){
    if($('pdfUtilityDirectBridgeStyle'))return;
    const style=document.createElement('style');
    style.id='pdfUtilityDirectBridgeStyle';
    style.textContent=`
      .pdfud-card{background:#fff;border:1px solid #dce5ef;border-radius:16px;padding:22px;min-height:100%;box-shadow:0 8px 24px rgba(15,23,42,.05)}
      .pdfud-grid{display:grid;grid-template-columns:minmax(280px,420px) minmax(0,1fr);gap:18px;align-items:start}.pdfud-panel{border:1px solid #e2e8f0;border-radius:14px;padding:16px;background:#fbfdff}.pdfud-panel h3{font-size:14px;color:#0f2f59;margin:0 0 6px}.pdfud-copy{font-size:12px;line-height:1.6;color:#64748b;margin-bottom:13px}.pdfud-file{display:block;border:2px dashed #bfd0df;border-radius:13px;padding:24px 14px;text-align:center;background:#fff;cursor:pointer;font-size:12px;font-weight:900;color:#335}.pdfud-file:hover{border-color:#60a5fa;background:#f8fbff}.pdfud-file input{position:absolute!important;width:1px!important;height:1px!important;opacity:0!important;overflow:hidden!important;clip-path:inset(50%)!important;pointer-events:none!important}.pdfud-file:focus-within{border-color:#2563eb;outline:3px solid #bfdbfe;outline-offset:2px}.pdfud-selected{font-size:12px;color:#0e7490;margin-top:8px;word-break:break-all;min-height:14px}.pdfud-field{display:grid;gap:5px;margin-top:11px}.pdfud-field label{font-size:12px;font-weight:900;color:#475569}.pdfud-field input,.pdfud-field select{width:100%;border:1px solid #cbd5e1;border-radius:9px;padding:9px 10px;background:#fff;font:750 13px Pretendard,"Noto Sans KR",sans-serif}.pdfud-row{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}.pdfud-row.four{grid-template-columns:repeat(4,minmax(0,1fr))}.pdfud-run{width:100%;border:0;border-radius:10px;padding:11px 14px;margin-top:14px;background:linear-gradient(135deg,#12396d,#1d9bb2);color:#fff;font:900 13px Pretendard,"Noto Sans KR",sans-serif;cursor:pointer}.pdfud-run:disabled{opacity:.45;cursor:not-allowed}.pdfud-status{margin-top:10px;border-radius:9px;padding:9px 10px;background:#eff6ff;color:#1d4ed8;font-size:12px;line-height:1.5;display:none}.pdfud-status.show{display:block}.pdfud-status.error{background:#fef2f2;color:#dc2626}.pdfud-result{min-height:300px}.pdfud-empty{min-height:300px;display:grid;place-items:center;text-align:center;color:#94a3b8;font-size:12px;line-height:1.6}.pdfud-result-head{display:flex;align-items:center;gap:10px;margin-bottom:12px}.pdfud-score{width:56px;height:56px;border-radius:50%;display:grid;place-items:center;background:#e0f2fe;color:#075985;font-size:17px;font-weight:950}.pdfud-checks{display:grid;gap:8px}.pdfud-check{border:1px solid #e2e8f0;border-radius:10px;padding:10px 11px;background:#fff}.pdfud-check strong{font-size:12px}.pdfud-check p{font-size:12px;color:#64748b;line-height:1.5;margin:4px 0 0}.pdfud-check.fail{border-color:#fecaca}.pdfud-check.warning{border-color:#fde68a}.pdfud-visual-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(115px,1fr));gap:10px}.pdfud-page{position:relative;border:1px solid #dbe4ee;border-radius:10px;padding:7px;background:#fff}.pdfud-page canvas{width:100%;height:auto;display:block;background:#fff}.pdfud-page.removed{opacity:.35}.pdfud-page-tools{display:flex;gap:3px;justify-content:center;margin-top:6px}.pdfud-page-tools button{border:1px solid #dbe4ee;background:#f8fafc;border-radius:6px;padding:4px 5px;font-size:12px;cursor:pointer}.pdfud-page-num{text-align:center;font-size:12px;color:#64748b;margin-top:4px}.pdfud-inline-note{font-size:12px;line-height:1.55;color:#64748b;background:#f8fafc;border:1px solid #e2e8f0;border-radius:9px;padding:9px 10px;margin-top:10px}
      @media(max-width:900px){.pdfud-grid{grid-template-columns:1fr}.pdfud-row.four{grid-template-columns:repeat(2,minmax(0,1fr))}}
    `;
    document.head.appendChild(style);
  }

  function typeFor(name){return TYPES.get(String(name||''))||'';}
  function requiresAuth(name){const type=typeFor(name);return type? !PUBLIC_TYPES.has(type):undefined;}
  function handles(name){return TYPES.has(String(name||''));}
  function stage(){return $('pdfUtilityStageBody');}
  function filenameBase(file){return String(file?.name||'document.pdf').replace(/\.pdf$/i,'').replace(/[\\/:*?"<>|]+/g,'_').slice(0,80)||'document';}
  function download(blob,name){const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download=name;document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),60000);}
  function setStatus(root,text,error=false){const el=root.querySelector('.pdfud-status');if(!el)return;el.textContent=text;el.className='pdfud-status show'+(error?' error':'');}
  function selected(root,value){
    const el=root.querySelector('.pdfud-selected');if(!el)return;
    const files=Array.isArray(value)?value:value?[value]:[];
    const valid=files.filter(item=>item&&typeof item.name==='string'&&Number.isFinite(item.size));
    el.textContent=valid.length?valid.map(file=>file.name).join(', ')+' · '+valid.length+'개 · '+(valid.reduce((total,file)=>total+file.size,0)/1048576).toFixed(1)+'MB':'';
    const run=root.querySelector('.pdfud-run');
    if(run)run.disabled=!valid.length;
  }
  function fileValid(file,maxMB=200){if(!file)throw new Error('PDF 파일을 선택하세요.');if(file.type!=='application/pdf'&&!/\.pdf$/i.test(file.name))throw new Error('PDF 파일만 선택할 수 있습니다.');if(file.size>maxMB*1024*1024)throw new Error(`PDF 한 파일은 최대 ${maxMB}MB까지 지원합니다.`);}
  async function token(){const user=window.auth?.currentUser;if(!user)throw new Error('로그인이 필요합니다.');return user.getIdToken();}
  async function readError(resp){try{const data=await resp.clone().json();return data.detail||data.message||`서버 오류 (${resp.status})`;}catch(_){return (await resp.text().catch(()=>''))||`서버 오류 (${resp.status})`;}}
  async function readBlob(resp){const type=resp.headers.get('content-type')||'';if(!type.includes('application/json'))return resp.blob();const data=await resp.json();if(data?.delivery==='storage'&&data.download_url){const out=await fetch(data.download_url,{cache:'no-store'});if(!out.ok)throw new Error('완성 파일을 내려받지 못했습니다.');return out.blob();}throw new Error('완성 PDF 정보가 올바르지 않습니다.');}
  async function pdfTool(op,file,params={}){fileValid(file);const form=new FormData();form.append('file',file);form.append('params',JSON.stringify(params));if(params.quality)form.append('quality',params.quality);if(params.password!==undefined)form.append('password',params.password);const resp=await fetch(`/api/pdf-tools/${op}`,{method:'POST',headers:{Authorization:`Bearer ${await token()}`},body:form});if(!resp.ok)throw new Error(await readError(resp));return {blob:await readBlob(resp),headers:resp.headers};}
  async function preflight(file){fileValid(file);if(file.size>20*1024*1024)throw new Error('문서 진단의 직접 업로드는 20MB 이하를 지원합니다.');const form=new FormData();form.append('file',file);const resp=await fetch('/api/preflight/check',{method:'POST',headers:{Authorization:`Bearer ${await token()}`},body:form});if(!resp.ok)throw new Error(await readError(resp));return resp.json();}
  function basePanel(tool,extra='',accept='.pdf,application/pdf',multiple=false){
    const root=document.createElement('section');root.className='pdfud-card';root.dataset.pdfudTool=tool.name;
    root.innerHTML=`<div class="pdfud-grid"><div class="pdfud-panel"><h3>${esc(tool.name)}</h3><div class="pdfud-copy">${esc(tool.desc||'파일을 선택하면 이 화면에서 바로 작업합니다.')}</div><label class="pdfud-file">📂 ${multiple?'파일 선택':'PDF 파일 선택'}<input class="pdfud-file-input" type="file" accept="${esc(accept)}" ${multiple?'multiple':''}></label><div class="pdfud-selected" role="status" aria-live="polite"></div>${extra}<button type="button" class="pdfud-run" disabled>실행</button><div class="pdfud-status"></div></div><div class="pdfud-panel pdfud-result"><div class="pdfud-empty">처리 결과와 미리보기가 이곳에 표시됩니다.</div></div></div>`;
    return root;
  }

  function mountSimple(tool,type){
    let extra='';
    if(type==='compress')extra='<div class="pdfud-field"><label>압축 품질</label><select data-opt="quality"><option value="low">작은 용량</option><option value="medium" selected>균형</option><option value="high">선명</option></select></div>';
    if(type==='encrypt')extra='<div class="pdfud-field"><label>새 비밀번호</label><input data-opt="password" type="password" minlength="4" maxlength="32" placeholder="4~32자"></div><div class="pdfud-field"><label>비밀번호 확인</label><input data-opt="password2" type="password" minlength="4" maxlength="32"></div>';
    if(type==='decrypt')extra='<div class="pdfud-field"><label>현재 비밀번호</label><input data-opt="password" type="password" placeholder="PDF 열기 비밀번호" autocomplete="off"></div><div class="pdfud-copy">정확한 열기 비밀번호가 필요합니다. 비밀번호를 모르는 암호화 PDF는 이 기능으로 해독할 수 없습니다. 열기 암호 없이 권한만 제한된 파일은 별도로 확인할 수 있습니다.</div>';
    const root=basePanel(tool,extra);stage().appendChild(root);let file=null;const input=root.querySelector('.pdfud-file-input');input.addEventListener('change',()=>{file=input.files?.[0]||null;selected(root,file);});
    root.querySelector('.pdfud-run').addEventListener('click',async()=>{const btn=root.querySelector('.pdfud-run');try{fileValid(file);btn.disabled=true;setStatus(root,'처리 중...');let result,name;
      if(type==='remove-blank'){result=await pdfTool('remove-blank',file);name=`${filenameBase(file)}_빈페이지제거.pdf`;}
      if(type==='compress'){result=await pdfTool('compress',file,{quality:root.querySelector('[data-opt="quality"]').value});name=`${filenameBase(file)}_압축.pdf`;}
      if(type==='encrypt'){const pw=root.querySelector('[data-opt="password"]').value,pw2=root.querySelector('[data-opt="password2"]').value;if(pw.length<4)throw new Error('비밀번호는 4자 이상 입력하세요.');if(pw!==pw2)throw new Error('비밀번호 확인이 일치하지 않습니다.');result=await pdfTool('encrypt',file,{password:pw});name=`${filenameBase(file)}_암호설정.pdf`;}
      if(type==='decrypt'){const pw=root.querySelector('[data-opt="password"]').value;if(!pw)throw new Error('현재 비밀번호를 입력하세요.');result=await pdfTool('decrypt',file,{password:pw});name=`${filenameBase(file)}_암호해제.pdf`;}
      download(result.blob,name);root.querySelector('.pdfud-result').innerHTML=`<div class="pdfud-empty"><div><strong style="display:block;color:#166534;font-size:15px">완료</strong><p>${esc(name)} 다운로드가 시작되었습니다.</p></div></div>`;setStatus(root,'완료되었습니다.');
    }catch(error){setStatus(root,error.message||'처리 중 오류가 발생했습니다.',true);}finally{btn.disabled=false;}});
  }

  function mountPreflight(tool){const root=basePanel(tool);stage().appendChild(root);let file=null;const input=root.querySelector('.pdfud-file-input');input.addEventListener('change',()=>{file=input.files?.[0]||null;selected(root,file);});root.querySelector('.pdfud-run').textContent='진단 시작';root.querySelector('.pdfud-run').addEventListener('click',async()=>{const btn=root.querySelector('.pdfud-run');try{fileValid(file);btn.disabled=true;setStatus(root,'문서를 진단하는 중...');const report=await preflight(file);const checks=Array.isArray(report.checks)?report.checks:[];root.querySelector('.pdfud-result').innerHTML=`<div class="pdfud-result-head"><div class="pdfud-score">${Number(report.score||0)}</div><div><strong>${esc(report.filename||file.name)}</strong><div class="pdfud-copy" style="margin:3px 0 0">${Number(report.page_count||0)}페이지 · 항목 ${checks.length}개</div></div></div><div class="pdfud-checks">${checks.map(c=>`<div class="pdfud-check ${esc(c.severity||'')}"><strong>${c.severity==='fail'?'❌':c.severity==='warning'?'⚠️':'✅'} ${esc(c.label||'검사 항목')}</strong><p>${esc(c.detail||'')}</p></div>`).join('')}</div>`;setStatus(root,'진단이 완료되었습니다.');}catch(error){setStatus(root,error.message||'진단 중 오류가 발생했습니다.',true);}finally{btn.disabled=false;}});}

  function mountFix(tool){
    const root=basePanel(tool);
    stage().appendChild(root);
    const input=root.querySelector('.pdfud-file-input');
    const legacyRun=root.querySelector('.pdfud-run');
    // Print corrections have their own mandatory preview/confirmation buttons.
    if(legacyRun)legacyRun.hidden=true;
    let file=null;
    const widget=window.PdfPrintAutoFix?.mountStandalone(root,()=>file);
    if(!widget){
      setStatus(root,'인쇄 보정 화면을 준비하지 못했습니다. 새로고침 후 다시 시도해 주세요.',true);
      return;
    }
    input.addEventListener('change',()=>{
      file=input.files?.[0]||null;
      selected(root,file);
      widget.sync();
    });
  }

  function loadScript(id,src,ready){return new Promise((resolve,reject)=>{if(ready?.())return resolve();let el=$(id);if(el){el.addEventListener('load',()=>resolve(),{once:true});el.addEventListener('error',()=>reject(new Error('필요한 라이브러리를 불러오지 못했습니다.')),{once:true});return;}el=document.createElement('script');el.id=id;el.src=src;el.onload=()=>resolve();el.onerror=()=>reject(new Error('필요한 라이브러리를 불러오지 못했습니다.'));document.head.appendChild(el);});}
  async function ensurePdfLib(){await loadScript('pdfudPdfLib',LIBS.pdfLib,()=>Boolean(window.PDFLib));return window.PDFLib;}
  async function ensurePdfJs(){await loadScript('pdfudPdfJs',LIBS.pdfjs,()=>Boolean(window.pdfjsLib));window.pdfjsLib.GlobalWorkerOptions.workerSrc=LIBS.pdfWorker;return window.pdfjsLib;}
  async function ensureZip(){await loadScript('pdfudZip',LIBS.jszip,()=>Boolean(window.JSZip));return window.JSZip;}

  function mountImage(tool,type){const pdfMode=type==='pdf-to-image';const extra=pdfMode?'<div class="pdfud-row"><div class="pdfud-field"><label>형식</label><select data-opt="format"><option value="png">PNG</option><option value="jpg">JPG</option></select></div><div class="pdfud-field"><label>DPI</label><select data-opt="dpi"><option>96</option><option selected>150</option><option>200</option><option>300</option></select></div></div>':'<div class="pdfud-field"><label>페이지 크기</label><select data-opt="size"><option value="auto">이미지 크기</option><option value="a4" selected>A4</option></select></div>';const root=basePanel(tool,extra,pdfMode?'.pdf,application/pdf':'.jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp',!pdfMode);stage().appendChild(root);let files=[];const input=root.querySelector('.pdfud-file-input');input.addEventListener('change',()=>{files=Array.from(input.files||[]);selected(root,files);});root.querySelector('.pdfud-run').textContent=pdfMode?'이미지로 변환':'PDF 만들기';root.querySelector('.pdfud-run').addEventListener('click',async()=>{const btn=root.querySelector('.pdfud-run');try{if(!files.length)throw new Error('파일을 선택하세요.');btn.disabled=true;setStatus(root,'변환 준비 중...');if(pdfMode){const file=files[0];fileValid(file);const pdfjs=await ensurePdfJs(),Zip=await ensureZip();const pdf=await pdfjs.getDocument({data:await file.arrayBuffer()}).promise;const zip=new Zip(),dpi=Number(root.querySelector('[data-opt="dpi"]').value),format=root.querySelector('[data-opt="format"]').value;for(let i=1;i<=pdf.numPages;i++){setStatus(root,`${i}/${pdf.numPages} 페이지 변환 중...`);const page=await pdf.getPage(i),base=page.getViewport({scale:1}),scale=dpi/72,view=page.getViewport({scale});const canvas=document.createElement('canvas');canvas.width=Math.ceil(view.width);canvas.height=Math.ceil(view.height);const ctx=canvas.getContext('2d');ctx.fillStyle='#fff';ctx.fillRect(0,0,canvas.width,canvas.height);await page.render({canvasContext:ctx,viewport:view}).promise;const blob=await new Promise((resolve,reject)=>canvas.toBlob(b=>b?resolve(b):reject(new Error('이미지 변환 실패')),format==='png'?'image/png':'image/jpeg',.92));zip.file(`${filenameBase(file)}_${String(i).padStart(3,'0')}.${format}`,blob);canvas.width=1;canvas.height=1;}download(await zip.generateAsync({type:'blob'}),`${filenameBase(file)}_이미지.zip`);await pdf.destroy?.();}else{if(files.length>20)throw new Error('이미지는 최대 20장까지 선택하세요.');const {PDFDocument}=await ensurePdfLib(),pdf=await PDFDocument.create();for(const file of files){
        const extension=String(file.name||'').toLowerCase();
        const isPng=file.type==='image/png'||/\.png$/.test(extension);
        const isJpeg=file.type==='image/jpeg'||/\.jpe?g$/.test(extension);
        const isWebp=file.type==='image/webp'||/\.webp$/.test(extension);
        if(!isPng&&!isJpeg&&!isWebp)throw new Error('JPG·PNG·WebP 이미지만 지원합니다.');
        if(file.size>50*1024*1024)throw new Error('이미지 한 장은 최대 50MB까지 지원합니다.');
        let img;
        if(isWebp){
          // WebP is not supported by pdf-lib directly. Use the same robust
          // browser image loader as the poster-tile tool; createImageBitmap
          // plus asynchronous toBlob may stall on some browsers/print PCs.
          const imageUrl=URL.createObjectURL(file);
          try{
            const picture=await new Promise((resolve,reject)=>{
              const loaded=new Image();
              loaded.onload=()=>resolve(loaded);
              loaded.onerror=()=>reject(new Error('WebP 이미지를 열 수 없습니다.'));
              loaded.src=imageUrl;
            });
            if(picture.naturalWidth*picture.naturalHeight>25000000)throw new Error('WebP 이미지가 너무 큽니다(2,500만 픽셀 이하).');
            const canvas=document.createElement('canvas');canvas.width=picture.naturalWidth;canvas.height=picture.naturalHeight;
            canvas.getContext('2d').drawImage(picture,0,0);
            // pdf-lib accepts PNG data URIs. Synchronous PNG encoding avoids
            // browser Blob-encoder scheduling races for an already decoded image.
            img=await pdf.embedPng(canvas.toDataURL('image/png'));canvas.width=1;canvas.height=1;
          }finally{URL.revokeObjectURL(imageUrl);}
        }else img=isPng?await pdf.embedPng(await file.arrayBuffer()):await pdf.embedJpg(await file.arrayBuffer());
        let w=img.width,h=img.height;if(root.querySelector('[data-opt="size"]').value==='a4'){const pw=595.28,ph=841.89,scale=Math.min((pw-40)/w,(ph-40)/h,1);w*=scale;h*=scale;const page=pdf.addPage([pw,ph]);page.drawImage(img,{x:(pw-w)/2,y:(ph-h)/2,width:w,height:h});}else{const page=pdf.addPage([w,h]);page.drawImage(img,{x:0,y:0,width:w,height:h});}}download(new Blob([await pdf.save()],{type:'application/pdf'}),'이미지_변환.pdf');}root.querySelector('.pdfud-result').innerHTML='<div class="pdfud-empty"><div><strong style="display:block;color:#166534;font-size:15px">변환 완료</strong><p>완성 파일 다운로드가 시작되었습니다.</p></div></div>';setStatus(root,'변환이 완료되었습니다.');}catch(error){setStatus(root,error.message||'변환에 실패했습니다.',true);}finally{btn.disabled=false;}});}

  async function mountVisual(tool){const root=basePanel(tool,'<div class="pdfud-inline-note">파일을 선택하면 페이지 썸네일이 자동으로 표시됩니다. ← → 로 순서를 이동하고, ↻ 회전, ✕ 제외 후 새 PDF로 저장할 수 있습니다.</div>');stage().appendChild(root);root.querySelector('.pdfud-run').textContent='정리된 PDF 저장';root.querySelector('.pdfud-run').disabled=true;const input=root.querySelector('.pdfud-file-input');input.addEventListener('change',async()=>{const loadId=++visualLoadId;const file=input.files?.[0];selected(root,file);root.querySelector('.pdfud-run').disabled=true;const previousVisual=visualState;visualState=null;previousVisual?.pdf?.destroy?.().catch?.(()=>{});root.querySelector('.pdfud-result').innerHTML='<div class="pdfud-empty">PDF 파일을 선택하면 페이지 미리보기가 표시됩니다.</div>';if(!file)return;try{fileValid(file);setStatus(root,'페이지를 불러오는 중...');const pdfjs=await ensurePdfJs(),pdf=await pdfjs.getDocument({data:await file.arrayBuffer()}).promise;if(loadId!==visualLoadId||!root.isConnected){await pdf.destroy?.();return;}if(pdf.numPages>120){await pdf.destroy?.();throw new Error('시각적 페이지 정리는 최대 120페이지까지 지원합니다.');}visualState={file,pdf,pages:[]};for(let i=1;i<=pdf.numPages;i++){const page=await pdf.getPage(i),view=page.getViewport({scale:.23}),canvas=document.createElement('canvas');canvas.width=Math.ceil(view.width);canvas.height=Math.ceil(view.height);await page.render({canvasContext:canvas.getContext('2d'),viewport:view}).promise;if(loadId!==visualLoadId||!root.isConnected){await pdf.destroy?.();return;}visualState.pages.push({source:i-1,rotation:0,removed:false,canvas});}if(loadId!==visualLoadId||!root.isConnected)return;renderVisual(root);root.querySelector('.pdfud-run').disabled=false;setStatus(root,`${pdf.numPages}페이지를 불러왔습니다.`);}catch(error){if(loadId===visualLoadId&&root.isConnected){const failed=visualState;visualState=null;await failed?.pdf?.destroy?.().catch?.(()=>{});if(loadId!==visualLoadId||!root.isConnected)return;root.querySelector('.pdfud-run').disabled=true;setStatus(root,error.message||'페이지를 불러오지 못했습니다.',true);}}});root.querySelector('.pdfud-run').addEventListener('click',async()=>{const btn=root.querySelector('.pdfud-run');try{if(!visualState)throw new Error('PDF를 먼저 선택하세요.');btn.disabled=true;setStatus(root,'새 PDF를 만드는 중...');const {PDFDocument,degrees}=await ensurePdfLib(),source=await PDFDocument.load(await visualState.file.arrayBuffer(),{ignoreEncryption:false}),out=await PDFDocument.create();for(const item of visualState.pages.filter(p=>!p.removed)){const [page]=await out.copyPages(source,[item.source]);if(item.rotation)page.setRotation(degrees((page.getRotation().angle+item.rotation)%360));out.addPage(page);}if(!out.getPageCount())throw new Error('최소 한 페이지는 남겨야 합니다.');download(new Blob([await out.save()],{type:'application/pdf'}),`${filenameBase(visualState.file)}_페이지정리.pdf`);setStatus(root,'저장이 완료되었습니다.');}catch(error){setStatus(root,error.message||'저장 중 오류가 발생했습니다.',true);}finally{btn.disabled=false;}});}
  function renderVisual(root){const result=root.querySelector('.pdfud-result');result.innerHTML=`<div class="pdfud-visual-grid">${visualState.pages.map((p,i)=>`<div class="pdfud-page ${p.removed?'removed':''}" data-idx="${i}"><div class="pdfud-canvas-slot"></div><div class="pdfud-page-tools"><button data-act="left">←</button><button data-act="right">→</button><button data-act="rotate">↻</button><button data-act="remove">${p.removed?'복원':'✕'}</button></div><div class="pdfud-page-num">${i+1} · 원본 ${p.source+1}p</div></div>`).join('')}</div>`;result.querySelectorAll('.pdfud-page').forEach(node=>{const i=Number(node.dataset.idx),item=visualState.pages[i],slot=node.querySelector('.pdfud-canvas-slot');const c=document.createElement('canvas');c.width=item.canvas.width;c.height=item.canvas.height;c.getContext('2d').drawImage(item.canvas,0,0);c.style.transform=`rotate(${item.rotation}deg)`;slot.appendChild(c);node.querySelectorAll('button').forEach(btn=>btn.addEventListener('click',()=>{const act=btn.dataset.act;if(act==='left'&&i>0)[visualState.pages[i-1],visualState.pages[i]]=[visualState.pages[i],visualState.pages[i-1]];if(act==='right'&&i<visualState.pages.length-1)[visualState.pages[i+1],visualState.pages[i]]=[visualState.pages[i],visualState.pages[i+1]];if(act==='rotate')item.rotation=(item.rotation+90)%360;if(act==='remove')item.removed=!item.removed;renderVisual(root);}));});}

  function activate(tool){const type=typeFor(tool?.name);if(!type||!stage())return false;installStyle();if(type==='preflight'){mountPreflight(tool);return true;}if(type==='auto-fix'){mountFix(tool);return true;}if(type==='visual'){mountVisual(tool);return true;}if(type==='image-to-pdf'||type==='pdf-to-image'){mountImage(tool,type);return true;}if(['remove-blank','compress','encrypt','decrypt'].includes(type)){mountSimple(tool,type);return true;}if(type==='background-crop'){mountBackground(tool);return true;}return false;}

  function mountBackground(tool){
    const extra='<div class="pdfud-field"><label>배경 정리 강도</label><select data-opt="strength"><option value="none">여백만 제거 (원본 품질)</option><option value="light">약하게</option><option value="medium" selected>보통</option><option value="strong">강하게</option></select></div><div class="pdfud-field"><label>배경 제거 해상도</label><select data-opt="dpi"><option value="160">160dpi (기본)</option><option value="300">300dpi (인쇄)</option><option value="600">600dpi (고해상도)</option></select></div><div class="pdfud-row four"><div class="pdfud-field"><label>위 mm</label><input data-opt="top" type="number" min="0" max="100" value="0"></div><div class="pdfud-field"><label>아래 mm</label><input data-opt="bottom" type="number" min="0" max="100" value="0"></div><div class="pdfud-field"><label>왼쪽 mm</label><input data-opt="left" type="number" min="0" max="100" value="0"></div><div class="pdfud-field"><label>오른쪽 mm</label><input data-opt="right" type="number" min="0" max="100" value="0"></div></div><div class="pdfud-inline-note">파일당 최대 500MB · 최대 300페이지(페이지 크기와 총 렌더링량 제한 적용). 배경 제거 시 160·300·600dpi 이미지로 변환되며 텍스트·벡터 편집성은 유지되지 않습니다. 여백만 제거하면 원본 객체를 유지합니다. 고해상도는 페이지 수 제한이 더 엄격합니다. 서버 처리이므로 로그인이 필요합니다.</div>';
    const root=basePanel(tool,extra);stage().appendChild(root);
    let file=null,busy=false;
    const input=root.querySelector('.pdfud-file-input'),btn=root.querySelector('.pdfud-run');
    input.addEventListener('change',()=>{file=input.files?.[0]||null;selected(root,file);if(file)try{fileValid(file,500);}catch(error){file=null;btn.disabled=true;setStatus(root,error.message,true);}});
    btn.addEventListener('click',async()=>{
      if(busy)return;
      let storage=null,path='',resultUrl='',remote=false;
      try{
        fileValid(file,500);busy=true;btn.disabled=true;input.disabled=true;
        const user=window.auth?.currentUser;if(!user)throw new Error('로그인이 필요합니다.');
        const params={filename:file.name,strength:root.querySelector('[data-opt="strength"]').value,dpi:Number(root.querySelector('[data-opt="dpi"]').value)};
        for(const key of ['top','bottom','left','right']){
          const value=Number(root.querySelector('[data-opt="'+key+'"]').value||0);
          if(!Number.isFinite(value)||value<0||value>100)throw new Error('여백은 0~100mm 범위로 입력하세요.');
          params['margin_'+key+'_mm']=value;
        }
        await loadScript('pdfudStorageSdk','https://www.gstatic.com/firebasejs/9.23.0/firebase-storage-compat.js',()=>Boolean(window.firebase?.storage));
        storage=window.firebase.storage();
        const sid=Date.now().toString(36)+Math.random().toString(36).slice(2,7);
        path='pdf_temp/'+user.uid+'/'+sid+'/margin.pdf';
        setStatus(root,'원본 PDF 업로드 중...');
        try{
          const task=storage.ref(path).put(file,{contentType:'application/pdf'});
          await new Promise((resolve,reject)=>task.on('state_changed',s=>setStatus(root,'원본 PDF 업로드 중 '+Math.round(100*s.bytesTransferred/Math.max(1,s.totalBytes))+'%'),reject,resolve));
        }catch(error){
          if(typeof window.recoverTemporaryPdfUpload!=='function')throw error;
          path=await window.recoverTemporaryPdfUpload(error,file,user);
        }
        if(window.auth?.currentUser?.uid!==user.uid)throw new Error('로그인 계정이 변경되었습니다.');
        setStatus(root,'배경 및 여백 처리 중... 대용량 문서는 처리 시간이 길어질 수 있습니다.');
        const project=window.firebase.app().options.projectId;
        const resp=await fetch('https://us-central1-'+project+'.cloudfunctions.net/api/api/pdf-utility/background-cleanup-crop-storage',{method:'POST',mode:'cors',credentials:'omit',headers:{Authorization:'Bearer '+await user.getIdToken(),'Content-Type':'application/json'},body:JSON.stringify({...params,storage_path:path})});
        if(!resp.ok)throw new Error(await readError(resp));
        let name=filenameBase(file)+'_배경및여백제거.pdf';
        if((resp.headers.get('content-type')||'').includes('application/json')){
          const data=await resp.json();if(data?.delivery!=='storage'||!data.download_url)throw new Error('완성 PDF 정보가 올바르지 않습니다.');
          const url=new URL(data.download_url);
          if(url.protocol!=='https:'||url.username||url.password||!(url.hostname==='firebasestorage.googleapis.com'||url.hostname==='storage.googleapis.com'||url.hostname.endsWith('.storage.googleapis.com')))throw new Error('안전하지 않은 PDF 다운로드 주소입니다.');
          remote=true;resultUrl=url.href;name=data.filename||name;
        }else{
          const blob=await resp.blob();if(!blob.size)throw new Error('완성 PDF 파일이 비어 있습니다.');
          resultUrl=URL.createObjectURL(blob);
        }
        const result=root.querySelector('.pdfud-result');result.replaceChildren();
        const a=document.createElement('a');a.className='pdfud-run';a.style.display='inline-block';a.style.width='auto';a.textContent='완성 PDF 다운로드';a.href=resultUrl;a.download=name;a.rel='noopener';result.appendChild(a);a.click();
        if(!remote){const url=resultUrl;setTimeout(()=>URL.revokeObjectURL(url),600000);}
        setStatus(root,'처리가 완료되었습니다. 자동 다운로드가 안 되면 결과 다운로드 버튼을 누르세요.');
      }catch(error){setStatus(root,error.message||'처리 중 오류가 발생했습니다.',true);}
      finally{if(path&&storage)await storage.ref(path).delete().catch(()=>{});busy=false;input.disabled=false;btn.disabled=!file;}
    });
  }

  function reset(){visualLoadId++;visualState?.pdf?.destroy?.().catch?.(()=>{});visualState=null;}
  installStyle();
  window.ProgramStudioPdfUtilityDirectBridge=Object.freeze({activate,handles,requiresAuth,reset,typeFor,stage:'pdf-utility-direct-tools-v1'});
})();