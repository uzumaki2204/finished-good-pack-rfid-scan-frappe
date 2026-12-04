(() => {
  'use strict';
  const catalog = {
    vi: {
      pending:'Chưa đồng bộ dữ liệu scan', print:'In / Lưu PDF', refresh:'Làm mới', view:'Xem phiên', back:'Tổng quan',
      choice:'Vui lòng chọn một mã trong danh sách.', loadError:'Không thể tải báo cáo. Vui lòng thử lại.',
      company:'Công ty', status:'Trạng thái', completed:'Đã hoàn thành', active:'Đang scan', vehicle:'Biển số xe',
      driver:'Tài xế', note:'Ghi chú', started:'Bắt đầu', finished:'Hoàn thành', scannedItems:'Hàng scan',
      plannedItems:'Hàng kế hoạch', metal:'Rà kim', scannedBoxes:'Thùng scan', plannedBoxes:'Thùng kế hoạch',
      device:'Thiết bị', sessionId:'Mã phiên', item:'Mã hàng', marketCode:'Mã thị trường', marketName:'Thị trường',
      colorCode:'Mã màu', colorName:'Tên màu', sizeCode:'Mã size', sizeName:'Tên size', box:'Số thùng',
      boxCode:'Code thùng', scannedAt:'Thời gian scan', details:'Chi tiết', empty:'Không có dữ liệu.',
      previous:'Trang trước', next:'Trang sau', pages:'{total} dòng · Trang {page}/{pages}',
      overviewTitle:'BÁO CÁO TỔNG QUAN SCAN RFID LOAD CONT', detailTitle:'BÁO CÁO CHI TIẾT SCAN RFID LOAD CONT',
      search:'Gõ để tìm {label}', from:'Từ ngày', to:'Đến ngày', allCompany:'Tất cả công ty',
      allDevice:'Tất cả thiết bị', allStatus:'Tất cả trạng thái', allBooking:'Tất cả Booking', allPo:'Tất cả PO',
      all:'Tất cả', retry:'Thử lại', dataError:'Không thể tải dữ liệu. Vui lòng kiểm tra quyền truy cập hoặc thử lại.',
      loading:'Đang tải báo cáo…', datesInvalid:'Vui lòng chọn khoảng ngày hợp lệ.', detailLoading:'Đang tải chi tiết…',
      sessionDetail:'CHI TIẾT PHIÊN', session:'Phiên quét', plannedCount:'Kế hoạch: {count} hàng',
      plannedBoxesCount:'Kế hoạch: {count} thùng', savedOnServer:'Dữ liệu đã lưu trên máy chủ',
      shipmentInfo:'Thông tin chuyến hàng', sessionInfo:'Thông tin phiên quét', photos:'Hình ảnh',
      activeNotice:'Phiên đang scan. Hiển thị các lượt đã đồng bộ lên máy chủ; lượt quét khi mất mạng sẽ được gửi khi có mạng trở lại.',
      detailCount:'Chi tiết RFID · {count} dòng', pageSize:'Số dòng mỗi trang', checked:'Đã rà kim', unchecked:'Chưa rà kim',
      filter:'Lọc', clearFilter:'Xóa lọc', emptyFiltered:'Không có RFID phù hợp với bộ lọc.',
      emptyCompleted:'Phiên này chưa có dữ liệu RFID.', emptyActive:'Phiên đang scan — chưa có chi tiết RFID trên máy chủ.',
      close:'Đóng', imageError:'Không thể tải ảnh. Ảnh có thể đã bị xóa hoặc quyền truy cập đã thay đổi.',
      imageLoading:'Đang tải ảnh…', imageFailed:'Không tải được ảnh', imageEmpty:'Chưa có ảnh.', imageMore:'Tải thêm ảnh',
      optionsError:'Không tải được bộ lọc công ty/thiết bị. Hãy tải lại trang và kiểm tra quyền báo cáo.',
      exportQueued:'Đã đưa báo cáo vào hàng đợi tạo PDF.', exportRunning:'Đang tạo PDF…',
      exportReady:'PDF đã sẵn sàng.', exportDownload:'Tải PDF', exportFailed:'Không thể tạo PDF. Vui lòng thử lại.',
      exportStatusError:'Không thể kiểm tra trạng thái PDF. Vui lòng thử lại.',
    },
    en: {
      pending:'Scans not yet synchronized', print:'Print / Save PDF', refresh:'Refresh', view:'View session', back:'Overview',
      choice:'Please choose a code from the list.', loadError:'Could not load the report. Try again.',
      company:'Company', status:'Status', completed:'Completed', active:'Scanning', vehicle:'Vehicle plate',
      driver:'Driver', note:'Note', started:'Started', finished:'Completed at', scannedItems:'Scanned items',
      plannedItems:'Planned items', metal:'Metal check', scannedBoxes:'Scanned boxes', plannedBoxes:'Planned boxes',
      device:'Device', sessionId:'Session ID', item:'Item', marketCode:'Market code', marketName:'Market',
      colorCode:'Color code', colorName:'Color', sizeCode:'Size code', sizeName:'Size', box:'Box number',
      boxCode:'Box code', scannedAt:'Scanned at', details:'Details', empty:'No data.',
      previous:'Previous page', next:'Next page', pages:'{total} rows · Page {page}/{pages}',
      overviewTitle:'RFID LOAD CONT SUMMARY REPORT', detailTitle:'RFID LOAD CONT DETAIL REPORT',
      search:'Search {label}', from:'From date', to:'To date', allCompany:'All companies',
      allDevice:'All devices', allStatus:'All statuses', allBooking:'All bookings', allPo:'All POs',
      all:'All', retry:'Retry', dataError:'Could not load data. Check access or try again.',
      loading:'Loading report…', datesInvalid:'Select a valid date range.', detailLoading:'Loading details…',
      sessionDetail:'SESSION DETAILS', session:'Scan session', plannedCount:'Plan: {count} items',
      plannedBoxesCount:'Plan: {count} boxes', savedOnServer:'Data saved on the server',
      shipmentInfo:'Shipment information', sessionInfo:'Session information', photos:'Photos',
      activeNotice:'This session is still scanning. Only scans saved on the server are shown.',
      detailCount:'RFID details · {count} rows', pageSize:'Rows per page', checked:'Metal checked', unchecked:'Not metal checked',
      filter:'Filter', clearFilter:'Clear filters', emptyFiltered:'No RFIDs match the filters.',
      emptyCompleted:'This session has no RFID data.', emptyActive:'This session has no scans saved on the server yet.',
      close:'Close', imageError:'Could not load the image. It may have been deleted or access changed.',
      imageLoading:'Loading photos…', imageFailed:'Could not load image', imageEmpty:'No photos.', imageMore:'Load more photos',
      optionsError:'Could not load report filters. Reload the page and check your access.',
      exportQueued:'PDF generation queued.', exportRunning:'Generating PDF…', exportReady:'PDF is ready.',
      exportDownload:'Download PDF', exportFailed:'Could not generate PDF. Try again.',
      exportStatusError:'Could not check PDF status. Try again.',
    },
  };
  const language = String(window.frappe?.boot?.lang || document.documentElement.lang || 'vi').split('-')[0];
  const entries = catalog[language] || catalog.vi;
  window.RfidReportText = (key, values = {}) => {
    const template = entries[key] || catalog.vi[key];
    if (template === undefined) throw new Error(`Missing report catalog key: ${key}`);
    return template.replace(/\{([a-zA-Z_]+)\}/g, (_, name) => String(values[name] ?? ''));
  };
})();
