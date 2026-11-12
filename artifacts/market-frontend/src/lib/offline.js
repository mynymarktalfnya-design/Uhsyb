/**
 * Offline-First helper for ميني ماركت الفنية.
 *
 * Provides:
 *  - Service Worker registration
 *  - Online/Offline status detection
 *  - Sync queue for mutations made while offline (IndexedDB-backed)
 *  - Auto-retry on reconnect
 */

const DB_NAME = 'mmf-offline-db';
const DB_VERSION = 3;
const QUEUE_STORE = 'sync_queue';
const CACHE_STORE = 'response_cache';
const CRYPTO_SALT = 'uhsyb-offline-first-v1';
const PBKDF2_ITERATIONS = 100000;

function getSessionSecret() {
  const secret = typeof localStorage !== 'undefined' ? localStorage.getItem('mm_token') : '';
  if (!secret) throw new Error('لا يمكن تشفير البيانات المحلية بدون جلسة مستخدم صالحة');
  return secret;
}

function toBase64(bytes) {
  let binary = '';
  bytes.forEach((byte) => { binary += String.fromCharCode(byte); });
  return btoa(binary);
}

function fromBase64(value) {
  return Uint8Array.from(atob(value), (char) => char.charCodeAt(0));
}

async function deriveKey() {
  const material = await crypto.subtle.importKey(
    'raw', new TextEncoder().encode(getSessionSecret()), 'PBKDF2', false, ['deriveKey'],
  );
  return crypto.subtle.deriveKey(
    { name: 'PBKDF2', salt: new TextEncoder().encode(CRYPTO_SALT), iterations: PBKDF2_ITERATIONS, hash: 'SHA-256' },
    material, { name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt'],
  );
}

async function encryptValue(value) {
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const key = await deriveKey();
  const encoded = new TextEncoder().encode(JSON.stringify(value));
  const ciphertext = await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, key, encoded);
  return { v: 1, iv: toBase64(iv), ciphertext: toBase64(new Uint8Array(ciphertext)) };
}

async function decryptValue(payload) {
  const key = await deriveKey();
  const plaintext = await crypto.subtle.decrypt(
    { name: 'AES-GCM', iv: fromBase64(payload.iv) }, key, fromBase64(payload.ciphertext),
  );
  return JSON.parse(new TextDecoder().decode(plaintext));
}

/** Open IndexedDB (lazy) */
function openDB() {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, DB_VERSION);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains(QUEUE_STORE)) {
        db.createObjectStore(QUEUE_STORE, { keyPath: 'id', autoIncrement: true });
      }
      if (!db.objectStoreNames.contains(CACHE_STORE)) {
        db.createObjectStore(CACHE_STORE, { keyPath: 'key' });
      }
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

/** Add a queued mutation (for offline sync later) */
export async function enqueueRequest({ url, method, body, headers }) {
  try {
    const db = await openDB();
    const payload = await encryptValue({ body, headers });
    return await new Promise((resolve, reject) => {
      const tx = db.transaction(QUEUE_STORE, 'readwrite');
      const store = tx.objectStore(QUEUE_STORE);
      const item = {
        url, method, encrypted: true, payload,
        ts: Date.now(),
        retries: 0,
      };
      const req = store.add(item);
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
  } catch (e) {
    console.warn('enqueueRequest failed:', e);
  }
}

/** Cache successful JSON GET responses so read-only screens remain useful offline. */
export async function cacheResponse(key, data, headers = {}) {
  try {
    const db = await openDB();
    const payload = await encryptValue({ data, headers });
    await new Promise((resolve, reject) => {
      const tx = db.transaction(CACHE_STORE, 'readwrite');
      const req = tx.objectStore(CACHE_STORE).put({ key, encrypted: true, payload, ts: Date.now() });
      req.onsuccess = resolve;
      req.onerror = () => reject(req.error);
    });
  } catch (e) { console.warn('cacheResponse failed:', e); }
}

export async function readCachedResponse(key) {
  try {
    const db = await openDB();
    return await new Promise((resolve, reject) => {
      const req = db.transaction(CACHE_STORE, 'readonly').objectStore(CACHE_STORE).get(key);
      req.onsuccess = async () => {
        if (!req.result) return resolve(null);
        if (!req.result.encrypted) return resolve(req.result);
        try {
          const value = await decryptValue(req.result.payload);
          resolve({ key: req.result.key, ...value, ts: req.result.ts });
        } catch { resolve(null); }
      };
      req.onerror = () => reject(req.error);
    });
  } catch { return null; }
}

/** List queued mutations */
export async function listQueue() {
  try {
    const db = await openDB();
    return await new Promise((resolve, reject) => {
      const tx = db.transaction(QUEUE_STORE, 'readonly');
      const req = tx.objectStore(QUEUE_STORE).getAll();
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
  } catch { return []; }
}

/** Drop a queue entry by id */
export async function removeFromQueue(id) {
  try {
    const db = await openDB();
    return await new Promise((resolve, reject) => {
      const tx = db.transaction(QUEUE_STORE, 'readwrite');
      const req = tx.objectStore(QUEUE_STORE).delete(id);
      req.onsuccess = () => resolve();
      req.onerror = () => reject(req.error);
    });
  } catch { /* ignore */ }
}

/** Replay queued mutations sequentially. Returns counts. A single in-flight
 * promise prevents the browser online event and the manual button from
 * replaying the same sale at the same time. */
async function notifySyncComplete(success, failed) {
  if (!success || typeof window === 'undefined') return false;
  try {
    const base = process.env.REACT_APP_BACKEND_URL || '';
    const token = localStorage.getItem('mm_token');
    const response = await fetch(`${base}/api/telegram/offline-sync-notice`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) },
      body: JSON.stringify({ success, failed, device: navigator.userAgent.slice(0, 80) }),
    });
    return response.ok;
  } catch { return false; }
}

let flushInFlight = null;

async function flushQueueInternal({ notify = true } = {}) {
  const items = await listQueue();
  let success = 0, failed = 0;
  for (const item of items) {
    try {
      const request = item.encrypted ? await decryptValue(item.payload) : item;
      const res = await fetch(item.url, {
        method: item.method,
        headers: request.headers || { 'Content-Type': 'application/json' },
        body: request.body,
      });
      if (res.ok) {
        await removeFromQueue(item.id);
        success += 1;
      } else {
        failed += 1;
        // Keep failures visible for retry/manual resolution; never lose a sale silently.
      }
    } catch {
      failed += 1;
      // Keep in queue for next round (network still down)
    }
  }
  if (notify && success > 0) await notifySyncComplete(success, failed);
  return { success, failed };
}

export async function flushQueue(options = {}) {
  if (flushInFlight) return flushInFlight;
  flushInFlight = flushQueueInternal(options).finally(() => { flushInFlight = null; });
  return flushInFlight;
}

/** Listen to online/offline events */
let onlineListeners = [];
export function onConnectivityChange(cb) {
  onlineListeners.push(cb);
  return () => { onlineListeners = onlineListeners.filter((c) => c !== cb); };
}

function _emit() {
  onlineListeners.forEach((cb) => {
    try { cb(navigator.onLine); } catch { /* ignore */ }
  });
}

if (typeof window !== 'undefined') {
  window.addEventListener('online', async () => {
    _emit();
    const { success, failed } = await flushQueue();
    if (success > 0) {
      console.info(`[offline] ✅ مزامنة ${success} عملية محلية. فشل: ${failed}`);
      // Show toast if available
      try {
        const evt = new CustomEvent('offline-sync', { detail: { success, failed } });
        window.dispatchEvent(evt);
      } catch { /* ignore */ }
    }
  });
  window.addEventListener('offline', () => _emit());

  // A page reload or a browser restart must not leave queued sales waiting
  // for a future online event that already happened.
  window.addEventListener('load', () => {
    if (navigator.onLine) flushQueue().catch(() => {});
  }, { once: true });
}

/** Register service worker (call once on app boot) */
export function registerServiceWorker() {
  if (typeof window === 'undefined' || !('serviceWorker' in navigator)) return;
  // Don't register on dev preview (HMR conflicts) — only on production-like origins
  // For our needs we register always, since the SW only caches GETs.
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js')
      .then((reg) => console.info('[sw] registered:', reg.scope))
      .catch((err) => console.warn('[sw] registration failed:', err));
  });
}

export function isOnline() {
  return typeof navigator !== 'undefined' ? navigator.onLine : true;
}
