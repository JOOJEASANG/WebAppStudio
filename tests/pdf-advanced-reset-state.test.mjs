import test from 'node:test';
import assert from 'node:assert/strict';

globalThis.window = new EventTarget();
if (!globalThis.CustomEvent) {
  globalThis.CustomEvent = class CustomEvent extends Event {
    constructor(type, options = {}) { super(type); this.detail = options.detail; }
  };
}
const { advancedState, checkpoint, undo, resetAllState, serializeSettings, overlayRange, overlayApplies, sectionMatches, reservedContentMargins, validateOutputMargins, updateManualTrimDimensions, trimSizeMmForPage, commitManualTrimDimensions } = await import('../js/pdf-editor-advanced/state.js');

test('reset preserves references held by live editor input handlers', () => {
  const original = {
    paper: advancedState.paper,
    margins: advancedState.margins,
    headerFooter: advancedState.headerFooter,
    pageNumbers: advancedState.pageNumbers,
  };
  advancedState.paper.preset = 'a3';
  advancedState.margins.left = 14;
  advancedState.headerFooter.enabled = true;
  advancedState.pageNumbers.start = 42;
  resetAllState();
  for (const name of Object.keys(original)) assert.equal(advancedState[name], original[name], name);
  assert.equal(advancedState.paper.preset, 'original');
  assert.equal(advancedState.margins.left, 0);
  assert.equal(advancedState.headerFooter.enabled, false);
  assert.equal(advancedState.pageNumbers.start, 1);
  original.margins.right = 12;
  assert.equal(advancedState.margins.right, 12);
});

test('undo keeps editor setting references after restoring a snapshot', () => {
  resetAllState();
  const previous = advancedState.paper;
  const oldMargins = advancedState.margins;
  advancedState.margins.left = 3;
  checkpoint('좌측 여백');
  advancedState.margins.left = 19;
  advancedState.paper.preset = 'a4';
  assert.equal(undo(), true);
  assert.equal(advancedState.paper, previous);
  assert.equal(advancedState.margins, oldMargins);
  assert.equal(advancedState.margins.left, 3);
  assert.equal(advancedState.paper.preset, 'original');
});

test('advanced overlay ranges, section overrides and reservation survive serialization and undo', () => {
  resetAllState();
  const hf=advancedState.headerFooter, pn=advancedState.pageNumbers;
  Object.assign(hf,{enabled:true,startPage:2,endPage:4,applyTo:'even',sections:[{ranges:'2-4',header_center:'A'},{ranges:'4',header_center:'B'}]});
  Object.assign(pn,{enabled:true,start:0,startPage:2,endPage:4,applyTo:'even',autoReserve:true});
  assert.deepEqual(overlayRange(pn,5),[2,4]);
  assert.deepEqual([1,2,3,4,5].map(n=>overlayApplies(pn,n,5)),[false,true,false,true,false]);
  assert.equal([...hf.sections].reverse().find(s=>sectionMatches(s.ranges,4)).header_center,'B');
  assert.equal(reservedContentMargins(advancedState.margins,pn,1,5).bottom,0);
  assert.ok(Math.abs(reservedContentMargins(advancedState.margins,pn,2,5).bottom-(7+10*25.4/72*1.8))<1e-9);
  const saved=serializeSettings();
  assert.equal(saved.page_numbers.start,0);
  assert.equal(saved.page_numbers.start_page,2);
  assert.equal(saved.page_numbers.end_page,4);
  assert.equal(saved.page_numbers.auto_reserve_space,true);
  assert.deepEqual(saved.header_footer.sections,hf.sections);
  checkpoint('overlay change');
  hf.sections.push({ranges:'3',header_center:'C'});
  pn.startPage=3;
  assert.equal(undo(),true);
  assert.equal(advancedState.headerFooter,hf);
  assert.equal(advancedState.pageNumbers,pn);
  assert.equal(hf.sections.length,2);
  assert.equal(pn.startPage,2);
  resetAllState();
  assert.equal(hf.sections.length,0);
  assert.equal(pn.autoReserve,false);
});

test('number space validation uses output paper instead of small source dimensions', () => {
  resetAllState();
  const page={widthPt:100,heightPt:30,rotation:0};
  Object.assign(advancedState.pageNumbers,{enabled:true,autoReserve:true});
  assert.throws(()=>validateOutputMargins(page,1,1),/여백 합계/);
  advancedState.paper.preset='a4';
  assert.doesNotThrow(()=>validateOutputMargins(page,1,1));
  advancedState.paper.preset='custom';
  advancedState.paper.customWidthMm=20;
  advancedState.paper.customHeightMm=20;
  advancedState.margins.top=15;
  assert.throws(()=>validateOutputMargins(page,1,1),/여백 합계/);
});

test('manual trim keeps a single dimension until the second is entered and disables incomplete marks', () => {
  resetAllState();
  updateManualTrimDimensions('148.5','');
  assert.equal(advancedState.paper.trimWidthMm,148.5);
  assert.equal(advancedState.paper.trimHeightMm,0);
  assert.equal(trimSizeMmForPage({}).width,0);
  updateManualTrimDimensions('148.5','210');
  assert.equal(trimSizeMmForPage({}).width,148.5);
  assert.equal(trimSizeMmForPage({}).height,210);
  advancedState.paper.cropMarks=true;
  updateManualTrimDimensions('148.5','');
  assert.equal(advancedState.paper.cropMarks,false);
  assert.equal(advancedState.paper.trimWidthMm,148.5);
});

test('committed trim edits undo to the prior size and preserve crop marks', () => {
  resetAllState();
  advancedState.pages.push({id:'trim-test',widthPt:420,heightPt:595,rotation:0});
  advancedState.selectedId='trim-test';
  updateManualTrimDimensions('148','210');
  advancedState.paper.cropMarks=true;
  commitManualTrimDimensions('150','210');
  assert.equal(advancedState.paper.trimWidthMm,150);
  assert.equal(undo(),true);
  assert.equal(advancedState.paper.trimWidthMm,148);
  assert.equal(advancedState.paper.trimHeightMm,210);
  assert.equal(advancedState.paper.cropMarks,true);
  commitManualTrimDimensions('148','');
  assert.equal(advancedState.paper.cropMarks,false);
  assert.equal(undo(),true);
  assert.equal(advancedState.paper.trimHeightMm,210);
  assert.equal(advancedState.paper.cropMarks,true);
});
