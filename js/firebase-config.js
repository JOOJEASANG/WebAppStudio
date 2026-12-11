const firebaseConfig = {
  apiKey: "AIzaSyAfbBsZVWfUXyDxP-FrNdnO4r71dnmAd1U",
  authDomain: "program-tool.firebaseapp.com",
  projectId: "program-tool",
  storageBucket: "program-tool.firebasestorage.app",
  messagingSenderId: "660190959615",
  appId: "1:660190959615:web:86959be41774132c84b9ca",
  measurementId: "G-1Y1FC82J4X"
};

if (!firebase.apps.length) firebase.initializeApp(firebaseConfig);

const auth = typeof firebase.auth === 'function' ? firebase.auth() : null;
const googleProvider = auth ? new firebase.auth.GoogleAuthProvider() : null;
const authPersistenceReady = auth
  ? auth.setPersistence(firebase.auth.Auth.Persistence.LOCAL).catch(error => {
      console.warn('Firebase auth persistence could not be initialized.', error);
    })
  : Promise.resolve();
const db = firebase.firestore();
const storage = typeof firebase.storage === 'function' ? firebase.storage() : null;

window.auth = auth;
window.authPersistenceReady = authPersistenceReady;
window.db = db;
window.storage = storage;
window.googleProvider = googleProvider;
window.firebaseConfig = firebaseConfig;

// Shared fallback for saved originals when Storage SDK or browser CORS fails.
// The server checks account approval, document ownership and the recorded path.
window.downloadOwnedSessionSource = async function(collection, docId, index, path, mime = 'application/pdf') {
  const allowed = new Set(['pdf_sessions','pdf_advanced_sessions','pdf_smart_layout_sessions','print_checker_sessions']);
  const user = auth?.currentUser;
  if (!user || !allowed.has(collection) || !/^[A-Za-z0-9_-]{1,128}$/.test(String(docId || '')) ||
      !Number.isInteger(index) || index < 0 || index > 49 || typeof path !== 'string') {
    throw new Error('저장 원본 요청이 올바르지 않습니다.');
  }
  const maxBytes = (collection === 'print_checker_sessions' ? 200 : 500) * 1024 * 1024;
  const token = await user.getIdToken(true);
  const blocks = [];
  let offset = 0, total = null;
  const checkAccount = () => {
    if (auth.currentUser?.uid !== user.uid) throw new Error('로그인 계정이 변경되었습니다.');
  };
  while (total === null || offset < total) {
    checkAccount();
    const params = new URLSearchParams({collection,session:docId,index:String(index),offset:String(offset),source_path:path});
    const response = await fetch('/api/pdf/session-source?' + params.toString(), {
      headers:{Authorization:'Bearer ' + token}, cache:'no-store', credentials:'same-origin'
    });
    checkAccount();
    if (!response.ok) {
      const body = await response.json().catch(() => null);
      throw new Error(body?.detail || '저장 원본 다운로드 실패 (HTTP ' + response.status + ')');
    }
    const parseHeader = name => {
      const value = response.headers.get(name);
      return value !== null && /^[0-9]+$/.test(value) ? Number(value) : NaN;
    };
    const size = parseHeader('X-Session-File-Size');
    const start = parseHeader('X-Session-Offset');
    const length = parseHeader('X-Session-Chunk-Bytes');
    if (!Number.isSafeInteger(size) || size < 1 || size > maxBytes ||
        (total !== null && total !== size) || start !== offset ||
        length !== Math.min(4 * 1024 * 1024, size - offset)) {
      throw new Error('저장 원본 다운로드 정보가 올바르지 않습니다.');
    }
    const block = await response.blob();
    checkAccount();
    if (!block.size || block.size !== length) throw new Error('저장 원본 다운로드가 불완전합니다.');
    total = size; offset += block.size; blocks.push(block);
  }
  checkAccount();
  return new Blob(blocks, {type:mime});
};

// Recover only rejected temporary PDF uploads using the existing approved,
// immutable, server-generated staging path. No caller-supplied path is signed.
window.recoverTemporaryPdfUpload = async function(error, file, user, root = 'pdf_temp') {
  if (!['storage/unauthorized','storage/unauthenticated'].includes(error?.code)) throw error;
  if (!['pdf_temp','preflight_temp'].includes(root)) throw new Error('허용되지 않은 임시 저장 영역입니다.');
  const checkOwner = () => {
    if (!user?.uid || auth?.currentUser?.uid !== user.uid)
      throw new Error('로그인 계정이 변경되었습니다. 다시 로그인해 주세요.');
  };
  checkOwner();
  const token = await user.getIdToken(true);
  checkOwner();
  const response = await fetch(`https://us-central1-${firebase.app().options.projectId}.cloudfunctions.net/api/api/pdf/stage-upload`, {
    method:'POST', mode:'cors', credentials:'omit',
    headers:{Authorization:`Bearer ${token}`,'Content-Type':'application/json'},
    body:JSON.stringify({size_bytes:file.size,prefix:root})
  });
  const body = await response.json().catch(()=>null);
  if (!response.ok) throw new Error(body?.detail || `서버 승인 임시 업로드 실패 (HTTP ${response.status})`);
  const url = new URL(body?.upload_url || '');
  const path = body?.storage_path || '';
  const prefix = root + '/' + user.uid + '/';
  const allowed = url.hostname === 'storage.googleapis.com' || url.hostname.endsWith('.storage.googleapis.com') || url.hostname === 'www.googleapis.com';
  if (!path.startsWith(prefix) || !/^[a-f0-9]{32}[/]source[.]pdf$/.test(path.slice(prefix.length))
      || url.protocol !== 'https:' || !allowed || url.username || url.password)
    throw new Error('서버 승인 임시 업로드 주소가 올바르지 않습니다.');
  checkOwner();
  const result = await fetch(url.href,{method:'PUT',headers:{'Content-Type':'application/pdf'},body:file,credentials:'omit',redirect:'error'});
  if (!result.ok) throw new Error(`서버 승인 임시 업로드 실패 (HTTP ${result.status})`);
  checkOwner();
  return path;
};

// Recover a rejected Firebase Storage SDK upload through the same authenticated
// server policy; the server only issues immutable, owner-scoped session paths.
window.uploadSessionSourceWithApproval = async function(path, file, metadata, sdkUpload) {
  try {
    return await sdkUpload();
  } catch (error) {
    if (!['storage/unauthorized','storage/unauthenticated'].includes(error?.code)) throw error;
    const user = auth?.currentUser;
    if (!user) throw error;
    const parts = String(path).split('/');
    const [root, uid, sessionId, fileName] = parts;
    if (parts.length !== 4 || uid !== user.uid || !/^[a-f0-9]{32}$/.test(sessionId)) throw error;
    const kind = root === 'pdf_sessions' ? 'pdf' : root === 'print_checker_sessions' ? 'checker' : '';
    if (!kind) throw error;
    const token = await user.getIdToken(true);
    const response = await fetch(`https://us-central1-${firebase.app().options.projectId}.cloudfunctions.net/api/api/pdf/session-stage-upload`, {
      method:'POST', mode:'cors', credentials:'omit',
      headers:{Authorization:`Bearer ${token}`,'Content-Type':'application/json'},
      body:JSON.stringify({kind,session_id:sessionId,file_name:fileName,size_bytes:file.size})
    });
    const body = await response.json().catch(()=>null);
    if (!response.ok) throw new Error(body?.detail || `서버 승인 저장 실패 (HTTP ${response.status})`);
    const url = new URL(body?.upload_url);
    const allowed = url.hostname === 'storage.googleapis.com' || url.hostname.endsWith('.storage.googleapis.com') || url.hostname === 'www.googleapis.com';
    if (body?.storage_path !== path || url.protocol !== 'https:' || !allowed || url.username || url.password || auth.currentUser?.uid !== uid)
      throw new Error('서버 승인 저장 주소가 올바르지 않습니다.');
    const result = await fetch(url.href,{method:'PUT',headers:{'Content-Type':metadata.contentType},body:file,credentials:'omit',redirect:'error'});
    if (!result.ok) throw new Error(`서버 승인 원본 저장 실패 (HTTP ${result.status})`);
  }
};


(() => {
  const UI_VERSION = '20261007-03';
  const existingUiStyles = document.getElementById('programStudioUiV2Styles')
    || document.querySelector('link[data-program-studio-ui]');
  if (existingUiStyles) {
    existingUiStyles.id = 'programStudioUiV2Styles';
  } else {
    const link = document.createElement('link');
    link.id = 'programStudioUiV2Styles';
    link.rel = 'stylesheet';
    link.href = `/css/program-studio-ui-v2.css?v=${UI_VERSION}`;
    document.head.appendChild(link);
  }
  if (!document.getElementById('programStudioUiV2Script')) {
    const script = document.createElement('script');
    script.id = 'programStudioUiV2Script';
    script.src = `/js/program-studio-ui-v2.js?v=${UI_VERSION}`;
    script.defer = true;
    document.head.appendChild(script);
  }

  if (!document.getElementById('programStudioHomeSidebarContrast')) {
    const style = document.createElement('style');
    style.id = 'programStudioHomeSidebarContrast';
    style.textContent = `
      body[data-home-suite] .sidebar{--sb-text:#e2edf8;--sb-dim:#b7c9dc}
      body[data-home-suite] .sidebar .nav-item{color:#e2edf8!important;font-weight:800!important}
      body[data-home-suite] .sidebar .nav-item:hover{color:#fff!important}
      body[data-home-suite] .sidebar .sb-section-label,
      body[data-home-suite] .sidebar .sb-sub,
      body[data-home-suite] .sidebar .sb-user-email{color:#b7c9dc!important}
      body[data-home-suite] .sidebar .sb-logout-btn{color:#e5edf7!important;font-weight:800!important;background:rgba(255,255,255,.055)!important}
      body[data-home-suite] .sidebar .sb-logout-btn:hover{color:#fecaca!important;background:rgba(239,68,68,.18)!important}
    `;
    document.head.appendChild(style);
  }
})();

(() => {
  const path = String(location.pathname || '').replace(/\/+$/, '');
  const directPrintPath = [
    '/smart-print-layout', '/smart-print-layout/index.html',
    '/pdf-editor', '/pdf-editor/index.html', '/tools/pdf-editor.html',
    '/ai-design-maker', '/ai-design-maker/index.html'
  ].some(item => path.endsWith(item));
  if (!directPrintPath || document.getElementById('programStudioDirectPrintScript')) return;
  const script = document.createElement('script');
  script.id = 'programStudioDirectPrintScript';
  script.src = '/js/direct-print.js?v=20260930-1';
  script.async = false;
  document.head.appendChild(script);
})();

(() => {
  if (document.getElementById('programStudioCacheBootstrap')) return;
  const script = document.createElement('script');
  script.id = 'programStudioCacheBootstrap';
  script.src = '/js/sw-register.js?v=2026.12.11.003';
  script.defer = true;
  document.head.appendChild(script);
})();

window.ProgramAccess = {
  _cache: new Map(),
  _cacheTtlMs: 30000,

  normalizeEmail(value) {
    return String(value || '').trim().toLowerCase();
  },

  _cacheGet(key) {
    const item = this._cache.get(key);
    if (!item || Date.now() - item.time > this._cacheTtlMs) {
      this._cache.delete(key);
      return undefined;
    }
    return item.value;
  },

  _cacheSet(key, value) {
    this._cache.set(key, { value, time: Date.now() });
    return value;
  },

  clearCache(user) {
    const uid = typeof user === 'string' ? user : user?.uid;
    if (!uid) {
      this._cache.clear();
      return;
    }
    for (const key of this._cache.keys()) {
      if (key.includes(`:${uid}`)) this._cache.delete(key);
    }
  },

  async isAdmin(user) {
    if (!user) return false;
    const cacheKey = `admin:${user.uid}`;
    const cached = this._cacheGet(cacheKey);
    if (cached !== undefined) return cached;

    try {
      const tokenResult = await user.getIdTokenResult(false);
      return this._cacheSet(cacheKey, tokenResult?.claims?.admin === true);
    } catch (error) {
      console.warn('Admin claim could not be read.', error);
      return this._cacheSet(cacheKey, false);
    }
  },

  async ensureUserDocument(user) {
    if (!user) return null;
    const reference = db.collection('user_permissions').doc(user.uid);
    const snapshot = await reference.get();
    if (!snapshot.exists) {
      const data = {
        uid: user.uid,
        email: this.normalizeEmail(user.email),
        displayName: user.displayName || '',
        status: 'pending',
        createdAt: firebase.firestore.FieldValue.serverTimestamp()
      };
      await reference.set(data);
      return data;
    }
    return snapshot.data();
  },

  async getAccess(user) {
    if (!user) {
      return {
        loggedIn: false,
        admin: false,
        approved: false,
        status: 'signed_out',
        profile: null
      };
    }

    const cacheKey = `access:${user.uid}`;
    const cached = this._cacheGet(cacheKey);
    if (cached !== undefined) return cached;

    const adminPromise = this.isAdmin(user).catch(() => false);
    const profilePromise = (async () => {
      try {
        return await this.ensureUserDocument(user);
      } catch (error) {
        console.warn('User profile could not be loaded or created.', error);
        try {
          const snapshot = await db.collection('user_permissions').doc(user.uid).get();
          return snapshot.exists ? snapshot.data() : null;
        } catch (_) {
          return null;
        }
      }
    })();

    const [admin, profile] = await Promise.all([adminPromise, profilePromise]);
    const status = admin ? 'approved' : String(profile?.status || 'pending');
    return this._cacheSet(cacheKey, {
      loggedIn: true,
      admin,
      approved: admin || status === 'approved',
      status,
      profile
    });
  },

  async canUseProgram(user, programId) {
    if (!user || !programId) {
      return {
        allowed: false,
        status: 'signed_out',
        admin: false,
        public: false,
        profile: null,
        programId: programId || ''
      };
    }

    const access = await this.getAccess(user);
    return {
      ...access,
      allowed: access.approved,
      public: false,
      assigned: access.approved,
      programId
    };
  },

  async routeAfterLogin(user, options = {}) {
    if (!user) return false;
    const adminUrl = options.adminUrl || '/admin.html';
    const homeUrl = options.homeUrl || '/index.html';
    const admin = await this.isAdmin(user);
    window.location.replace(admin ? adminUrl : homeUrl);
    return true;
  },

  programForPath(pathname) {
    const path = String(pathname || '').replace(/\\/g, '/').replace(/\/+$/, '');
    if (['/print-checker', '/print-checker/index.html'].some(item => path.endsWith(item))) {
      return 'print-checker';
    }
    if (['/ai-design-maker', '/ai-design-maker/index.html'].some(item => path.endsWith(item))) {
      return 'ai-design-maker';
    }
    if (['/smart-print-layout', '/smart-print-layout/index.html'].some(item => path.endsWith(item))) {
      return 'smart-print-layout';
    }
    if (['/pdf-suite', '/pdf-suite/index.html'].some(item => path.endsWith(item))) {
      return 'pdf-suite';
    }
    if (['/tools/pdf-editor.html', '/pdf-editor', '/pdf-editor/index.html', '/pdf-editor-advanced', '/pdf-editor-advanced/index.html', '/booklet', '/booklet/index.html'].some(item => path.endsWith(item))) {
      return 'pdf-editor';
    }
    if (['/tools/preflight.html', '/tools/pdf-Checker.html', '/pdf-preflight', '/pdf-preflight/index.html'].some(item => path.endsWith(item))) {
      return 'preflight';
    }
    if (['/tools/perfect-binding-cover.html', '/perfect-binding-cover', '/perfect-binding-cover/index.html'].some(item => path.endsWith(item))) {
      return 'design-studio';
    }
    return '';
  },

  async guardTool(options = {}) {
    const loginUrl = options.loginUrl || '../login.html';
    const waitingUrl = options.waitingUrl || '../approval-waiting.html';
    const programId = options.programId || this.programForPath(location.pathname);
    const timeoutMs = Math.max(3000, Number(options.timeoutMs) || 8000);

    if (!auth) {
      document.documentElement.style.visibility = '';
      location.replace(loginUrl);
      return null;
    }

    return new Promise(resolve => {
      let settled = false;
      let unsubscribe = () => {};
      const root = document.documentElement;

      const finish = value => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        try { unsubscribe(); } catch (_) {}
        root.style.visibility = '';
        delete root.dataset.accessChecking;
        resolve(value);
      };

      const redirect = url => {
        finish(null);
        location.replace(url);
      };

      const timer = setTimeout(() => {
        console.warn('Program access check timed out.');
        redirect(`${waitingUrl}?status=timeout&program=${encodeURIComponent(programId || '')}`);
      }, timeoutMs);

      unsubscribe = auth.onAuthStateChanged(async user => {
        if (settled) return;
        if (!user) {
          redirect(loginUrl);
          return;
        }
        try {
          this.clearCache(user);
          const access = programId
            ? await this.canUseProgram(user, programId)
            : await this.getAccess(user);
          if (settled) return;
          const allowed = programId ? access.allowed : access.approved;
          if (!allowed) {
            const status = access.status === 'approved'
              ? 'forbidden'
              : (access.status || 'pending');
            redirect(`${waitingUrl}?status=${encodeURIComponent(status)}&program=${encodeURIComponent(programId || '')}`);
            return;
          }
          root.dataset.accessReady = 'true';
          root.dataset.programAccess = programId || 'approved';
          finish(access);
        } catch (error) {
          console.error(error);
          redirect(`${waitingUrl}?status=error&program=${encodeURIComponent(programId || '')}`);
        }
      }, error => {
        console.error('Authentication state could not be read.', error);
        redirect(`${waitingUrl}?status=error&program=${encodeURIComponent(programId || '')}`);
      });
    });
  }
};

window.ProgramAccessReady = Promise.resolve(null);

(() => {
  const programId = ProgramAccess.programForPath(location.pathname);
  if (!auth || !programId) return;

  const root = document.documentElement;
  root.style.visibility = 'hidden';
  root.dataset.accessChecking = 'true';
  const watchdog = setTimeout(() => {
    root.style.visibility = '';
    root.dataset.accessWatchdog = 'released';
  }, 8500);
  const accessPromise = ProgramAccess.guardTool({ programId, timeoutMs: 8000 });
  window.ProgramAccessReady = accessPromise;
  accessPromise.finally(() => {
    clearTimeout(watchdog);
    root.style.visibility = '';
    delete root.dataset.accessChecking;
  });
})();

window.addEventListener('DOMContentLoaded', async () => {
  const year = new Date().getFullYear();
  document.querySelectorAll('[data-current-year],#copyrightYear').forEach(element => {
    element.textContent = year;
  });

  const footer = document.querySelector('footer');
  if (!footer) return;

  footer.querySelectorAll('span').forEach(element => {
    if (/©\s*\d{4}/.test(element.textContent || '')) {
      element.textContent = element.textContent.replace(/©\s*\d{4}/g, `© ${year}`);
    }
  });

  const shell = footer.querySelector('.footer-inner') || footer;
  const hasLegalUi = Boolean(footer.querySelector('.footer-links,.footer-legal,[data-legal]'));
  if (!hasLegalUi) {
    const style = document.createElement('style');
    style.textContent = '.footer-legal{display:flex;gap:12px;flex-wrap:wrap;align-items:center}.footer-legal a{color:inherit;text-decoration:none}.footer-business-name{font-size:10px;line-height:1.5;opacity:.72}@media(max-width:650px){.footer-legal{margin-top:12px}}';
    document.head.appendChild(style);
    const legal = document.createElement('div');
    legal.className = 'footer-legal';
    legal.innerHTML = '<a href="/guide.html">이용안내</a><a href="/terms.html">이용약관</a><a href="/privacy.html">개인정보처리방침</a>';
    shell.appendChild(legal);
  }

  if (!footer.querySelector('.footer-business-name')) {
    try {
      let snapshot = await db.collection('settings').doc('business').get().catch(() => null);
      if (!snapshot || !snapshot.exists) {
        snapshot = await db.collection('site_settings').doc('business').get().catch(() => null);
      }
      const business = snapshot && snapshot.exists ? snapshot.data() : {};
      const name = String(business.bizName || '').trim();
      if (name) {
        const info = document.createElement('span');
        info.className = 'footer-business-name';
        info.textContent = name;
        const copyright = [...footer.querySelectorAll('span')]
          .find(element => (element.textContent || '').includes('©'));
        if (copyright) copyright.insertAdjacentElement('afterend', info);
        else shell.appendChild(info);
      }
    } catch (_) {}
  }
});