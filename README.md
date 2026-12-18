# Finished Good Pack RFID Scan for Frappe 16

App độc lập cho quét RFID thành phẩm theo booking. Module **Finished Good Pack RFID Scan** xuất hiện trong Desk; trang `/finished-good-pack-rfid-scan` bố trí một cột giữa màn hình trên điện thoại, có logo và nút header dạng icon. Giao diện dùng nền Desk/Bootstrap của Frappe và CSS riêng được giới hạn trong `#rfid-app`. Patch cập nhật HTML của Web Page khi nâng cấp app.

## Lưu trữ finished-good-pack hằng ngày
Sau khi migrate, scheduler `daily_long` đồng bộ các ngày SQL Server đã kết thúc (+07:00) vào DocType **Finished Good Pack Archive**. DocType có liên kết trong card **Operations & Reports** của workspace và sidebar **Finished Good Pack**; cần quyền đọc **RFID Scan Manager** hoặc **System Manager**. Nguồn: **RFID SQL Account** đang bật theo Company; cần quyền `SELECT` trên `T_PACK`, `T_PACK_DETAIL`, `V_PackDetail`, `T_PACK_DELETE`, `T_PACK_DETAIL_DELETE`, `T_ORDER_DETAIL`, `T_SET_DETAIL`, `T_CONTAINER_PACK`, `T_CONTAINER`, `T_BOOKING_CONTAINER`, `T_BOOKING`. Không ghi vào SQL Server. Cấu hình tài khoản SQL phải có trong Frappe; không đưa mật khẩu vào mã nguồn.

Mỗi dòng lưu `InnerPackNum`, PO/DO, ngày đóng, mã thị trường (hai ký tự đầu `SampleCode`), mã hàng (phần còn lại), `ColorCode`/`Color`, `SizeCode`/`Size`, SKU và số lượng nhóm. Mã màu/size là chuỗi để giữ số 0 đầu. Trạng thái thùng (`load_status`) riêng: `Not Loaded` nếu chưa có liên kết container, `Truck Loading` khi `T_CONTAINER.ContainerShipStatus=3` và đã có `T_CONTAINER_PACK.ActShipTime`, `Shipped` khi mã `4` và có `ActEFD`; dữ liệu thiếu/xung đột là `Unknown`. Lưu thêm trạng thái booking (`booking_status`) theo mã 2/3/4 khi liên kết booking rõ ràng, cùng mã nguồn, container, thời điểm xếp, ngày `ActEFD` và thời điểm kiểm tra. `ActEFD` chỉ có độ chính xác theo ngày; trạng thái `Shipped` ở đây là trạng thái hệ thống nguồn, chưa chứng minh vận đơn đã hoàn tất. Lịch tự động đọc thay đổi xếp thùng và container, kể cả carton đóng từ ngày trước; backfill phạm vi ngày chỉ đồng bộ được trạng thái của các thùng đã lưu hoặc có hoạt động nguồn trong phạm vi đó. Với thùng bị xóa, `is_deleted` giữ nguyên ý nghĩa xóa nguồn; khi không còn liên kết container, `load_status=Unknown` vì không biết thùng đã từng xuất hay chưa. Với dữ liệu cũ, chạy backfill ngày đóng thùng trước để có dòng lưu trữ. Không lưu RFID. Thùng không có detail được giữ tổng `QtyPerSet` nhưng `detail_available=0`, màu/size trống. Khi có sự kiện `T_PACK_DELETE`, thùng được đánh dấu `is_deleted=1`/`deleted_at`; nếu đã bị xóa trước khi đồng bộ, app đọc header từ lịch sử xóa và nhóm màu/size từ `T_PACK_DETAIL_DELETE`. Danh sách mặc định gồm cả dòng đã xóa; lọc `is_deleted=0` khi báo cáo sản lượng còn hiệu lực.

**Backfill thủ công:** mở **RFID SQL Account** đã lưu và bật → **Actions → Backfill Finished Good Packs** → chọn từ ngày/đến ngày (bao gồm hai đầu, tối đa 31 ngày, cho phép cả hôm nay theo SQL Server +07:00). Ngày hiện tại là dữ liệu chưa chốt; chạy lại ngày này sau khi kết thúc để lấy đủ thay đổi → **Start Backfill**. Hệ thống tạo job nền và mở **Finished Good Pack Sync**; bấm **Refresh Status** để xem. Người dùng cần quyền sửa SQL Account; mật khẩu không truyền qua thao tác này. Không cho chạy đồng thời hai job trên cùng Company. Với khoảng dài hơn 31 ngày, chạy từng đợt để giảm tải; chạy lại an toàn.

**Theo dõi lịch tự động:** mở **Finished Good Pack Sync** từ workspace/sidebar. Mỗi lượt có `Automatic` hoặc `Manual`, ngày bắt đầu/kết thúc, trạng thái `Queued`/`Running`/`Completed`/`Failed`, ngày hoàn tất gần nhất, số ngày xử lý, số carton nguồn, sự kiện xóa, số dòng lưu trữ và tổng số lượng xử lý. Số liệu **của lượt chạy**, kể cả ngày quét lại; không phải số bản ghi mới ròng. `Source Cartons` đếm thùng hiện hành/đã xóa thực sự xử lý (không tính thùng đã biến mất nhưng ngày xóa nằm ngoài phạm vi); `Source Deletions` đếm sự kiện xóa trong phạm vi, có thể gồm sự kiện cũ lặp lại. Lỗi hiển thị ngày xử lý thất bại, vị trí hàm/dòng trong job, loại lỗi và loại ràng buộc khi có `IntegrityError`, không hiện dữ liệu/credential. Nếu cần xác định bảng/index chính xác, quản trị viên lấy traceback worker từ máy chủ; job không ghi traceback có thể chứa thông tin SQL nhạy cảm vào Error Log. Lịch lấy ba ngày gần nhất lần đầu, sau đó bắt kịp ngày chưa hoàn tất và chạy lại ba ngày gần nhất để nhận detail/xóa muộn; checkpoint `archive_synced_through` trên **RFID SQL Account** chỉ tiến sau từng ngày thành công. Lượt chạy dài được chia tối đa 31 ngày và tiếp tục ở lần chạy sau; job đang chờ/đang chạy không sinh lượt trùng. Job thất bại có thể chạy lại bằng thao tác backfill hoặc chờ lần lịch tiếp theo. Nếu worker bị ngắt đột ngột và trạng thái mắc kẹt `Queued`/`Running`, quản trị viên cần kiểm tra worker trước khi đặt lượt đó thành `Failed` để chạy lại; không tự ghi đè trạng thái có thể còn đang xử lý. Sau khi cập nhật app, chạy migrate trên site để đồng bộ hai liên kết **Finished Good Pack Archive** và **Finished Good Pack Sync** vào sidebar/workspace đã lưu; tải lại Desk sau migrate. `T_PACK.CreateTime`/`T_PACK_DELETE.OperateTime` chưa có index thời gian ở nguồn; cần DBA đánh giá tải, không tự tạo index. Tham khảo [khảo sát SQL](soap-flow-survey.md#76-khảo-sát-dữ-liệu-đóng-thùng-thực-tế-và-phương-án-lưu-hằng-ngày-2026-12-16).

## Theo dõi tiến độ sản xuất và xuất hàng
Trang Desk **Tiến độ sản xuất và xuất hàng** hiển thị quy trình 4 bước theo **số lượng thùng hàng** (`COUNT(DISTINCT inner_pack_num)`): **Đã đóng thùng** (`Finished Good Pack Archive` theo ngày `packed_at`), **Pre-loading (scan barcode)** (thùng có `loaded_at` từ `T_CONTAINER_PACK.ActShipTime`), **Đã quét RFID** (thùng có ít nhất một RFID trong phiên Frappe `Completed`, ghép theo công ty/PO/DO/số thùng), và **Đã xuất (Shipped)** (`load_status=Shipped`). Giao diện gồm biểu đồ process tổng hợp 4 trạm, danh sách nhóm theo tên công ty (`Company.company_name`, sắp xếp A-Z) và mã hàng; mở rộng mã hàng để xem chi tiết thị trường, màu, size (thùng trộn nhiều màu/size được tính ở từng dòng chi tiết tương ứng). Dùng hai ô **Từ ngày**/**Đến ngày** dạng Date của Frappe (`dd/mm/yyyy` theo cấu hình site, giá trị gửi server vẫn `yyyy-mm-dd`) cạnh biểu đồ, bấm **Áp dụng** để lọc khoảng ngày đóng thùng (bao gồm hai đầu); chọn **Đơn vị: Thùng/Cái** để đổi toàn bộ số liệu. Khi chọn **Cái**, đóng thùng/Pre-loading/Đã xuất cộng `quantity` từ archive; RFID cộng `quantity` của các dòng nhóm màu/size trong thùng có phiên quét `Completed` khớp. Đây là số sản phẩm trong thùng đã có RFID, không phải số tag quét được. Nút **Xem báo cáo** cũng dùng cùng khoảng ngày và đơn vị. Có thể lọc thêm công ty, mã hàng và thị trường. Chỉ giữ nút **Xem báo cáo**, không còn nút refresh riêng. Dữ liệu lấy từ snapshot Frappe **Finished Good Pack Archive** và các phiên RFID đã hoàn tất; báo cáo không truy vấn SQL Server khi mở. Không còn dòng chú thích tỷ lệ dưới biểu đồ. Trang phân trang 500 nhóm công ty/mã hàng và giới hạn khoảng ngày 366 ngày. Các trường lọc cần role xem báo cáo; chọn Company còn kiểm tra quyền đọc Company. Migration tạo index tổng hợp trên ngày, công ty, mã hàng, thị trường. Nút mở từ workspace/sidebar **Finished Good Pack** sau migrate.\n\n## Phạm vi dữ liệu

- Từ bản `0.1.75`, Frappe đọc booking header, thùng được phân bổ, mapping pack và RFID trực tiếp từ SQL Server. App không gọi SOAP và không có SOAP fallback. **RFID SQL Account** là cấu hình nguồn dữ liệu bắt buộc theo Company.
- Kết nối SQL chạy trên máy chủ Frappe, không chạy trên tablet. Mật khẩu SQL được lưu trong trường Password của Frappe. Phiên mới, snapshot booking và scan detail vẫn được lưu trong database Frappe. Migration `0.1.75` xóa DocType **RFID SOAP Account** cùng dữ liệu và thông tin xác thực đã lưu.
- Thiết bị phải là **Factory Device** đã Approved, active và gán Company trong `factory_management`. ID Frappe của thiết bị được dùng trên tablet.
- Trang web có thể lưu snapshot và scan chưa hoàn thành trong IndexedDB. Lần đầu mở tablet phải có mạng để tải shell, xác thực thiết bị và nạp booking. Cache của host .NET cũ không được dùng lại. Camera QR cần HTTPS hoặc localhost.

## Cài bằng Pilot

App: `finished_good_pack_rfid_scan`.
Repository: `finished-good-pack-rfid-scan-frappe`.
Branch: `version-16`.
Yêu cầu: Frappe `>=16.53,<17`, `factory_management >=0.1.76,<0.2`.

1. Thêm repository và branch vào **bench** trên Pilot, sau đó chọn **Install App** cho đúng **site** đang mở Desk. Chỉ có file trong `/assets/` nghĩa là mã đã có trên bench, chưa chứng minh app đã cài vào site.
2. Chạy migration qua quy trình Pilot. `bench migrate` đồng bộ DocType, Module Def và chạy patch cập nhật HTML trang tablet; bản `0.1.75` xóa DocType SOAP cùng dữ liệu tài khoản đã lưu. Không sửa trực tiếp trên máy chủ.
3. Biểu tượng app hiện cho người dùng đã đăng nhập Desk. Gán vai trò **RFID Scan Manager** hoặc **RFID Scan Operator** để xem các DocType tương ứng. Manager tạo **RFID SQL Account** theo Company, sau đó bấm **Actions → Test Connection**.
4. Tạo và duyệt thiết bị trong **Factory Device**; mở trang tablet trên HTTPS, nhập hoặc quét ID thiết bị Frappe.
5. Nghiệm thu: chọn nhiều booking → xem xung đột → tạo phiên → scan RFID (có thể offline) → kết nối lại → hoàn thành → xem lịch sử.

Không đưa thông tin đăng nhập SQL hoặc SSH vào GitHub, OpenAPI hay Postman collection. Dữ liệu phiên .NET trước đây tiếp tục xem trên ứng dụng cũ.

### SQL Server trực tiếp (0.1.75)

- Các câu SQL có tham số đọc header từ `V_Booking`, thùng được phân bổ từ `T_BOOKING_CONTAINER`/`T_CONTAINER`/`T_CONTAINER_PACK`, source field từ `T_DO_INFO`/`T_PO_INFO`/`T_BOOKING_SUBDO_DETAIL`, và pack/RFID từ `T_PACK`, `V_Pack`, `V_PackDetail`. Header, source carton và pack/RFID được đọc trên cùng kết nối SQL trong lúc tạo snapshot.
- `quantity` hiện ánh xạ từ `T_BOOKING_SUBDO_DETAIL.LoadQuantity`, ghép theo BookingRequestNo, PO, DO và SetCode. Giá trị thiếu hoặc không phải số nguyên làm yêu cầu thất bại; app không đổi sang `QtyPerSet` hoặc mặc định 0. Cần nghiệm thu parity field này với nguồn ERP cho booking `B26112600005` trước khi triển khai lên site vận hành.
- **RFID SQL Account** là cấu hình bắt buộc. SQL lỗi, thiếu cấu hình hoặc sai quyền sẽ báo lỗi và không tự chuyển sang SOAP.
- Cài dependency Python `pyodbc>=5.3,<6` cùng app và cài Microsoft ODBC Driver 17 hoặc 18 trên **máy chủ Frappe**. Với Linux, cài package driver theo hướng dẫn [Microsoft](https://learn.microsoft.com/en-us/sql/connect/odbc/linux/installing-the-microsoft-odbc-driver-for-sql-server-on-linux). Máy chủ Frappe cũng cần network route tới SQL Server.
- Cấp login quyền `SELECT` trên các bảng/views nguồn. Login vẫn có thể có quyền ghi; app chỉ thực thi `SELECT` có tham số và không ghi booking hoặc lượt quét ngược về SQL Server. Kết nối bật `Encrypt=yes`; không bỏ qua kiểm tra chứng thư mặc định.
- Trên form **RFID SQL Account**, bấm **Actions → Test Connection** trước khi Save. Nút kiểm tra các trường chưa lưu, quyền SELECT và schema của cả ba câu truy vấn; mật khẩu chỉ được gửi bằng POST để kiểm tra, không lưu trong thao tác này.

Nếu Desk chưa hiện biểu tượng, kiểm tra **Installed Apps** của đúng site trong Pilot. App phải có tên `finished_good_pack_rfid_scan` và trang `/finished-good-pack-rfid-scan` phải mở được. Nếu API báo `App finished_good_pack_rfid_scan is not installed`, hãy dùng bước **Install App** trên site; thao tác **Update App** trên bench chưa đủ.

Khi API trả HTTP 500, nội dung response vẫn giữ thông báo chung; **Error Log** của Frappe ghi traceback trong bản `0.1.6` trở lên để quản trị viên truy nguyên lỗi.

Bản `0.1.7` đọc operation từ query string trực tiếp để tương thích với cách Frappe bind request POST JSON.

Bản `0.1.8` loại ký tự không hợp lệ theo XML 1.0 trong phản hồi SOAP kiểu legacy và ghi tên operation cùng lỗi parser vào **Error Log** khi parse vẫn thất bại; nội dung SOAP không được ghi log.

Bản `0.1.9` giữ nguyên kích hoạt khi mở cài đặt thiết bị từ biểu tượng trên header; nút **Đổi thiết bị** vẫn có thao tác xóa kích hoạt rõ ràng. Nút quay lại phục hồi màn hình đang dùng, kể cả phiên quét đang mở.

Bản `0.1.10` chia dữ liệu phiên thành tab PO, Mã hàng, Thùng, Đồng bộ; bổ sung lọc và tìm số thùng. Trên màn hình quét, thanh RFID/hoàn thành cố định ở đáy. Biển số xe, tài xế và ghi chú được nhập ở bước hoàn thành; phiên đã hoàn thành hiển thị lại thông tin dưới dạng chỉ đọc.

Bản `0.1.11` thêm nút **Hoàn thành** và **Xóa phiên** trên từng thẻ trong **Phiên đang quét**. Nút hoàn thành mở bước xác nhận của đúng phiên; nút xóa yêu cầu xác nhận trước khi gọi API. Số RFID trên thẻ đang quét lấy từ scan đã lưu trên tablet.

Bản `0.1.12` gộp tab **Mã hàng** theo booking, PO và mã hàng để hiển thị số RFID đã quét/tổng. Nút **Chi tiết** mở số lượng theo thị trường, màu và size bằng hộp thoại dùng style Desk mặc định. Patch `v0_1_12_sync_item_details` cập nhật Web Page đã lưu khi Pilot migrate.

Bản `0.1.13` hiển thị mã hàng bằng `SampleCode` như RFID cũ, và đặt **Đã scan**, **Rà kim**, **Thùng hoàn thành/kế hoạch** trong ba thẻ đầu phiên. Tab PO cũng tính số thùng hoàn thành thay cho số item đã scan. Khi số thùng nguồn thấp hơn kế hoạch booking, mẫu chỉ có một mã hàng và cùng `QtyPerSet` sẽ hiển thị số item kế hoạch ước tính; cảnh báo và chi tiết vẫn phân biệt phần chưa có RFID. Patch `v0_1_13_sync_session_metrics` cập nhật Web Page đã lưu khi Pilot migrate.

Bản `0.1.14` giữ bốn tab phiên trên cùng một hàng ở điện thoại, giảm khoảng cách ngang giữa các tab và bỏ Booking ID cùng nút Trang chủ khỏi phần đầu thẻ chỉ số. Nút Trang chủ dạng icon nằm trên header cạnh Wi-Fi và cài đặt thiết bị, chỉ hiện khi đang xem phiên. Patch `v0_1_14_sync_session_navigation` cập nhật Web Page đã lưu khi Pilot migrate.

Bản `0.1.15` thay `nav-tabs` bằng nhóm nút chuẩn Desk vì CSS website của site thêm lề phải 32px vào từng tab, làm cắt tab đầu trên điện thoại. Nhóm mới nằm gọn một hàng, giữ điều hướng bàn phím và trạng thái ARIA. Tab Mã hàng bỏ khung ngoài, mỗi mã chỉ còn một viền bo. Patch `v0_1_15_sync_compact_tabs` cập nhật Web Page đã lưu khi Pilot migrate.

Bản `0.1.16` dàn nhóm bốn tab rộng bằng cột nội dung, vẫn giữ cùng một hàng trên điện thoại. Bảng PO bỏ viền ô bên trong và giữ khung bo ngoài của panel. Patch `v0_1_16_sync_full_width_tabs` cập nhật Web Page đã lưu khi Pilot migrate.

Bản `0.1.17` nhận máy quét RFID khi ô nhập chưa được focus, xử lý Enter/Tab và chuỗi có ký tự kết thúc, đồng thời tự chốt sau 60 ms im lặng. Quy tắc chuẩn hóa RFID giống .NET; lỗi không tìm thấy và RFID trùng trong kế hoạch có thông báo riêng. Tăng cache service worker để tablet nạp client mới.

Bản `0.1.18` bỏ tab và danh sách RFID Đồng bộ, dàn đều ba tab PO/Mã hàng/Thùng; các tùy chọn cập nhật booking, khôi phục kế hoạch và xóa phiên chuyển vào phần tùy chọn phiên. Khi hoàn tất, giao diện hiển thị số bản ghi đang xử lý, đã tải lên trên tổng số, hoặc trạng thái chưa xác nhận. Patch `v0_1_18_hide_sync_tab_and_show_upload_count` cập nhật Web Page đã lưu khi Pilot migrate; cache service worker tăng lên v13.

Bản `0.1.19` báo trạng thái đang tải booking khi tạo phiên và chuyển sang màn hình quét ngay sau khi API tạo phiên thành công. Nếu IndexedDB không lưu được, phiên vẫn mở để hiện rõ lỗi bộ nhớ offline. Cache service worker tăng lên v14.

Bản `0.1.20` đưa thông báo số RFID đã tải lên ra màn hình danh sách sau khi hoàn tất phiên và bỏ phần Tùy chọn phiên khỏi trang quét.

Bản `0.1.21` chạy lại cập nhật Web Page đã lưu để gỡ phần Tùy chọn phiên còn sót trên site đã cài bản trước. Patch `v0_1_21_hide_session_options` cập nhật nội dung trang khi Pilot migrate; cache service worker tăng lên v16.

## Luồng API

Một endpoint Frappe: `/api/method/finished_good_pack_rfid_scan.api.dispatch?operation=...`. GET: `device_check`, `active`, `history`, `session`, `preview_conflicts`. POST JSON: `start`, `preload`, `refresh_delta`, `rehydrate`, `complete`, `delete`. Mọi thao tác kiểm tra lại ID của Factory Device và dùng Company lấy từ thiết bị. Payload phản hồi nằm trong `message` chuẩn của Frappe, bên trong có `success`, `data`, `message` và `errorCode` khi lỗi.

`start` trả lỗi xung đột 409 nếu booking đang có phiên active và chưa gửi `confirmConflicts: true`. `complete` đối chiếu toàn bộ scan với snapshot phía server, ghi scan và chuyển trạng thái trong cùng giao dịch; retry cùng phiên đã hoàn thành trả lại kết quả đã lưu.

Tài liệu: [OpenAPI](docs/openapi.yaml) · [Postman collection](docs/postman-collection.json).

## Kiểm thử cục bộ

```sh
python -m unittest discover -s tests -v
python -m compileall -q finished_good_pack_rfid_scan tests
node --check finished_good_pack_rfid_scan/public/rfid/client.js
```

Chưa thể kiểm tra SQL parity trên dữ liệu ERP, chạy Pilot migration, HTTPS/camera hoặc luồng tablet trên site Frappe trong repo cục bộ. Trước khi vận hành, đối chiếu booking `B26112600005` và thử trên site Pilot bằng login SQL có quyền SELECT cùng thiết bị thử nghiệm.

Bản `0.1.22` cập nhật giao diện theo RFID Scan: khung 480px, thẻ thống kê gradient, danh sách PO dạng thẻ, giao diện sáng/tối, thanh quét cố định với tạm dừng/tiếp tục, Trang chủ, Làm mới booking và Hoàn thành. Giữ ba tab hiện tại. Patch cập nhật Web Page khi migrate; service worker v17 nạp CSS và client mới.

Bản `0.1.23` đồng bộ trang tạo phiên, lịch sử, kích hoạt và thông tin thiết bị với giao diện RFID mẫu. Trang chủ có tab Phiên quét/Lịch sử, booking dạng danh sách, thẻ phiên có trạng thái và chỉ số, hộp thoại thiết bị hỗ trợ bàn phím. Chỉ số Thùng đã scan trên lịch sử là số thùng đã có RFID, không phải số thùng quét đủ. Patch cập nhật Web Page khi migrate; service worker v18.

Bản `0.1.24` giữ Trang chủ/Làm mới/Hoàn thành ở thanh cố định dưới cùng cả khi xem lịch sử. Phiên đã hoàn thành ẩn ô quét, khóa Làm mới/Hoàn thành và bỏ phần hiển thị biển số xe, tài xế, ghi chú trên màn hình phiên. Form nhập lúc hoàn thành vẫn được giữ. Patch cập nhật Web Page; service worker v19.

## Ảnh phiên RFID (0.1.25)

Form hoàn thành và thanh thao tác phiên lịch sử có nút **Hình ảnh**. Ảnh tùy chọn, không giới hạn số lượng mỗi phiên; thư viện tải 24 ảnh/lần. Chỉ tải khi có mạng, có tiến trình từng ảnh, thử lại và xác nhận xóa. Khi tải thất bại, thư viện báo lỗi chung và lý do cạnh tên ảnh; hiển thị mã HTTP nếu máy chủ có phản hồi, phân biệt mất kết nối và hết thời gian chờ. Không lưu hàng đợi ảnh offline. Đóng thư viện khi có ảnh lỗi yêu cầu xác nhận bỏ các ảnh chưa tải; ảnh đã lưu vẫn giữ nếu hủy form hoàn thành.

Máy chủ chỉ nhận JPEG, PNG, WebP tĩnh, tối đa 20 MiB và 40 triệu pixel mỗi ảnh. Pillow sửa chiều xoay EXIF, thu nhỏ cạnh dài đến 2048px (không phóng lớn), chuyển WebP quality 80 và xóa metadata. Thumbnail tối đa 320px. Không giữ bản gốc. File riêng tư gắn vào RFID Session Photo; mỗi API kiểm tra lại thiết bị được duyệt, công ty và thiết bị sở hữu phiên. Request UUID ngăn retry tạo bản sao; bản ghi xóa giữ request key để tránh retry khôi phục ảnh.

API mới:
- POST `/api/method/finished_good_pack_rfid_scan.api.upload_photo`: multipart `deviceId`, `sessionId`, `requestId` (UUID), `file`.
- GET `dispatch?operation=photos`: `deviceId`, `sessionId`, `before` tùy chọn; trả `items` và `nextCursor` (24 ảnh/trang).
- GET `/api/method/finished_good_pack_rfid_scan.api.photo_content`: `deviceId`, `sessionId`, `photoId`, `thumbnail=1` tùy chọn; trả WebP với `Cache-Control: private, no-store`.
- POST `dispatch?operation=delete_photo`: JSON `deviceId`, `sessionId`, `photoId`; xóa cả hai File sau commit bằng lifecycle Frappe.

Upload và API JSON giữ envelope `message: {success, data, errorCode?, message}`. Không trả URL file nội bộ. Khi dùng phiên đăng nhập Frappe, POST gửi CSRF token. Proxy phải cho phép multipart trên 20 MiB cộng phần header; không tăng quyền hay bỏ kiểm tra thiết bị.

Cập nhật bằng Pilot, migrate để tạo DocType và áp dụng patch `v0_1_25_session_photos`. Service worker v20 nạp module ảnh mới. Dependency Pillow >=12,<14 được cài cùng app. Kiểm thử: `python -m unittest discover -s tests -v` và `node --check finished_good_pack_rfid_scan/public/rfid/photos.js`.


## Báo cáo quản lý RFID Load Cont (0.1.26)

Mở `/app/rfid-load-cont-report` trong Frappe Desk (hoặc tìm “Báo cáo RFID Load Cont”).
Role `RFID Report Manager` và `System Manager` được xem mọi công ty; migration không gán thêm role cho người dùng.
Báo cáo chỉ đọc, không sửa scan hoặc ảnh.

- Tổng quan: 50 phiên/trang, lọc theo ngày bắt đầu (giờ Việt Nam), công ty, thiết bị, trạng thái, Booking và PO chính xác. Mặc định From date và To date đều là hôm nay.
- Mỗi dòng là một phiên. Không cộng kế hoạch của nhiều phiên cùng Booking.
- Chi tiết: 100 RFID/trang, dữ liệu snapshot tại thời điểm hoàn thành; `usedPackNum` là code thùng. Trường thiếu để “—”.
- Active chưa gửi scan lên server: chỉ tiêu scan hiển thị “Chưa đồng bộ dữ liệu scan”. Kế hoạch và ảnh đã tải vẫn xem được.
- Ảnh chỉ xem, 24 ảnh/trang; ảnh riêng tư đi qua API xác thực, không trả URL File.
- Phiên Deleted không được truy cập; API tablet và quyền theo thiết bị giữ nguyên.

API GET (Frappe `message` wrapper), tất cả yêu cầu đăng nhập + role:
`finished_good_pack_rfid_scan.reporting.options`, `.overview`, `.detail`, `.photo_list`, `.photo_content`.
`overview`: from_date/to_date (YYYY-MM-DD), company/device (ID), status, booking, po, page.
`detail`: session_id, page. `photo_list`: session_id, before. `photo_content`: session_id, photo_id, thumbnail=1.
Ngày lọc chuyển từ UTC+7 sang UTC lưu trong session; cận cuối là ngày kế tiếp không bao gồm.
Danh sách trả items/total/page/pageSize; ảnh dùng nextCursor, nội dung WebP có no-store.

Pilot cập nhật rồi migrate để đồng bộ Page, role và index ngày. Tài khoản quản lý báo cáo chuyên biệt cần được quản trị viên gán role thủ công.


### In báo cáo theo mẫu Excel (0.1.27)

Nút **In** ở tổng quan mở bản in cho toàn bộ kết quả của bộ lọc đã áp dụng; nút **In** trong chi tiết mở toàn bộ RFID của phiên, kể cả các trang chưa xem.
Bản xem trước có nút **In / Lưu PDF** dùng hộp thoại in của trình duyệt. Bố cục A4 ngang, tiêu đề, thông tin đầu trang và thứ tự cột theo hai sheet Excel mẫu; lặp tiêu đề bảng khi sang trang, không in menu/nút/ảnh.
Phiên nhiều Booking có thêm cột Booking trong bảng chi tiết để phân biệt. Phiên Active vẫn ghi rõ chưa đồng bộ.
API GET `finished_good_pack_rfid_scan.reporting.print_report` nhận `session_id` hoặc bộ lọc của overview (không nhận page), trả HTML riêng tư no-store, kiểm tra cùng role quản lý và chặn phiên Deleted.

### Giới hạn đọc dữ liệu lớn

- Danh sách Desk của `RFID Scan Detail` chỉ trả dữ liệu khi có bộ lọc `session` chính xác; API danh sách cùng DocType áp dụng điều kiện này và giới hạn tối đa 500 dòng/trang. Index `(session, scanned_at)` phục vụ sắp xếp Desk, còn `(session, creation)` phục vụ API mặc định. Người quản trị vẫn có thể nhập và sửa bản ghi theo quyền hiện có.
- Standard Data Export/Report của DocType được tắt. Xuất PDF qua báo cáo RFID cần `session_id`, cặp ngày `from_date`/`to_date`, hoặc Booking/PO chính xác. Mỗi site chỉ chạy một job xuất PDF RFID tại một thời điểm.
- Các lựa chọn Booking/PO được đọc theo nhóm tối đa 100 phiên, dùng index `fg_rfid_options_scan` và hợp nhất dữ liệu snapshot với scan. Cập nhật app qua Pilot rồi chạy migrate để patch quyền trên site đã cài.
