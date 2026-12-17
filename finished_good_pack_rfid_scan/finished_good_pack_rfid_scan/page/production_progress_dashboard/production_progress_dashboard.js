frappe.pages['production-progress-dashboard'].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({
        parent: wrapper,
        title: __('Tiến độ sản xuất và xuất hàng'),
        single_column: true
    });
    injectStyles();

    const state = { page: 1, expandedCompanies: new Set(), expandedProducts: new Set(), detailCache: {} };
    const filters = {};
    [
        { fieldname: 'company', label: __('Công ty'), fieldtype: 'Link', options: 'Company' },
        { fieldname: 'product_code', label: __('Mã hàng'), fieldtype: 'Data' },
        { fieldname: 'market_code', label: __('Thị trường'), fieldtype: 'Data' }
    ].forEach((field) => {
        filters[field.fieldname] = page.add_field(field);
    });

    page.set_primary_action(__('Xem báo cáo'), () => datesReady.then(() =>
        page.main.find('.fg-date-filters')[0].requestSubmit()));
    page.main.html(`
        <div class="fg-progress-root">
            <form class="fg-date-filters" aria-label="${frappe.utils.escape_html(__('Lọc theo ngày đóng thùng'))}">
                <div class="fg-date-from"></div>
                <div class="fg-date-to"></div>
                <label>${__('Đơn vị')}
                    <select class="fg-unit form-control" aria-label="${frappe.utils.escape_html(__('Đơn vị'))}">
                        <option value="carton">${__('Thùng')}</option>
                        <option value="piece">${__('Cái')}</option>
                    </select>
                </label>
                <button class="btn btn-primary" type="submit">${__('Áp dụng')}</button>
            </form>
            <div class="fg-process-card"></div>
            <div class="fg-company-card"></div>
            <div class="fg-progress-pager mt-3"></div>
        </div>
    `);
    const dates = {};
    const datesReady = Promise.all([
        { fieldname: 'from_date', label: __('Từ ngày'), selector: '.fg-date-from', value: frappe.datetime.month_start() },
        { fieldname: 'to_date', label: __('Đến ngày'), selector: '.fg-date-to', value: frappe.datetime.get_today() }
    ].map(({ fieldname, label, selector, value }) => {
        dates[fieldname] = frappe.ui.form.make_control({
            parent: page.main.find(selector)[0],
            df: { fieldtype: 'Date', fieldname, label, reqd: 1 },
            render_input: true
        });
        return dates[fieldname].set_value(value);
    }));
    page.main.find('.fg-unit').on('change', () => datesReady.then(() =>
        page.main.find('.fg-date-filters')[0].requestSubmit()));
    page.main.find('.fg-date-filters').on('submit', function (event) {
        event.preventDefault();
        const start = dates.from_date.get_value();
        const end = dates.to_date.get_value();
        const days = Math.round((Date.parse(end) - Date.parse(start)) / 86400000);
        if (!Number.isFinite(days) || days < 0 || days > 365) {
            frappe.msgprint(__('Chọn khoảng ngày hợp lệ, tối đa 366 ngày.'));
            return;
        }
        load(1);
    });

    const STATIONS = [
        { key: 'packedQty', title: __('Đã đóng thùng'), shortTitle: __('Đóng thùng'), sub: '' },
        { key: 'preloadingQty', title: __('Pre-loading'), shortTitle: __('Barcode'), sub: __('(scan barcode)') },
        { key: 'rfidQty', title: __('Đã quét RFID'), shortTitle: __('RFID'), sub: '' },
        { key: 'shippedQty', title: __('Đã xuất'), shortTitle: __('Đã xuất'), sub: __('(Shipped)') }
    ];

    function filterArgs(pageNumber) {
        return {
            page: pageNumber,
            from_date: dates.from_date.get_value(),
            to_date: dates.to_date.get_value(),
            unit: page.main.find('.fg-unit').val(),
            company: filters.company.get_value() || undefined,
            product_code: filters.product_code.get_value() || undefined,
            market_code: filters.market_code.get_value() || undefined
        };
    }

    function load(pageNumber) {
        state.detailCache = {};
        state.expandedProducts.clear();
        frappe.call({
            method: 'finished_good_pack_rfid_scan.production_progress.progress',
            args: filterArgs(pageNumber),
            type: 'GET',
            freeze: true,
            callback({ message }) {
                if (!message) return;
                state.page = message.page;
                render(message);
            }
        });
    }

    function fmtNum(value) {
        return Number(value || 0).toLocaleString('vi-VN');
    }

    function pct(value, base) {
        if (!base || base <= 0) return 0;
        return Math.max(0, Math.min(100, (Number(value || 0) / Number(base)) * 100));
    }

    function fmtPct(ratio) {
        if (!ratio) return '0%';
        const rounded = Math.round(ratio * 10) / 10;
        return Number.isInteger(rounded) ? `${rounded}%` : `${rounded.toLocaleString('vi-VN', { minimumFractionDigits: 1, maximumFractionDigits: 1 })}%`;
    }

    function bigRingSvg(ratio) {
        const r = 36;
        const c = 2 * Math.PI * r;
        const dash = (ratio / 100) * c;
        const stroke = ratio > 0 ? '#2f66c8' : '#d5d8de';
        return `<svg class="fg-ring-lg" viewBox="0 0 88 88" aria-hidden="true">
            <circle cx="44" cy="44" r="${r}" fill="none" stroke="#dde0e6" stroke-width="8"></circle>
            <circle cx="44" cy="44" r="${r}" fill="none" stroke="${stroke}" stroke-width="8"
                stroke-dasharray="${dash.toFixed(2)} ${c.toFixed(2)}" transform="rotate(-90 44 44)"></circle>
            <text x="44" y="48" text-anchor="middle" class="fg-ring-lg-text">${frappe.utils.escape_html(fmtPct(ratio))}</text>
        </svg>`;
    }

    function miniRingSvg(ratio) {
        const r = 11;
        const c = 2 * Math.PI * r;
        const dash = (ratio / 100) * c;
        const stroke = ratio > 0 ? '#2f66c8' : '#d5d8de';
        return `<svg class="fg-ring-sm" viewBox="0 0 30 30" aria-hidden="true">
            <circle cx="15" cy="15" r="${r}" fill="none" stroke="#dde0e6" stroke-width="4.5"></circle>
            <circle cx="15" cy="15" r="${r}" fill="none" stroke="${stroke}" stroke-width="4.5"
                stroke-dasharray="${dash.toFixed(2)} ${c.toFixed(2)}" transform="rotate(-90 15 15)"></circle>
        </svg>`;
    }

    function renderSummary(result) {
        const s = result.summary || {};
        const base = s.packedQty || 0;
        const steps = STATIONS.map((st, idx) => {
            const val = s[st.key] || 0;
            const ratio = idx === 0 && base > 0 ? 100 : pct(val, base);
            const sub = st.sub ? `<div class="fg-step-sub">${frappe.utils.escape_html(st.sub)}</div>` : '<div class="fg-step-sub">&nbsp;</div>';
            const arrow = idx < STATIONS.length - 1 ? '<div class="fg-step-arrow" aria-hidden="true"><span>&#8594;</span></div>' : '';
            return `<div class="fg-step-item">
                <div class="fg-step-title">${frappe.utils.escape_html(st.title)}</div>
                ${sub}
                <div class="fg-ring-box">${bigRingSvg(ratio)}</div>
                <div class="fg-step-val">${frappe.utils.escape_html(fmtNum(val))}</div>
            </div>${arrow}`;
        }).join('');
        page.main.find('.fg-process-card').html(`<div class="fg-process-flow">${steps}</div>`);
    }

    function groupCompanies(items) {
        const map = new Map();
        items.forEach((item) => {
            if (!map.has(item.company)) {
                map.set(item.company, {
                    company: item.company,
                    companyName: item.companyName || item.company,
                    packedQty: 0, preloadingQty: 0, rfidQty: 0, shippedQty: 0,
                    products: []
                });
            }
            const grp = map.get(item.company);
            grp.packedQty += item.packedQty || 0;
            grp.preloadingQty += item.preloadingQty || 0;
            grp.rfidQty += item.rfidQty || 0;
            grp.shippedQty += item.shippedQty || 0;
            grp.products.push(item);
        });
        const list = Array.from(map.values());
        list.sort((a, b) => a.companyName.localeCompare(b.companyName, 'vi'));
        list.forEach((c) => c.products.sort((a, b) => a.productCode.localeCompare(b.productCode, 'vi')));
        return list;
    }

    function processCells(row, base) {
        return `<div class="fg-row-track">
            ${STATIONS.map((st, idx) => {
                const val = row[st.key] || 0;
                const ratio = idx === 0 && base > 0 ? 100 : pct(val, base);
                const zeroCls = val === 0 ? 'is-zero' : '';
                return `<div class="fg-row-stage">
                    <div class="fg-mini-wrap">${miniRingSvg(ratio)}</div>
                    <div class="fg-row-num ${zeroCls}">${frappe.utils.escape_html(fmtNum(val))}</div>
                </div>`;
            }).join('')}
        </div>`;
    }

    function detailKey(company, productCode) {
        return `${company}\x1f${productCode}`;
    }

    function renderDetailBox(company, productCode) {
        const key = detailKey(company, productCode);
        const cached = state.detailCache[key];
        if (!cached || cached.loading) {
            return `<div class="fg-detail-wrap text-muted">${__('Đang tải chi tiết thị trường, màu, size...')}</div>`;
        }
        if (!cached.items.length) {
            return `<div class="fg-detail-wrap text-muted">${__('Không có dữ liệu chi tiết.')}</div>`;
        }
        const rows = cached.items.map((d) => {
            const colorText = [d.colorCode, d.colorName].filter(Boolean).join(' - ') || '-';
            const sizeText = [d.sizeCode, d.sizeName].filter(Boolean).join(' - ') || '-';
            return `<tr>
                <td>${frappe.utils.escape_html(d.marketCode || '-')}</td>
                <td>${frappe.utils.escape_html(colorText)}</td>
                <td>${frappe.utils.escape_html(sizeText)}</td>
                <td class="text-right">${frappe.utils.escape_html(fmtNum(d.packedQty))}</td>
                <td class="text-right">${frappe.utils.escape_html(fmtNum(d.preloadingQty))}</td>
                <td class="text-right">${frappe.utils.escape_html(fmtNum(d.rfidQty))}</td>
                <td class="text-right">${frappe.utils.escape_html(fmtNum(d.shippedQty))}</td>
            </tr>`;
        }).join('');
        return `<div class="fg-detail-wrap">
            <table class="table table-sm table-bordered fg-detail-table mb-0">
                <thead>
                    <tr>
                        <th>${__('Thị trường')}</th>
                        <th>${__('Màu')}</th>
                        <th>${__('Size')}</th>
                        <th class="text-right">${__('Đóng thùng')}</th>
                        <th class="text-right">${__('Barcode')}</th>
                        <th class="text-right">${__('RFID')}</th>
                        <th class="text-right">${__('Đã xuất')}</th>
                    </tr>
                </thead>
                <tbody>${rows}</tbody>
            </table>
        </div>`;
    }

    function renderCompanies(result) {
        const $card = page.main.find('.fg-company-card');
        if (!result.items.length) {
            $card.html(`<div class="text-muted py-4 text-center">${__('Không có dữ liệu trong khoảng ngày này.')}</div>`);
            return;
        }
        const companies = groupCompanies(result.items);
        if (companies.length === 1 && state.expandedCompanies.size === 0) {
            state.expandedCompanies.add(companies[0].company);
        }
        const head = `<div class="fg-list-title">${__('Chi tiết theo công ty')}</div>
            <div class="fg-list-head">
                <div class="fg-col-name">${__('Công ty')}</div>
                <div class="fg-col-stages">${STATIONS.map((s) => `<div>${frappe.utils.escape_html(s.shortTitle)}</div>`).join('')}</div>
            </div>`;
        const body = companies.map((c) => {
            const expanded = state.expandedCompanies.has(c.company);
            const productsHtml = expanded ? c.products.map((p) => {
                const pKey = detailKey(c.company, p.productCode);
                const pExpanded = state.expandedProducts.has(pKey);
                const detailHtml = pExpanded ? renderDetailBox(c.company, p.productCode) : '';
                return `<div class="fg-product-block">
                    <div class="fg-row fg-product-row" data-company="${frappe.utils.escape_html(c.company)}" data-product="${frappe.utils.escape_html(p.productCode)}">
                        <div class="fg-col-name">
                            <span class="fg-chevron">${pExpanded ? '&#9662;' : '&#9656;'}</span>
                            <span class="fg-product-code">${frappe.utils.escape_html(p.productCode)}</span>
                            <span class="fg-count-hint">${__('Chi tiết thị trường / màu / size')}</span>
                        </div>
                        ${processCells(p, p.packedQty)}
                    </div>
                    ${detailHtml}
                </div>`;
            }).join('') : '';

            return `<div class="fg-company-block">
                <div class="fg-row fg-company-row" data-company="${frappe.utils.escape_html(c.company)}">
                    <div class="fg-col-name">
                        <span class="fg-chevron">${expanded ? '&#9662;' : '&#9656;'}</span>
                        <span class="fg-company-name">${frappe.utils.escape_html(c.companyName)}</span>
                        <span class="fg-count-hint">${c.products.length} ${__('mã hàng')}</span>
                    </div>
                    ${processCells(c, c.packedQty)}
                </div>
                ${productsHtml}
            </div>`;
        }).join('');
        $card.html(head + body);
        bindRowEvents(result);
    }

    function bindRowEvents(result) {
        page.main.find('.fg-company-row').off('click').on('click', function () {
            const company = $(this).attr('data-company');
            if (state.expandedCompanies.has(company)) {
                state.expandedCompanies.delete(company);
            } else {
                state.expandedCompanies.add(company);
            }
            renderCompanies(result);
        });
        page.main.find('.fg-product-row').off('click').on('click', function (e) {
            e.stopPropagation();
            const company = $(this).attr('data-company');
            const productCode = $(this).attr('data-product');
            const key = detailKey(company, productCode);
            if (state.expandedProducts.has(key)) {
                state.expandedProducts.delete(key);
                renderCompanies(result);
                return;
            }
            state.expandedProducts.add(key);
            if (state.detailCache[key] && !state.detailCache[key].loading) {
                renderCompanies(result);
                return;
            }
            state.detailCache[key] = { loading: true, items: [] };
            renderCompanies(result);
            frappe.call({
                method: 'finished_good_pack_rfid_scan.production_progress.product_details',
                args: {
                    company,
                    product_code: productCode,
                    from_date: result.fromDate,
                    to_date: result.toDate,
                    market_code: filters.market_code.get_value() || undefined,
                    unit: result.unit
                },
                type: 'GET',
                callback({ message }) {
                    state.detailCache[key] = { loading: false, items: (message && message.items) || [] };
                    renderCompanies(result);
                },
                error() {
                    state.detailCache[key] = { loading: false, items: [] };
                    renderCompanies(result);
                }
            });
        });
    }

    function render(result) {
        renderSummary(result);
        renderCompanies(result);
        const $pager = page.main.find('.fg-progress-pager').empty();
        if (result.page > 1) {
            $('<button class="btn btn-default btn-sm mr-2">').text(__('Trước')).appendTo($pager).on('click', () => load(result.page - 1));
        }
        if (result.page * result.pageSize < result.total) {
            $('<button class="btn btn-default btn-sm">').text(__('Tiếp')).appendTo($pager).on('click', () => load(result.page + 1));
        }
    }

    function injectStyles() {
        if (document.getElementById('fg-progress-dashboard-style')) return;
        const style = document.createElement('style');
        style.id = 'fg-progress-dashboard-style';
        style.textContent = `
            .fg-progress-root { display: flex; flex-direction: column; gap: 16px; }
            .fg-date-filters { display: flex; flex-wrap: wrap; align-items: flex-end; gap: 12px; }
            .fg-date-from, .fg-date-to { flex: 0 1 215px; min-width: 165px; }
            .fg-date-filters .frappe-control { width: 100%; }
            .fg-date-filters .frappe-control .form-group { margin: 0; }
            .fg-date-filters .frappe-control .clearfix { min-height: 20px; }
            .fg-date-filters > label { display: flex; flex: 0 1 110px; flex-direction: column; gap: 4px; margin: 0; font-weight: 500; }
            .fg-date-filters select { min-width: 110px; }
            .fg-date-filters button { align-self: flex-end; }
            .fg-process-card, .fg-company-card {
                background: var(--card-bg, #fff); border: 1px solid var(--border-color, #e2e8f0);
                border-radius: 10px; padding: 18px 20px;
            }
            .fg-process-flow { display: flex; align-items: center; justify-content: space-between; gap: 4px; overflow-x: auto; padding: 4px 0; }
            .fg-step-item { flex: 1 1 0; min-width: 120px; text-align: center; }
            .fg-step-title { font-weight: 600; font-size: 14px; color: var(--text-color, #1f2937); }
            .fg-step-sub { font-size: 12px; color: var(--text-muted, #6b7280); margin-bottom: 8px; }
            .fg-ring-box { display: inline-flex; align-items: center; justify-content: center; }
            .fg-ring-lg { width: 88px; height: 88px; }
            .fg-ring-lg-text { font-size: 16px; font-weight: 600; fill: #1f2937; }
            .fg-step-val { margin-top: 8px; font-size: 24px; font-weight: 700; color: var(--text-color, #111827); }
            .fg-step-arrow { flex: 0 0 36px; display: flex; align-items: center; justify-content: center; color: #9ca3af; font-size: 18px; position: relative; top: 8px; }
            .fg-step-arrow::before { content: ""; position: absolute; left: 0; right: 0; top: 50%; border-top: 1px solid #cbd5e1; z-index: 0; }
            .fg-step-arrow span { background: var(--card-bg, #fff); padding: 0 4px; position: relative; z-index: 1; }
            .fg-list-title { font-size: 16px; font-weight: 600; margin-bottom: 12px; color: var(--text-color, #111827); }
            .fg-list-head, .fg-row { display: grid; grid-template-columns: minmax(220px, 1.6fr) 3fr; align-items: center; gap: 12px; }
            .fg-list-head { padding: 8px 10px; border-bottom: 1px solid var(--border-color, #e5e7eb); font-size: 12px; color: var(--text-muted, #6b7280); font-weight: 600; }
            .fg-col-stages, .fg-row-track { display: grid; grid-template-columns: repeat(4, 1fr); text-align: center; align-items: center; position: relative; }
            .fg-row-track::before { content: ""; position: absolute; left: 12.5%; right: 12.5%; top: 15px; border-top: 1px solid #cbd5e1; z-index: 0; }
            .fg-row { padding: 12px 10px; border-bottom: 1px solid var(--border-color, #f1f5f9); cursor: pointer; }
            .fg-company-row:hover { background: var(--bg-light-gray, #f8fafc); }
            .fg-product-row { padding-left: 28px; background: #fafbfc; }
            .fg-product-row:hover { background: #f1f5f9; }
            .fg-col-name { display: flex; align-items: center; gap: 8px; min-width: 0; }
            .fg-chevron { color: #6b7280; width: 12px; flex: 0 0 12px; }
            .fg-company-name, .fg-product-code { font-weight: 600; color: var(--text-color, #111827); }
            .fg-count-hint { font-size: 12px; color: var(--text-muted, #6b7280); white-space: nowrap; }
            .fg-row-stage { position: relative; z-index: 1; display: flex; flex-direction: column; align-items: center; gap: 4px; }
            .fg-mini-wrap { background: var(--card-bg, #fff); border-radius: 999px; display: inline-flex; padding: 1px; }
            .fg-product-row .fg-mini-wrap { background: #fafbfc; }
            .fg-ring-sm { width: 30px; height: 30px; }
            .fg-row-num { font-weight: 600; font-size: 13px; color: var(--text-color, #111827); }
            .fg-row-num.is-zero { color: #9ca3af; font-weight: 500; }
            .fg-detail-wrap { padding: 10px 14px 14px 48px; background: #f8fafc; border-bottom: 1px solid #e5e7eb; }
            .fg-detail-table th, .fg-detail-table td { font-size: 12px; background: #fff; }
        `;
        document.head.appendChild(style);
    }

    datesReady.then(() => load(1));
};
