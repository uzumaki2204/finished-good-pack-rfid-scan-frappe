const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');

const source = fs.readFileSync('finished_good_pack_rfid_scan/public/rfid/client.js', 'utf8');
const api = source.slice(source.indexOf('  const api = async'), source.indexOf('  const renderNetwork ='));
const start = source.slice(source.indexOf('  const start = async'), source.indexOf('  const scanAcknowledgements ='));

(async () => {
  const writes = [], logs = [], button = { disabled: false, textContent: '' };
  const session = { sessionId: 'S', plannedBoxCount: 1596, plannedItemCount: 18044,
    preloadedBookings: [{ bookingId: 'B', items: [{ rfid: 'SECRET-RFID' }] }] };
  let tick = 0;
  const ctx = {
    URLSearchParams, JSON, Date,
    navigator: { onLine: true },
    window: { performance: { now: () => ++tick }, console: { info: (...args) => logs.push(args) } },
    i18n: { language: 'vi', text: key => key },
    state: { device: { id: 'DEVICE' }, bookingIds: ['B'] },
    store: { put: async (...args) => writes.push(args) },
    $: () => button,
    addBooking() {}, renderBookings() {}, resetScannerBuffer() {}, resetSessionNavigation() {},
    views() {}, clearNotice() {}, notice() {}, explain(error) { throw error; },
    renderSession: async () => true,
    fetch: async url => url.includes('preview_conflicts')
      ? { json: async () => ({ message: { success: true, data: { sessions: [] } } }) }
      : { text: async () => JSON.stringify({ message: { success: true, data: { session } } }) },
  };
  vm.createContext(ctx);
  vm.runInContext(`let startTransportMetrics = null; const nowMs = () => window.performance?.now?.() ?? Date.now();\n${api}\n${start}\nglobalThis.runStart = start;`, ctx);
  await ctx.runStart();
  assert.equal(writes[0][0], 'sessions');
  assert.equal(writes[0][1].preloadedBookings[0].items[0].rfid, 'SECRET-RFID');
  assert.equal(ctx.state.session.sessionId, 'S');
  assert.equal(logs.length, 1);
  assert.equal(logs[0][1].rfids, 18044);
  assert.ok(logs[0][1].receive_body_ms >= 0);
  assert.ok(logs[0][1].storage_ms >= 0);
  assert.ok(logs[0][1].render_ms >= 0);
  assert.ok(!JSON.stringify(logs).includes('SECRET-RFID'));
  console.log('Start client: response timing, offline save and safe aggregate logging passed');
})().catch(error => { console.error(error); process.exitCode = 1; });
