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
