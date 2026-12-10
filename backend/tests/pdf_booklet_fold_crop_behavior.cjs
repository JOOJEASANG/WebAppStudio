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

context.bookletSourceSizeEnabled=()=>true;
context.bookletPageSizeMm=page=>page.size;
for(const [w,h] of [[210,297],[182,257],[148,210],[176,248],[216,303]]){
  for(const amount of [0,1.5,3,5,20]){
    crop=amount;calls.length=0;
    const source={width:w*10,height:h*10};
    for(let column=0;column<2;column++){
      const cell=context.window.PdfBookletSpineGeometry.cell(column,457,{left:0,right:0,top:0,bottom:0});
      context.drawPageInCell(ctx,source,cell.x,0,cell.width,305,1,cell.align,column===0?'left':'right',0,{pageType:'pdf',size:{widthMm:w,heightMm:h}});
    }
    const close=(actual,expected)=>{assert.equal(actual.length,expected.length);actual.forEach((v,i)=>assert(Math.abs(v-expected[i])<1e-7));};
    close(calls[0].slice(1),[0,0,(w-amount)*10,h*10,228.5-(w-amount),(305-h)/2,w-amount,h]);
    close(calls[1].slice(1),[amount*10,0,(w-amount)*10,h*10,228.5,(305-h)/2,w-amount,h]);
  }
}

const input={value:'3'};
const fields={bookletBleedMm:input,bookletBleedEnabled:{checked:true}};
context.$=id=>fields[id];context.nup=2;context.isBookletLayoutActive=()=>true;
vm.runInContext(extract('function readBookletCropMm()', 'function bookletSourceSizeEnabled()'),context);
for(const [value,expected] of [['0',0],['1.5',1.5],['3',3],['5',5],['20',20]]){
  input.value=value;assert.equal(context.bookletCropInputValid(),true);assert.equal(context.getBookletBleedMm(),expected);
}
for(const value of ['','-1','20.1','1.55','NaN']){
  input.value=value;assert.equal(context.bookletCropInputValid(),false);
}
fields.bookletBleedEnabled.checked=false;assert.equal(context.bookletCropInputValid(),true);assert.equal(context.getBookletBleedMm(),0);

// Odd pixel width: both painted leaves use exactly the same seam.
context.pdfDedicatedBooklet=()=>true; context.bookletCropInputValid=()=>true; context.getBookletBleedMm=()=>3;
ctx.canvas={width:1727,height:1153,dataset:{}};calls.length=0;
const scale=3.7795275591, w=216,h=303;
for(let column=0;column<2;column++){
 const cell=context.window.PdfBookletSpineGeometry.cell(column,457,{left:0,right:0,top:0,bottom:0});
 context.drawPageInCell(ctx,{width:2160,height:3030},cell.x*scale,0,cell.width*scale,305*scale,scale,cell.align,column===0?'left':'right',0,{pageType:'pdf',size:{widthMm:w,heightMm:h}});
}
assert.equal(calls[0][5]+calls[0][7],calls[1][5]);
assert.equal(calls[1][5],864);
