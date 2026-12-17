frappe.pages['production-progress-dashboard'].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({
        parent: wrapper,
        title: __('Tiến độ sản xuất và xuất hàng'),
        single_column: true
    });
    const state = { page: 1 };
    const fields = [
        { fieldname: 'from_date', label: __('Từ ngày'), fieldtype: 'Date', default: frappe.datetime.month_start() },
        { fieldname: 'to_date', label: __('Đến ngày'), fieldtype: 'Date', default: frappe.datetime.get_today() },
        { fieldname: 'company', label: __('Công ty'), fieldtype: 'Link', options: 'Company' },
        { fieldname: 'product_code', label: __('Mã hàng'), fieldtype: 'Data' },
        { fieldname: 'market_code', label: __('Thị trường'), fieldtype: 'Data' }
    ];
    const filters = {};
    fields.forEach((field) => {
        filters[field.fieldname] = page.add_field(field);
    });
    page.set_primary_action(__('Xem báo cáo'), () => load(1), 'refresh');
    page.main.html('<div class="progress-summary text-muted mb-3"></div><div class="progress-table"></div><div class="progress-pager mt-3"></div>');
    page.add_inner_button(__('Làm mới'), () => load(state.page), 'refresh');

    function load(page_number) {
        const args = { page: page_number };
        fields.forEach(({ fieldname }) => {
            args[fieldname] = filters[fieldname].get_value() || undefined;
        });
        frappe.call({
            method: 'finished_good_pack_rfid_scan.production_progress.progress',
            args,
            type: 'GET',
            freeze: true,
            callback({ message }) {
                if (!message) return;
                state.page = message.page;
                render(message);
            }
        });
    }

    function render(result) {
        const $summary = page.main.find('.progress-summary');
        const $table = page.main.find('.progress-table');
        const $pager = page.main.find('.progress-pager');
        $summary.text(__('Thùng đóng từ {0} đến {1} · {2} nhóm · Pre-loading: số actual loaded theo lượt scan barcode lên container · RFID: phiên quét đã hoàn tất trên Frappe · Đã xuất: trạng thái Shipped của SQL Server.', [
            result.fromDate, result.toDate, result.total
        ]));
        if (!result.items.length) {
            $table.html(`<div class="text-muted py-4 text-center">${__('Không có dữ liệu trong khoảng ngày này.')}</div>`);
        } else {
            const numericKeys = new Set(['packedQty', 'preloadingQty', 'rfidQty', 'shippedQty']);
            const columns = [
                ['company', __('Công ty')],
                ['productCode', __('Mã hàng')],
                ['marketCode', __('Thị trường')],
                ['packedQty', __('Đã đóng thùng')],
                ['preloadingQty', __('Pre-loading (scan barcode)')],
                ['rfidQty', __('Đã quét RFID')],
                ['shippedQty', __('Đã xuất (Shipped)')]
            ];
            const head = columns.map(([key, label]) => (
                `<th class="${numericKeys.has(key) ? 'text-right' : ''}">${frappe.utils.escape_html(label)}</th>`
            )).join('');
            const body = result.items.map((row) => `<tr>${columns.map(([key]) => {
                const raw = row[key];
                const text = numericKeys.has(key) ? Number(raw || 0).toLocaleString('en-US') : String(raw || '');
                return `<td class="${numericKeys.has(key) ? 'text-right' : ''}">${frappe.utils.escape_html(text)}</td>`;
            }).join('')}</tr>`).join('');
            $table.html(`<div class="table-responsive"><table class="table table-bordered table-hover"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`);
        }
        $pager.empty();
        if (result.page > 1) {
            $('<button class="btn btn-default btn-sm mr-2">').text(__('Trước')).appendTo($pager).on('click', () => load(result.page - 1));
        }
        if (result.page * result.pageSize < result.total) {
            $('<button class="btn btn-default btn-sm">').text(__('Tiếp')).appendTo($pager).on('click', () => load(result.page + 1));
        }
    }

    load(1);
};
