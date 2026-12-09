# Kiểm soát tải RFID trên production

Ngày 09/12/2026, slow log có 12 lượt logical backup đọc toàn bộ `tabRFID Scan Detail` bằng `SQL_NO_CACHE`. Các truy vấn ứng dụng chậm riêng gồm danh sách Desk trả 20 dòng nhưng xét khoảng 2,49 triệu dòng và truy vấn Booking/PO của `reporting.options`.

Cron backup của Pilot cho `frappe.local` giữ lịch `0 19 * * *` theo giờ UTC (02:00 giờ Việt Nam). Lệnh backup hiện được bọc bằng `flock -w 3600`, `nice -n 10` và `ionice -c 2 -n 7`. Pilot quản lý dòng cron này; sau khi đổi lịch backup trong Pilot cần kiểm tra lại ba tùy chọn ưu tiên. Chỉ kiểm tra cú pháp cron trong lúc triển khai, không chạy thêm một lượt backup để xác nhận.

Ứng dụng áp dụng giới hạn danh sách theo `session`, truy vấn lựa chọn theo lô và một job PDF RFID đang chạy. Kiểm tra production cho thấy Desk sắp xếp theo `scanned_at` trả 2 dòng trong 0,22 giây; API mặc định sắp xếp theo `creation` cần thêm index `(session, creation)`. Sau khi Pilot cập nhật app và migrate, đo lại truy vấn, CPU system, iowait, tốc độ đọc đĩa và cgroup MariaDB trong giờ làm và lúc backup.

Trước cập nhật app, `pilot-mariadb.service` dùng khoảng 6,40 GB, trong đó `anon` khoảng 6,38 GB; `MemoryHigh` là 6,34 GB, `MemoryMax` là 7,05 GB, còn buffer pool là 1,31 GiB. Phân tích các khoản cấp phát ngoài buffer pool và đo lại áp lực bộ nhớ sau cập nhật app trước khi chỉnh các giới hạn hay buffer pool.

Trong migrate, cgroup bị throttling với `memory.pressure full avg10` gần 98%. Đã đặt `MemoryHigh=7G` và `MemoryMax=8G` tại `/home/ktg/.config/systemd/user/pilot-mariadb.service.d/99-rfid-memory.conf`, sau đó `systemctl --user daemon-reload`. Ngưỡng này còn hiệu lực sau Pilot restart và `full avg10` về 0%; Pilot vẫn tính mức cũ từ `memory_share=0.5` trong `50-pilot-memory.conf`, nên cần giữ drop-in ưu tiên cao hơn khi Pilot cập nhật. Buffer pool giữ ở 1,31 GiB. Lúc đo sau migrate, `Threads_connected=5`, `Max_used_connections=83`, `Memory_used` theo MariaDB khoảng 1,80 GB trong khi RSS tiến trình khoảng 6,25 GB; cần phân tích phần chênh lệch và đo lại trong chu kỳ vận hành trước khi tăng buffer pool hay đổi `memory_share`.

Sau bản `0.1.77`, `EXPLAIN` chọn `fg_rfid_scan_session_created` cho `ORDER BY creation` và `fg_rfid_scan_session` cho `ORDER BY scanned_at`. Kiểm tra Frappe thực tế: thiếu `session` trả 0 dòng; cả hai kiểu sắp xếp có `session` trả 2 dòng đúng phiên gần như tức thì; 501 dòng/trang bị chặn. `production-web`, `production-worker_pool`, `pilot-mariadb` đều active; HTTP qua nginx trả 301. Mẫu `vmstat` sau triển khai cho CPU system khoảng 1–2%, iowait khoảng 0–5%; cần so sánh thêm trong giờ cao điểm và sau cron backup 02:00 giờ Việt Nam. Cron còn đúng một job với `flock`, `nice`, `ionice`.

Slow log ghi nhận truy vấn `UQQC Inspection Event` 1.122,87 giây ngày 03/12/2026 và không ghi nhận truy vấn UQQC từ 60 giây trở lên sau ngày đó. Index `uqqc_occurred_name` đang tồn tại; tiếp tục đối chiếu trace và log nếu truy vấn tái diễn.
