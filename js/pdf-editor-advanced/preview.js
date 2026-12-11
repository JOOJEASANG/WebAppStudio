import {
  advancedState,
  selectedPage,
  paperPointsForPage,
  isSheetLayoutMode,
  trimSizeMmForPage,
  overlayRange, overlayApplies, sectionMatches, reservedContentMargins,
} from './state.js';

const PT_PER_MM = 72 / 25.4;
const MAX_SOURCE_CANVAS_CACHE = 8;
const sourceCanvasCache = new Map();
let lastLayout = null;

const clamp = (value, min, max) => Math.max(min, Math.min(max, value));

function normalizeQuarter(value) {
  const normalized = ((Number(value || 0) % 360) + 360) % 360;
  return [0, 90, 180, 270].reduce((best, candidate) => {
    const distance = Math.min(Math.abs(normalized - candidate), 360 - Math.abs(normalized - candidate));
    const bestDistance = Math.min(Math.abs(normalized - best), 360 - Math.abs(normalized - best));
    return distance < bestDistance ? candidate : best;
  }, 0);
}

function normalizeFine(value) {
  const number = Number(value || 0);
  if (!Number.isFinite(number)) return 0;
  return clamp(Math.round(number * 10) / 10, -15, 15);
}

function cacheSourceCanvas(key, canvas) {
  if (sourceCanvasCache.has(key)) sourceCanvasCache.delete(key);
  sourceCanvasCache.set(key, canvas);
  while (sourceCanvasCache.size > MAX_SOURCE_CANVAS_CACHE) {
    const oldestKey = sourceCanvasCache.keys().next().value;
    if (oldestKey == null) break;
    sourceCanvasCache.delete(oldestKey);
  }
}

export function clearPreviewCache() {
  sourceCanvasCache.clear();
  lastLayout = null;
}

export async function sourceCanvasFor(page) {
  const key = `${page.fileIndex}:${page.pageIndex}`;
  if (sourceCanvasCache.has(key)) {
    const cached = sourceCanvasCache.get(key);
    sourceCanvasCache.delete(key);
    sourceCanvasCache.set(key, cached);
    return cached;
  }
  const pdf = advancedState.documents[page.fileIndex];
  if (!pdf) throw new Error('원본 PDF를 찾을 수 없습니다.');
  const pdfPage = await pdf.getPage(page.pageIndex + 1);
  const base = pdfPage.getViewport({ scale: 1, rotation: 0 });
  const maxDim = Math.max(base.width, base.height);
  const renderScale = clamp(1600 / Math.max(1, maxDim), 1.1, 2.4);
  const viewport = pdfPage.getViewport({ scale: renderScale, rotation: 0 });
  const canvas = document.createElement('canvas');
  canvas.width = Math.max(1, Math.round(viewport.width));
  canvas.height = Math.max(1, Math.round(viewport.height));
  const context = canvas.getContext('2d', { alpha: false });
  context.fillStyle = '#fff';
  context.fillRect(0, 0, canvas.width, canvas.height);
  await pdfPage.render({ canvasContext: context, viewport }).promise;
  cacheSourceCanvas(key, canvas);
  return canvas;
}

export function outputPagePoints(page) {
  const quarter = normalizeQuarter(page.rotation);
  return quarter === 90 || quarter === 270
    ? { width: page.heightPt, height: page.widthPt }
    : { width: page.widthPt, height: page.heightPt };
}

function pageNumberFor(page) {
  const index = advancedState.pages.findIndex(item => item.id === page.id);
  return index >= 0 ? index + 1 : 1;
}

function isFacingEvenPage(page) {
  return !!advancedState.margins.facingPages && pageNumberFor(page) % 2 === 0;
}

function effectiveMargins(page) {
  const margin = advancedState.margins;
  if (isFacingEvenPage(page)) {
    return { left: margin.right, right: margin.left, top: margin.top, bottom: margin.bottom };
  }
  return { left: margin.left, right: margin.right, top: margin.top, bottom: margin.bottom };
}

function mirroredPosition(position, page) {
  if (!isFacingEvenPage(page)) return position;
  if (position.includes('left')) return position.replace('left', 'right');
  if (position.includes('right')) return position.replace('right', 'left');
  return position;
}

function drawSourceWithErase(page, source) {
  if (!page.eraseRegions?.length) return source;
  const canvas = document.createElement('canvas');
  canvas.width = source.width;
  canvas.height = source.height;
  const ctx = canvas.getContext('2d', { alpha: false });
  ctx.drawImage(source, 0, 0);
  ctx.fillStyle = '#fff';
  for (const region of page.eraseRegions) {
    const x0 = clamp(Number(region.x0 || 0), 0, 1) * source.width;
    const y0 = clamp(Number(region.y0 || 0), 0, 1) * source.height;
    const x1 = clamp(Number(region.x1 || 0), 0, 1) * source.width;
    const y1 = clamp(Number(region.y1 || 0), 0, 1) * source.height;
    ctx.fillRect(x0, y0, Math.max(0, x1 - x0), Math.max(0, y1 - y0));
  }
  return canvas;
}

function quarterRotatedCanvas(crop, quarter) {
  if (!quarter) return crop;
  const rotated = document.createElement('canvas');
  if (quarter === 90 || quarter === 270) {
    rotated.width = crop.height;
    rotated.height = crop.width;
  } else {
    rotated.width = crop.width;
    rotated.height = crop.height;
  }
  const ctx = rotated.getContext('2d', { alpha: false });
  ctx.fillStyle = '#fff';
  ctx.fillRect(0, 0, rotated.width, rotated.height);
  if (quarter === 90) { ctx.translate(crop.height, 0); ctx.rotate(Math.PI / 2); }
  else if (quarter === 180) { ctx.translate(crop.width, crop.height); ctx.rotate(Math.PI); }
  else if (quarter === 270) { ctx.translate(0, crop.width); ctx.rotate(-Math.PI / 2); }
  ctx.drawImage(crop, 0, 0);
  return rotated;
}

function fineRotatedCanvas(source, fine) {
  if (Math.abs(fine) < 0.0001) return source;
  const radians = fine * Math.PI / 180;
  const cosine = Math.abs(Math.cos(radians));
  const sine = Math.abs(Math.sin(radians));
  const rotated = document.createElement('canvas');
  rotated.width = Math.max(1, Math.ceil(source.width * cosine + source.height * sine));
  rotated.height = Math.max(1, Math.ceil(source.width * sine + source.height * cosine));
  const ctx = rotated.getContext('2d', { alpha: false });
  ctx.fillStyle = '#fff';
  ctx.fillRect(0, 0, rotated.width, rotated.height);
  ctx.save();
  ctx.translate(rotated.width / 2, rotated.height / 2);
  ctx.rotate(radians);
  ctx.drawImage(source, -source.width / 2, -source.height / 2);
  ctx.restore();
  return rotated;
}

function croppedRotatedCanvas(page, source) {
  const left = clamp(page.crop.left, 0, .9);
  const top = clamp(page.crop.top, 0, .9);
  const right = clamp(page.crop.right, 0, .9);
  const bottom = clamp(page.crop.bottom, 0, .9);
  const cx = Math.round(source.width * left);
  const cy = Math.round(source.height * top);
  const cw = Math.max(1, Math.round(source.width * (1 - left - right)));
  const ch = Math.max(1, Math.round(source.height * (1 - top - bottom)));
  const crop = document.createElement('canvas');
  crop.width = cw;
  crop.height = ch;
  const cropCtx = crop.getContext('2d', { alpha: false });
  cropCtx.fillStyle = '#fff';
  cropCtx.fillRect(0, 0, cw, ch);
  cropCtx.drawImage(source, cx, cy, cw, ch, 0, 0, cw, ch);
  const quarter = normalizeQuarter(page.rotation);
  const fine = normalizeFine(page.fineRotation);
  const quarterCanvas = quarterRotatedCanvas(crop, quarter);
  const finalCanvas = fineRotatedCanvas(quarterCanvas, fine);
  return {
    canvas: finalCanvas,
    cropPx: { x: cx, y: cy, width: cw, height: ch },
    full: { width: source.width, height: source.height },
    quarterWidth: quarterCanvas.width,
    quarterHeight: quarterCanvas.height,
    rotation: quarter,
    fineRotation: fine,
  };
}

function physicalRotatedPoints(page) {
  let width = Number(page.widthPt || 0) * Math.max(.05, 1 - Number(page.crop.left || 0) - Number(page.crop.right || 0));
  let height = Number(page.heightPt || 0) * Math.max(.05, 1 - Number(page.crop.top || 0) - Number(page.crop.bottom || 0));
  const quarter = normalizeQuarter(page.rotation);
  if (quarter === 90 || quarter === 270) [width, height] = [height, width];
  const radians = Math.abs(normalizeFine(page.fineRotation)) * Math.PI / 180;
  const cosine = Math.abs(Math.cos(radians));
  const sine = Math.abs(Math.sin(radians));
  return {
    width: width * cosine + height * sine,
    height: width * sine + height * cosine,
  };
}

function substitute(text, pageNumber, total) {
  return String(text || '').replaceAll('{page}', String(pageNumber)).replaceAll('{pages}', String(total)).replaceAll('{n}',String(pageNumber)).replaceAll('{total}',String(total)).replaceAll('{date}',new Date().toISOString().slice(0,10));
}

function drawAlignedText(ctx, text, x0, x1, y, align, size, color) {
  if (!text) return;
  ctx.save();
  ctx.fillStyle = color;
  ctx.font = `${Math.max(8, size)}px Pretendard, Arial, sans-serif`;
  ctx.textBaseline = 'top';
  ctx.textAlign = align;
  const x = align === 'left' ? x0 : align === 'right' ? x1 : (x0 + x1) / 2;
  ctx.fillText(text, x, y, Math.max(1, x1 - x0));
  ctx.restore();
}

function drawOverlays(ctx, page, scaleX, scaleY, paperWidth, paperHeight) {
  const index = advancedState.pages.findIndex(item => item.id === page.id);
  const number = index + 1;
  const total = advancedState.pages.length;
  const facingEven = isFacingEvenPage(page);
  const margin = effectiveMargins(page);
  const hf = advancedState.headerFooter;
  if (overlayApplies(hf,number,total)) {
    const [first,last]=overlayRange(hf,total);
    const section=[...hf.sections].reverse().find(s=>sectionMatches(s.ranges,number));
    const text = (camel,snake) => section ? section[snake] || '' : hf[camel];
    const values={headerLeft:text('headerLeft','header_left'),headerCenter:text('headerCenter','header_center'),headerRight:text('headerRight','header_right'),footerLeft:text('footerLeft','footer_left'),footerCenter:text('footerCenter','footer_center'),footerRight:text('footerRight','footer_right')};
    const marginY = hf.margin * PT_PER_MM * scaleY;
    const marginX = Math.max(hf.margin, margin.left) * PT_PER_MM * scaleX;
    const rightMargin = Math.max(hf.margin, margin.right) * PT_PER_MM * scaleX;
    const fontPx = hf.fontSize * scaleY;
    const left = marginX;
    const right = paperWidth - rightMargin;
    const topY = marginY;
    const bottomY = Math.max(0, paperHeight - marginY - fontPx * 1.5);
    const headerLeft = facingEven ? values.headerRight : values.headerLeft;
    const headerRight = facingEven ? values.headerLeft : values.headerRight;
    const footerLeft = facingEven ? values.footerRight : values.footerLeft;
    const footerRight = facingEven ? values.footerLeft : values.footerRight;
    drawAlignedText(ctx, substitute(headerLeft, number-first+1, last-first+1), left, (left + right) / 2, topY, 'left', fontPx, hf.color);
    drawAlignedText(ctx, substitute(values.headerCenter, number-first+1, last-first+1), left, right, topY, 'center', fontPx, hf.color);
    drawAlignedText(ctx, substitute(headerRight, number-first+1, last-first+1), (left + right) / 2, right, topY, 'right', fontPx, hf.color);
    drawAlignedText(ctx, substitute(footerLeft, number-first+1, last-first+1), left, (left + right) / 2, bottomY, 'left', fontPx, hf.color);
    drawAlignedText(ctx, substitute(values.footerCenter, number-first+1, last-first+1), left, right, bottomY, 'center', fontPx, hf.color);
    drawAlignedText(ctx, substitute(footerRight, number-first+1, last-first+1), (left + right) / 2, right, bottomY, 'right', fontPx, hf.color);
  }
  const pn = advancedState.pageNumbers;
  if (overlayApplies(pn,number,total,pn.excludeFirst)) {
    const [first,last]=overlayRange(pn,total,pn.excludeFirst);
    const visible = number-first+pn.start;
    const visibleTotal = Math.max(0,last-first+1)+pn.start-1;
    let text = String(visible);
    if (pn.format === '1/N') text = `${visible}/${visibleTotal}`;
    else if (pn.format === '-1-') text = `- ${visible} -`;
    else if (pn.format === '-1/N-') text = `- ${visible}/${visibleTotal} -`;
    const fontPx = pn.fontSize * scaleY;
    const gapY = Math.max(pn.margin, margin.top) * PT_PER_MM * scaleY;
    const bottomGapY = Math.max(pn.margin, margin.bottom) * PT_PER_MM * scaleY;
    const leftGapX = Math.max(pn.margin, margin.left) * PT_PER_MM * scaleX;
    const rightGapX = Math.max(pn.margin, margin.right) * PT_PER_MM * scaleX;
    const position = mirroredPosition(pn.position, page);
    const y = position.startsWith('bottom') ? paperHeight - bottomGapY - fontPx * 1.45 : gapY;
    const horizontal = position.split('-')[1];
    drawAlignedText(ctx, text, leftGapX, paperWidth - rightGapX, y, horizontal === 'center' ? 'center' : horizontal, fontPx, pn.color);
  }
}

function drawCropMarks(ctx, dest, scaleX, scaleY, dpr) {
  const gapX = 2 * PT_PER_MM * scaleX;
  const gapY = 2 * PT_PER_MM * scaleY;
  const lenX = 5 * PT_PER_MM * scaleX;
  const lenY = 5 * PT_PER_MM * scaleY;
  ctx.save();
  ctx.strokeStyle = 'rgba(17,24,39,.9)';
  ctx.lineWidth = Math.max(1, dpr * .65);
  ctx.beginPath();
  for (const y of [dest.y, dest.y + dest.height]) {
    ctx.moveTo(dest.x - gapX - lenX, y); ctx.lineTo(dest.x - gapX, y);
    ctx.moveTo(dest.x + dest.width + gapX, y); ctx.lineTo(dest.x + dest.width + gapX + lenX, y);
  }
  for (const x of [dest.x, dest.x + dest.width]) {
    ctx.moveTo(x, dest.y - gapY - lenY); ctx.lineTo(x, dest.y - gapY);
    ctx.moveTo(x, dest.y + dest.height + gapY); ctx.lineTo(x, dest.y + dest.height + gapY + lenY);
  }
  ctx.stroke();
  ctx.strokeStyle = 'rgba(220,38,38,.48)';
  ctx.setLineDash([5 * dpr, 4 * dpr]);
  ctx.strokeRect(dest.x, dest.y, dest.width, dest.height);
  ctx.restore();
}

// All geometry is in physical points until the final display transform.
export function workspaceGeometry(paper, dest, trim, expanded = true, content = paper) {
  const pad = 9 * PT_PER_MM;
  const include = expanded ? [paper, dest, ...(trim ? [trim] : [])] : [paper];
  const overflow = {
    left: Math.max(0, paper.x - dest.x) / PT_PER_MM,
    top: Math.max(0, paper.y - dest.y) / PT_PER_MM,
    right: Math.max(0, dest.x + dest.width - paper.x - paper.width) / PT_PER_MM,
    bottom: Math.max(0, dest.y + dest.height - paper.y - paper.height) / PT_PER_MM,
  };
  const needsSpace = expanded && (Object.values(overflow).some(value => value > .01) || trim &&
    (trim.x - pad < paper.x || trim.y - pad < paper.y ||
     trim.x + trim.width + pad > paper.x + paper.width || trim.y + trim.height + pad > paper.y + paper.height));
  const padding = expanded ? pad : 0;
  const left = Math.min(...include.map(rect => rect.x)) - padding;
  const top = Math.min(...include.map(rect => rect.y)) - padding;
  const right = Math.max(...include.map(rect => rect.x + rect.width)) + padding;
  const bottom = Math.max(...include.map(rect => rect.y + rect.height)) + padding;
  return { x:left, y:top, width:right-left, height:bottom-top, overflow, needsSpace:!!needsSpace };
}

export async function renderPagePreview(page, canvas, options = {}) {
  if (!page || !canvas) return null;
  const sourceBase = await sourceCanvasFor(page);
  const source = drawSourceWithErase(page, sourceBase);
  const rotated = croppedRotatedCanvas(page, source);
  const out = paperPointsForPage(page);
  const paperPt = {x:0,y:0,width:out.width,height:out.height};
  const margin = reservedContentMargins(effectiveMargins(page),advancedState.pageNumbers,pageNumberFor(page),advancedState.pages.length);
  const contentPt = {
    x:margin.left * PT_PER_MM, y:margin.top * PT_PER_MM,
    width:Math.max(.01, out.width - (margin.left + margin.right)*PT_PER_MM),
    height:Math.max(.01, out.height - (margin.top + margin.bottom)*PT_PER_MM),
  };
  const physical = physicalRotatedPoints(page);
  const fitScale = isSheetLayoutMode() ? 1 : Math.min(contentPt.width / physical.width, contentPt.height / physical.height);
  const destW = physical.width * fitScale * page.scale;
  const destH = physical.height * fitScale * page.scale;
  const destPt = {
    x:contentPt.x + contentPt.width/2 + page.offsetX*PT_PER_MM - destW/2,
    y:contentPt.y + contentPt.height/2 + page.offsetY*PT_PER_MM - destH/2,
    width:destW,height:destH,
  };
  const trim = trimSizeMmForPage(page);
  const trimPt = isSheetLayoutMode() && advancedState.paper.cropMarks && trim.width > 0 && trim.height > 0 ? {
    x:destPt.x + (destW - trim.width*PT_PER_MM)/2,
    y:destPt.y + (destH - trim.height*PT_PER_MM)/2,
    width:trim.width*PT_PER_MM,height:trim.height*PT_PER_MM,
  } : null;
  // Companion/print previews continue to show only the physical output page.
  const expanded = options.expanded === true;
  const bounds = workspaceGeometry(paperPt, destPt, trimPt, expanded, contentPt);
  const zoom = clamp(options.zoom ?? advancedState.zoom ?? 1, .5, 2.5);
  const fit = Math.min((Number(options.maxCssWidth || 900)*zoom)/bounds.width,
    (Number(options.maxCssHeight || 1250)*zoom)/bounds.height);
  const cssWidth = Math.max(1, Math.round(bounds.width*fit));
  const cssHeight = Math.max(1, Math.round(bounds.height*fit));
  const dpr = clamp(window.devicePixelRatio || 1, 1, 2);
  canvas.width = Math.max(1,Math.round(cssWidth*dpr));
  canvas.height = Math.max(1,Math.round(cssHeight*dpr));
  canvas.style.width = `${cssWidth}px`;
  canvas.style.height = `${cssHeight}px`;
  const ctx = canvas.getContext('2d', {alpha:false});
  const scaleX = canvas.width/bounds.width;
  const scaleY = canvas.height/bounds.height;
  const transform = rect => ({
    x:(rect.x-bounds.x)*scaleX,y:(rect.y-bounds.y)*scaleY,
    width:rect.width*scaleX,height:rect.height*scaleY,
  });
  const paper = transform(paperPt);
  const content = transform(contentPt);
  const dest = transform(destPt);
  ctx.fillStyle = expanded ? '#e2e8f0' : '#fff';
  ctx.fillRect(0,0,canvas.width,canvas.height);
  if (expanded) {
    ctx.save();
    ctx.globalAlpha = .48;
    ctx.drawImage(rotated.canvas,dest.x,dest.y,dest.width,dest.height);
    ctx.restore();
  }
  ctx.fillStyle = '#fff';
  ctx.fillRect(paper.x,paper.y,paper.width,paper.height);
  // The final printable region never changes when display bounds expand.
  ctx.save();
  ctx.beginPath();
  ctx.rect(content.x,content.y,content.width,content.height);
  ctx.clip();
  ctx.drawImage(rotated.canvas,dest.x,dest.y,dest.width,dest.height);
  ctx.restore();
  if (margin.left || margin.right || margin.top || margin.bottom) {
    ctx.save();
    ctx.strokeStyle='rgba(30,100,190,.45)';
    ctx.lineWidth=Math.max(1,dpr);
    ctx.setLineDash([6*dpr,4*dpr]);
    ctx.strokeRect(content.x,content.y,content.width,content.height);
    ctx.restore();
  }
  if (trimPt) drawCropMarks(ctx,transform(trimPt),scaleX,scaleY,dpr);
  ctx.save();
  ctx.beginPath();
  ctx.rect(paper.x,paper.y,paper.width,paper.height);
  ctx.clip();
  ctx.translate(paper.x,paper.y);
  drawOverlays(ctx,page,scaleX,scaleY,paper.width,paper.height);
  ctx.restore();
  if (expanded) {
    ctx.save();
    ctx.strokeStyle='#64748b';
    ctx.lineWidth=Math.max(1,dpr);
    ctx.strokeRect(paper.x,paper.y,paper.width,paper.height);
    ctx.restore();
  }
  const layout = {
    pageId:page.id,canvasWidth:canvas.width,canvasHeight:canvas.height,cssWidth,cssHeight,
    dest,content,paper,paperPoints:out,overflow:bounds.overflow,expanded,
    cropPx:rotated.cropPx,full:rotated.full,rotatedWidth:rotated.canvas.width,
    rotatedHeight:rotated.canvas.height,quarterWidth:rotated.quarterWidth,quarterHeight:rotated.quarterHeight,
    rotation:rotated.rotation,fineRotation:rotated.fineRotation,
  };
  if (options.trackLayout) lastLayout=layout;
  return layout;
}

export async function renderSelectedPreview(canvas, { expanded = true } = {}) {
  const page=selectedPage();
  if (!page) { lastLayout=null; return null; }
  return renderPagePreview(page,canvas,{trackLayout:true,expanded});
}

export function currentLayout() { return lastLayout; }

export function backingPointFromClient(canvas, clientX, clientY) {
  const rect = canvas.getBoundingClientRect();
  return {
    x: (clientX - rect.left) * (canvas.width / Math.max(1, rect.width)),
    y: (clientY - rect.top) * (canvas.height / Math.max(1, rect.height)),
  };
}

export function sourceNormalizedFromBacking(point, layout = lastLayout) {
  if (!layout) return null;
  const d = layout.dest;
  const fx = clamp((point.x - d.x) / Math.max(1e-6, d.width), 0, 1) * layout.rotatedWidth;
  const fy = clamp((point.y - d.y) / Math.max(1e-6, d.height), 0, 1) * layout.rotatedHeight;
  let qx = fx;
  let qy = fy;
  const fine = Number(layout.fineRotation || 0);
  if (Math.abs(fine) > 0.0001) {
    const radians = -fine * Math.PI / 180;
    const dx = fx - layout.rotatedWidth / 2;
    const dy = fy - layout.rotatedHeight / 2;
    qx = Math.cos(radians) * dx - Math.sin(radians) * dy + layout.quarterWidth / 2;
    qy = Math.sin(radians) * dx + Math.cos(radians) * dy + layout.quarterHeight / 2;
  }
  const cw = layout.cropPx.width;
  const ch = layout.cropPx.height;
  let u = qx;
  let v = qy;
  if (layout.rotation === 90) { u = qy; v = ch - qx; }
  else if (layout.rotation === 180) { u = cw - qx; v = ch - qy; }
  else if (layout.rotation === 270) { u = cw - qy; v = qx; }
  return {
    x: clamp((layout.cropPx.x + u) / layout.full.width, 0, 1),
    y: clamp((layout.cropPx.y + v) / layout.full.height, 0, 1),
  };
}

export function sourceSideForVisualEdge(edge, rotation) {
  const maps = {
    0: { left: 'left', right: 'right', top: 'top', bottom: 'bottom' },
    90: { left: 'bottom', right: 'top', top: 'left', bottom: 'right' },
    180: { left: 'right', right: 'left', top: 'bottom', bottom: 'top' },
    270: { left: 'top', right: 'bottom', top: 'right', bottom: 'left' },
  };
  return (maps[normalizeQuarter(rotation)] || maps[0])[edge];
}

export async function renderThumbnail(page, canvas) {
  const pdf = advancedState.documents[page.fileIndex];
  if (!pdf) return;
  const pdfPage = await pdf.getPage(page.pageIndex + 1);
  const rotation = normalizeQuarter(page.rotation);
  const base = pdfPage.getViewport({ scale: 1, rotation });
  const scale = clamp(Math.min(72 / Math.max(1, base.width), 92 / Math.max(1, base.height)), .05, .5);
  const viewport = pdfPage.getViewport({ scale, rotation });
  canvas.width = Math.max(1, Math.round(viewport.width));
  canvas.height = Math.max(1, Math.round(viewport.height));
  const ctx = canvas.getContext('2d', { alpha: false });
  ctx.fillStyle = '#fff';
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  await pdfPage.render({ canvasContext: ctx, viewport }).promise;
}
