// Server-authorized recovery for rejected Firebase SDK uploads.
export async function recoverStorageUpload(error, path, file, user, contentType, signal) {
  if (!['storage/unauthorized', 'storage/unauthenticated'].includes(error?.code)) throw error;
  if (!user || window.auth?.currentUser?.uid !== user.uid) throw new Error('로그인 계정이 변경되었습니다. 다시 로그인해 주세요.');
  const token = await user.getIdToken(true);
  if (window.auth?.currentUser?.uid !== user.uid) throw new Error('로그인 계정이 변경되었습니다.');
  const response = await fetch('https://us-central1-program-tool.cloudfunctions.net/api/api/pdf/authorized-upload', {
    method: 'POST', mode: 'cors', credentials: 'omit', signal,
    headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
    body: JSON.stringify({ storage_path: path, size_bytes: file.size, content_type: contentType }),
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new Error((data?.detail || '서버 저장 권한 확인 실패') + ' (HTTP ' + response.status + ')' + (data?.request_id ? ' / 요청번호: ' + data.request_id : ''));
  const url = new URL(data?.upload_url || '');
  const host = url.hostname;
  if (data?.storage_path !== path || url.protocol !== 'https:' || url.username || url.password ||
      !(host === 'storage.googleapis.com' || host.endsWith('.storage.googleapis.com') || host === 'www.googleapis.com')) throw new Error('서버 업로드 주소가 올바르지 않습니다.');
  if (window.auth?.currentUser?.uid !== user.uid) throw new Error('로그인 계정이 변경되었습니다.');
  const result = await fetch(url.href, {
    method: 'PUT', headers: { 'Content-Type': contentType },
    body: file, signal, credentials: 'omit', redirect: 'error',
  });
  if (!result.ok) throw new Error('서버 승인 업로드 실패 (HTTP ' + result.status + ')');
}

 // Same-origin authenticated chunks avoid Storage rules/CORS failures. The
 // backend resolves the actual object from the signed-in owner's session doc.
export async function downloadSavedSource(collection, docId, index, mime = 'application/pdf') {
  const user = window.auth?.currentUser;
  if (!user || !docId) throw new Error('저장본 또는 로그인 정보를 확인할 수 없습니다.');
  const token = await user.getIdToken(true);
  const blocks = [];
  let offset = 0, total = null;
  do {
    if (window.auth?.currentUser?.uid !== user.uid) throw new Error('로그인 계정이 변경되었습니다.');
    const query = new URLSearchParams({ collection, session: docId, index: String(index), offset: String(offset) });
    const response = await fetch('/api/pdf/session-source?' + query, {
      headers: { Authorization: 'Bearer ' + token }, cache: 'no-store',
    });
    if (!response.ok) {
      const data = await response.json().catch(() => null);
      throw new Error(data?.detail || '저장 원본 다운로드 실패 (HTTP ' + response.status + ')');
    }
    const size = Number(response.headers.get('X-Session-File-Size'));
    const receivedOffset = Number(response.headers.get('X-Session-Offset'));
    const block = await response.arrayBuffer();
    if (!Number.isSafeInteger(size) || size <= 0 || size > 200 * 1024 * 1024 ||
        (total !== null && size !== total) || receivedOffset !== offset ||
        !block.byteLength || block.byteLength > 4 * 1024 * 1024 || offset + block.byteLength > size) {
      throw new Error('저장 원본 다운로드 데이터가 올바르지 않습니다.');
    }
    total = size;
    blocks.push(block);
    offset += block.byteLength;
  } while (offset < total);
  return new Blob(blocks, { type: mime });
}
