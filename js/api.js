/**
 * API client.
 * 일반 API는 Firebase Hosting의 /api/** rewrite를 사용하고,
 * 60초를 넘길 수 있는 PDF 생성 작업은 Cloud Functions 직접 URL을 사용한다.
 */

const PDF_LONG_API_REGION = 'us-central1';

function _firebaseProjectId() {
  try { return firebase.app().options.projectId || 'program-tool'; }
  catch (_) { return 'program-tool'; }
}

function _longPdfApiUrl(path) {
  const suffix = String(path || '').startsWith('/') ? String(path) : '/' + String(path || '');
  return `https://${PDF_LONG_API_REGION}-${_firebaseProjectId()}.cloudfunctions.net/api${suffix}`;
}

async function _fetchLongPdfApi(path, init = {}) {
  try {
    return await fetch(_longPdfApiUrl(path), {
      ...init,
      mode: 'cors',
      credentials: 'omit',
    });
  } catch (error) {
    if (error?.name === 'AbortError') throw error;
    throw new Error(
      'PDF 처리 서버 연결에 실패했습니다. 네트워크 상태를 확인한 뒤 다시 시도하세요: '
      + (error?.message || '연결 오류')
    );
  }
}

async function _getToken() {
  const user = auth.currentUser;
  if (!user) throw new Error('로그인이 필요합니다.');
  return user.getIdToken();
}

async function _authHeaders() {
  const token = await _getToken();
  return { Authorization: `Bearer ${token}` };
}

async function _readApiError(resp, fallback) {
  const contentType = resp.headers.get('content-type') || '';
  if (contentType.includes('application/json')) {
    const err = await resp.json().catch(() => null);
    return err?.detail || err?.message || fallback;
  }
  const text = await resp.text().catch(() => '');
  return text?.trim() || fallback;
}

function _loadScriptOnce(id, src) {
  return new Promise((resolve, reject) => {
    const existing = document.getElementById(id);
    if (existing) {
      existing.addEventListener('load', resolve, { once: true });
      existing.addEventListener('error', reject, { once: true });
      if (existing.dataset.loaded === 'true') resolve();
      return;
    }
    const script = document.createElement('script');
    script.id = id;
    script.src = src;
    script.async = true;
    script.onload = () => { script.dataset.loaded = 'true'; resolve(); };
    script.onerror = () => reject(new Error('Firebase Storage SDK 로드 실패'));
    document.head.appendChild(script);
  });
}

async function _ensureStorage() {
  if (typeof storage !== 'undefined' && storage && storage.ref) return storage;
  if (!firebase.storage) {
    await _loadScriptOnce('firebaseStorageCompatSdk', 'https://www.gstatic.com/firebasejs/9.23.0/firebase-storage-compat.js');
  }
  if (!firebase.storage) throw new Error('Firebase Storage를 초기화할 수 없습니다.');
  window.storage = firebase.storage();
  return window.storage;
}

function _delayWithSignal(ms, signal) {
  if (!signal) return new Promise(resolve => setTimeout(resolve, ms));
  if (signal.aborted) return Promise.reject(_makeAbortError());
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      signal.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      clearTimeout(timer);
      signal.removeEventListener('abort', onAbort);
      reject(_makeAbortError());
    };
    signal.addEventListener('abort', onAbort, { once: true });
  });
}

async function _fetchPdfResult(downloadUrl, { signal, attempts = 3 } = {}) {
  let lastError = null;
  for (let attempt = 1; attempt <= attempts; attempt++) {
    try {
      const resultResp = await fetch(downloadUrl, {
        cache: 'no-store',
        credentials: 'omit',
        signal,
      });
      if (!resultResp.ok) {
        throw new Error(`완성 PDF 다운로드 실패 (${resultResp.status})`);
      }
      return resultResp;
    } catch (error) {
      if (error?.name === 'AbortError' || signal?.aborted) throw error;
      lastError = error;
      if (attempt < attempts) await _delayWithSignal(attempt * 700, signal);
    }
  }
  throw new Error(
    '완성 PDF 다운로드 연결에 실패했습니다. 네트워크 상태를 확인한 뒤 다시 시도하세요: '
    + (lastError?.message || '연결 오류')
  );
}

async function _readPdfDelivery(resp, { signal, browserDownload = false } = {}) {
  const contentType = resp.headers.get('content-type') || '';
  if (!contentType.includes('application/json')) { const blob=await resp.blob(); if(!blob.size)throw new Error('완성 PDF 파일이 비어 있습니다.'); return blob; }
  const delivery = await resp.json();
  if (delivery?.delivery !== 'storage' || !delivery.download_url) {
    throw new Error('PDF 다운로드 정보가 올바르지 않습니다.');
  }
  if (browserDownload) {
    const url = new URL(delivery.download_url);
    const allowedHost = url.hostname === 'firebasestorage.googleapis.com' || url.hostname === 'storage.googleapis.com' || url.hostname.endsWith('.storage.googleapis.com');
    if (url.protocol !== 'https:' || !allowedHost || url.username || url.password) throw new Error('안전하지 않은 PDF 다운로드 주소입니다.');
    return { __pdfStorageBrowserDeliveryV1: true, download_url: url.href, filename: delivery.filename, size_bytes: delivery.size_bytes };
  }
  const resultResp = await _fetchPdfResult(delivery.download_url, { signal });
  const blob = await resultResp.blob();
  if (!blob.size) throw new Error('완성 PDF 파일이 비어 있습니다.');
  if (delivery.storage_path) {
    try {
      const st = await _ensureStorage();
      await st.ref(delivery.storage_path).delete();
    } catch (error) {
      console.warn('[pdf] temporary result cleanup failed', error);
    }
  }
  return blob;
}

function _preparePdfSettings(settings) {
  let next = settings && typeof settings === 'object' ? { ...settings } : {};
  next = window.PdfOutputContract?.enrichSettings?.(next) || next;
  next = window.PdfEditorLayoutExport?.patchSettings?.(next) || next;
  if (window.PdfPrintMarks?.settings) {
    next.print_marks = window.PdfPrintMarks.settings();
  }
  return next;
}

function _preparePdfOptions(options = {}) {
  const managed = window.PdfOperationManager?.apiOptions?.();
  if (!managed) return { ...options, __managedOperation: false };
  return {
    ...options,
    signal: managed.signal,
    onStatus: message => {
      options.onStatus?.(message);
      managed.onStatus?.(message);
    },
    onProgress: progress => {
      options.onProgress?.(progress);
      managed.onProgress?.(progress);
    },
    __managedOperation: true,
  };
}

function _finishManagedPdfOperation(managed, result, message) {
  if (managed) window.PdfOperationManager?.finishOperation?.(result, message);
}

function _makeAbortError(message = '작업이 취소되었습니다.') {
  try { return new DOMException(message, 'AbortError'); }
  catch (_) { const error = new Error(message); error.name = 'AbortError'; return error; }
}

function _reportProgress(callback, stage, percent, message, current, total) {
  if (typeof callback !== 'function') return;
  callback({
    stage,
    percent: Number.isFinite(Number(percent)) ? Math.max(0, Math.min(100, Number(percent))) : null,
    message: message || '',
    current: Number.isFinite(Number(current)) ? Number(current) : null,
    total: Number.isFinite(Number(total)) ? Number(total) : null,
  });
}

function _uploadStorageFile(ref, file, { signal, onProgress, fileIndex, fileCount } = {}) {
  if (signal?.aborted) return Promise.reject(_makeAbortError());
  const task = ref.put(file, { contentType: 'application/pdf' });
  return new Promise((resolve, reject) => {
    let settled = false;
    const finish = (callback, value) => {
      if (settled) return;
      settled = true;
      signal?.removeEventListener('abort', onAbort);
      callback(value);
    };
    const onAbort = () => {
      try { task.cancel(); } catch (_) {}
      finish(reject, _makeAbortError());
    };
    signal?.addEventListener('abort', onAbort, { once: true });
    task.on(
      'state_changed',
      snapshot => {
        const ratio = snapshot.totalBytes ? snapshot.bytesTransferred / snapshot.totalBytes : 0;
        const overall = ((fileIndex || 0) + ratio) / Math.max(1, fileCount || 1);
        _reportProgress(onProgress, 'upload', 5 + overall * 35, '원본 PDF 업로드 중', (fileIndex || 0) + 1, fileCount || 1);
      },
      error => {
        if (error?.code === 'storage/canceled' || signal?.aborted) finish(reject, _makeAbortError());
        else finish(reject, error);
      },
      () => finish(resolve, task.snapshot)
    );
  });
}

// Only an approved account may obtain an owner-scoped, one-object upload
// capability. This fallback keeps the existing Firebase rules unchanged.
async function _uploadPdfViaAuthorizedSession(file, user, signal, onProgress, fileIndex, fileCount) {
  const token = await user.getIdToken(true);
  const response = await _fetchLongPdfApi('/api/pdf/stage-upload', {
    method: 'POST',
    headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    body: JSON.stringify({ size_bytes: file.size }),
    signal,
  });
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const error = new Error((body?.detail || '서버 업로드 권한 확인 실패') +
      ' (HTTP ' + response.status + ')' + (body?.request_id ? ' / 요청번호: ' + body.request_id : ''));
    error.code = body?.code || 'PDF_STAGE_ACCESS_FAILED';
    throw error;
  }
  const url = new URL(body?.upload_url || '');
  const path = body?.storage_path || '';
  const validHost = url.hostname === 'storage.googleapis.com' || url.hostname.endsWith('.storage.googleapis.com') || url.hostname === 'www.googleapis.com';
  if (url.protocol !== 'https:' || !validHost || url.username || url.password ||
      !path.startsWith('pdf_temp/' + user.uid + '/') || !/^[a-f0-9]{32}[/]source[.]pdf$/.test(path.slice(('pdf_temp/' + user.uid + '/').length))) {
    throw new Error('서버의 임시 업로드 주소가 올바르지 않습니다.');
  }
  _reportProgress(onProgress, 'upload', 5 + fileIndex / Math.max(1, fileCount) * 35, '승인된 임시 저장소로 원본 업로드 중');
  // Session URI authorizes only the specific object. Never attach the Firebase ID token.
  let result;
  try {
    result = await fetch(url.href, {
      method: 'PUT', headers: { 'Content-Type': 'application/pdf' },
      body: file, signal, credentials: 'omit', redirect: 'error',
    });
  } catch (error) {
    if (error?.name === 'AbortError') throw error;
    throw new Error('서버 승인 업로드 연결 실패 (네트워크 또는 저장소 연결 오류)');
  }
  if (!result.ok) throw new Error('서버 승인 업로드 실패 (HTTP ' + result.status + ')');
  _reportProgress(onProgress, 'upload', 5 + (fileIndex + 1) / Math.max(1, fileCount) * 35, '원본 업로드 완료');
  return path;
}

async function _processPdfDirect(files, settings, token, signal, onStatus, onProgress, browserDownload = false) {
  onStatus && onStatus('임시 업로드 방식 실패 → 직접 업로드 방식으로 재시도 중...');
  _reportProgress(onProgress, 'direct-upload', 35, '직접 업로드 방식으로 재시도 중');
  const form = new FormData();
  files.forEach(f => form.append('files', f));
  form.append('settings', JSON.stringify(settings));

  const resp = await _fetchLongPdfApi('/api/pdf/process', {
    method: 'POST',
    headers: { Authorization: `Bearer ${token}` },
    body: form,
    signal,
  });

  if (!resp.ok) {
    const msg = await _readApiError(resp, `서버 오류 (${resp.status})`);
    throw new Error(msg || 'PDF 처리 중 오류가 발생했습니다.');
  }
  _reportProgress(onProgress, 'download', 92, '완성 PDF 내려받는 중');
  return _readPdfDelivery(resp, { signal, browserDownload });
}

/**
 * Process PDF with backend.
 * @param {File[]} files
 * @param {object} settings
 * @param {{ onStatus?: Function, onProgress?: Function, signal?: AbortSignal }} [opts]
 * @returns {Promise<Blob>}
 */
// Reuse immutable input objects for repeated PDF layout downloads in one tab.
// The PDF server still renders the full edit settings; only input upload is skipped.
const _pdfEditorExportInputs = new Map();
let _pdfEditorExportOwner = '';

async function apiProcessPdf(files, settings, options = {}) {
  const preparedOptions = _preparePdfOptions(options);
  const { onStatus, onProgress, signal, __managedOperation } = preparedOptions;
  settings = _preparePdfSettings(settings);
  const user = auth.currentUser;
  if (!user) throw new Error('로그인이 필요합니다.');
  if (!Array.isArray(files) || !files.length) throw new Error('처리할 PDF 파일이 없습니다.');
  if (signal?.aborted) throw _makeAbortError();

  // Reject unsupported output before Storage initialization or any network upload.
  const maxOutputInputBytes = 800 * 1024 * 1024;
  const inputBytes = files.reduce((sum, file) => sum + Number(file?.size || 0), 0);
  let capacityError = '';
  if (files.length > 50) capacityError = '최종 PDF 생성은 원본 파일 최대 50개까지 지원합니다.';
  else if (files.some(file => Number(file?.size || 0) > 500 * 1024 * 1024)) capacityError = '최종 PDF 생성은 파일당 최대 500MB까지 지원합니다.';
  else if (inputBytes > maxOutputInputBytes) capacityError = '최종 PDF 생성용 원본 합계는 최대 800MB입니다. 작업을 나누어 출력해 주세요.';
  else if (Array.isArray(settings?.pages) && settings.pages.length > 2000) capacityError = '최종 PDF 생성은 작업당 최대 2,000페이지까지 지원합니다. 작업을 나누어 출력해 주세요.';
  if (capacityError) {
    _finishManagedPdfOperation(__managedOperation, 'error', capacityError);
    throw new Error(capacityError);
  }

  _reportProgress(onProgress, 'prepare', 2, '저장 작업 준비 중');
  const st = await _ensureStorage();
  const uid = user.uid;
  let sessionId = crypto.randomUUID().replace(/-/g, '');
  const storagePaths = [];
  const newlyUploadedPaths = [];
  const reuseSources = preparedOptions.reuseSources === true;
  let completedViaStorage = false;
  let stage = '원본 업로드';
  let trace = '';
  let forceFreshSources = false;
  const browserDownload = preparedOptions.browserDownload === true;
  if (reuseSources && _pdfEditorExportOwner !== uid) {
    _pdfEditorExportInputs.clear();
    _pdfEditorExportOwner = uid;
  }
  const saved = reuseSources ? window.PdfSessionSaveSafety?.reusableSourcePaths?.(files) : null;
  const token = await user.getIdToken(true);
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), 15 * 60 * 1000);
  const forwardAbort = () => controller.abort();
  signal?.addEventListener('abort', forwardAbort, { once: true });

  const cleanup = async () => {
    if (reuseSources && !completedViaStorage) {
      for (const [file, cached] of _pdfEditorExportInputs) {
        if (newlyUploadedPaths.includes(cached.path)) _pdfEditorExportInputs.delete(file);
      }
    }
    // A session's saved source and a previously cached temporary source must
    // never be deleted by PDF rendering.
    const deletions = reuseSources && completedViaStorage ? [] : newlyUploadedPaths;
    await Promise.allSettled(deletions.map(path => st.ref(path).delete()));
  };

  try {
    let resp;
    for (let attempt = 0; attempt < 2; attempt++) {
      stage = '원본 업로드';
      storagePaths.length = 0;
    for (let i = 0; i < files.length; i++) {
      if (controller.signal.aborted) throw _makeAbortError();
      const savedPath = forceFreshSources ? null : saved?.paths?.[i];
      if (reuseSources && savedPath && !storagePaths.includes(savedPath)) {
        storagePaths.push(savedPath);
        continue;
      }
      const existing = reuseSources && !forceFreshSources ? _pdfEditorExportInputs.get(files[i]) : null;
      if (existing?.uid === uid && existing.path && !storagePaths.includes(existing.path)) {
        storagePaths.push(existing.path);
        continue;
      }
      onStatus && onStatus(`새 원본 업로드 중... (${i + 1}/${files.length})`);
      const path = `pdf_temp/${uid}/${sessionId}/${i}.pdf`;
      storagePaths.push(path);
      newlyUploadedPaths.push(path);
      let actualPath = path;
      try {
        await _uploadStorageFile(st.ref(path), files[i], {
          signal: controller.signal,
          onProgress,
          fileIndex: i,
          fileCount: files.length,
        });
      } catch (error) {
        if (error?.code !== 'storage/unauthorized') throw error;
        onStatus?.('저장소 권한 확인 중 · 서버 승인 업로드로 재시도합니다...');
        actualPath = await _uploadPdfViaAuthorizedSession(files[i], user, controller.signal, onProgress, i, files.length);
        storagePaths[storagePaths.length - 1] = actualPath;
        newlyUploadedPaths.push(actualPath);
      }
      if (reuseSources) _pdfEditorExportInputs.set(files[i], { uid, path: actualPath });
    }

    onStatus && onStatus(newlyUploadedPaths.length
      ? '서버에서 PDF 생성 중... (대용량·소책자 작업은 몇 분 걸릴 수 있습니다)'
      : '원본 재업로드 없이 현재 편집 내용으로 PDF 생성 중...');
    _reportProgress(onProgress, 'server', 45, '서버에서 PDF 생성 중');
    stage = '서버 PDF 생성';
    resp = await _fetchLongPdfApi('/api/pdf/process-storage', {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
      body: JSON.stringify({
        storage_paths: storagePaths, settings,
        ...(reuseSources ? { retain_temp_sources: true, source_session_doc: forceFreshSources ? null : (saved?.docId || null) } : {}),
      }),
      signal: controller.signal,
    });

    if (resp.ok) break;
    const detail = await resp.clone().json().catch(() => null);
    const msg = await _readApiError(resp, `서버 오류 (${resp.status})`);
    trace = detail?.request_id || '';
    if (attempt === 0 && reuseSources && ((resp.status === 404 && detail?.code === 'PDF_STORAGE_FILE_NOT_FOUND') || (resp.status === 403 && detail?.code === 'PDF_STORAGE_PATH_FORBIDDEN' && saved?.docId) || (resp.status === 400 && detail?.code === 'PDF_DUPLICATE_STORAGE_PATH'))) {
      for (const [file, cached] of _pdfEditorExportInputs) {
        if (storagePaths.includes(cached.path)) _pdfEditorExportInputs.delete(file);
      }
      forceFreshSources = true;
      sessionId = crypto.randomUUID().replace(/-/g, '');
      onStatus?.('임시 원본을 다시 업로드한 뒤 PDF 저장을 재시도합니다...');
      continue;
    }
    const error = new Error((msg || 'PDF 처리 중 오류가 발생했습니다.') + ' (HTTP ' + resp.status + ')');
    error.code = detail?.code;
    throw error;
    }

    stage = '완성 PDF 다운로드';
    onStatus?.('완성 PDF 다운로드 준비 중...');
    _reportProgress(onProgress, 'download', 92, '완성 PDF 내려받는 중');
    const blob = await _readPdfDelivery(resp, { signal: controller.signal, browserDownload });
    completedViaStorage = true;
    _reportProgress(onProgress, 'complete', 100, 'PDF 생성 완료');
    _finishManagedPdfOperation(__managedOperation, 'success', 'PDF 생성이 완료되었습니다.');
    return blob;
  } catch (storageErr) {
    if (storageErr?.name === 'AbortError' || signal?.aborted || controller.signal.aborted) {
      _finishManagedPdfOperation(__managedOperation, 'canceled', '작업이 취소되었습니다.');
      throw _makeAbortError(signal?.aborted ? '작업이 취소되었습니다.' : '처리 시간이 초과되었습니다. 페이지 수나 파일 크기를 줄여 다시 시도하세요.');
    }

    if (['PDF_DAILY_LIMIT', 'PDF_DAILY_GUARD_UNAVAILABLE'].includes(storageErr?.code)) {
      _finishManagedPdfOperation(__managedOperation, 'error', storageErr.message);
      throw storageErr;
    }
    const directBytes = files.reduce((sum, file) => sum + Number(file?.size || 0), 0);
    if (directBytes > 20 * 1024 * 1024) {
      _finishManagedPdfOperation(__managedOperation, 'error', storageErr?.message);
      const errorCode = storageErr?.code ? ' [' + storageErr.code + ']' : '';
      const detail = stage + ': ' + (storageErr?.message || String(storageErr || '알 수 없는 오류')) + (trace ? ' / 요청번호: ' + trace : '');
      console.error('[pdf-export] storage export failed', { code: storageErr?.code, detail, inputBytes: directBytes });
      throw new Error('대용량 PDF 저장 실패' + errorCode + ': ' + detail
        + ' (20MB 초과 파일은 직접 업로드로 전환할 수 없습니다. 로그인 상태, 저장소 권한 및 서버 연결을 확인해 주세요.)');
    }
    try {
      const blob = await _processPdfDirect(files, settings, token, controller.signal, onStatus, onProgress, browserDownload);
      _reportProgress(onProgress, 'complete', 100, 'PDF 생성 완료');
      _finishManagedPdfOperation(__managedOperation, 'success', 'PDF 생성이 완료되었습니다.');
      return blob;
    } catch (directErr) {
      if (directErr?.name === 'AbortError' || signal?.aborted || controller.signal.aborted) {
        _finishManagedPdfOperation(__managedOperation, 'canceled', '작업이 취소되었습니다.');
        throw _makeAbortError();
      }
      _finishManagedPdfOperation(__managedOperation, 'error', directErr?.message);
      throw new Error(
        'PDF 저장 실패: ' + (directErr?.message || storageErr?.message || '알 수 없는 오류')
        + (storageErr?.message ? ` / 임시 업로드 오류: ${storageErr.message}` : '')
      );
    }
  } finally {
    clearTimeout(timeoutId);
    signal?.removeEventListener('abort', forwardAbort);
    await cleanup();
  }
}

async function apiPdfTool(op, fileOrFiles, params = {}) {
  const headers = await _authHeaders();
  const form = new FormData();
  if (Array.isArray(fileOrFiles)) {
    const totalBytes = fileOrFiles.reduce((sum, file) => sum + Number(file?.size || 0), 0);
    if (totalBytes > 20 * 1024 * 1024) throw new Error('PDF 도구의 전체 파일 용량은 20MB 이하여야 합니다.');
    fileOrFiles.forEach(f => form.append('files', f));
  } else if (fileOrFiles) {
    if (Number(fileOrFiles.size || 0) > 20 * 1024 * 1024) throw new Error('PDF 도구는 20MB 이하 파일만 지원합니다.');
    form.append('file', fileOrFiles);
  }
  Object.entries(params).forEach(([k, v]) => form.append(k, v));

  const resp = await fetch(`/api/pdf-tools/${op}`, { method: 'POST', headers, body: form });
  if (!resp.ok) {
    const err = await resp.json().catch(() => ({ detail: resp.statusText }));
    throw new Error(err.detail || `${op} 실패`);
  }
  const removed = resp.headers.get('X-Removed-Count');
  const blob = await _readPdfDelivery(resp);
  return { blob, meta: { removed: removed ? Number(removed) : null } };
}

// Each preflight endpoint consumes and deletes its temporary source. Never
// share that object between concurrent requests or different user accounts.
async function _ensurePreflightStoragePath(file, onStatus, user = auth.currentUser) {
  if (!user) throw new Error('로그인이 필요합니다.');
  if (!file) throw new Error('PDF 파일을 먼저 선택하세요.');
  const st = await _ensureStorage();
  const uid = user.uid;
  const checkOwner = () => {
    if (auth.currentUser?.uid !== uid) throw new Error('로그인 계정이 변경되었습니다.');
  };
  checkOwner();
  const sessionId = crypto.randomUUID().replace(/-/g, '');
  const safeName = (file.name || 'document.pdf').replace(/[^a-zA-Z0-9_.-]/g, '_').slice(0, 80) || 'document.pdf';
  let path = `preflight_temp/${uid}/${sessionId}/${safeName.toLowerCase().endsWith('.pdf') ? safeName : safeName + '.pdf'}`;
  onStatus && onStatus('대용량 PDF 임시 업로드 중...');
  try {
    try {
      await st.ref(path).put(file, { contentType: 'application/pdf' });
    } catch (error) {
      if (typeof window.recoverTemporaryPdfUpload !== 'function') throw error;
      path = await window.recoverTemporaryPdfUpload(error, file, user, 'preflight_temp');
    }
    checkOwner();
    return path;
  } catch (error) {
    try { await st.ref(path).delete(); } catch (_) {}
    throw error;
  }
}

async function _preflightStorageRequest(endpoint, file, { expectBlob = false, onStatus } = {}) {
  const user = auth.currentUser;
  if (!user) throw new Error('로그인이 필요합니다.');
  const token = await user.getIdToken(true);
  if (auth.currentUser?.uid !== user.uid) throw new Error('로그인 계정이 변경되었습니다.');
  const path = await _ensurePreflightStoragePath(file, onStatus, user);
  try {
    if (auth.currentUser?.uid !== user.uid) throw new Error('로그인 계정이 변경되었습니다.');
    onStatus && onStatus(endpoint.includes('check') ? '서버에서 PDF 검수 중...' : '서버에서 PDF 복구/정상화 중...');
    const resp = await _fetchLongPdfApi(`/api/preflight/${endpoint}`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
      body: JSON.stringify({ storage_path: path, filename: file.name || 'document.pdf' }),
    });
    if (!resp.ok) {
      const msg = await _readApiError(resp, `서버 오류 (${resp.status})`);
      throw new Error(msg || 'PDF 처리 중 오류가 발생했습니다.');
    }
    return expectBlob ? await _readPdfDelivery(resp) : await resp.json();
  } finally {
    // Normally removed by the server; also clean up on connection failure.
    try { const st = await _ensureStorage(); await st.ref(path).delete(); } catch (_) {}
  }
}

async function _preflightDirectCheck(file) {
  const headers = await _authHeaders();
  const form = new FormData();
  form.append('file', file);
  form.append('use_ai', 'false');

  const resp = await fetch('/api/preflight/check', {
    method: 'POST',
    headers,
    body: form,
  });

  if (!resp.ok) {
    const msg = await _readApiError(resp, resp.statusText || '검수 중 오류가 발생했습니다.');
    const error = new Error(msg || '검수 중 오류가 발생했습니다.');
    error.status = resp.status;
    throw error;
  }
  return resp.json();
}

async function apiPreflightCheck(file, opts = {}) {
  const useStorage = (file?.size || 0) > 20 * 1024 * 1024;
  if (useStorage) return _preflightStorageRequest('check-storage', file, opts);
  try {
    return await _preflightDirectCheck(file);
  } catch (directErr) {
    if (directErr?.status === 429 || directErr?.status === 503) throw directErr;
    return _preflightStorageRequest('check-storage', file, {
      ...opts,
      onStatus: opts.onStatus || (() => {})
    }).catch(storageErr => {
      throw new Error((storageErr?.message || '검수 실패') + (directErr?.message ? ` / 직접 업로드 오류: ${directErr.message}` : ''));
    });
  }
}

async function _preflightDirectFix(file) {
  const headers = await _authHeaders();
  const form = new FormData();
  form.append('file', file);

  const resp = await fetch('/api/preflight/fix', {
    method: 'POST',
    headers,
    body: form,
  });

  if (!resp.ok) {
    const msg = await _readApiError(resp, resp.statusText || 'PDF 보정 중 오류가 발생했습니다.');
    const error = new Error(msg || 'PDF 보정 중 오류가 발생했습니다.');
    error.status = resp.status;
    throw error;
  }
  return _readPdfDelivery(resp);
}

async function apiPreflightFix(file, opts = {}) {
  const useStorage = (file?.size || 0) > 20 * 1024 * 1024;
  if (useStorage) return _preflightStorageRequest('fix-storage', file, { ...opts, expectBlob: true });
  try {
    return await _preflightDirectFix(file);
  } catch (directErr) {
    if (directErr?.status === 429 || directErr?.status === 503) throw directErr;
    return _preflightStorageRequest('fix-storage', file, { ...opts, expectBlob: true }).catch(storageErr => {
      throw new Error((storageErr?.message || 'PDF 보정 실패') + (directErr?.message ? ` / 직접 업로드 오류: ${directErr.message}` : ''));
    });
  }
}