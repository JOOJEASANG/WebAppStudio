const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync('pdf-editor/index.html','utf8');
function extract(start,end){
  const a=html.indexOf(start),b=html.indexOf(end,a);
  assert(a>=0&&b>a);return html.slice(a,b);
}
let crop=3;
const calls=[];
const ctx={save(){},restore(){},beginPath(){},rect(){},clip(){},drawImage(...args){calls.push(args);}};
const context={getActualPlacementSize:()=>({enabled:true,widthMm:216-crop,heightMm:303}),getBookletBleedMm:()=>crop,recordActualTrimRect(){},showBorder:false,window:{}};
vm.createContext(context);
vm.runInContext(extract('function drawPageInCell(', '// ── Get canvas for a page'),context);
vm.runInContext(extract('function bookletSpineCell(', '// ── Build one output page'),context);
const src={width:2160,height:3030,dataset:{pdfAutoFitRotation:'disabled'}};
for (const amount of [3,0]){
  crop=amount;calls.length=0;
  for(let column=0;column<2;column++){
    const cell=context.window.PdfBookletSpineGeometry.cell(column,457,{left:0,right:0,top:0,bottom:0});
    context.drawPageInCell(ctx,src,cell.x,0,cell.width,305,1,cell.align,column===0?'left':'right',0);
  }
  const left=calls[0],right=calls[1];
  if(amount){
    assert.deepEqual(left.slice(1),[0,0,2130,3030,15.5,1,213,303]);
    assert.deepEqual(right.slice(1),[30,0,2130,3030,228.5,1,213,303]);
  }else{
    assert.deepEqual(left.slice(1),[12.5,1,216,303]);
    assert.deepEqual(right.slice(1),[228.5,1,216,303]);
  }
}
console.log('booklet fold crop preview behavior passed');
