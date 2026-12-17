/**
 * LilyJoe Textiles POS - Offline-First IndexedDB Queue & Catalog Cache Manager
 * Persists catalog snapshots and pending offline sales in device memory (IndexedDB),
 * guaranteeing zero lost checkouts during network blackouts and duplicate-safe auto-sync.
 */
(function (global) {
    'use strict';

    const DB_NAME = 'lilyjoe_offline';
    const DB_VERSION = 2;
    const STORE_SALES = 'pending_sales';
    const STORE_INVENTORY = 'pending_inventory';
    const STORE_CATALOG = 'catalog_cache';

    let _dbPromise = null;
    let _syncInFlight = false;

    function openDB() {
        if (_dbPromise) return _dbPromise;
        _dbPromise = new Promise((resolve, reject) => {
            if (typeof indexedDB === 'undefined') {
                reject(new Error('IndexedDB unavailable'));
                return;
            }
            const req = indexedDB.open(DB_NAME, DB_VERSION);
            req.onerror = () => {
                _dbPromise = null;
                reject(req.error);
            };
            req.onsuccess = () => resolve(req.result);
            req.onupgradeneeded = (event) => {
                const db = event.target.result;
                if (!db.objectStoreNames.contains(STORE_SALES)) {
                    db.createObjectStore(STORE_SALES, { keyPath: 'id', autoIncrement: true });
                }
                if (!db.objectStoreNames.contains(STORE_INVENTORY)) {
                    db.createObjectStore(STORE_INVENTORY, { keyPath: 'id', autoIncrement: true });
                }
                if (!db.objectStoreNames.contains(STORE_CATALOG)) {
                    db.createObjectStore(STORE_CATALOG, { keyPath: 'key' });
                }
            };
        });
        return _dbPromise;
    }

    function generateClientOrderId() {
        const now = new Date();
        const y = now.getFullYear();
        const m = String(now.getMonth() + 1).padStart(2, '0');
        const d = String(now.getDate()).padStart(2, '0');
        const rand = Math.random().toString(36).substring(2, 6).toUpperCase();
        const ms = String(now.getTime()).slice(-4);
        return `OFF-${y}${m}${d}-${rand}${ms}`;
    }

    async function saveCatalog(key, value) {
        try {
            const db = await openDB();
            return await new Promise((resolve, reject) => {
                const tx = db.transaction(STORE_CATALOG, 'readwrite');
                tx.objectStore(STORE_CATALOG).put({
                    key: String(key),
                    value: value,
                    updated_at: Date.now()
                });
                tx.oncomplete = () => resolve(true);
                tx.onerror = () => reject(tx.error);
            });
        } catch (err) {
            console.warn('[OfflineQueue] saveCatalog failed:', err);
            return false;
        }
    }

    async function loadCatalog(key) {
        try {
            const db = await openDB();
            return await new Promise((resolve, reject) => {
                const tx = db.transaction(STORE_CATALOG, 'readonly');
                const req = tx.objectStore(STORE_CATALOG).get(String(key));
                req.onsuccess = () => resolve(req.result ? req.result.value : null);
                req.onerror = () => reject(req.error);
            });
        } catch (err) {
            console.warn('[OfflineQueue] loadCatalog failed:', err);
            return null;
        }
    }

    async function enqueueSale(saleData, token) {
        const clientOrderId = saleData.client_order_id || generateClientOrderId();
        const enrichedPayload = Object.assign({}, saleData, {
            client_order_id: clientOrderId
        });
        const record = {
            client_order_id: clientOrderId,
            data: enrichedPayload,
            token: token || null,
            created_at: Date.now(),
            retries: 0
        };

        const db = await openDB();
        const insertedId = await new Promise((resolve, reject) => {
            const tx = db.transaction(STORE_SALES, 'readwrite');
            const req = tx.objectStore(STORE_SALES).add(record);
            req.onsuccess = () => resolve(req.result);
            req.onerror = () => reject(req.error);
        });
        record.id = insertedId;

        // Register background sync if supported by browser
        try {
            if ('serviceWorker' in navigator && 'SyncManager' in window) {
                const reg = await navigator.serviceWorker.ready;
                await reg.sync.register('sync-sales');
            }
        } catch (_) {}

        return record;
    }

    async function getPendingSales() {
        try {
            const db = await openDB();
            return await new Promise((resolve, reject) => {
                const tx = db.transaction(STORE_SALES, 'readonly');
                const req = tx.objectStore(STORE_SALES).getAll();
                req.onsuccess = () => resolve(req.result || []);
                req.onerror = () => reject(req.error);
            });
        } catch (err) {
            console.warn('[OfflineQueue] getPendingSales failed:', err);
            return [];
        }
    }

    async function getPendingCount() {
        const list = await getPendingSales();
        return list.length;
    }

    async function removePendingSale(id) {
        const db = await openDB();
        return await new Promise((resolve, reject) => {
            const tx = db.transaction(STORE_SALES, 'readwrite');
            tx.objectStore(STORE_SALES).delete(id);
            tx.oncomplete = () => resolve(true);
            tx.onerror = () => reject(tx.error);
        });
    }

    async function syncPendingSales(apiBase, activeToken, onProgress) {
        if (_syncInFlight) {
            return { skipped: true, synced: 0, remaining: await getPendingCount(), authExpired: false };
        }
        if (typeof navigator !== 'undefined' && !navigator.onLine) {
            return { skipped: true, synced: 0, remaining: await getPendingCount(), authExpired: false };
        }

        _syncInFlight = true;
        let synced = 0;
        let authExpired = false;

        try {
            const queue = await getPendingSales();
            if (queue.length === 0) {
                return { synced: 0, remaining: 0, authExpired: false };
            }

            const base = (apiBase || '/api').replace(/\/+$/, '');
            for (const entry of queue) {
                const useToken = activeToken || entry.token;
                const headers = { 'Content-Type': 'application/json' };
                if (useToken) headers['Authorization'] = `Bearer ${useToken}`;

                try {
                    const res = await fetch(`${base}/sales`, {
                        method: 'POST',
                        headers,
                        body: JSON.stringify(entry.data)
                    });

                    if (res.status === 401) {
                        authExpired = true;
                        break;
                    }

                    if (res.ok) {
                        await removePendingSale(entry.id);
                        synced++;
                        if (typeof onProgress === 'function') {
                            onProgress({ synced, total: queue.length, order: entry.client_order_id });
                        }
                    } else if (res.status >= 400 && res.status < 500) {
                        // Validation error (e.g. deleted product) - log and stop retrying infinitely
                        const errBody = await res.text().catch(() => '');
                        console.error('[OfflineQueue] Rejected sale:', entry.client_order_id, res.status, errBody);
                    } else {
                        // 5xx transient server issue - stop batch and retry later
                        break;
                    }
                } catch (netErr) {
                    console.warn('[OfflineQueue] Sync paused (network error):', netErr.message);
                    break;
                }
            }
        } finally {
            _syncInFlight = false;
        }

        const remaining = await getPendingCount();
        return { synced, remaining, authExpired };
    }

    global.LILYJOE_OFFLINE = {
        openDB,
        generateClientOrderId,
        saveCatalog,
        loadCatalog,
        enqueueSale,
        getPendingSales,
        getPendingCount,
        removePendingSale,
        syncPendingSales
    };
})(window);
