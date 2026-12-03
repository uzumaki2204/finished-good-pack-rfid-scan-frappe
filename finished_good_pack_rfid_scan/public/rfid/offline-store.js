(() => {
  'use strict';
  const NAME = 'finished-good-rfid-v1';
  const open = () => new Promise((resolve, reject) => {
    const request = indexedDB.open(NAME, 2);
    request.onupgradeneeded = () => {
      const db = request.result;
      if (!db.objectStoreNames.contains('sessions')) db.createObjectStore('sessions', { keyPath: 'sessionId' });
      const scans = db.objectStoreNames.contains('scans')
        ? request.transaction.objectStore('scans') : db.createObjectStore('scans', { keyPath: 'key' });
      if (!scans.indexNames.contains('sessionId')) scans.createIndex('sessionId', 'sessionId');
      if (!db.objectStoreNames.contains('meta')) db.createObjectStore('meta');
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
  const transaction = async (table, mode, action) => {
    const db = await open();
    try {
      return await new Promise((resolve, reject) => {
        const tx = db.transaction(table, mode);
        const request = action(tx.objectStore(table));
        let result;
        request.onsuccess = () => { result = request.result; };
        request.onerror = () => reject(request.error);
        tx.oncomplete = () => resolve(result);
        tx.onerror = () => reject(tx.error);
        tx.onabort = () => reject(tx.error);
      });
    } finally { db.close(); }
  };
  const put = (table, value, key) => transaction(table, 'readwrite', store => key === undefined ? store.put(value) : store.put(value, key));
  const get = (table, key) => transaction(table, 'readonly', store => store.get(key));
  const all = table => transaction(table, 'readonly', store => store.getAll());
  const remove = (table, key) => transaction(table, 'readwrite', store => store.delete(key));
  const scanRows = sessionId => transaction('scans', 'readonly', store => store.index('sessionId').getAll(sessionId));
  const scans = async sessionId => (await scanRows(sessionId)).map(scan => scan.payload);
  const countScans = sessionId => transaction('scans', 'readonly', store => store.index('sessionId').count(sessionId));
  const removeScans = async keys => {
    const db = await open();
    try {
      await new Promise((resolve, reject) => {
        const tx = db.transaction('scans', 'readwrite');
        for (const key of keys) tx.objectStore('scans').delete(key);
        tx.oncomplete = resolve;
        tx.onerror = () => reject(tx.error);
        tx.onabort = () => reject(tx.error);
      });
    } finally { db.close(); }
  };
  const clearScans = async sessionId => {
    const db = await open();
    try {
      await new Promise((resolve, reject) => {
        const tx = db.transaction('scans', 'readwrite');
        const request = tx.objectStore('scans').index('sessionId').openKeyCursor(sessionId);
        request.onsuccess = () => {
          const cursor = request.result;
          if (cursor) { tx.objectStore('scans').delete(cursor.primaryKey); cursor.continue(); }
        };
        tx.oncomplete = resolve;
        tx.onerror = () => reject(tx.error);
        tx.onabort = () => reject(tx.error);
      });
    } finally { db.close(); }
  };
  window.RfidOffline = { put, get, all, remove, scans, scanRows, countScans, removeScans, clearScans };
})();
