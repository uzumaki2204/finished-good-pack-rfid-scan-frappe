(() => {
  'use strict';
  const i18n = window.RfidI18n;
  const store = window.RfidOffline;
  const $ = id => document.getElementById(id);
  const state = { device: null, session: null, renderedSessionId: null, stream: null, cameraTimer: null, returnView: null,
    homeTab: 'active', bookingIds: [], scanPaused: false, refreshing: false, activeSessionTab: 'po', activeBoxFilter: 'not-scanned', boxSearch: '', sessionRows: null, completing: false, completionPending: false, completionProgress: null,
    historyFromDate: '', historyToDate: '', historyPage: 1, historyItems: [] };
  const SCAN_COMMIT_DELAY_MS = 60;
  let scannerCommitTimer = null;
  let lastFocusedRfidKeyAt = 0;
  let focusedRfidKeyBurst = 0;
  let scanQueue = Promise.resolve();
  let historyRequestId = 0;
  let scanMetrics = null, scanMetricFrame = null, manualScanScrollY = null;
  let startTransportMetrics = null;
  const nowMs = () => window.performance?.now?.() ?? Date.now();
  let scanFocusTimer = null, scanPointerActive = false;
  const SESSION_TABS = ['po', 'items', 'boxes'];
  const BOX_FILTERS = ['not-scanned', 'scanning', 'completed'];
  const COMPLETION_LOCKED_CONTROLS = ['back-home', 'device-settings'];
  const normalized = value => String(value || '').trim().toUpperCase();
  const normalizedRfid = value => String(value || '').replace(/[\u0000-\u0008\u000A-\u001F\u007F-\u009F]/g, '').trim().slice(0, 200).toUpperCase();
  const formatCount = count => Number(count || 0).toLocaleString(i18n.language === 'vi' ? 'vi-VN' : 'en-US');
  const node = (tag, className = '', label = '') => { const element = document.createElement(tag); element.className = className; element.textContent = label; return element; };
  const value = id => $(id).value.trim();
  const show = (id, visible) => { const element = $(id); if (element) element.hidden = !visible; };
  const boxKey = (bookingId, item) => JSON.stringify([bookingId, item.orderNo || '', item.doNo || '', item.dispPackNum || '']);
  const renderScanMetrics = () => {
    if (!scanMetrics) return;
    $('metric-scanned').textContent = formatCount(scanMetrics.scanned);
    $('metric-metal').textContent = formatCount(scanMetrics.metal);
    $('metric-boxes').textContent = `${formatCount(scanMetrics.completedBoxes)}/${formatCount(scanMetrics.totalBoxes)}`;
  };
  const scheduleScanMetrics = () => {
    if (scanMetricFrame !== null) return;
    scanMetricFrame = window.requestAnimationFrame(() => {
      scanMetricFrame = null;
      if (scanMetrics?.session === state.session && !$('session-view').hidden) renderScanMetrics();
    });
  };
  const canFocusRfid = () => state.session?.sessionStatus === 'Active' && !state.session?.readOnly
    && !state.scanPaused && !state.refreshing && !state.completing && !state.completionPending
    && !document.hidden && !$('session-view').hidden && !$('scan-dock').hidden
    && !$('photo-dialog').open && !$('device-info-modal').open && $('item-detail-modal').hidden;
  const focusRfidInput = () => {
    if (!canFocusRfid()) return;
    const input = $('rfid-input');
    if (document.activeElement === input) return;
    const x = window.scrollX, y = window.scrollY;
    input.focus({ preventScroll: true });
    if (window.scrollX !== x || window.scrollY !== y) window.scrollTo(x, y);
  };
  const queueRfidFocus = () => {
    if (!canFocusRfid() || scanFocusTimer !== null) return;
    scanFocusTimer = window.setTimeout(() => {
      scanFocusTimer = null;
      if (!scanPointerActive) focusRfidInput();
    }, 0);
  };
  const positionScanDock = () => {
    const viewport = window.visualViewport;
    const offset = viewport ? Math.max(0, window.innerHeight - viewport.height - viewport.offsetTop) : 0;
    $('scan-dock').style.bottom = `${offset}px`;
  };
  const onScanViewportResize = () => {
    positionScanDock();
    if (manualScanScrollY !== null && document.activeElement === $('rfid-input')) {
      window.requestAnimationFrame(() => {
        if (manualScanScrollY !== null && document.activeElement === $('rfid-input')) {
          window.scrollTo(window.scrollX, manualScanScrollY);
        }
      });
    }
  };
  const renderCompletionProgress = () => {
    const status = $('completion-upload-status');
    if (!status) return;
    const progress = state.completionProgress;
    if (!progress) { status.hidden = true; status.textContent = ''; return; }
    const messages = { uploading: 'ui.uploading_records', finalizing: 'ui.finalizing_session', complete: 'ui.uploaded_records', failed: 'ui.upload_failed' };
    const styles = { uploading: 'info', finalizing: 'info', complete: 'success', failed: 'danger' };
    status.className = `alert alert-${styles[progress.phase]} mb-3`;
    status.textContent = i18n.text(messages[progress.phase], {
      uploaded: formatCount(progress.uploaded), total: formatCount(progress.total),
    });
    status.hidden = false;
  };
  const lockCompletionNavigation = locked => { for (const id of COMPLETION_LOCKED_CONTROLS) $(id).disabled = locked; };
  const expandPageShell = () => $('rfid-app')?.closest('body > div')?.classList.add('w-100');
  const notice = (key, kind = 'info', values = {}) => {
    const node = $('notice');
    node.className = `alert alert-${kind}`;
    node.textContent = i18n.text(key, values);
    node.hidden = false;
  };
  const clearNotice = () => { $('notice').hidden = true; $('notice').textContent = ''; };
  const explain = error => {
    if (error?.code && (window.FinishedGoodRfidCatalog?.[i18n.language] || {})[error.code]) {
      notice(error.code, 'danger');
    } else notice(navigator.onLine ? 'error.unexpected' : 'error.network', 'danger');
  };
  const api = async (operation, payload = {}, method = 'GET') => {
    if (!navigator.onLine) throw { code: 'error.network' };
    const data = { deviceId: state.device?.id, ...payload };
    const path = `/api/method/finished_good_pack_rfid_scan.api.dispatch?operation=${encodeURIComponent(operation)}`;
    const url = method === 'GET' ? `${path}&${new URLSearchParams(Object.entries(data).filter(([, v]) => v !== undefined && v !== null).map(([k, v]) => [k, Array.isArray(v) ? JSON.stringify(v) : String(v)]))}` : path;
    let response;
    const measuringStart = operation === 'start';
    const fetchStarted = measuringStart ? nowMs() : 0;
    try {
      response = await fetch(url, {
        method, credentials: 'same-origin', cache: 'no-store',
        headers: { Accept: 'application/json', 'Accept-Language': i18n.language,
          ...(method === 'POST' ? { 'Content-Type': 'application/json' } : {}),
          ...(window.frappe?.csrf_token ? { 'X-Frappe-CSRF-Token': window.frappe.csrf_token } : {}) },
        ...(method === 'POST' ? { body: JSON.stringify(data) } : {}),
      });
    } catch { throw { code: 'error.network' }; }
    let envelope;
    try {
      if (measuringStart) {
        const receivedHeaders = nowMs();
        const body = await response.text();
        const receivedBody = nowMs();
        envelope = JSON.parse(body).message;
        startTransportMetrics = {
          fetch_headers_ms: Math.round(receivedHeaders - fetchStarted),
          receive_body_ms: Math.round(receivedBody - receivedHeaders),
          parse_json_ms: Math.round(nowMs() - receivedBody),
          response_chars: body.length,
        };
      } else envelope = (await response.json()).message;
    } catch { throw { code: 'error.network' }; }
    if (!envelope?.success) throw { code: envelope?.errorCode || 'error.unexpected' };
    return envelope.data;
  };
  const renderNetwork = () => {
    const node = $('network-status');
    const key = navigator.onLine ? 'ui.online' : 'ui.offline';
    const label = i18n.text(key);
    node.className = `${navigator.onLine ? 'text-success' : 'text-danger'} mr-2`;
    node.setAttribute('aria-label', label);
    node.title = label;
    $('network-status-label').textContent = label;
  };
  const renderDeviceInfo = () => {
    const badge = $('device-status-badge');
    badge.className = `indicator-pill ${state.device ? 'green' : 'orange'}`;
    badge.textContent = i18n.text(state.device ? 'ui.device_activated' : 'ui.device_not_activated');
    $('return-to-app').hidden = !state.device;
    $('device-name-label').textContent = state.device?.deviceName || i18n.text('ui.not_available');
    $('device-company-label').textContent = state.device?.companyName || i18n.text('ui.not_available');
  };
  const views = name => {
    $('rfid-app').dataset.view = name;
    document.documentElement.classList.toggle('rfid-scan-page', name === 'session-view');
    for (const id of ['device-view', 'home-view', 'session-view']) show(id, id === name);
    show('back-home', name === 'session-view');
    $('screen-title').textContent = i18n.text(name === 'session-view' ? 'ui.scan_session' : name === 'device-view' ? 'ui.device_info' : 'ui.title');
    show('session-booking', name === 'session-view');
  };
  const table = (target, columns, rows, emptyKey = 'ui.empty_rows', tableClass = 'table table-bordered') => {
    const parent = $(target);
    parent.replaceChildren();
    if (!rows.length) { const p = document.createElement('p'); p.className = 'text-muted'; p.textContent = i18n.text(emptyKey); parent.append(p); return; }
    const element = document.createElement('table'); element.className = tableClass;
    const head = document.createElement('thead'); const header = document.createElement('tr');
    for (const [label] of columns) { const th = document.createElement('th'); th.scope = 'col'; th.textContent = i18n.text(label); header.append(th); }
    head.append(header); element.append(head);
    const body = document.createElement('tbody');
    for (const row of rows) { const tr = document.createElement('tr'); for (const [, read] of columns) { const td = document.createElement('td'); const content = read(row); if (content instanceof Node) td.append(content); else td.textContent = String(content ?? ''); tr.append(td); } body.append(tr); }
    element.append(body); parent.append(element);
  };
  const scansForSession = async () => {
    const session = state.session;
    if (!session) return [];
    const local = await store.scans(session.sessionId);
    const merged = new Map(local.map(x => [x.bookingId+'|'+x.finishedGoodPackDetailId,x]));
    for (const scan of session.scannedItems || []) merged.set(scan.bookingId+'|'+scan.finishedGoodPackDetailId,scan);
    return [...merged.values()];
  };
  const pendingCompletionScans = (scans, session, acknowledged) => {
    const stored = new Map((session.scannedItems || []).map(scan =>
      [scan.bookingId+'|'+scan.finishedGoodPackDetailId, normalizedRfid(scan.rfid)]));
    return scans.filter(scan => {
      const identity = scan.bookingId+'|'+scan.finishedGoodPackDetailId;
      return !acknowledged.has(identity) && stored.get(identity) !== normalizedRfid(scan.rfid);
    });
  };
  const boxStatus = row => row.scanned === 0 ? 'not-scanned' : row.scanned < row.total ? 'scanning' : 'completed';
  const renderBoxLabel = row => {
    const label = document.createElement('div');
    label.className = 'rfid-box-label';
    const number = document.createElement('span');
    number.textContent = row.label || i18n.text('ui.not_available');
    label.append(number);
    if (row.noRfid) {
      const note = document.createElement('span');
      note.className = 'rfid-box-no-rfid-note';
      note.textContent = i18n.text('ui.box_no_rfid');
      const help = document.createElement('details');
      help.className = 'rfid-box-retention-help';
      const summary = document.createElement('summary');
      summary.textContent = 'ⓘ';
      summary.setAttribute('aria-label', i18n.text('ui.rfid_retention_help'));
      const retention = document.createElement('span');
      retention.className = 'rfid-box-retention-note';
      retention.textContent = i18n.text('ui.rfid_retention_note');
      help.append(summary, retention);
      label.append(note, help);
    }
    return label;
  };
  const renderBoxList = () => {
    for (const button of document.querySelectorAll('[data-box-filter]')) {
      const active = button.dataset.boxFilter === state.activeBoxFilter;
      button.classList.toggle('btn-primary', active);
      button.classList.toggle('btn-default', !active);
      button.setAttribute('aria-pressed', String(active));
    }
    const rows = (state.sessionRows?.boxes || []).filter(row => boxStatus(row) === state.activeBoxFilter
      && (!state.boxScope || (row.bookingId === state.boxScope.bookingId && row.orderNo === state.boxScope.orderNo))
      && String(row.label || '').toLocaleLowerCase().includes(state.boxSearch))
      .sort((a, b) => Number(Boolean(a.noRfid)) - Number(Boolean(b.noRfid))
        || String(a.label || '').localeCompare(String(b.label || ''), undefined, { numeric: true, sensitivity: 'base' }));
    const renderBoxProgress = row => {
      if (!row.total) return row.progress;
      const wrap = node('div', 'd-inline-flex align-items-center');
      wrap.append(node('span', '', row.progress));
      const button = node('button', 'btn btn-default btn-sm ml-2', i18n.text('ui.item_detail_button'));
      button.type = 'button';
      button.onclick = () => openBoxDetail(row, button);
      wrap.append(button);
      return wrap;
    };
    table('box-list', [['ui.boxes', renderBoxLabel], ['ui.scanned', renderBoxProgress]], rows);
  };
  const openBoxDetail = (row, trigger) => {
    state.itemDetailTrigger = trigger;
    $('item-detail-title').textContent = i18n.text('ui.box_details', { box: row.label || i18n.text('ui.not_available') });
    const body = $('item-detail-body'); body.replaceChildren();
    const summary = node('div', 'row mb-3');
    const scannedBox = node('div', 'col-6'); scannedBox.append(node('div', 'border rounded p-2 h-100 font-weight-bold', itemProgress(row)));
    const totalBoxWrap = node('div', 'col-6');
    const totalBox = node('div', 'border rounded p-2 h-100');
    totalBox.append(node('small', 'text-muted d-block', i18n.text('ui.total_items')), node('strong', '', formatCount(row.total)));
    totalBoxWrap.append(totalBox); summary.append(scannedBox, totalBoxWrap); body.append(summary);
    const scannedIds = new Set((state.sessionRows?.scans || []).map(scan => `${scan.bookingId}|${scan.finishedGoodPackDetailId}`));
    const booking = (state.session?.preloadedBookings || []).find(b => b.bookingId === row.bookingId);
    const boxItems = (booking?.items || []).filter(item =>
      (item.orderNo || '') === (row.orderNo || '') && (item.doNo || '') === (row.doNo || '')
      && (item.dispPackNum || '') === (row.dispPackNum || ''));
    const missing = boxItems.filter(item => !scannedIds.has(`${row.bookingId}|${item.finishedGoodPackDetailId}`));
    const done = boxItems.filter(item => scannedIds.has(`${row.bookingId}|${item.finishedGoodPackDetailId}`));
    for (const [key, list] of [['ui.box_missing_rfids', missing], ['ui.box_scanned_rfids', done]]) {
      if (!list.length) continue;
      const section = node('section', 'border rounded p-2 mb-3');
      section.append(node('strong', 'd-block mb-2', `${i18n.text(key)} (${formatCount(list.length)})`));
      const ul = document.createElement('ul'); ul.className = 'mb-0 pl-3';
      for (const item of list) {
        const label = [item.rfid, [item.colorCode, item.sizeCode].filter(Boolean).join(' / ')].filter(Boolean).join(' · ');
        ul.append(node('li', 'text-break small', label));
      }
      section.append(ul); body.append(section);
    }
    const modal = $('item-detail-modal');
    modal.hidden = false; modal.classList.add('show', 'd-block'); modal.setAttribute('aria-hidden', 'false');
    document.body.classList.add('modal-open');
    const backdrop = node('div', 'modal-backdrop show'); backdrop.id = 'item-detail-backdrop';
    document.body.append(backdrop);
    $('rfid-app').firstElementChild.inert = true;
    $('close-item-detail').focus();
  };
  const itemProgress = row => `${formatCount(row.scanned)}/${formatCount(row.total)}`;
  const bookingTargetBoxes = booking => Math.max(
    Number(booking.plannedBoxCount || 0), Number(booking.headerPlannedCartonCount || 0), Number(booking.headerActualCartonCount || 0));
  const closeItemDetail = () => {
    const modal = $('item-detail-modal');
    if (modal.hidden) return;
    modal.hidden = true; modal.classList.remove('show', 'd-block'); modal.setAttribute('aria-hidden', 'true');
    document.body.classList.remove('modal-open');
    $('rfid-app').firstElementChild.inert = false;
    document.getElementById('item-detail-backdrop')?.remove();
    const trigger = state.itemDetailTrigger; state.itemDetailTrigger = null;
    if (trigger?.isConnected) trigger.focus();
  };
  const renderItemDetail = row => {
    const body = $('item-detail-body'); body.replaceChildren();
    const summary = node('div', 'row mb-3');
    const scanned = node('div', 'col-6'); scanned.append(node('div', 'border rounded p-2 h-100 font-weight-bold', itemProgress(row)));
    const total = node('div', 'col-6');
    const totalBox = node('div', 'border rounded p-2 h-100');
    totalBox.append(node('small', 'text-muted d-block', i18n.text('ui.total_items')), node('strong', '', formatCount(row.total)));
    total.append(totalBox); summary.append(scanned, total); body.append(summary);
    if (row.pendingBoxes) {
      const key = row.pendingItems ? 'ui.item_pending_items' : 'ui.item_pending_boxes';
      body.append(node('p', 'alert alert-warning', i18n.text(key, {
        items: formatCount(row.pendingItems), boxes: formatCount(row.pendingBoxes),
      })));
    }
    for (const market of row.markets) {
      const section = node('section', 'border rounded p-2 mb-3');
      const heading = node('div', 'd-flex justify-content-between align-items-center mb-2');
      heading.append(node('strong', 'text-break mr-2', [market.code, market.name].filter(Boolean).join(' - ') || i18n.text('ui.not_available')),
        node('strong', 'text-nowrap', itemProgress(market)));
      section.append(heading);
      for (const variant of market.variants) {
        const card = node('div', 'border rounded p-2 mb-2');
        const top = node('div', 'd-flex justify-content-between align-items-center mb-2');
        top.append(node('small', 'text-muted', i18n.text('ui.color_size')), node('strong', 'text-nowrap', itemProgress(variant)));
        const color = node('div', 'd-flex flex-wrap');
        color.append(node('small', 'text-muted mr-2', i18n.text('ui.color')),
          node('span', 'text-break', [variant.colorCode, variant.colorName].filter(Boolean).join(' - ') || i18n.text('ui.not_available')));
        const size = node('div', 'd-flex flex-wrap');
        size.append(node('small', 'text-muted mr-2', i18n.text('ui.size')),
          node('span', 'text-break', [variant.sizeCode, variant.sizeName].filter(Boolean).join(' - ') || i18n.text('ui.not_available')));
        card.append(top, color, size);
        if (variant.qtyPerSet > 0) card.append(node('small', 'text-muted d-block mt-1', i18n.text('ui.qty_per_set', { count: formatCount(variant.qtyPerSet) })));
        section.append(card);
      }
      body.append(section);
    }
  };
  const openItemDetail = (row, trigger) => {
    state.itemDetailTrigger = trigger;
    $('item-detail-title').textContent = i18n.text('ui.item_details', { item: row.label || i18n.text('ui.not_available') });
    renderItemDetail(row);
    const modal = $('item-detail-modal');
    modal.hidden = false; modal.classList.add('show', 'd-block'); modal.setAttribute('aria-hidden', 'false');
    document.body.classList.add('modal-open');
    const backdrop = node('div', 'modal-backdrop show'); backdrop.id = 'item-detail-backdrop';
    document.body.append(backdrop);
    $('rfid-app').firstElementChild.inert = true;
    $('close-item-detail').focus();
  };
  const renderItemList = rows => {
    const parent = $('item-list'); parent.replaceChildren();
    if (!rows.length) { parent.append(node('p', 'text-muted', i18n.text('ui.empty_rows'))); return; }
    for (const row of rows) {
      const card = node('article', 'border rounded p-2 mb-2');
      const layout = node('div', 'd-flex justify-content-between align-items-start');
      const meta = node('div', 'text-break mr-2');
      meta.append(node('strong', 'd-block', row.label || i18n.text('ui.not_available')),
        node('small', 'text-muted d-block', i18n.text('ui.item_po', { po: row.orderNo || i18n.text('ui.not_available') })),
        node('small', 'text-muted d-block', i18n.text('ui.item_booking', { booking: row.bookingId })),
        node('small', 'text-muted d-block', i18n.text('ui.item_box_variant_summary', {
          completed: formatCount(row.completedBoxes), boxes: formatCount(row.boxCount), variants: formatCount(row.variantCount),
        })));
      const actions = node('div', 'text-right');
      actions.append(node('strong', 'd-block text-nowrap', itemProgress(row)));
      const button = node('button', 'btn btn-default btn-sm mt-1', i18n.text('ui.item_detail_button'));
      button.type = 'button'; button.onclick = () => openItemDetail(row, button);
      actions.append(button); layout.append(meta, actions); card.append(layout); parent.append(card);
    }
  };
  const renderSelectedSessionTab = () => {
    const rows = state.sessionRows;
    if (!rows) return;
    if (state.activeSessionTab === 'po') {
      const parent = $('po-list'); parent.replaceChildren();
      if (!rows.po.length) parent.append(node('p', 'text-muted', i18n.text('ui.empty_rows')));
      for (const row of rows.po) {
        const card = node('article', 'rfid-po-card');
        const info = node('div', 'rfid-po-info');
        info.append(node('strong', 'd-block', row.label || i18n.text('ui.not_available')),
          node('small', 'text-muted d-block', i18n.text('ui.item_booking', { booking: row.bookingId })),
          node('small', 'text-muted d-block', i18n.text('ui.po_summary', { count: rows.items.filter(item => item.bookingId === row.bookingId && item.orderNo === row.label).length, progress: row.progress })));
        const actions = node('div', 'text-right');
        const button = node('button', 'btn btn-default btn-sm mt-1', i18n.text('ui.view_boxes'));
        button.type = 'button'; button.onclick = () => {
          state.boxScope = { bookingId: row.bookingId, orderNo: row.label };
          selectSessionTab('boxes', true);
        };
        actions.append(node('strong', 'd-block text-nowrap', row.progress), button);
        card.append(info, actions); parent.append(card);
      }
    }
    else if (state.activeSessionTab === 'items') renderItemList(rows.items);
    else if (state.activeSessionTab === 'boxes') renderBoxList();
  };
  const selectSessionTab = (name, focus = false) => {
    if (!SESSION_TABS.includes(name)) return;
    state.activeSessionTab = name;
    for (const button of document.querySelectorAll('[data-session-tab]')) {
      const active = button.dataset.sessionTab === name;
      button.classList.toggle('active', active);
      button.classList.toggle('btn-primary', active);
      button.classList.toggle('btn-default', !active);
      button.setAttribute('aria-selected', String(active));
      button.tabIndex = active ? 0 : -1;
      show(`panel-${button.dataset.sessionTab}`, active);
      if (active && focus) button.focus();
    }
    renderSelectedSessionTab();
  };
  const selectBoxFilter = (name, focus = false) => {
    if (!BOX_FILTERS.includes(name)) return;
    state.activeBoxFilter = name;
    renderBoxList();
    if (focus) document.querySelector(`[data-box-filter="${name}"]`).focus();
  };
  const navigateTabsWithKeyboard = (event, names, current, select) => {
    const index = names.indexOf(current);
    let next;
    if (event.key === 'ArrowRight') next = names[(index + 1) % names.length];
    else if (event.key === 'ArrowLeft') next = names[(index - 1 + names.length) % names.length];
    else if (event.key === 'Home') next = names[0];
    else if (event.key === 'End') next = names[names.length - 1];
    else return;
    event.preventDefault(); select(next, true);
  };
  const renderSession = async () => {
    const s = state.session;
    if (!s) return;
    closeItemDetail();
    const firstRender = state.renderedSessionId !== s.sessionId;
    if (firstRender) {
      state.renderedSessionId = s.sessionId; state.scanPaused = false; state.boxScope = null; renderScanMode();
      state.activeSessionTab = 'po'; state.activeBoxFilter = 'not-scanned'; state.boxSearch = ''; state.completing = false; state.completionProgress = null;
      $('box-search').value = '';
    }
    views('session-view');
    $('session-booking').textContent = `Booking: ${(s.preloadedBookings || []).map(b => b.displayBookingId || b.bookingId).join(', ')}`;
    let local = [];
    let storageReady = true;
    if (s.sessionStatus !== 'Completed' && !s.readOnly) {
      try { local = await scansForSession(); }
      catch { storageReady = false; }
    }
    const mergedScans = new Map((s.scannedItems || []).map(x=>[x.bookingId+'|'+x.finishedGoodPackDetailId,x]));
    local.forEach(x=>mergedScans.set(x.bookingId+'|'+x.finishedGoodPackDetailId,x));
    const scans = [...mergedScans.values()];
    const plannedItems = (s.preloadedBookings || []).flatMap(b => (b.items || []).map(item => ({ ...item, bookingId: b.bookingId })));
    const plannedById = new Map(plannedItems.map(item => [`${item.bookingId}|${item.finishedGoodPackDetailId}`, item]));
    const metalCount = scans.filter(scan => {
      const item = plannedById.get(`${scan.bookingId}|${scan.finishedGoodPackDetailId}`);
      return ['Y', 'YES', 'TRUE', '1'].includes(normalized(item?.isMetalCheck || scan.isMetalCheck));
    }).length;
    const editable = s.sessionStatus === 'Active' && !s.readOnly;
    if (!editable) state.completing = false;
    lockCompletionNavigation(state.refreshing || (editable && state.completing));
    show('scan-dock', !state.completing);
    show('scan-controls', editable);
    show('session-photos', !editable);
    show('refresh-session', editable);
    show('complete-session', editable);
    $('refresh-session').disabled = !editable || state.refreshing;
    $('complete-session').disabled = !editable || state.refreshing;
    show('scan-dock-spacer', !state.completing);
    show('completion-form', editable && state.completing);
    if (s.sessionStatus === 'Completed') {
      const total = Number(s.totalScannedCount ?? scans.length);
      state.completionProgress = { phase: 'complete', uploaded: total, total };
    }
    renderCompletionProgress();
    const warnings = (s.planningWarnings || []).map(warning => String(warning)
      .replace(/^Booking (.+): (\d+)\/(\d+) (?:cartons|thùng)\.$/, 'Booking $1: Số thùng thực tế ($2) khác số thùng kế hoạch ($3).')
      .replace(/^(\d+) cartons are not mapped to RFID\.$/, 'Còn $1 thùng chưa được liên kết RFID.'));
    const planLookup = new Map((s.preloadedBookings || []).flatMap(b => (b.items || []).map(i => [`${b.bookingId}|${i.finishedGoodPackDetailId}`, i])));
    const noLongerValid = scans.filter(scan => {
      const item = planLookup.get(`${scan.bookingId}|${scan.finishedGoodPackDetailId}`);
      return !item || normalizedRfid(item.rfid) !== normalizedRfid(scan.rfid);
    }).length;
    if (s.sessionStatus === 'Active' && noLongerValid) warnings.push(i18n.text('ui.plan_changed_scans', { count: formatCount(noLongerValid) }));
    show('session-warnings', warnings.length > 0); $('session-warnings').replaceChildren(...warnings.map(w => { const p = document.createElement('p'); p.textContent = w; return p; }));
    const scannedIds = new Set(scans.map(x => `${x.bookingId}|${x.finishedGoodPackDetailId}`));
    const po = new Map(), items = new Map(), boxes = new Map(), poBoxKeys = new Map(), poPendingBoxes = new Map();
    for (const booking of s.preloadedBookings || []) {
      const bookingId = booking?.bookingId || '';
      for (const item of booking.items || []) {
        const found = scannedIds.has(`${bookingId}|${item.finishedGoodPackDetailId}`);
        const poKey = JSON.stringify([bookingId, item.orderNo || '']);
        const itemBoxKey = boxKey(bookingId, item);
        if (!poBoxKeys.has(poKey)) poBoxKeys.set(poKey, new Set());
        poBoxKeys.get(poKey).add(itemBoxKey);
        for (const [map, signature, label] of [[po, poKey, item.orderNo], [boxes, itemBoxKey, item.dispPackNum]]) {
          const row = map.get(signature) || { label, bookingId, orderNo: item.orderNo, ...(map === boxes ? { doNo: item.doNo || '', dispPackNum: item.dispPackNum || '' } : {}), total: 0, scanned: 0 };
          row.total += 1; row.scanned += Number(found); map.set(signature, row);
        }
        const itemCode = item.sampleCode || item.itemCode || '';
        const itemKey = JSON.stringify([bookingId, item.orderNo || '', itemCode]);
        let row = items.get(itemKey);
        if (!row) {
          row = { label: itemCode, bookingId, orderNo: item.orderNo || '', total: 0, scanned: 0,
            boxKeys: new Set(), variantKeys: new Set(), markets: new Map(), qtyPerSetValues: new Set(), pendingBoxes: 0, pendingItems: 0 };
          items.set(itemKey, row);
        }
        row.total += 1; row.scanned += Number(found); row.boxKeys.add(itemBoxKey);
        if (Number(item.qtyPerSet || 0) > 0) row.qtyPerSetValues.add(Number(item.qtyPerSet));
        const marketKey = JSON.stringify([item.marketCode || '', item.marketName || '']);
        let market = row.markets.get(marketKey);
        if (!market) {
          market = { code: item.marketCode || '', name: item.marketName || '', total: 0, scanned: 0, variants: new Map() };
          row.markets.set(marketKey, market);
        }
        market.total += 1; market.scanned += Number(found);
        const variantKey = JSON.stringify([item.colorCode || '', item.colorName || '', item.sizeCode || '', item.sizeName || '']);
        row.variantKeys.add(variantKey);
        let variant = market.variants.get(variantKey);
        if (!variant) {
          variant = { colorCode: item.colorCode || '', colorName: item.colorName || '', sizeCode: item.sizeCode || '',
            sizeName: item.sizeName || '', qtyPerSet: Number(item.qtyPerSet || 0), total: 0, scanned: 0 };
          market.variants.set(variantKey, variant);
        } else if (variant.qtyPerSet !== Number(item.qtyPerSet || 0)) variant.qtyPerSet = 0;
        variant.total += 1; variant.scanned += Number(found);
      }
      for (const box of booking.noRfidBoxes || []) {
        const itemBoxKey = boxKey(bookingId, box);
        boxes.set(itemBoxKey, {
          label: box.dispPackNum || box.usedPackNum || '', bookingId, orderNo: box.orderNo || '',
          total: 0, scanned: 0, noRfid: true,
        });
        const poKey = JSON.stringify([bookingId, box.orderNo || '']);
        if (!poBoxKeys.has(poKey)) poBoxKeys.set(poKey, new Set());
        poBoxKeys.get(poKey).add(itemBoxKey);
        if (!po.has(poKey)) po.set(poKey, { label: box.orderNo || '', bookingId, orderNo: box.orderNo || '', total: 0, scanned: 0 });
        const itemCode = box.sampleCode || box.itemCode || '';
        const itemKey = JSON.stringify([bookingId, box.orderNo || '', itemCode]);
        let itemRow = items.get(itemKey);
        if (!itemRow) {
          itemRow = { label: itemCode, bookingId, orderNo: box.orderNo || '', total: 0, scanned: 0,
            boxKeys: new Set(), variantKeys: new Set(), markets: new Map(), qtyPerSetValues: new Set(), pendingBoxes: 0, pendingItems: 0 };
          items.set(itemKey, itemRow);
        }
        itemRow.pendingBoxes += 1;
      }
    }
    const mappedBoxCounts = new Map();
    for (const signature of boxes.keys()) {
      const [bookingId] = JSON.parse(signature);
      mappedBoxCounts.set(bookingId, (mappedBoxCounts.get(bookingId) || 0) + 1);
    }
    let plannedBoxTotal = 0;
    const addPendingBoxes = (row, count) => {
      row.pendingBoxes += count;
      if (row.qtyPerSetValues.size === 1) {
        const qtyPerSet = row.qtyPerSetValues.values().next().value;
        row.pendingItems += count * qtyPerSet;
        row.total += count * qtyPerSet;
      }
    };
    for (const booking of s.preloadedBookings || []) {
      const bookingId = booking.bookingId || '';
      const mappedCount = mappedBoxCounts.get(bookingId) || 0;
      const target = Math.max(mappedCount, bookingTargetBoxes(booking));
      plannedBoxTotal += target;
      let remaining = target - mappedCount;
      const bookingItems = [...items.values()].filter(row => row.bookingId === bookingId);
      const bookingPoKeys = [...poBoxKeys.keys()].filter(signature => JSON.parse(signature)[0] === bookingId);
      for (const group of booking.unmappedBoxGroups || []) {
        if (!remaining) break;
        const count = Math.min(remaining, Math.max(0, Number(group.unmappedBoxCount || 0)));
        const matching = bookingItems.filter(row => normalized(row.orderNo) === normalized(group.orderNo)
          && (!group.sampleCode || normalized(row.label) === normalized(group.sampleCode)));
        if (count && matching.length === 1) addPendingBoxes(matching[0], count);
        const poKey = bookingPoKeys.find(signature => normalized(JSON.parse(signature)[1]) === normalized(group.orderNo));
        if (count && poKey) poPendingBoxes.set(poKey, (poPendingBoxes.get(poKey) || 0) + count);
        remaining -= count;
      }
      if (remaining && bookingItems.length === 1) addPendingBoxes(bookingItems[0], remaining);
      if (remaining && bookingPoKeys.length === 1) poPendingBoxes.set(bookingPoKeys[0], (poPendingBoxes.get(bookingPoKeys[0]) || 0) + remaining);
    }
    plannedBoxTotal = Math.max(plannedBoxTotal, Number(s.plannedBoxCount || 0));
    const completedBoxCount = [...boxes.values()].filter(row => row.total > 0 && row.scanned >= row.total).length;
    const actualBoxTotal = (s.preloadedBookings || []).reduce((total, booking) =>
      total + Math.max(0, Number(booking.headerActualCartonCount ?? booking.plannedBoxCount ?? 0) || 0), 0);
    scanMetrics = { session: s, scanned: scans.length, metal: metalCount, completedBoxes: completedBoxCount,
      totalBoxes: actualBoxTotal, countedIds: scannedIds,
      boxes: new Map([...boxes].map(([key, row]) => [key, { total: row.total, scanned: row.scanned }])) };
    renderScanMetrics();
    const progress = rows => [...rows.values()].map(row => ({ ...row,
      progress: row.noRfid ? i18n.text('ui.no_rfid_progress') : `${row.scanned}/${row.total}` }));
    const poRows = [...po.entries()].map(([signature, row]) => {
      const boxKeys = poBoxKeys.get(signature) || new Set();
      const completed = [...boxKeys].filter(key => {
        const box = boxes.get(key);
        return box?.total > 0 && box.scanned >= box.total;
      }).length;
      return { label: row.label, bookingId: row.bookingId, progress: `${completed}/${boxKeys.size + (poPendingBoxes.get(signature) || 0)}` };
    });
    const itemRows = [...items.values()].map(row => ({
      label: row.label, bookingId: row.bookingId, orderNo: row.orderNo, total: row.total, scanned: row.scanned,
      boxCount: row.boxKeys.size + row.pendingBoxes, pendingBoxes: row.pendingBoxes, pendingItems: row.pendingItems,
      completedBoxes: [...row.boxKeys].filter(key => {
        const box = boxes.get(key);
        return box?.total > 0 && box.scanned >= box.total;
      }).length,
      variantCount: row.variantKeys.size,
      markets: [...row.markets.values()].map(market => ({
        code: market.code, name: market.name, total: market.total, scanned: market.scanned,
        variants: [...market.variants.values()],
      })),
    }));
    state.sessionRows = { po: poRows, items: itemRows, boxes: progress(boxes), scans, editable };
    $('tab-po-count').textContent = String(state.sessionRows.po.length);
    $('tab-items-count').textContent = String(state.sessionRows.items.length);
    for (const filter of BOX_FILTERS) $('box-' + filter + '-count').textContent = String(state.sessionRows.boxes.filter(row => boxStatus(row) === filter).length);
    selectSessionTab(state.activeSessionTab);
    // Android keyboard-wedge readers need a focused input; inputmode=none hides the soft keyboard.
    if (firstRender && editable) focusRfidInput();
    return storageReady;
  };
  const resetSessionNavigation = () => {
    closeItemDetail();
    if (scanFocusTimer !== null) window.clearTimeout(scanFocusTimer);
    scanFocusTimer = null; scanPointerActive = false;
    state.renderedSessionId = null; state.activeSessionTab = 'po'; state.activeBoxFilter = 'not-scanned';
    state.boxSearch = ''; state.sessionRows = null; state.completing = false; state.completionProgress = null;
    scanMetrics = null;
    renderCompletionProgress();
    lockCompletionNavigation(false);
    $('box-search').value = '';
  };
  const saveSession = async session => { state.session = session; await store.put('sessions', session); await store.put('meta', session.sessionId, 'currentSession'); await renderSession(); };
  const fetchSession = async sessionId => {
    const cached = await store.get('sessions', sessionId).catch(() => null);
    const knownPlanVersion = cached?.preloadedBookings?.length ? cached.planVersion || '' : '';
    let session = await api('session', { sessionId, knownPlanVersion });
    if (session.planUnchanged && !cached?.preloadedBookings?.length) {
      session = await api('session', { sessionId, knownPlanVersion: '' });
    }
    return session.planUnchanged ? { ...cached, ...session, preloadedBookings: cached.preloadedBookings } : session;
  };
  const openSession = async sessionId => {
    resetSessionNavigation(); clearNotice();
    try {
      const session = await fetchSession(sessionId);
      scanAcknowledgements.set(session.sessionId, new Set((session.scannedItems || []).map(scan =>
        scan.bookingId+'|'+scan.finishedGoodPackDetailId)));
      await saveSession(session); return true;
    }
    catch (error) {
      if (!navigator.onLine) {
        try {
          const cached = await store.get('sessions', sessionId);
          const sameCompany = cached?.companyId && state.device?.companyId && cached.companyId === state.device.companyId;
          if (cached && (cached.deviceId === state.device?.id || (cached.sessionStatus === 'Active' && sameCompany))) {
            await saveSession(cached); return true;
          }
        } catch { notice('error.offline_storage', 'danger'); return false; }
      }
      explain(error); return false;
    }
  };
  const localScanCounts = async rows => {
    try {
      return new Map(await Promise.all(rows.map(async row => [row.sessionId, await store.countScans(row.sessionId)])));
    } catch { return new Map(); }
  };
  const formatCardTime = (timestamp, className = '') => {
    const date = timestamp ? new Date(timestamp) : null;
    if (!date || Number.isNaN(date.getTime())) return null;
    const time = node('time', className, date.toLocaleString(i18n.language === 'vi' ? 'vi-VN' : 'en-US', { hour: '2-digit', minute: '2-digit', day: '2-digit', month: '2-digit', year: 'numeric' }));
    time.dateTime = date.toISOString();
    return time;
  };
  const buildCardMetrics = metricValues => {
    const metrics = node('div', 'rfid-card-metrics');
    for (const [label, number] of metricValues) {
      const metric = node('div');
      metric.append(node('small', 'text-muted', i18n.text(label)), node('strong', '', number));
      metrics.append(metric);
    }
    return metrics;
  };
  const buildActiveCard = (row, title, scanCounts) => {
    const card = document.createElement('article');
    card.className = 'rfid-session-card is-active';
    const top = node('div', 'rfid-card-top');
    top.append(node('span', 'rfid-status-pill', i18n.text('ui.scanning_status')));
    const time = formatCardTime(row.sessionStartedAtUtc, 'text-muted');
    if (time) top.append(time);
    const meta = node('div', 'rfid-card-meta text-muted');
    meta.append(node('div', '', `${i18n.text('ui.driver')}: ${row.driverFullName || '—'}`),
      node('div', '', i18n.text('ui.item_po', { po: (row.orderNos || []).join(', ') || '—' })));
    if (row.vehiclePlateNumber) meta.append(node('div', '', `${i18n.text('ui.vehicle')}: ${row.vehiclePlateNumber}`));
    if (row.readOnly) meta.append(node('div', '', `Chỉ xem · Thiết bị tạo phiên: ${row.deviceName || row.deviceId}`));
    else if (row.deviceId && state.device?.id && row.deviceId !== state.device.id) meta.append(node('div', '', `Thiết bị tạo phiên: ${row.deviceName || row.deviceId}`));
    const count = Math.max(Number(scanCounts.get(row.sessionId) || 0), Number(row.totalScannedCount || 0));
    const metrics = buildCardMetrics([
      ['ui.metric_scanned', formatCount(count)],
      ['ui.total_items', formatCount(row.plannedItemCount)],
      ['ui.planned_boxes', formatCount(row.plannedBoxCount)],
    ]);
    const actions = node('div', 'rfid-card-actions');
    const openButton = document.createElement('button');
    openButton.type = 'button';
    openButton.className = 'btn btn-default btn-sm mr-2 mt-2';
    openButton.textContent = i18n.text(row.readOnly ? 'ui.view_details' : 'ui.continue');
    openButton.onclick = () => openSession(row.sessionId);
    actions.append(openButton);
    if (!row.readOnly) {
      const completeButton = document.createElement('button');
      completeButton.type = 'button';
      completeButton.className = 'btn btn-primary btn-sm mr-2 mt-2';
      completeButton.textContent = i18n.text('ui.complete_short');
      completeButton.onclick = async () => { completeButton.disabled = true; try { if (await openSession(row.sessionId)) await beginCompletion(); } finally { completeButton.disabled = false; } };
      actions.append(completeButton);
      if (row.canDelete ?? (!row.deviceId || !state.device?.id || row.deviceId === state.device.id)) {
        const deleteButton = document.createElement('button');
        deleteButton.type = 'button';
        deleteButton.className = 'btn btn-danger btn-sm mt-2';
        deleteButton.textContent = i18n.text('ui.delete');
        deleteButton.onclick = async () => { deleteButton.disabled = true; try { await deleteSession(row.sessionId); } finally { deleteButton.disabled = false; } };
        actions.append(deleteButton);
      }
    }
    card.append(top, title, meta, metrics, actions);
    return card;
  };
  const buildCompletedCard = (row, title) => {
    const card = document.createElement('article');
    card.className = 'rfid-session-card is-completed';
    const topRow = node('div', 'rfid-card-top');
    const openButton = document.createElement('button');
    openButton.type = 'button';
    openButton.className = 'btn btn-default btn-sm';
    openButton.textContent = i18n.text('ui.view_details');
    openButton.onclick = () => openSession(row.sessionId);
    topRow.append(title, openButton);
    const meta = node('div', 'rfid-card-meta-compact');
    const driverAndPlate = [
      `${i18n.text('ui.driver')}: ${row.driverFullName || '—'}`,
      row.vehiclePlateNumber && `${i18n.text('ui.vehicle')}: ${row.vehiclePlateNumber}`,
    ].filter(Boolean).join(' · ');
    meta.append(node('div', '', driverAndPlate),
      node('div', '', i18n.text('ui.item_po', { po: (row.orderNos || []).join(', ') || '—' })));
    const count = row.totalScannedCount || 0;
    const metrics = buildCardMetrics([
      ['ui.metric_scanned', `${formatCount(count)}/${formatCount(row.plannedItemCount)}`],
      ['ui.metal_checked', formatCount(row.metalCheckedCount)],
      ['ui.scanned_boxes', `${formatCount(row.boxScannedCount)}/${formatCount(row.plannedBoxCount)}`],
    ]);
    const time = formatCardTime(row.sessionCompletedAtUtc || row.sessionStartedAtUtc);
    if (time) {
      const tsLine = node('div', 'rfid-card-timestamp');
      tsLine.append(time);
      card.append(topRow, meta, tsLine, metrics);
    } else {
      card.append(topRow, meta, metrics);
    }
    return card;
  };
  const sessionCards = (target, rows, emptyKey, active = false, scanCounts = new Map()) => {
    const parent = $(target); parent.replaceChildren();
    if (!rows.length) { const p = document.createElement('p'); p.className = 'text-muted'; p.textContent = i18n.text(emptyKey); parent.append(p); return; }
    for (const row of rows) {
      const title = document.createElement('div');
      title.textContent = (row.bookingIds || []).join(', ') || row.sessionId;
      title.className = 'rfid-session-card-title';
      parent.append(active ? buildActiveCard(row, title, scanCounts) : buildCompletedCard(row, title));
    }
  };
  const historyQueryParams = pageIndex => {
    const params = { pageIndex };
    if (state.historyFromDate) params.fromDate = state.historyFromDate;
    if (state.historyToDate) params.toDate = state.historyToDate;
    return params;
  };
  const syncHistoryFilterControls = () => {
    const fromInput = $('history-from-date'), toInput = $('history-to-date'), clearButton = $('history-clear-filter');
    if (fromInput) fromInput.max = state.historyToDate || '';
    if (toInput) toInput.min = state.historyFromDate || '';
    if (clearButton) clearButton.disabled = !(state.historyFromDate || state.historyToDate);
  };
  const localCalendarDate = timestamp => {
    const date = timestamp ? new Date(timestamp) : null;
    if (!date || Number.isNaN(date.getTime())) return '';
    return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
  };
  const filterLocalHistory = sessions => sessions
    .filter(s => {
      if (s.sessionStatus !== 'Completed') return false;
      if (!state.historyFromDate && !state.historyToDate) return true;
      const day = localCalendarDate(s.sessionCompletedAtUtc || s.sessionStartedAtUtc);
      if (!day) return false;
      if (state.historyFromDate && day < state.historyFromDate) return false;
      if (state.historyToDate && day > state.historyToDate) return false;
      return true;
    })
    .sort((a, b) => String(b.sessionCompletedAtUtc || b.sessionStartedAtUtc || '').localeCompare(String(a.sessionCompletedAtUtc || a.sessionStartedAtUtc || '')));
  const renderHistoryPagination = history => {
    const container = $('history-pagination');
    if (!container) return;
    container.replaceChildren();
    if (!history || !history.totalCount) { container.hidden = true; return; }
    container.hidden = false;
    container.append(node('span', 'rfid-history-count', i18n.text('ui.history_count', { shown: state.historyItems.length, total: history.totalCount })));
    if (history.pageIndex < history.totalPages) {
      const btn = node('button', 'btn btn-default btn-sm', i18n.text('ui.load_more'));
      btn.type = 'button';
      btn.onclick = async () => {
        btn.disabled = true;
        try { await loadHistory({ append: true }); }
        finally { if (btn.isConnected) btn.disabled = false; }
      };
      container.append(btn);
    }
  };
  const loadOfflineHome = async () => {
    const sessions = await store.all('sessions');
    const belongs = s => s.deviceId === state.device.id || (s.sessionStatus === 'Active' && s.companyId && state.device.companyId && s.companyId === state.device.companyId);
    const cached = sessions.filter(belongs);
    const active = cached.filter(s => s.sessionStatus === 'Active');
    sessionCards('active-list', active, 'ui.empty_sessions', true, await localScanCounts(active));
    state.historyPage = 1;
    state.historyItems = filterLocalHistory(cached);
    sessionCards('history-list', state.historyItems, 'ui.empty_history');
    renderHistoryPagination(null);
  };
  const loadHistory = async ({ append = false } = {}) => {
    if (!state.device) return;
    syncHistoryFilterControls();
    const requestId = ++historyRequestId;
    const targetPage = append ? state.historyPage + 1 : 1;
    if (!navigator.onLine) {
      const sessions = await store.all('sessions');
      if (requestId !== historyRequestId) return;
      state.historyPage = 1;
      state.historyItems = filterLocalHistory(sessions.filter(s => s.deviceId === state.device.id));
      sessionCards('history-list', state.historyItems, 'ui.empty_history');
      renderHistoryPagination(null);
      return;
    }
    try {
      const history = await api('history', historyQueryParams(targetPage));
      if (requestId !== historyRequestId) return;
      state.historyPage = targetPage;
      state.historyItems = append ? [...state.historyItems, ...history.items] : history.items;
      sessionCards('history-list', state.historyItems, 'ui.empty_history');
      renderHistoryPagination(history);
    } catch (error) {
      if (requestId !== historyRequestId) return;
      if (!navigator.onLine) await loadHistory({ append: false });
      else explain(error);
    }
  };
  const loadHome = async () => {
    if (!state.device) return views('device-view');
    views('home-view'); selectHomeTab(state.homeTab);
    const pageVersion = window.FinishedGoodRfidVersion || i18n.text('ui.not_available');
    $('device-summary').textContent = `${state.device.deviceName} · ${state.device.companyName} · ${i18n.text('ui.page_version')}: ${pageVersion}`;
    syncHistoryFilterControls();
    const requestId = ++historyRequestId;
    state.historyPage = 1;
    if (!navigator.onLine) {
      await loadOfflineHome();
      return;
    }
    try {
      const [active, history] = await Promise.all([api('active'), api('history', historyQueryParams(1))]);
      sessionCards('active-list', active, 'ui.empty_sessions', true, await localScanCounts(active));
      if (requestId !== historyRequestId) return;
      state.historyItems = history.items;
      sessionCards('history-list', history.items, 'ui.empty_history');
      renderHistoryPagination(history);
    } catch (error) {
      if (requestId !== historyRequestId) return;
      if (!navigator.onLine) await loadOfflineHome();
      else explain(error);
    }
  };
  const activate = async id => {
    try {
      const device = await api('device_check', { deviceId: id });
      if (state.session && state.device?.id && state.device.id !== device.id) throw { code: 'error.device_session' };
      state.device = device; await store.put('meta', device, 'device');
      $('device-id').value = device.id; renderDeviceInfo(); stopCamera(); notice('success.device_ready', 'success');
      const returnView = state.returnView;
      state.returnView = null;
      if (returnView === 'session-view' && state.session) { await renderSession(); focusRfidInput(); }
      else await loadHome();
    } catch (error) { explain(error); }
  };
  const start = async () => {
    addBooking();
    const bookingIds = [...state.bookingIds];
    if (!bookingIds.length) return notice('error.bookings_required', 'danger');
    const button = $('start-session');
    if (button.disabled) return;
    button.disabled = true;
    button.textContent = i18n.text('ui.starting');
    try {
      const preview = await api('preview_conflicts', { bookingIds });
      const confirmConflicts = preview.sessions.length > 0;
      if (confirmConflicts && !window.confirm(i18n.text('ui.confirm_conflict'))) return;
      startTransportMetrics = null;
      const result = await api('start', { bookingIds, confirmConflicts }, 'POST');
      const session = result?.session;
      if (!session?.sessionId) throw { code: 'error.unexpected' };
      resetScannerBuffer(); resetSessionNavigation();
      state.bookingIds = []; renderBookings();
      state.session = session;
      views('session-view');
      let cacheReady = true;
      const storageStarted = nowMs();
      try {
        await store.put('sessions', session);
        await store.put('meta', session.sessionId, 'currentSession');
      } catch { cacheReady = false; }
      const storageMs = Math.round(nowMs() - storageStarted);
      const renderStarted = nowMs();
      const sessionRendered = await renderSession();
      window.console?.info?.(i18n.text('diagnostic.start_metrics'), {
        ...startTransportMetrics, storage_ms: storageMs,
        render_ms: Math.round(nowMs() - renderStarted),
        cartons: Number(session.plannedBoxCount || 0),
        rfids: Number(session.plannedItemCount || 0),
      });
      if (cacheReady && sessionRendered) clearNotice();
      else notice('error.offline_storage', 'warning');
    } catch (error) { explain(error); }
    finally { button.disabled = false; button.textContent = i18n.text('ui.start'); }
  };
  const scanAcknowledgements = new Map();
  let scanLookupSession = null, scanLookupBookings = null, scanLookup = new Map();
  let savedScanSession = null, savedRfids = new Set();
  const pendingRfids = new Map();
  const matchScan = rfid => {
    const session = state.session;
    if (scanLookupSession !== session || scanLookupBookings !== session?.preloadedBookings) {
      scanLookupSession = session; scanLookupBookings = session?.preloadedBookings; scanLookup = new Map();
      for (const booking of scanLookupBookings || []) for (const item of booking.items || []) {
        const key = normalizedRfid(item.rfid);
        if (!key) continue;
        // null marks ambiguous RFID; never silently pick one matching item.
        scanLookup.set(key, scanLookup.has(key) ? null : {booking,item});
      }
    }
    return scanLookup.get(rfid);
  };
  const addScan = async (rfid, sessionId, focusAfter = false, scannedAtUtc = new Date().toISOString()) => {
    if (state.session?.readOnly || !state.session || state.session.sessionId !== sessionId || state.session.sessionStatus !== 'Active'
      || state.completing || state.completionPending) return;
    const lookupRfid = normalizedRfid(rfid);
    if (!lookupRfid) return;
    const match = matchScan(lookupRfid);
    if (match === undefined) return;
    if (match === null) return notice('error.scan_ambiguous_in_plan', 'danger');
    const session = state.session;
    try {
      if (savedScanSession !== session) {
        const scans = await scansForSession();
        if (state.session !== session) return;
        savedRfids = new Set(scans.map(x => normalizedRfid(x.rfid))); savedScanSession = session;
      }
    } catch { return notice('error.offline_storage', 'danger'); }
    if (savedRfids.has(lookupRfid)) return;
    const { booking, item } = match;
    const scan = { bookingId: booking.bookingId, finishedGoodPackDetailId: item.finishedGoodPackDetailId,
      rfid: item.rfid, orderNo: item.orderNo, doNo: item.doNo, dispPackNum: item.dispPackNum, scannedAtUtc };
    try {
      await store.put('scans', { key: `${sessionId}|${lookupRfid}`, sessionId, payload: scan });
      if (savedScanSession === session) savedRfids.add(lookupRfid);
      if (state.session?.sessionId !== sessionId) return;
      clearNotice();
      const input = $('rfid-input');
      if (normalizedRfid(input.value) === lookupRfid) input.value = '';
      const metrics = scanMetrics;
      if (metrics?.session === session) {
        const identity = `${booking.bookingId}|${item.finishedGoodPackDetailId}`;
        if (!metrics.countedIds.has(identity)) {
          metrics.countedIds.add(identity);
          metrics.scanned += 1;
          if (['Y', 'YES', 'TRUE', '1'].includes(normalized(item.isMetalCheck))) metrics.metal += 1;
          const box = metrics.boxes.get(boxKey(booking.bookingId, item));
          if (box && box.scanned < box.total) {
            box.scanned += 1;
            if (box.scanned === box.total) metrics.completedBoxes += 1;
          }
          scheduleScanMetrics();
        }
      }
      if (focusAfter || document.activeElement !== input) focusRfidInput();
    } catch { notice('error.offline_storage', 'danger'); }
  };
  const canCaptureScans = () => !state.session?.readOnly && state.session?.sessionStatus === 'Active' && !state.completing && !state.completionPending && !state.scanPaused && !state.refreshing
    && !$('photo-dialog').open && !$('device-info-modal').open && !$('session-view').hidden && !$('scan-dock').hidden && $('item-detail-modal').hidden;
  const enqueueScan = (rfid, focusAfter = false, sessionId = state.session?.sessionId) => {
    const session = state.session;
    if (!sessionId || session?.sessionId !== sessionId || session.readOnly || session.sessionStatus !== 'Active' || state.completing || state.completionPending) return Promise.resolve();
    const key = normalizedRfid(rfid);
    // Reject unrelated tags before creating any queued work or reading IndexedDB.
    if (!key || matchScan(key) === undefined || (savedScanSession === session && savedRfids.has(key))) return Promise.resolve();
    const pendingKey = sessionId + '|' + key;
    if (pendingRfids.has(pendingKey)) return pendingRfids.get(pendingKey);
    const receivedAt = new Date().toISOString();
    const work = scanQueue.catch(() => {}).then(() => addScan(key, sessionId, focusAfter, receivedAt))
      .finally(() => {pendingRfids.delete(pendingKey);});
    pendingRfids.set(pendingKey, work); scanQueue = work;
    return work;
  };
  const clearScannerCommitTimer = () => {
    if (scannerCommitTimer !== null) window.clearTimeout(scannerCommitTimer);
    scannerCommitTimer = null;
  };
  const resetFocusedRfidKeyBurst = () => {
    lastFocusedRfidKeyAt = 0;
    focusedRfidKeyBurst = 0;
  };
  const commitScannerInput = (focusAfter = false) => {
    clearScannerCommitTimer();
    resetFocusedRfidKeyBurst();
    if (!canCaptureScans()) return;
    const input = $('rfid-input');
    const rfid = input.value;
    if (!normalizedRfid(rfid)) return;
    const sessionId = state.session.sessionId;
    input.value = '';
    void enqueueScan(rfid, focusAfter, sessionId);
    if (focusAfter) queueRfidFocus();
  };
  const resetScannerBuffer = () => {
    clearScannerCommitTimer(); resetFocusedRfidKeyBurst();
    $('rfid-input').value = '';
  };
  const queueScannerCommit = () => {
    clearScannerCommitTimer();
    scannerCommitTimer = window.setTimeout(() => {
      scannerCommitTimer = null;
      commitScannerInput(true);
    }, SCAN_COMMIT_DELAY_MS);
  };
  const appendScannerText = chunk => {
    if (!canCaptureScans()) return;
    const raw = String(chunk || '');
    if (!raw) return;
    const parts = raw.split(/[\r\n\t]/);
    for (let i = 0; i < parts.length; i++) {
      if (parts[i]) $('rfid-input').value = `${$('rfid-input').value || ''}${parts[i]}`;
      if (i < parts.length - 1) commitScannerInput(true);
    }
    if (parts[parts.length - 1]) queueScannerCommit();
  };
  const shouldCaptureScannerKeys = event => {
    return canCaptureScans() && event.target !== $('rfid-input');
  };
  const handleScannerKeyDown = event => {
    if (event.target === $('rfid-input')) {
      if (!canCaptureScans()) return;
      if (event.key === 'Enter' || event.key === 'Tab') {
        event.preventDefault(); event.stopPropagation(); commitScannerInput(true); queueRfidFocus();
      } else if (event.key.length === 1 && !event.ctrlKey && !event.altKey && !event.metaKey && !event.isComposing) {
        const now = performance.now();
        focusedRfidKeyBurst = now - lastFocusedRfidKeyAt <= SCAN_COMMIT_DELAY_MS ? focusedRfidKeyBurst + 1 : 1;
        lastFocusedRfidKeyAt = now;
        if (focusedRfidKeyBurst >= 4) queueScannerCommit();
      } else if (event.key === 'Backspace') {
        focusedRfidKeyBurst = 0; lastFocusedRfidKeyAt = 0;
      }
      return;
    }
    if (!shouldCaptureScannerKeys(event)) return;
    const input = $('rfid-input');
    if (event.key === 'Enter' || event.key === 'Tab') {
      event.preventDefault(); event.stopPropagation(); commitScannerInput(true); queueRfidFocus(); return;
    }
    if (event.key === 'Backspace') {
      if (!input.value) return;
      event.preventDefault(); event.stopPropagation(); input.value = input.value.slice(0, -1); queueScannerCommit(); return;
    }
    if (event.key.length !== 1 || event.ctrlKey || event.altKey || event.metaKey || event.isComposing) return;
    event.preventDefault(); event.stopPropagation(); appendScannerText(event.key);
  };
  const handleScannerBeforeInput = event => {
    if (!canCaptureScans()) return;
    const text = typeof event.data === 'string' ? event.data : '';
    if (event.inputType === 'insertLineBreak') {
      event.preventDefault(); event.stopPropagation(); commitScannerInput(true); queueRfidFocus(); return;
    }
    if (event.target === $('rfid-input')) {
      if (text && /[\r\n\t]/.test(text)) {
        event.preventDefault(); appendScannerText(text);
      }
      return;
    }
    if (!shouldCaptureScannerKeys(event) || !text) return;
    event.preventDefault(); event.stopPropagation(); appendScannerText(text);
  };
  const handleScannerPaste = event => {
    if (!canCaptureScans()) return;
    if (event.target !== $('rfid-input') && !shouldCaptureScannerKeys(event)) return;
    const text = event.clipboardData?.getData('text');
    if (!text) return;
    event.preventDefault();
    if (event.target !== $('rfid-input')) event.stopPropagation();
    appendScannerText(text);
  };
  const auditSessionScans = async () => {
    const session = state.session;
    const planned = new Map();
    for (const booking of session.preloadedBookings || []) for (const item of booking.items || []) {
      planned.set(`${booking.bookingId}|${item.finishedGoodPackDetailId}`, item);
    }
    const seen = new Map(), invalid = [];
    const check = (scan, key = null) => {
      const identity = `${scan?.bookingId || ''}|${scan?.finishedGoodPackDetailId || ''}`;
      const item = planned.get(identity);
      const rfid = normalizedRfid(scan?.rfid);
      let reason = !item || !rfid || normalizedRfid(item.rfid) !== rfid ? 'error.scan_not_in_plan' : null;
      if (!reason && seen.has(rfid) && seen.get(rfid) !== identity) reason = 'error.scan_duplicate';
      if (reason) invalid.push({ key, scan, item, reason });
      else seen.set(rfid, identity);
    };
    for (const scan of session.scannedItems || []) check(scan);
    for (const row of await store.scanRows(session.sessionId)) check(row.payload, row.key);
    return invalid;
  };
  const renderInvalidScans = invalid => {
    const panel = $('completion-invalid-scans');
    panel.hidden = !invalid.length;
    const list = $('completion-invalid-list'); list.replaceChildren();
    if (!invalid.length) return;
    $('completion-invalid-summary').textContent = i18n.text('ui.invalid_scans', { count: formatCount(invalid.length) });
    for (const { scan, item, reason } of invalid) {
      const line = node('li', '', i18n.text('ui.invalid_scan_item', {
        rfid: scan?.rfid || i18n.text('ui.not_available'),
        booking: scan?.bookingId || i18n.text('ui.not_available'),
        box: item?.dispPackNum || scan?.dispPackNum || i18n.text('ui.not_available'),
        reason: i18n.text(reason),
      }));
      list.append(line);
    }
    if (invalid.some(row => !row.key)) list.append(node('li', '', i18n.text('ui.invalid_server_scans')));
    const removable = invalid.filter(row => row.key);
    const hasServer = invalid.some(row => !row.key);
    $('discard-invalid-scans').hidden = !invalid.length;
    $('discard-invalid-scans').onclick = async () => {
      if (!window.confirm(i18n.text('ui.confirm_discard_invalid', { count: formatCount(invalid.length) }))) return;
      try {
        if (removable.length) await store.removeScans(removable.map(row => row.key));
        if (hasServer) {
          const pruned = await api('prune_invalid_scans', { sessionId: state.session.sessionId }, 'POST');
          const planned = new Map((state.session.preloadedBookings || []).flatMap(b =>
            (b.items || []).map(i => [`${b.bookingId}|${i.finishedGoodPackDetailId}`, normalizedRfid(i.rfid)])));
          state.session.scannedItems = (state.session.scannedItems || []).filter(scan =>
            planned.get(`${scan.bookingId}|${scan.finishedGoodPackDetailId}`) === normalizedRfid(scan.rfid));
          state.session.totalScannedCount = pruned.totalScannedCount;
          state.session.metalCheckedCount = pruned.metalCheckedCount;
          await store.put('sessions', state.session);
          scanAcknowledgements.set(state.session.sessionId, new Set(state.session.scannedItems.map(scan =>
            `${scan.bookingId}|${scan.finishedGoodPackDetailId}`)));
        }
        savedScanSession = null;
        renderInvalidScans(await auditSessionScans());
        await renderSession();
      } catch (error) {
        if (error?.code) explain(error); else notice('error.offline_storage', 'danger');
      }
    };
  };
  const beginCompletion = async () => {
    if (state.session?.readOnly || !state.session || state.session.sessionStatus !== 'Active') return;
    if (!navigator.onLine) return notice('ui.network_required', 'warning');
    try {
      await scanQueue;
      const beforeCount = (await scansForSession()).length;
      const pendingRfid = normalizedRfid($('rfid-input').value);
      if (pendingRfid) {
        commitScannerInput();
        await scanQueue;
        const afterPendingScan = await scansForSession();
        if (afterPendingScan.length === beforeCount) return;
      }
      const scans = await scansForSession();
      if (!scans.length) return notice('error.scan_required', 'danger');
      $('completion-vehicle').value = state.session.vehiclePlateNumber || '';
      $('completion-driver').value = state.session.driverFullName || '';
      $('completion-note').value = state.session.note || '';
      state.completing = true;
      state.completionProgress = null;
      renderCompletionProgress();
      lockCompletionNavigation(true);
      show('completion-form', true); show('scan-dock', false); show('scan-dock-spacer', false);
      renderInvalidScans(await auditSessionScans());
      clearNotice(); $('completion-form').scrollIntoView({ block: 'start' });
      ($('completion-vehicle').value ? ($('completion-driver').value ? $('completion-note') : $('completion-driver')) : $('completion-vehicle')).focus();
    } catch {
      state.completing = false;
      lockCompletionNavigation(false);
      show('completion-form', false); show('scan-dock', true); show('scan-dock-spacer', true);
      notice('error.offline_storage', 'danger');
    }
  };
  const cancelCompletion = () => {
    if (state.completionPending) return;
    state.completing = false;
    state.completionProgress = null;
    renderCompletionProgress();
    renderInvalidScans([]);
    lockCompletionNavigation(false);
    show('completion-form', false); show('scan-dock', true); show('scan-dock-spacer', true);
    clearNotice(); focusRfidInput();
  };
  const finishConfirmedSession = async (session, scans) => {
    let cacheReady = true;
    try { await store.clearScans(session.sessionId); } catch { cacheReady = false; }
    try { await store.put('sessions', { ...state.session, ...session, scannedItems: scans }); } catch { cacheReady = false; }
    try { await store.remove('meta', 'currentSession'); } catch { cacheReady = false; }
    state.session = null;
    state.completing = false;
    resetSessionNavigation();
    lockCompletionNavigation(false);
    let homeReady = true;
    try { await loadHome(); } catch { homeReady = false; }
    const message = !homeReady ? 'ui.completed_home_refresh_warning' :
      cacheReady ? 'ui.uploaded_records' : 'ui.uploaded_records_cache_warning';
    notice(message, cacheReady && homeReady ? 'success' : 'warning', {
      uploaded: formatCount(session.totalScannedCount ?? scans.length), total: formatCount(scans.length),
    });
  };
  const complete = async () => {
    if (state.session?.readOnly || !state.completing || state.completionPending || state.session?.sessionStatus !== 'Active') return;
    if (!navigator.onLine) return notice('ui.network_required', 'warning');
    const vehiclePlateNumber = value('completion-vehicle'), driverFullName = value('completion-driver');
    if (!vehiclePlateNumber || !driverFullName) {
      notice('error.session_header', 'danger');
      $(vehiclePlateNumber ? 'completion-driver' : 'completion-vehicle').focus();
      return;
    }
    state.completionPending = true;
    const pendingControls = ['confirm-completion', 'cancel-completion', 'completion-photos'];
    for (const id of pendingControls) $(id).disabled = true;
    let total = 0, uploaded = 0;
    try {
      total = (await scansForSession()).length;
      state.session = await fetchSession(state.session.sessionId);
      if (state.session.sessionStatus === 'Completed') {
        await finishConfirmedSession(state.session, await scansForSession());
        return;
      }
      const invalid = await auditSessionScans();
      renderInvalidScans(invalid);
      if (invalid.length) { state.completionProgress = null; renderCompletionProgress(); return; }
      if (!await window.RfidPhotos.prepareCompletion(state.session.sessionId)) return;
      const scans = await scansForSession();
      total = scans.length;
      const acknowledged = new Set((state.session.scannedItems || []).map(scan =>
        scan.bookingId+'|'+scan.finishedGoodPackDetailId));
      scanAcknowledgements.set(state.session.sessionId, acknowledged);
      const pending = state.session.sessionStatus === 'Completed' ? [] : pendingCompletionScans(scans, state.session, acknowledged);
      uploaded = total - pending.length;
      state.completionProgress = { phase: 'uploading', uploaded, total };
      renderCompletionProgress();
      for (let offset = 0; offset < pending.length; offset += 500) {
        const batch = pending.slice(offset, offset + 500);
        let response;
        try { response = await api('sync_scans', { sessionId: state.session.sessionId, scans: batch }, 'POST'); }
        catch (error) {
          if (error?.code === 'error.session_inactive') break;
          throw error;
        }
        batch.forEach(scan => acknowledged.add(scan.bookingId+'|'+scan.finishedGoodPackDetailId));
        scanAcknowledgements.set(state.session.sessionId, acknowledged);
        uploaded = Math.min(total, Math.max(uploaded + batch.length, Number(response?.syncedCount || 0)));
        state.completionProgress = { phase: 'uploading', uploaded, total };
        renderCompletionProgress();
      }
      state.completionProgress = { phase: 'finalizing', uploaded, total };
      renderCompletionProgress();
      const session = await api('complete', { sessionId: state.session.sessionId, scans: [], compactResult: true,
        vehiclePlateNumber, driverFullName, note: value('completion-note') }, 'POST');
      uploaded = Number(session.totalScannedCount ?? scans.length);
      state.completionProgress = { phase: 'complete', uploaded, total };
      await finishConfirmedSession(session, scans);
    } catch (error) {
      try {
        const session = await fetchSession(state.session.sessionId);
        state.session = session;
        uploaded = Math.max(uploaded, Math.min(total, Number(session.totalScannedCount || 0)));
        if (session.sessionStatus === 'Completed') {
          const scans = await scansForSession();
          await finishConfirmedSession(session, scans);
          return;
        }
      } catch { /* Preserve local scans when the server cannot be reached. */ }
      state.completionProgress = { phase: 'failed', uploaded, total };
      renderCompletionProgress();
      explain(error);
    }
    finally { state.completionPending = false; for (const id of pendingControls) $(id).disabled = false; }
  };
  const deleteSession = async sessionId => {
    if (!sessionId || !window.confirm(i18n.text('ui.confirm_delete'))) return;
    try { await api('delete', { sessionId }, 'POST'); }
    catch (error) { explain(error); return; }
    let cacheError = false;
    try {
      await store.clearScans(sessionId);
      await store.remove('sessions', sessionId);
      if (await store.get('meta', 'currentSession') === sessionId) await store.remove('meta', 'currentSession');
    } catch { cacheError = true; }
    if (state.session?.sessionId === sessionId) { state.session = null; resetSessionNavigation(); }
    await loadHome(); notice(cacheError ? 'error.offline_storage' : 'success.session_deleted', cacheError ? 'danger' : 'success');
  };
  const stopCamera = () => {
    if (state.cameraTimer) clearInterval(state.cameraTimer);
    state.cameraTimer = null;
    if (state.stream) state.stream.getTracks().forEach(track => track.stop());
    state.stream = null; $('qr-video').srcObject = null; show('camera-preview', false);
    $('camera-status').textContent = i18n.text('ui.camera_idle');
  };
  const parseDeviceId = raw => {
    try { const url = new URL(raw); return url.searchParams.get('deviceId') || url.searchParams.get('id') || raw; }
    catch { return raw; }
  };
  const scanQr = async () => {
    if (!window.isSecureContext) return notice('error.camera_secure', 'danger');
    if (!('BarcodeDetector' in window) || !navigator.mediaDevices?.getUserMedia) return notice('error.camera_unsupported', 'danger');
    try {
      const detector = new BarcodeDetector({ formats: ['qr_code'] });
      state.stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } });
      show('camera-preview', true);
      const video = $('qr-video'); video.srcObject = state.stream; await video.play();
      $('camera-status').textContent = i18n.text('ui.camera_scanning');
      state.cameraTimer = setInterval(async () => {
        if (!state.stream || video.readyState < 2) return;
        try { const codes = await detector.detect(video); if (codes.length) { const id = parseDeviceId(codes[0].rawValue); stopCamera(); $('device-id').value = id; await activate(id); } }
        catch { /* Keep the camera open for the next frame. */ }
      }, 500);
    } catch { stopCamera(); notice('error.camera_failed', 'danger'); }
  };
  const selectHomeTab = (name, focus = false) => {
    state.homeTab = name;
    for (const tab of ['active', 'history']) {
      const selected = tab === name;
      const button = $(`home-tab-${tab}`);
      button.setAttribute('aria-selected', String(selected)); button.tabIndex = selected ? 0 : -1;
      show(`home-${tab}-panel`, selected);
      if (selected && focus) button.focus();
    }
  };
  const renderBookings = () => {
    const list = $('booking-chips'); list.replaceChildren();
    $('booking-ids').value = state.bookingIds.join('\n');
    if (!state.bookingIds.length) list.append(node('p', 'rfid-empty', i18n.text('ui.empty_bookings')));
    for (const booking of state.bookingIds) {
      const chip = node('div', 'rfid-booking-chip');
      const remove = node('button', '', '×'); remove.type = 'button';
      remove.setAttribute('aria-label', i18n.text('ui.remove_booking', { booking }));
      remove.onclick = () => { state.bookingIds = state.bookingIds.filter(id => id !== booking); renderBookings(); $('booking-entry').focus(); };
      chip.append(node('span', '', booking), remove); list.append(chip);
    }
  };
  const addBooking = () => {
    const entered = value('booking-entry').split(/[\n,;\s]+/).map(normalized).filter(Boolean);
    state.bookingIds = [...new Set([...state.bookingIds, ...entered])];
    $('booking-entry').value = ''; renderBookings();
  };
  const renderScanMode = () => {
    $('toggle-scan').textContent = i18n.text(state.scanPaused ? 'ui.resume_scan' : 'ui.pause_scan');
    $('toggle-scan').setAttribute('aria-pressed', String(state.scanPaused));
    $('rfid-input').disabled = state.scanPaused || state.refreshing;
    $('box-search').disabled = state.session?.sessionStatus === 'Active' && !state.session?.readOnly && !state.scanPaused;
  };
  const hasCartonMismatch = booking => Number(booking.headerPlannedCartonCount || 0) > 0
    && Number(booking.headerActualCartonCount || 0) !== Number(booking.headerPlannedCartonCount);
  const refreshSession = async ({ automatic = false } = {}) => {
    if (automatic && !state.scanPaused) return;
    if (state.session?.readOnly || state.completing || state.completionPending || state.refreshing || state.refreshRequest || state.session?.sessionStatus !== 'Active') return;
    if (!navigator.onLine) return automatic ? undefined : notice('ui.network_required', 'warning');
    const sessionId = state.session.sessionId;
    const deviceId = state.device?.id;
    const stillCurrent = () => state.session?.sessionId === sessionId && state.device?.id === deviceId
      && state.session.sessionStatus === 'Active' && !state.completing && !state.completionPending;
    state.refreshRequest = true;
    $('refresh-session').disabled = true;
    try {
      for (const booking of [...(state.session.preloadedBookings || [])].filter(b => !automatic || hasCartonMismatch(b))) {
        if (!stillCurrent()) break;
        const result = await api('refresh_optimized', { sessionId, bookingId: booking.bookingId,
          planVersion: booking.planVersion, mode: automatic ? 'light' : 'full' }, 'POST');
        if (!stillCurrent() || result.stale) continue;
        if (!result.booking && !result.patch) continue;
        // Do not interrupt a partially typed RFID, a modal, or a background page.
        // The next check receives a full snapshot if this response was not applied.
        if (document.hidden || $('session-view').hidden || $('rfid-input').value
            || $('photo-dialog').open || $('device-info-modal').open || !$('item-detail-modal').hidden) continue;
        state.refreshing = true; renderScanMode(); lockCompletionNavigation(true);
        try {
          await scanQueue;
          if (!stillCurrent()) continue;
          const current = state.session.preloadedBookings.find(b => b.bookingId === booking.bookingId);
          if (!current || current.planVersion !== result.baseVersion) continue;
          let updated = result.booking;
          if (!updated) {
            const items = new Map((current.items || []).map(i => [i.finishedGoodPackDetailId, i]));
            result.patch.remove.forEach(id => items.delete(id));
            result.patch.upsert.forEach(item => items.set(item.finishedGoodPackDetailId, item));
            updated = { ...result.patch.metadata, items: [...items.values()] };
          }
          const next = { ...state.session,
            preloadedBookings: state.session.preloadedBookings.map(b => b.bookingId === updated.bookingId ? updated : b) };
          next.plannedItemCount = new Set(next.preloadedBookings.flatMap(b =>
            (b.items || []).map(i => `${b.bookingId}|${i.finishedGoodPackDetailId}`))).size;
          next.plannedBoxCount = next.preloadedBookings.reduce((n,b) => n + Number(b.plannedBoxCount || 0), 0);
          next.planningWarnings = next.preloadedBookings.flatMap(b => b.planningWarnings || []);
          const normRfid = typeof normalizedRfid === 'function'
            ? normalizedRfid
            : v => String(v || '').replace(/[\u0000-\u0008\u000A-\u001F\u007F-\u009F]/g, '').trim().slice(0, 200).toUpperCase();
          const validPlan = new Map(next.preloadedBookings.flatMap(b =>
            (b.items || []).map(i => [`${b.bookingId}|${i.finishedGoodPackDetailId}`, normRfid(i.rfid)])));
          if (Array.isArray(next.scannedItems)) {
            next.scannedItems = next.scannedItems.filter(scan =>
              validPlan.get(`${scan.bookingId}|${scan.finishedGoodPackDetailId}`) === normRfid(scan.rfid));
          }
          if (result.prunedCount) {
            next.totalScannedCount = result.totalScannedCount;
            next.metalCheckedCount = result.metalCheckedCount;
          }
          if (typeof store.scanRows === 'function' && typeof store.removeScans === 'function') {
            const localRows = await store.scanRows(sessionId);
            const staleKeys = localRows
              .filter(row => validPlan.get(`${row.payload?.bookingId || ''}|${row.payload?.finishedGoodPackDetailId || ''}`) !== normRfid(row.payload?.rfid))
              .map(row => row.key);
            if (staleKeys.length) await store.removeScans(staleKeys);
          }
          savedScanSession = null;
          if (typeof scanAcknowledgements !== 'undefined' && Array.isArray(next.scannedItems)) {
            scanAcknowledgements.set(sessionId, new Set(next.scannedItems.map(scan =>
              `${scan.bookingId}|${scan.finishedGoodPackDetailId}`)));
          }
          const x = window.scrollX, y = window.scrollY;
          const focus = document.activeElement;
          // Plan and version are committed in a single IndexedDB record/transaction.
          await store.put('sessions', next);
          if (!stillCurrent()) continue;
          state.session = next;
          await renderSession();
          window.scrollTo(x,y);
          if (focus?.isConnected) focus.focus({preventScroll:true});
        } finally {
          state.refreshing = false; renderScanMode();
          focusRfidInput();
          lockCompletionNavigation(state.completing || state.completionPending);
        }
      }
      if (!automatic && stillCurrent()) notice('success.booking_refreshed', 'success');
    } catch (error) {
      if (!automatic) explain(error);
    } finally {
      state.refreshRequest = false;
      $('refresh-session').disabled = state.session?.sessionStatus !== 'Active' || state.completing || state.completionPending;
    }
  };
  const init = async () => {
    expandPageShell();
    i18n.render(); renderNetwork();
    window.RfidPhotos.init({ api, context: () => ({ deviceId: state.device?.id, sessionId: state.session?.sessionId }) });
    window.addEventListener('online', renderNetwork);
    window.addEventListener('offline', renderNetwork);
    window.visualViewport?.addEventListener('resize', onScanViewportResize);
    window.visualViewport?.addEventListener('scroll', positionScanDock);
    positionScanDock();
    document.addEventListener('visibilitychange', () => { if (!document.hidden) queueRfidFocus(); });
    window.addEventListener('focus', () => { scanPointerActive = false; queueRfidFocus(); });
    window.setInterval(() => {
      if (!navigator.onLine || document.hidden || $('session-view').hidden
          || state.session?.readOnly || state.session?.sessionStatus !== 'Active' || state.refreshing || state.refreshRequest
          || !state.scanPaused || state.completing || state.completionPending || $('rfid-input').value
          || $('photo-dialog').open || $('device-info-modal').open || !$('item-detail-modal').hidden) return;
      if ((state.session.preloadedBookings || []).some(hasCartonMismatch)) {
        void refreshSession({ automatic: true });
      }
    }, 60000);
    $('activate-device').onclick = () => activate(value('device-id'));
    $('check-device').onclick = () => activate(value('device-id'));
    $('device-id').onkeydown = event => { if (event.key === 'Enter') activate(value('device-id')); };
    $('scan-qr').onclick = scanQr;
    $('device-settings').onclick = () => {
      resetScannerBuffer();
      if (!state.device) { views('device-view'); $('device-id').focus(); return; }
      $('info-device-id').textContent = state.device.id;
      $('info-device-name').textContent = state.device.deviceName || i18n.text('ui.not_available');
      $('info-company').textContent = state.device.companyName || i18n.text('ui.not_available');
      $('device-info-modal').showModal();
    };
    $('close-device-info').onclick = () => $('device-info-modal').close();
    $('manage-device').onclick = () => {
      $('device-info-modal').close();
      if (!state.returnView) state.returnView = $('session-view').hidden ? 'home-view' : 'session-view';
      $('device-id').value = state.device.id;
      renderDeviceInfo(); clearNotice(); views('device-view');
    };
    $('return-to-app').onclick = async () => {
      const returnView = state.returnView;
      state.returnView = null;
      clearNotice();
      if (returnView === 'session-view' && state.session) { await renderSession(); focusRfidInput(); }
      else await loadHome();
    };
    $('change-device').onclick = async () => { if (!window.confirm(i18n.text('ui.confirm_change_device'))) return; $('device-info-modal').close(); resetScannerBuffer(); stopCamera(); state.returnView = null; state.device = null; state.session = null; resetSessionNavigation(); renderDeviceInfo(); $('device-id').value = ''; await store.remove('meta', 'device'); await store.remove('meta', 'currentSession'); clearNotice(); views('device-view'); };
    $('start-session').onclick = start;
    $('add-booking').onclick = addBooking;
    $('booking-entry').onkeydown = event => { if (event.key === 'Enter') { event.preventDefault(); addBooking(); } };
    for (const button of document.querySelectorAll('[data-home-tab]')) {
      button.onclick = () => selectHomeTab(button.dataset.homeTab);
      button.onkeydown = event => navigateTabsWithKeyboard(event, ['active', 'history'], state.homeTab, selectHomeTab);
    }
    renderBookings();
    $('refresh-active').onclick = loadHome;
    $('refresh-history').onclick = () => loadHistory();
    $('history-from-date').onchange = () => { state.historyFromDate = $('history-from-date').value; loadHistory(); };
    $('history-to-date').onchange = () => { state.historyToDate = $('history-to-date').value; loadHistory(); };
    $('history-clear-filter').onclick = () => {
      state.historyFromDate = ''; state.historyToDate = '';
      $('history-from-date').value = ''; $('history-to-date').value = '';
      loadHistory();
    };
    $('back-home').onclick = async () => { resetScannerBuffer(); state.session = null; resetSessionNavigation(); clearNotice(); await store.remove('meta', 'currentSession'); await loadHome(); };
    $('toggle-scan').onclick = async () => {
      resetScannerBuffer(); state.scanPaused = !state.scanPaused; renderScanMode();
      if (state.scanPaused) { await scanQueue; if (state.scanPaused && state.session?.sessionStatus === 'Active') await renderSession(); }
      else focusRfidInput();
    };
    $('refresh-session').onclick = refreshSession;
    $('theme-toggle').onclick = () => {
      const dark = $('rfid-app').classList.toggle('rfid-dark');
      $('theme-toggle').setAttribute('aria-pressed', String(dark));
      $('theme-toggle').textContent = dark ? '☀' : '☾';
      try { localStorage.setItem('rfid-theme', dark ? 'dark' : 'light'); } catch { /* Theme is optional. */ }
    };
    try { if (localStorage.getItem('rfid-theme') === 'dark') $('theme-toggle').click(); } catch { /* Theme is optional. */ }
    document.addEventListener('keydown', handleScannerKeyDown);
    document.addEventListener('beforeinput', handleScannerBeforeInput);
    document.addEventListener('paste', handleScannerPaste);
    document.addEventListener('pointerdown', event => {
      if (canFocusRfid() && event.target !== $('rfid-input')) scanPointerActive = true;
    }, true);
    const releaseScanPointer = () => { scanPointerActive = false; queueRfidFocus(); };
    document.addEventListener('pointerup', releaseScanPointer, true);
    document.addEventListener('pointercancel', releaseScanPointer, true);
    document.addEventListener('focusin', event => { if (event.target !== $('rfid-input')) queueRfidFocus(); });
    // A deliberate tap permits manual entry; automatic hardware focus keeps the keyboard hidden.
    $('rfid-input').addEventListener('pointerdown', () => { manualScanScrollY = window.scrollY; $('rfid-input').inputMode = 'text'; });
    $('rfid-input').addEventListener('blur', () => {
      $('rfid-input').inputMode = 'none'; manualScanScrollY = null;
      queueRfidFocus();
    });
    $('complete-session').onclick = beginCompletion;
    $('cancel-completion').onclick = cancelCompletion; $('confirm-completion').onclick = complete;
    for (const button of document.querySelectorAll('[data-session-tab]')) {
      button.onclick = () => { state.boxScope = null; selectSessionTab(button.dataset.sessionTab); };
      button.onkeydown = event => navigateTabsWithKeyboard(event, SESSION_TABS, button.dataset.sessionTab, selectSessionTab);
    }
    for (const button of document.querySelectorAll('[data-box-filter]')) {
      button.onclick = () => selectBoxFilter(button.dataset.boxFilter);
      button.onkeydown = event => navigateTabsWithKeyboard(event, BOX_FILTERS, button.dataset.boxFilter, selectBoxFilter);
    }
    $('box-search').oninput = () => { state.boxSearch = value('box-search').toLocaleLowerCase(); renderBoxList(); };
    $('clear-box-search').onclick = () => { $('box-search').value = ''; state.boxSearch = ''; state.boxScope = null; renderBoxList(); $('box-search').focus(); };
    $('close-item-detail').onclick = closeItemDetail;
    $('item-detail-modal').onclick = event => { if (event.target === $('item-detail-modal')) closeItemDetail(); };
    $('item-detail-modal').onkeydown = event => {
      if (event.key === 'Escape') { event.preventDefault(); closeItemDetail(); }
      else if (event.key === 'Tab') { event.preventDefault(); $('close-item-detail').focus(); }
    };
    try {
      state.device = await store.get('meta', 'device');
      renderDeviceInfo();
      if (state.device) {
        if (navigator.onLine) state.device = await api('device_check');
        const current = await store.get('meta', 'currentSession');
        if (current) await openSession(current); else await loadHome();
      } else views('device-view');
    } catch (error) { state.device = null; views('device-view'); explain(error); }
    if ('serviceWorker' in navigator && window.isSecureContext) {
      navigator.serviceWorker.register('/finished-good-pack-rfid-scan-sw.js', {updateViaCache: 'none'}).then(() => navigator.serviceWorker.ready).then(registration => {
        const assets = [...document.querySelectorAll('link[rel="stylesheet"], script[src]')].map(el => el.href || el.src);
        registration.active?.postMessage({ type: 'CACHE_SHELL', assets });
      }).catch(() => {});
    }
  };
  window.RfidPrepareUpdate = async () => {
    await scanQueue;
    return !state.completing && !state.completionPending && !state.refreshRequest
      && !$('start-session').disabled && !$('photo-dialog').open
      && !state.bookingIds.length && !value('booking-entry');
  };
  document.addEventListener('DOMContentLoaded', init);
})();
