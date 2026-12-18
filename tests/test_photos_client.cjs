const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { test } = require('node:test');
const { webcrypto } = require('node:crypto');

const source = fs.readFileSync('finished_good_pack_rfid_scan/public/rfid/photos.js', 'utf8');
const catalog = JSON.parse(fs.readFileSync('finished_good_pack_rfid_scan/i18n.json', 'utf8')).vi;

function setup(outcomes) {
  class Element {
    constructor() { this.children = []; this.value = ''; this.disabled = false; }
    set textContent(value) { this.text = value; this.children = []; }
    get textContent() { return this.children.map(child => child.textContent).join('') || this.text || ''; }
    append(...children) { this.children.push(...children); }
    replaceChildren(...children) { this.children = children; }
    setAttribute(key, value) { this[key] = value; }
    showModal() {}
    close() {}
    addEventListener() {}
  }
  const elements = new Map();
  const get = id => {
    if (!elements.has(id)) elements.set(id, new Element());
    return elements.get(id);
  };
  class XHR {
    constructor() { this.upload = {}; }
    open() {}
    setRequestHeader() {}
    send() {
      const outcome = outcomes.shift();
      assert.ok(outcome, 'Unexpected upload request');
      queueMicrotask(() => {
        this.status = outcome.status || 0;
        this.responseText = outcome.body || '';
        this[outcome.event || 'onload']();
      });
    }
  }
  const context = {
    document: { getElementById: get, createElement: () => new Element() },
    window: { FinishedGoodRfidCatalog: { vi: catalog }, RfidI18n: {
      language: 'vi', text: (key, values = {}) => catalog[key].replace(/\{(\w+)\}/g, (_, name) => values[name]),
    }, addEventListener() {} },
    navigator: { onLine: true }, crypto: webcrypto, XMLHttpRequest: XHR,
    FormData: class { append() {} }, URLSearchParams, Promise,
  };
  vm.createContext(context);
  vm.runInContext(source, context);
  context.window.RfidPhotos.init({
    context: () => ({ deviceId: 'D', sessionId: 'S' }),
    api: async () => ({ items: [], nextCursor: null }),
  });
  return { get, open: () => get('completion-photos').onclick(), upload: () => {
    get('photo-files').onchange({ target: { files: [{ name: 'picture.jpg', size: 2048, type: 'image/jpeg' }], value: '' } });
  } };
}

const settle = async () => { for (let n = 0; n < 4; n++) await new Promise(setImmediate); };

for (const [name, outcome, expected] of [
  ['server error', { status: 400, body: JSON.stringify({ message: { errorCode: 'error.photo_format' } }) }, 'Ảnh không hợp lệ'],
  ['gateway error', { status: 502, body: '<html>Bad gateway</html>' }, 'HTTP 502'],
  ['timeout', { event: 'ontimeout' }, '3 phút'],
  ['connection error', { event: 'onerror' }, 'Không kết nối được máy chủ'],
]) {
  test(`photo upload reports ${name}`, async () => {
    const ui = setup([outcome]);
    await ui.open();
    ui.upload();
    await settle();
    const row = ui.get('photo-queue').children[0];
    assert.equal(row.role, 'alert');
    assert.match(row.textContent, new RegExp(expected));
    assert.equal(row.children[1].value, 0);
    assert.equal(ui.get('photo-status').textContent, catalog['ui.photo_upload_failed']);
  });
}

test('retry keeps failed photo visible until server confirms success', async () => {
  const ui = setup([
    { status: 500, body: 'error' },
    { status: 200, body: JSON.stringify({ message: { success: true, data: { id: 'P' } } }) },
  ]);
  await ui.open();
  ui.upload();
  await settle();
  assert.match(ui.get('photo-queue').children[0].textContent, /HTTP 500/);
  ui.get('photo-queue').children[0].children[3].onclick();
  await settle();
  assert.equal(ui.get('photo-queue').children.length, 0);
  assert.equal(ui.get('photo-status').textContent, catalog['ui.photo_empty']);
});
