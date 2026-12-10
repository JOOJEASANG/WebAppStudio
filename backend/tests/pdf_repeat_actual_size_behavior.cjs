const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync('pdf-editor/index.html','utf8');
const start = html.indexOf('function getActualSizeFit() {');
const end = html.indexOf('function firstSourceSizeMm()',start);
assert.ok(start>=0 && end>start);
const base={left:10,right:10,top:10,bottom:10};
const ctx={parsedPages:[{}, {excluded:true}, {}],window:{PdfEditorNupRepeat:{enabled:()=>true},
  PdfEditorLayoutExport:{marginValues:()=>base,layoutMargins:i=>({...base,bottom:i===1?25:10}),
    pageCellMargins:(page,margins)=>({...margins,...(page?.cellMargins||{})})}},
  getActualPlacementSize:()=>({enabled:true,widthMm:80,heightMm:120}),
  getSettings:()=>({pw:210,ph:297,mh:10,mv:10,gp:18}),
  getOutputLayout:()=>({cols:2,rows:2}),getActualLayoutNup:()=>4,isBookletLayoutActive:()=>false,nup:4};
vm.createContext(ctx);
vm.runInContext(html.slice(start,end),ctx);
assert.equal(ctx.getActualSizeFit().fits,false,'later numbered sheet must be validated');
assert.equal(ctx.getActualSizeFit().cellH,113.5);
ctx.parsedPages[2].cellMargins={bottom:10};
assert.equal(ctx.getActualSizeFit().fits,true,'explicit page override must match render geometry');
ctx.parsedPages[2].cellMargins={left:25};
assert.equal(ctx.getActualSizeFit().fits,false,'individual page margin must be checked');
ctx.parsedPages[2].excluded=true;
assert.equal(ctx.getActualSizeFit().fits,true,'excluded pages must not block save');
ctx.window.PdfEditorNupRepeat.enabled=()=>false;
assert.equal(ctx.getActualSizeFit().cellW,86);
assert.equal(ctx.getActualSizeFit().cellH,129.5);
console.log('repeat actual size validation passed');
