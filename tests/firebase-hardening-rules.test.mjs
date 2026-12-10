import assert from 'node:assert/strict';
import fs from 'node:fs';
import { after, before, beforeEach, test } from 'node:test';
import {
  assertFails,
  assertSucceeds,
  initializeTestEnvironment,
} from '@firebase/rules-unit-testing';
import { deleteField, doc, getDoc, serverTimestamp, setDoc, updateDoc } from 'firebase/firestore';
import { ref, uploadString } from 'firebase/storage';

const projectId = 'demo-program-tool';
const storageRules = fs.readFileSync('storage.rules', 'utf8');
let env;

before(async () => {
  env = await initializeTestEnvironment({
    projectId,
    firestore: { rules: fs.readFileSync('firestore.rules', 'utf8') },
    storage: { rules: storageRules },
  });
});

beforeEach(async () => {
  await env.clearFirestore();
  await env.clearStorage();
});

after(async () => {
  await env.cleanup();
});

async function approve(uid) {
  await env.withSecurityRulesDisabled(async context => {
    await setDoc(doc(context.firestore(), 'user_permissions', uid), { status: 'approved' });
  });
}

function sessionMetadata(overrides = {}) {
  return {
    name: '비용 방어 테스트',
    sessionId: 'session_ab12',
    storagePaths: ['pdf_sessions/cost-owner/session_ab12/src_0.pdf'],
    fileCount: 1,
    pageCount: 1,
    totalBytes: 1024,
    state: JSON.stringify({ pages: [{ pageType: 'pdf', file_index: 0, page_index: 0 }] }),
    createdAt: new Date('2026-08-31T05:00:00Z'),
    ...overrides,
  };
}

test('storage rules keep the 200 MiB single-object ceiling and explicit default deny', () => {
  assert.match(storageRules, /validPdfUpload\(524288000\)/);
  assert.match(storageRules, /match \/\{allPaths=\*\*\}/);
  assert.match(storageRules, /allow read, write: if false/);
});

test('business stamp stays admin-only while public business details remain readable', async () => {
  await env.withSecurityRulesDisabled(async context => {
    const db = context.firestore();
    await setDoc(doc(db, 'settings/business'), { bizName: 'Program Studio' });
    await setDoc(doc(db, 'settings/business_private'), { stampData: 'data:image/png;base64,c2VhbA==' });
  });
  await approve('approved-user');

  const publicDb = env.unauthenticatedContext().firestore();
  const memberDb = env.authenticatedContext('approved-user', { email: 'member@example.com' }).firestore();
  const adminDb = env.authenticatedContext('admin-user', { email: 'admin@example.com', admin: true }).firestore();

  await assertSucceeds(getDoc(doc(publicDb, 'settings/business')));
  await assertFails(getDoc(doc(publicDb, 'settings/business_private')));
  await assertFails(getDoc(doc(memberDb, 'settings/business_private')));
  await assertFails(setDoc(doc(memberDb, 'settings/business_private'), { stampData: 'member-write' }, { merge: true }));
  await assertSucceeds(getDoc(doc(adminDb, 'settings/business_private')));
  await assertSucceeds(setDoc(doc(adminDb, 'settings/business_private'), { stampData: 'admin-write' }, { merge: true }));
  await assertFails(setDoc(doc(adminDb, 'settings/business'), { stampData: 'data:image/png;base64,cHVibGlj' }, { merge: true }));
  await assertSucceeds(setDoc(doc(adminDb, 'settings/business_private'), { stampData: 'x'.repeat(690000) }, { merge: true }));
  await assertFails(setDoc(doc(adminDb, 'settings/business_private'), { stampData: 'x'.repeat(700001) }, { merge: true }));
});

test('legacy public business document with stamp is hidden until admin migration removes it', async () => {
  await env.withSecurityRulesDisabled(async context => {
    await setDoc(doc(context.firestore(), 'settings/business'), {
      bizName: 'Legacy Program Studio',
      stampData: 'data:image/png;base64,bGVnYWN5LXN0YW1w',
    });
  });

  const publicDb = env.unauthenticatedContext().firestore();
  const memberDb = env.authenticatedContext('approved-user', { email: 'member@example.com' }).firestore();
  const adminDb = env.authenticatedContext('admin-user', { email: 'admin@example.com', admin: true }).firestore();

  await assertFails(getDoc(doc(publicDb, 'settings/business')));
  await assertFails(getDoc(doc(memberDb, 'settings/business')));
  await assertSucceeds(getDoc(doc(adminDb, 'settings/business')));
  await assertFails(setDoc(doc(adminDb, 'settings/business'), { stampData: null }, { merge: true }));

  await assertSucceeds(setDoc(doc(adminDb, 'settings/business'), {
    stampData: deleteField(),
  }, { merge: true }));
  await assertSucceeds(getDoc(doc(publicDb, 'settings/business')));
});

test('temporary staging cannot be overwritten after the first upload', async () => {
  await approve('cost-owner');
  const storage = env.authenticatedContext('cost-owner', { email: 'owner@example.com' }).storage();
  const target = ref(storage, 'pdf_temp/cost-owner/session_ab12/source.pdf');

  await assertSucceeds(uploadString(target, '%PDF-first', 'raw', { contentType: 'application/pdf' }));
  await assertFails(uploadString(target, '%PDF-second', 'raw', { contentType: 'application/pdf' }));
});

test('saved PDF session objects require owner and session metadata', async () => {
  await approve('cost-owner');
  const storage = env.authenticatedContext('cost-owner', { email: 'owner@example.com' }).storage();
  const target = ref(storage, 'pdf_sessions/cost-owner/session_ab12/src_0.pdf');

  await assertFails(uploadString(target, '%PDF-no-meta', 'raw', { contentType: 'application/pdf' }));
  await assertSucceeds(uploadString(target, '%PDF-with-meta', 'raw', {
    contentType: 'application/pdf',
    customMetadata: {
      ownerUid: 'cost-owner',
      purpose: 'pdf-session-source',
      sessionId: 'session_ab12',
    },
  }));
});

test('PDF session Firestore snapshots are bounded, owner-scoped and safely revisioned', async () => {
  await approve('cost-owner');
  const db = env.authenticatedContext('cost-owner', { email: 'owner@example.com' }).firestore();
  const target = doc(db, 'users/cost-owner/pdf_sessions/snapshot-one');

  await assertSucceeds(setDoc(target, sessionMetadata()));
  await assertFails(updateDoc(target, { name: '덮어쓰기 시도' }));
  await assertFails(updateDoc(target, { sessionId: 'revision_next12' }));
  await assertFails(updateDoc(target, { sessionId: 'revision_next12', updatedAt: serverTimestamp(), createdAt: new Date('2026-09-01T00:00:00Z') }));
  await assertFails(updateDoc(target, { sessionId: 'revision_next12', updatedAt: serverTimestamp(), unexpected: true }));
  await assertSucceeds(updateDoc(target, {
    sessionId: 'revision_next12',
    storagePaths: ['pdf_sessions/cost-owner/revision_next12/src_0.pdf'],
    pageCount: 2,
    updatedAt: serverTimestamp(),
  }));
  await assertFails(updateDoc(target, {
    sessionId: 'revision_next12', updatedAt: serverTimestamp(),
  }));
  const otherDb = env.authenticatedContext('intruder', { email: 'intruder@example.com' }).firestore();
  await assertFails(updateDoc(doc(otherDb, 'users/cost-owner/pdf_sessions/snapshot-one'), {
    sessionId: 'new_intruder_rev', updatedAt: serverTimestamp(),
  }));
  await assertFails(setDoc(doc(db, 'users/cost-owner/pdf_sessions/too-large'), sessionMetadata({
    totalBytes: 838860801,
  })));
  await assertFails(setDoc(doc(db, 'users/cost-owner/pdf_sessions/extra-field'), {
    ...sessionMetadata(),
    unexpected: true,
  }));
});

test('design project metadata cannot point at another user or project path', async () => {
  await approve('design-owner');
  const db = env.authenticatedContext('design-owner', { email: 'owner@example.com' }).firestore();
  const createdAt = new Date('2026-08-31T05:00:00Z');
  const base = {
    id: 'design_alpha',
    name: '인쇄물',
    presetId: 'poster-a4',
    width: 210,
    height: 297,
    storagePath: 'design_projects/design-owner/design_alpha/rev_one.design.json',
    size: 1024,
    createdAt,
    updatedAt: createdAt,
  };

  await assertSucceeds(setDoc(doc(db, 'users/design-owner/design_projects/design_alpha'), base));
  await assertFails(setDoc(doc(db, 'users/design-owner/design_projects/design_beta'), {
    ...base,
    id: 'design_beta',
    storagePath: 'design_projects/other-owner/design_beta/rev_one.design.json',
  }));
  await assertFails(setDoc(doc(db, 'users/design-owner/design_projects/design_gamma'), {
    ...base,
    id: 'design_gamma',
    storagePath: 'design_projects/design-owner/design_alpha/rev_two.design.json',
  }));
});

test('design project Storage revisions are immutable', async () => {
  await approve('design-owner');
  const storage = env.authenticatedContext('design-owner', { email: 'owner@example.com' }).storage();
  const target = ref(storage, 'design_projects/design-owner/design_alpha/rev_one.design.json');
  const metadata = {
    contentType: 'application/json',
    customMetadata: {
      ownerUid: 'design-owner',
      format: 'program-studio-design-project',
    },
  };

  await assertSucceeds(uploadString(target, '{"version":1}', 'raw', metadata));
  await assertFails(uploadString(target, '{"version":2}', 'raw', metadata));
});
