const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');

const source = fs.readFileSync('finished_good_pack_rfid_scan/public/rfid/client.js', 'utf8');
const html = fs.readFileSync('finished_good_pack_rfid_scan/web_page.html', 'utf8');
const catalog = JSON.parse(fs.readFileSync('finished_good_pack_rfid_scan/i18n.json', 'utf8'));

for (const id of ['history-from-date', 'history-to-date', 'history-clear-filter', 'history-list', 'history-pagination']) {
  assert.match(html, new RegExp(`id="${id}"`), `web_page.html must define #${id}`);
}

const code = 'let historyRequestId = 0;\n'
  + source.slice(source.indexOf('  const formatCardTime ='), source.indexOf('  const activate = async'))
  + '\n'
  + source.slice(source.indexOf("    $('refresh-active').onclick ="), source.indexOf("    $('back-home').onclick ="))
  + '\nglobalThis.exports = { sessionCards, loadHome, loadHistory, renderHistoryPagination };';

class MockElement {
  constructor(tag, id = '') {
    this.tagName = tag.toUpperCase();
    this.id = id;
    this.className = '';
    this._text = '';
    this.children = [];
    this.hidden = false;
    this.disabled = false;
    this.value = '';
    this.min = '';
    this.max = '';
    this.dateTime = '';
    this.type = '';
    this.isConnected = true;
    this.attrs = {};
  }
  get textContent() {
    if (this.children.length) return this.children.map(c => c.textContent).join(' ');
    return this._text;
  }
  set textContent(v) {
    this._text = String(v ?? '');
    this.children = [];
  }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  append(...nodes) {
    for (const n of nodes) {
      if (n !== null && n !== undefined) {
        this.children.push(typeof n === 'string' ? { textContent: n, children: [] } : n);
      }
    }
  }
  replaceChildren(...nodes) {
    this.children = [];
    this.append(...nodes);
  }
  findByClass(cls) {
    const out = [];
    const walk = el => {
      if (el.className && el.className.split(/\s+/).includes(cls)) out.push(el);
      for (const c of el.children || []) walk(c);
    };
    walk(this);
    return out;
  }
}

function setup(apiImpl, online = true, cachedSessions = []) {
  const elements = new Map();
  const make = (tag, id = '') => new MockElement(tag, id);
  const $ = id => {
    if (!elements.has(id)) {
      const tag = id.includes('date') ? 'input' : id.includes('clear') ? 'button' : 'div';
      elements.set(id, make(tag, id));
    }
    return elements.get(id);
  };
  for (const id of ['history-from-date', 'history-to-date', 'history-clear-filter', 'history-list', 'history-pagination', 'active-list', 'refresh-active', 'refresh-history', 'device-summary']) {
    $(id);
  }
  const state = {
    device: { id: 'DEV-1', deviceName: 'Scanner 1', companyName: 'Company A' },
    homeTab: 'history',
    historyFromDate: '',
    historyToDate: '',
    historyPage: 1,
    historyItems: [],
  };
  const i18n = {
    language: 'vi',
    text: (key, values = {}) => {
      const tpl = catalog.vi[key];
      assert.ok(tpl !== undefined, `Missing i18n key ${key}`);
      return tpl.replace(/\{([a-zA-Z_]+)\}/g, (_, k) => String(values[k] ?? ''));
    },
  };
  const ctx = {
    state,
    i18n,
    navigator: { get onLine() { return online; } },
    window: { FinishedGoodRfidVersion: '0.1.68' },
    document: { createElement: tag => make(tag) },
    node: (tag, className = '', label = '') => {
      const el = make(tag);
      el.className = className;
      el.textContent = label;
      return el;
    },
    formatCount: n => String(Number(n || 0)),
    $: $,
    views: () => {},
    selectHomeTab: () => {},
    localScanCounts: async () => new Map(),
    store: { all: async () => cachedSessions },
    api: apiImpl,
    openSession: async id => { ctx.opened = id; },
    beginCompletion: async () => {},
    deleteSession: async () => {},
    explain: err => { ctx.lastError = err; },
    String, Number, Map, Promise, Date,
    setOnline: v => { online = v; },
  };
  vm.createContext(ctx);
  vm.runInContext(code, ctx);
  return ctx;
}

function completedRow(n, completedAt = '2026-11-27T01:37:00Z') {
  return {
    sessionId: `S-${n}`,
    sessionStatus: 'Completed',
    bookingIds: [`B261119000${String(n).padStart(2, '0')}`],
    driverFullName: 'Nguyễn tấn Thành',
    orderNos: ['P1027-492185-001'],
    vehiclePlateNumber: '51C-87313',
    readOnly: true,
    deviceId: '001SIDKT2',
    deviceName: '001SIDKT2',
    sessionCompletedAtUtc: completedAt,
    sessionStartedAtUtc: completedAt,
    totalScannedCount: 552,
    plannedItemCount: 552,
    metalCheckedCount: 552,
    boxScannedCount: 49,
    plannedBoxCount: 49,
  };
}

(async () => {
  // 1. Completed card layout check (no badge, no Chỉ xem, button top-right, timestamp below meta)
  const apiCalls = [];
  const ctx = setup(async (op, params) => {
    apiCalls.push({ op, params });
    if (op === 'active') {
      return [{
        sessionId: 'ACT-1', sessionStatus: 'Active', bookingIds: ['B-ACTIVE'],
        driverFullName: 'Tài xế A', orderNos: ['PO-1'], vehiclePlateNumber: '51A-11111',
        readOnly: true, deviceName: 'DEV-OTHER', sessionStartedAtUtc: '2026-11-27T02:00:00Z',
        totalScannedCount: 10, plannedItemCount: 20, plannedBoxCount: 2,
      }];
    }
    const page = params.pageIndex || 1;
    const items = page === 1
      ? Array.from({ length: 10 }, (_, i) => completedRow(i + 1))
      : Array.from({ length: 10 }, (_, i) => completedRow(i + 11));
    return { items, totalCount: 25, pageIndex: page, pageSize: 10, totalPages: 3 };
  });

  await ctx.exports.loadHome();
  const historyList = ctx.$('history-list');
  assert.equal(historyList.children.length, 10, 'Initial history load renders 10 cards');
  const firstCard = historyList.children[0];
  assert.ok(!firstCard.textContent.includes('Hoàn thành'), 'Completed card must not show Hoàn thành badge');
  assert.ok(!firstCard.textContent.includes('Chỉ xem'), 'Completed card must not show Chỉ xem line');
  assert.ok(!firstCard.textContent.includes('Thiết bị tạo phiên'), 'Completed card must not show device line');
  const topRow = firstCard.findByClass('rfid-card-top')[0];
  assert.equal(topRow.children[0].className, 'rfid-session-card-title');
  assert.equal(topRow.children[1].tagName, 'BUTTON');
  assert.equal(topRow.children[1].textContent, 'Xem chi tiết');
  topRow.children[1].onclick();
  assert.equal(ctx.opened, 'S-1');
  const tsDiv = firstCard.findByClass('rfid-card-timestamp')[0];
  assert.equal(tsDiv.children[0].tagName, 'TIME');
  assert.equal(tsDiv.children[0].dateTime, '2026-11-27T01:37:00.000Z');
  assert.equal(firstCard.children[1].className, 'rfid-card-meta-compact');
  assert.equal(firstCard.children[2].className, 'rfid-card-timestamp');
  assert.equal(firstCard.children[3].className, 'rfid-card-metrics');

  // Active card keeps status pill, Chỉ xem when readOnly, and action buttons
  const activeCard = ctx.$('active-list').children[0];
  assert.ok(activeCard.textContent.includes('Đang quét'));
  assert.ok(activeCard.textContent.includes('Chỉ xem · Thiết bị tạo phiên: DEV-OTHER'));

  // Shared active card (readOnly: false, canDelete: false) shows Tiếp tục & Hoàn thành, hides Xóa
  const ctxShared = setup(async op => op === 'active' ? [{
    sessionId: 'ACT-SHARED', sessionStatus: 'Active', bookingIds: ['B-SHARED'],
    driverFullName: 'Tài xế B', orderNos: ['PO-2'],
    readOnly: false, canDelete: false, deviceId: 'DEV-OTHER', deviceName: 'DEV-OTHER',
    sessionStartedAtUtc: '2026-11-27T02:00:00Z',
    totalScannedCount: 1740, plannedItemCount: 1740, plannedBoxCount: 145,
  }] : { items: [], totalCount: 0, pageIndex: 1, pageSize: 10, totalPages: 0 });
  await ctxShared.exports.loadHome();
  const sharedCard = ctxShared.$('active-list').children[0];
  assert.ok(sharedCard.textContent.includes('Thiết bị tạo phiên: DEV-OTHER'));
  assert.ok(!sharedCard.textContent.includes('Chỉ xem'));
  assert.ok(sharedCard.textContent.includes('Tiếp tục'));
  assert.ok(sharedCard.textContent.includes('Hoàn thành'));
  assert.ok(!sharedCard.textContent.includes('Xóa'));

  // 2. Pagination: Load more appends page 2, then loadHome resets back to page 1
  const pag = ctx.$('history-pagination');
  assert.equal(pag.hidden, false);
  assert.equal(pag.children[0].textContent, 'Hiển thị 10/25 phiên');
  const loadMoreBtn = pag.children[1];
  assert.equal(loadMoreBtn.textContent, 'Tải thêm');
  await loadMoreBtn.onclick();
  assert.equal(historyList.children.length, 20);
  assert.equal(pag.children[0].textContent, 'Hiển thị 20/25 phiên');

  await ctx.exports.loadHome();
  assert.equal(ctx.state.historyPage, 1, 'loadHome must reset pageIndex back to 1');
  assert.equal(historyList.children.length, 10, 'loadHome must show page 1 (10 cards), not page 2');

  // 3. Date filters & clear button
  assert.equal(ctx.$('history-clear-filter').disabled, true);
  ctx.$('history-from-date').value = '2026-11-25';
  ctx.$('history-from-date').onchange();
  await new Promise(setImmediate);
  assert.equal(ctx.$('history-to-date').min, '2026-11-25');
  assert.equal(ctx.$('history-clear-filter').disabled, false);
  assert.deepEqual(JSON.parse(JSON.stringify(apiCalls.at(-1))), { op: 'history', params: { pageIndex: 1, fromDate: '2026-11-25' } });

  ctx.$('history-to-date').value = '2026-11-27';
  ctx.$('history-to-date').onchange();
  await new Promise(setImmediate);
  assert.equal(ctx.$('history-from-date').max, '2026-11-27');
  assert.deepEqual(JSON.parse(JSON.stringify(apiCalls.at(-1))), { op: 'history', params: { pageIndex: 1, fromDate: '2026-11-25', toDate: '2026-11-27' } });

  ctx.$('history-clear-filter').onclick();
  await new Promise(setImmediate);
  assert.equal(ctx.$('history-from-date').value, '');
  assert.equal(ctx.$('history-to-date').value, '');
  assert.equal(ctx.$('history-clear-filter').disabled, true);
  assert.deepEqual(JSON.parse(JSON.stringify(apiCalls.at(-1))), { op: 'history', params: { pageIndex: 1 } });

  // 4. Empty result hides pagination
  const ctxEmpty = setup(async op => op === 'active' ? [] : { items: [], totalCount: 0, pageIndex: 1, pageSize: 10, totalPages: 0 });
  await ctxEmpty.exports.loadHome();
  assert.equal(ctxEmpty.$('history-pagination').hidden, true);
  assert.equal(ctxEmpty.$('history-list').children[0].textContent, 'Chưa có lịch sử phiên.');

  // 5. Out-of-order response guard ignores stale history call
  let resolveSlow;
  let callNum = 0;
  const ctxRace = setup(async (op, params) => {
    if (op === 'active') return [];
    callNum++;
    if (callNum === 1) return new Promise(r => { resolveSlow = r; });
    return { items: [completedRow(99)], totalCount: 1, pageIndex: 1, pageSize: 10, totalPages: 1 };
  });
  ctxRace.$('history-from-date').value = '2026-11-20';
  ctxRace.$('history-from-date').onchange();
  ctxRace.$('history-from-date').value = '2026-11-27';
  ctxRace.$('history-from-date').onchange();
  await new Promise(setImmediate);
  resolveSlow({ items: [completedRow(1)], totalCount: 1, pageIndex: 1, pageSize: 10, totalPages: 1 });
  await new Promise(setImmediate);
  assert.equal(ctxRace.state.historyItems[0].sessionId, 'S-99');

  // 6. Offline date filter
  const cached = [
    { ...completedRow(1, '2026-11-25T10:00:00Z'), deviceId: 'DEV-1' },
    { ...completedRow(2, '2026-11-27T10:00:00Z'), deviceId: 'DEV-1' },
    { ...completedRow(3, '2026-11-27T10:00:00Z'), deviceId: 'OTHER-DEV' },
  ];
  const ctxOffline = setup(async () => { throw Error('offline'); }, false, cached);
  ctxOffline.state.historyFromDate = '2026-11-27';
  ctxOffline.state.historyToDate = '2026-11-27';
  await ctxOffline.exports.loadHome();
  assert.equal(ctxOffline.state.historyItems.length, 1);
  assert.equal(ctxOffline.state.historyItems[0].sessionId, 'S-2');
  assert.equal(ctxOffline.$('history-pagination').hidden, true);

  console.log('History client: compact card layout, 10-item pagination, date range filtering, race guard, and offline filter passed');
})().catch(error => { console.error(error); process.exit(1); });
