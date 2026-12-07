const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(
  path.resolve(__dirname, '../../js/pdf-editor/viewport-lazy-preview.js'),
  'utf8',
);

const registry = new Map();

function createElement(tag, id = '') {
  const node = {
    tagName: String(tag || '').toUpperCase(),
    _id: '',
    get id() { return this._id; },
    set id(value) { this._id = String(value || ''); if (this._id) registry.set(this._id, this); },
    type: '',
    value: '',
    min: '',
    max: '',
    step: '',
    textContent: '',
    className: '',
    disabled: false,
    dataset: {},
    style: {},
    children: [],
    parentElement: null,
    scrollTop: 0,
    scrollHeight: 1000,
    clientHeight: 500,
    width: 320,
    height: 450,
    attributes: {},
    listeners: {},
    setAttribute(name, value) { this.attributes[name] = String(value); },
    addEventListener(type, listener) { this.listeners[type] = listener; },
    appendChild(child) { child.parentElement = this; this.children.push(child); return child; },
    append(...children) { children.forEach((child) => this.appendChild(child)); },
    insertBefore(child, before) {
      child.parentElement = this;
      const index = this.children.indexOf(before);
      if (index < 0) this.children.push(child);
      else this.children.splice(index, 0, child);
      return child;
    },
    replaceChildren(...children) {
      this.children = [];
      children.forEach((child) => this.appendChild(child));
    },
    contains(target) {
      if (target === this) return true;
      return this.children.some((child) => child === target || child.contains?.(target));
    },
    querySelector() { return null; },
    querySelectorAll() { return []; },
    closest(selector) {
      if (selector === '#previewScroll' && this.id === 'previewScroll') return this;
      return null;
    },
    scrollIntoView() { this.scrolled = true; },
    getContext() {
      return {
        canvas: node,
        fillStyle: '', strokeStyle: '', lineWidth: 1, textAlign: '', font: '',
        fillRect() {}, strokeRect() {}, fillText() {}, drawImage() {},
      };
    },
  };
  node.id = id;
  return node;
}

const elements = registry;
const previewParent = createElement('div', 'previewParent');
const previewScroll = createElement('div', 'previewScroll');
previewParent.appendChild(previewScroll);
for (const id of ['previewInfo', 'previewPages', 'previewBtn', 'downloadBtn', 'bookletCheck']) {
  elements.set(id, createElement(id === 'bookletCheck' ? 'input' : 'div', id));
}
elements.set('previewScroll', previewScroll);
elements.get('bookletCheck').checked = false;

let previewNodes = [];
const documentListeners = {};
const document = {
  readyState: 'complete',
  documentElement: { dataset: {} },
  head: createElement('head', 'head'),
  getElementById(id) { return elements.get(id) || null; },
  createElement(tag) {
    const node = createElement(tag);
    if (tag === 'style') node.textContent = '';
    return node;
  },
  querySelector(selector) {
    if (selector === '#thumbArea .thumb-wrap[data-sidebar-current="true"]') return null;
    return null;
  },
  querySelectorAll(selector) {
    if (selector === '#previewScroll .page-preview') return previewNodes;
    if (selector === '#previewScroll .page-preview[data-output-index]') return previewNodes;
    if (selector === '#thumbArea .thumb-wrap') return [];
    return [];
  },
  addEventListener(type, listener) { documentListeners[type] = listener; },
  dispatchEvent() {},
};

let delegate = null;
const coordinator = {
  setDelegate(next) { delegate = next; },
  getOriginal() { return async () => 'original-preview'; },
  request() {},
};

let outputCalls = [];
let editCalls = [];
let statusCalls = [];
let hydratedRenders = 0;
let sourceDocumentOpens = 0;
let sourceDocumentDestroys = 0;
let currentPages = [];

const context = {
  console,
  document,
  location: { pathname: '/pdf-editor/index.html' },
  Event: function Event(type) { this.type = type; },
  setTimeout(callback) { callback(); return 0; },
  clearTimeout() {},
  requestAnimationFrame(callback) { callback(); return 0; },
  Promise,
  Error,
  Number,
  String,
  Array,
  Object,
  Map,
  Set,
  Math,
  Date,
  __pdfEditorFastMode: true,
  __pdfEditorExtremeMode: false,
  __pdfEditorPreviewCoordinatorV8: coordinator,
  showStatus(message, type) { statusCalls.push([message, type]); },
  hideStatus() {},
  groupByNup(pages) {
    const groups = [];
    let current = null;
    for (const page of pages) {
      const n = page.nup || 2;
      if (!current || current.n !== n) {
        current = { n, pages: [] };
        groups.push(current);
      }
      current.pages.push(page);
    }
    return groups;
  },
  getLayout(n) { return n === 2 ? { cols: 2, rows: 1 } : { cols: 1, rows: 1 }; },
  buildOutputPage(groupPages, pageIndex, cols, rows, ppm, useHi, outputIndex, repeated = false, total = 1) {
    const perPage = cols * rows;
    const selected = groupPages.slice(pageIndex * perPage, pageIndex * perPage + perPage);
    outputCalls.push({ pageIndex, cols, rows, ppm, useHi, outputIndex, repeated, total, selected });
    const canvas = createElement('canvas');
    canvas.width = 500;
    canvas.height = 700;
    return canvas;
  },
  applyDocEdits(canvas, outputIndex, total, ppm) {
    editCalls.push({ canvas, outputIndex, total, ppm });
  },
  displayPreview(canvases) {
    previewNodes = canvases.map((canvas) => {
      const node = createElement('div');
      node.className = 'page-preview';
      node.canvas = canvas;
      return node;
    });
    previewScroll.replaceChildren(...previewNodes);
  },
  parsedPages: currentPages,
  uploadedFiles: [],
  previewCanvases: [],
  nup: 2,
  BOOKLET_STRIPS: {},
  triggerPreview() {},
};
context.window = context;
context.buildOutputPage.__pdfIndependentMarginOutputV3 = true;

vm.createContext(context);
vm.runInContext(source, context, { filename: 'viewport-lazy-preview.js' });
const api = context.PdfViewportLazyPreview;
assert.equal(api.stage, 'selected-output-window-real-source-hydration');
assert.equal(api.coordinatorInstalled, true);
assert.equal(typeof delegate, 'function');

const samplePages = Array.from({ length: 10 }, (_, index) => ({
  id: index + 1,
  nup: index < 6 ? 2 : 1,
  sourceFile: index < 6 ? '본문.pdf' : '부록.pdf',
  pageType: 'pdf',
  file_index: 0,
  page_index: index,
  excluded: false,
  thumbCanvas: createElement('canvas'),
  pdfPage: {},
}));
context.parsedPages = samplePages;
currentPages = samplePages;
const descriptors = api.buildOutputDescriptors(samplePages);
assert.equal(descriptors.length, 7);
assert.deepEqual(
  JSON.parse(JSON.stringify(descriptors.map((entry) => [entry.outputIndex, entry.cols, entry.rows, entry.sourcePages.length]))),
  [[0, 2, 1, 2], [1, 2, 1, 2], [2, 2, 1, 2], [3, 1, 1, 1], [4, 1, 1, 1], [5, 1, 1, 1], [6, 1, 1, 1]],
);
assert.equal(api.descriptorIndexForPage(samplePages[7], descriptors), 4);
assert.deepEqual(JSON.parse(JSON.stringify(api.chooseWindow(100, 50, 3))), { start: 47, end: 54, center: 50, total: 100 });
assert.deepEqual(JSON.parse(JSON.stringify(api.chooseWindow(4, 0, 3))), { start: 0, end: 4, center: 0, total: 4 });
assert.deepEqual(JSON.parse(JSON.stringify(api.chooseWindow(10, 9, 2))), { start: 5, end: 10, center: 9, total: 10 });
// A lazy preview range must fill complete UI rows except at the actual document end.
const row4 = api.chooseRowAlignedWindow(40, 0, 3, 4);
assert.deepEqual(JSON.parse(JSON.stringify(row4)), { start: 0, end: 8, center: 0, total: 40 });
assert.equal((row4.end - row4.start) % 4, 0);
const row2 = api.chooseRowAlignedWindow(100, 50, 1, 2);
assert.equal((row2.end - row2.start) % 2, 0);
assert.ok(row2.start <= 50 && row2.end > 50);
const rowEnd = api.chooseRowAlignedWindow(35, 34, 3, 4);
assert.equal(rowEnd.end, 35);
assert.equal(rowEnd.start % 4, 0);
assert.deepEqual(JSON.parse(JSON.stringify(api.chooseRowAlignedWindow(0, 0, 3, 4))), { start: 0, end: 0, center: 0, total: 0 });
assert.equal(api.isActive(Array.from({ length: 81 }, () => ({}))), true);
context.__pdfEditorFastMode = false;
assert.equal(api.isActive(Array.from({ length: 80 }, () => ({}))), false);
context.__pdfEditorFastMode = true;
assert.equal(api.isLightweightPage({ lightweight: true }), true);
assert.equal(api.isLightweightPage({ pdfPage: { __lightweightPdfPage: true } }), true);

(async () => {
  outputCalls = [];
  editCalls = [];
  context.parsedPages = samplePages.slice(0, 4);
  context.previewCanvases = [];
  const rendered = await api.renderLazyWindow(1);
  assert.equal(rendered, true);
  assert.equal(outputCalls.length, 2);
  assert.equal(JSON.stringify(outputCalls.map((call) => call.outputIndex)), JSON.stringify([0, 1]));
  assert.equal(JSON.stringify(editCalls.map((call) => [call.outputIndex, call.total])), JSON.stringify([[0, 2], [1, 2]]));
  assert.equal(previewNodes.length, 2);
  assert.equal(JSON.stringify(previewNodes.map((node) => Number(node.dataset.outputIndex))), JSON.stringify([0, 1]));
  assert.equal(previewNodes[1].dataset.lazySelected, 'true');
  assert.equal(elements.get('previewPages').textContent, '전체 2개 중 1–2 출력면');
  assert.equal(elements.get('pdfLazyPreviewOutputNumber').value, '2');

  // The displayed lazy preview now fills complete selected columns in every
  // ordinary row, not 4 faces on the first row and 3 on the next.
  context.parsedPages = Array.from({ length: 30 }, (_, index) => ({
    ...samplePages[0], id: 1000 + index, page_index: index,
  }));
  context._previewPerRow = 4;
  outputCalls = [];
  assert.equal(await api.renderLazyWindow(0), true);
  assert.equal(outputCalls.length, 8);
  assert.equal(previewNodes.length, 8);
  assert.equal(api.getCurrentWindow().end - api.getCurrentWindow().start, 8);
  const countBeforeFocus = outputCalls.length;
  assert.equal(api.focusRenderedOutput(3), true, 'navigation should reuse an existing face');
  assert.equal(outputCalls.length, countBeforeFocus, 'cached navigation should not rerender');
  assert.equal(previewNodes[3].dataset.lazySelected, 'true');
  context._previewPerRow = 2;
  outputCalls = [];
  assert.equal(await api.renderLazyWindow(0), true);
  assert.equal(outputCalls.length % 2, 0);
  assert.equal(previewNodes.length % 2, 0);
  context._previewPerRow = 2;

  // Repeated pages in a large-document preview must receive one overlay per
  // placement cell, with NO extra full-sheet overlay.
  const defaultGroups = context.groupByNup;
  context.groupByNup = (pages) => pages.map(page => ({
    n: 2,
    repeated: true,
    pages: [page, page],
  }));
  context.PdfEditorNupRepeat = { enabled: () => true };
  context.parsedPages = [samplePages[0]];
  outputCalls = [];
  editCalls = [];
  assert.equal(await api.renderLazyWindow(0), true);
  assert.equal(outputCalls.length, 1);
  assert.equal(outputCalls[0].repeated, true);
  assert.equal(outputCalls[0].total, 1);
  assert.equal(outputCalls[0].selected.length, 2);
  assert.equal(editCalls.length, 0, 'Repeated cells should not get a sheet-level overlay');
  context.groupByNup = defaultGroups;
  context.PdfEditorNupRepeat = { enabled: () => false };

  const lightweight = {
    id: 99,
    nup: 1,
    sourceFile: '초대용량.pdf',
    pageType: 'pdf',
    file_index: 0,
    page_index: 44,
    excluded: false,
    lightweight: true,
    thumbCanvas: Object.assign(createElement('canvas'), { dataset: { lightweightPage: '1' } }),
    pdfPage: { __lightweightPdfPage: true },
  };
  context.parsedPages = [lightweight];
  context.uploadedFiles = [{
    name: '초대용량.pdf',
    async arrayBuffer() { return 'source-buffer'; },
  }];
  context.__pdfEditorExtremeMode = true;
  context.PdfImportTransactionSafety = {
    async safePdfGetDocument(buffer, heavy) {
      sourceDocumentOpens += 1;
      assert.equal(buffer, 'source-buffer');
      assert.equal(heavy, true);
      return {
        async getPage(number) {
          assert.equal(number, 45);
          return { cleanup() {} };
        },
        async destroy() { sourceDocumentDestroys += 1; },
      };
    },
    async safeRenderPdfPage(pdfPage, scale, rotation, heavy) {
      hydratedRenders += 1;
      assert.equal(scale, 1.6);
      assert.equal(rotation, 0);
      assert.equal(heavy, true);
      const canvas = createElement('canvas');
      canvas.width = 360;
      canvas.height = 510;
      canvas.dataset.realSource = '1';
      return canvas;
    },
  };
  outputCalls = [];
  editCalls = [];
  const hydrated = await api.renderLazyWindow(0);
  assert.equal(hydrated, true);
  assert.equal(sourceDocumentOpens, 1);
  assert.equal(sourceDocumentDestroys, 1);
  assert.equal(hydratedRenders, 1);
  assert.equal(outputCalls.length, 1);
  assert.equal(outputCalls[0].selected[0].lightweight, false);
  assert.equal(outputCalls[0].selected[0].thumbCanvas.dataset.realSource, '1');
  assert.equal(outputCalls[0].selected[0].thumbCanvas.width, 1, 'temporary higher-resolution source released after drawing');
  assert.equal(JSON.stringify(editCalls.map((call) => [call.outputIndex, call.total])), JSON.stringify([[0, 1]]));
  assert.equal(previewNodes[0].dataset.outputIndex, '0');
  assert.equal(context.previewCanvases.length, 1);

  // A layout revision superseded while the source is being hydrated cannot
  // publish an obsolete canvas, even if no navigation request is queued.
  const previousCanvas = context.previewCanvases[0];
  let revision = 0;
  context.beginPdfLayoutPreview = () => ++revision;
  context.isCurrentPdfLayoutPreview = ticket => ticket === revision;
  const originalRender = context.PdfImportTransactionSafety.safeRenderPdfPage;
  context.PdfImportTransactionSafety.safeRenderPdfPage = async (...args) => {
    const canvas = await originalRender(...args);
    revision++;
    return canvas;
  };
  assert.equal(await api.renderLazyWindow(0), false);
  assert.equal(context.previewCanvases[0], previousCanvas, 'obsolete render replaced latest preview');
  context.PdfImportTransactionSafety.safeRenderPdfPage = originalRender;
  assert.equal(await api.renderLazyWindow(0), true);

  assert.equal(typeof documentListeners.change, 'function');
  assert.equal(typeof documentListeners.click, 'function');
  assert.equal(typeof documentListeners.keydown, 'function');
  assert.equal(typeof documentListeners.wheel, 'function');
  assert.ok(statusCalls.some(([message]) => String(message).includes('작업 미리보기 완료')));
  console.log('pdf-viewport-lazy-preview behavior passed');
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
