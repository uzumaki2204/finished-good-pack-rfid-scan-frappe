# Khảo sát luồng SOAP của WebService

Ngày khảo sát: 2026-12-03

## 1. Phạm vi và kết luận

Endpoint:

- Trang dịch vụ: http://192.168.1.249:3625/WebService.asmx
- WSDL: http://192.168.1.249:3625/WebService.asmx?WSDL
- Namespace: http://tempuri.org/
- Protocol: SOAP 1.1 và SOAP 1.2. Cả hai binding dùng cùng endpoint.

Trang dịch vụ liệt kê 244 operation. WSDL có 245 operation. HelloWorld chỉ xuất hiện trong WSDL.

Trước bản `0.1.75`, app gọi năm operation SOAP để lấy booking, source carton, pack và RFID. Từ `0.1.75`, runtime app dùng SQL Server cho toàn bộ lookup/header/source carton/pack/RFID; không gọi SOAP và không fallback. **RFID SQL Account** là cấu hình bắt buộc theo Company. `soap.py` chỉ giữ import tương thích và chuyển sang `sql_source.py`.

## 2. Luồng SQL hiện tại của app RFID

```mermaid
flowchart LR
    A["Tablet gửi Booking ID"] --> B["Frappe kết nối SQL Server"]
    B --> C["V_Booking + T_BOOKING<br/>tìm header/counts"]
    C --> D["Booking/container tables<br/>lấy carton vật lý và source quantity"]
    D --> E["V_Pack + V_PackDetail<br/>lấy mapping và RFID"]
    E --> F["Tạo snapshot không đổi format"]
    F --> G["Lưu trong Frappe"]
    G --> H["Tablet quét qua API Frappe"]
```

Lookup tìm theo `InnerBookingId`, `DispBookingId` hoặc `BookingRequestNo`; nếu khớp nhiều dòng, chọn booking có `ModifyTime` mới nhất. Pack và RFID được đọc trong một truy vấn SQL có tham số; header và carton source được đọc từ cùng kết nối SQL.

Header query dùng `V_Booking` kết hợp `T_BOOKING`. Carton source theo liên kết vật lý `T_BOOKING_CONTAINER` → `T_CONTAINER` → `T_CONTAINER_PACK` → `T_PACK`; loại carton ảo và đã xóa. Các source fields sample/warehouse đến từ `T_PO_INFO` và `T_DO_INFO`.

`quantity` được lấy từ `T_BOOKING_SUBDO_DETAIL.LoadQuantity`, ghép theo booking request, PO, DO và set. Giá trị thiếu hoặc không phải số nguyên làm yêu cầu thất bại. Đây là mapping cần đối chiếu parity với ERP cho booking `B26112600005` trước khi triển khai vận hành; không dùng `QtyPerSet` làm thay thế.

`V_Pack` supplies pack fields and `V_PackDetail` supplies RFID/SKU/color/size/metal-check values. App maps source cartons to packs by PO + DO + displayed pack number and validates `sampleCode` when both sides contain it. [plan.py](finished_good_pack_rfid_scan/plan.py)

SQL login must have SELECT on all source objects. It may also have write permissions; the app query set contains only parameterized SELECT statements and never writes booking or scan data to SQL Server. Connection errors never switch to SOAP. The test action checks SELECT access and query shapes.

Frappe stores the booking snapshot and scan details. The tablet receives only the snapshot through the Frappe API and does not receive SQL connection details. Refresh performs a complete SQL read. It does not call SOAP `SavePack` or `CheckPackageWithContainer`. [service.py](finished_good_pack_rfid_scan/service.py)

## 3. Luồng SOAP cũ và khảo sát dịch vụ

The following operation descriptions document the SOAP service and the app flow before `0.1.75`; they are not runtime paths in the current app.

## 4. Các nhóm luồng được mô tả trong SOAP

Những luồng sau được nhóm từ tên và mô tả operation. WSDL không xác nhận thứ tự gọi giữa các method, ngoài luồng RFID ở trên.

1. **Nhập đơn hàng và mapping PO/DO.** Lấy hoặc nhập PO/DO, đọc set và chi tiết, cập nhật lịch sử import, xem và cập nhật mapping PO–DO–set.
2. **Set, carton và RFID.** Đọc set, SKU và loại carton; lưu pack; đọc chi tiết RFID; xác nhận hoàn tất carton hoặc xóa carton.
3. **Booking và container.** Tạo hoặc cập nhật booking/container; xem pre-pack; phân bổ set vào booking/container; cập nhật thể tích và trạng thái.
4. **Quét tải hàng.** PDA gửi mã container, mã carton, DO và thông tin tải qua CheckPackageWithContainer hoặc CheckPackageWithContainerRFID. Có thêm method kiểm tra carton đã xóa, carton còn thiếu và trạng thái quét shipment.
5. **Shipment và báo cáo.** Truy vấn kết quả theo DO, container, set, pack hoặc SKU; cập nhật số pack theo DO/set; xuất Packing List, G1, stock và discrepancy.
6. **Kiểm kim.** Nạp hoặc đổi trạng thái chức năng; gửi và truy vấn chi tiết kiểm kim; quản lý bad tag.
7. **Tài khoản và cấu hình.** Đăng nhập, đổi mật khẩu, quản lý role/user, thiết lập login, cấu hình DB, phiên bản app, SKU whitelist và dữ liệu danh mục.

Service có cặp method Internal cho một số thao tác booking/container, warehouse và cảng. WSDL không giải thích quy tắc khác nhau giữa các cặp này.

## 5. Hợp đồng SOAP và kiểu dữ liệu chính

SOAP 1.1 dùng SOAPAction dạng http://tempuri.org/{Method}, Content-Type text/xml; charset=utf-8 và body có method trong namespace http://tempuri.org/. Client trong app gửi POST đến URL trong RFID SOAP Account. Client chuẩn hóa đường dẫn để kết thúc bằng /WebService.asmx.

Các model xuất hiện thường xuyên:

- BookingModel chứa inner/display booking ID, booking type, cảng, trạng thái, số container, số carton dự kiến/thực tế và thể tích.
- ContainerModel chứa inner/display container ID, booking, DO/SubDO, seal, loại container, trạng thái vận chuyển, thể tích và danh sách pre-pack.
- PrePackingModel chứa order/DO/set, quantity, pack count, container, warehouse, UsedpackNum, IsDel và IsVirtual.
- PackInfo chứa inner/display pack number, RFID, QtyPerSet, SKU/item, sample, nhà máy, workshop, cảng và warehouse. PackInfo kế thừa các field loại carton và thông tin đơn hàng.
- CartonScanModel chứa OrderNo, DONo, SetCode, QtyPerSet, DisPackNum, InnerPackNum, ItemCode, IsDisorder và SKUList.
- OrderExcelInfo chứa các sheet và danh sách PO, DO, SKU, set và set detail.

ArrayOfX là danh sách kiểu X. Nhiều method trả boolean cùng các tham số ref trong response. WSDL có 353 trường ref. Chín method không có phần tử MethodResult: GetShiptoPort, GetWarehouse, GetPackingListConst, GetWarehouseByShipToPortCode, CheckPackageWithContainer, GetShiptoPortInternal, GetWarehouseByShipToPortCodeInternal, CheckPackageWithContainerRFID và CheckPackageDelete. Các method này trả dữ liệu qua response field.

## 6. Ghi chú về tích hợp

- WSDL mô tả operation và kiểu dữ liệu. Nó không mô tả kiểm tra quyền, transaction hoặc quy tắc lỗi nghiệp vụ phía server.
- Endpoint được cung cấp dùng HTTP. UserLogin gửi thông tin đăng nhập trong SOAP body. Với môi trường production, bảo vệ đường truyền bằng TLS hoặc chỉ dùng trên mạng tin cậy.
- GetComboBoxItem nhận strSql:string để lấy dữ liệu combobox. WSDL không cho biết server giới hạn hoặc kiểm tra SQL ra sao.
- Các method Save, Delete, Update, Submit, Import, Insert, AddOrUpdate và một số method Check có thể làm thay đổi dữ liệu. Khảo sát này chỉ đọc WSDL, trang mô tả và mã client. Không gọi operation nghiệp vụ.
- tests/test_soap.py có test parser và SOAP fault bằng response giả lập. Không chạy test hoặc gọi SOAP trực tiếp trong lần khảo sát này.

## 7. Phân tích SQL Server `UNIQLO`

### 6.1 Phạm vi và cấu trúc

Khảo sát kết nối trực tiếp tới SQL Server bằng các truy vấn chỉ đọc trên system catalog. Không đọc giá trị dữ liệu nghiệp vụ, không đọc giá trị cột mật khẩu, không chạy stored procedure và không ghi dữ liệu. Số dòng dưới đây lấy từ metadata partition của SQL Server tại thời điểm khảo sát, nên xem là snapshot/ước lượng; chưa đối chiếu bằng `COUNT(*)`.

| Hạng mục | Kết quả |
| --- | ---: |
| Bảng người dùng (có tính `sysdiagrams`) | 68 |
| View | 30 |
| Stored procedure | 45 |
| Cột | 1.194 |
| Primary key constraint | 46 |
| Unique constraint | 1 |
| Foreign key constraint | 0 |
| Sequence / scalar function / trigger | 18 / 3 / 1 |

Database được tổ chức như hệ thống vận hành PO/DO, đóng gói RFID, booking/container, kiểm kim và shipment. Một số bảng lớn theo metadata: `T_PACK_DETAIL` khoảng 939 nghìn dòng; `T_METALCHECK_DETAIL` 594 nghìn; `T_PACK` 269 nghìn; `T_CONTAINER_PACK` 220 nghìn; `T_SET_DETAIL_HISTORY` 102 nghìn; `T_SET_INFO` 33 nghìn. Các bảng lịch sử/xóa như `T_BOOKING_SET_HISTORY`, `T_ORDER_DETAIL_HISTORY`, `T_SET_DETAIL_HISTORY`, `T_PACK_DELETE` và `T_PACK_DETAIL_DELETE` cũng có dữ liệu đáng kể.

Một số bảng staging/import và bảng nhận kết quả shipment có 0 dòng trong snapshot. Điều này chỉ cho biết chúng đang rỗng tại thời điểm khảo sát; chưa đủ căn cứ kết luận chúng không còn được ứng dụng sử dụng.

### 7.2 Các bảng chính và liên hệ với SOAP

Ánh xạ dưới đây dựa trên tên/cột bảng, khóa và dependency khai báo trong SQL catalog. Đây là bằng chứng về cấu trúc phía database; nó không chứng minh từng SOAP method gọi trực tiếp đúng bảng đó, vì mã server ASMX không có trong workspace.

| Luồng | Bảng và cấu trúc quan sát được | Đối chiếu SOAP / SQL |
| --- | --- | --- |
| Booking và container | `T_BOOKING` có khóa `InnerBookingId`; `T_CONTAINER` có khóa `InnerContainerId`; `T_BOOKING_CONTAINER` nối booking với container nhưng không khai báo PK. | SQL dependencies cho thấy `CheckPackageWithContainer`, `CheckPackageWithContainerRFID`, `P_UpdateBooking` và các view booking tham chiếu các bảng này. Hai SOAP `CheckPackageWithContainer*` có tham số phù hợp với chữ ký stored procedure tương ứng. |
| Carton gắn vào container | `T_CONTAINER_PACK` có khóa ghép `InnerContainerId` + `InnerPackNum`, cùng thời gian load và cờ xóa. | Procedure kiểm container và view discrepancy/stock tham chiếu bảng này. |
| Pack/carton | `T_PACK` có khóa `InnerPackNum`, cùng `DispPackNum`, PO, DO, set, sample và cờ xóa. | SQL dependencies của `P_SaveSetPack`, `P_DeletePack`, `P_GetRFIDData` và các view pack xác nhận đây là nhóm lưu/truy vấn carton. |
| RFID của carton | `T_PACK_DETAIL` có khóa `RFID` kiểu `binary(32)` và liên kết theo pack/PO/DO/set/SKU. | `P_GetPackByRFID`, `P_GetRFIDData` và `P_SaveSetPack` tham chiếu bảng này. WSDL truyền RFID dưới dạng `string`; lớp dịch vụ cần chuyển kiểu, còn format chuyển đổi chưa được xác định. |
| PO/DO | `T_PO_INFO` khóa `OrderNo`; `T_DO_INFO` khóa `DONo`, chứa thông tin giao/warehouse và liên hệ PO. | `P_ImportOrderExcel`, `P_SaveSetPack` cùng các view PO/DO tham chiếu các bảng này. |
| Set và SKU detail | `T_SET_INFO` có khóa ghép `DONo` + `SetCode`; `T_SET_DETAIL` có khóa ghép `DONo` + `SetCode` + `SetDetailNo`. | `P_SaveSetPack`, `P_SetCartonNo` và các view set/detail dùng nhóm bảng này. |
| Kiểm kim | `T_METALCHECK_DETAIL` có khóa `RFID` kiểu `varchar(32)`, cùng order/detail/SKU và trạng thái xóa. | `P_MetalCheckRFID` và `V_MetalCheckDetail` tham chiếu bảng này; phù hợp với nhóm SOAP kiểm kim. |

Trước `0.1.75`, app đọc booking/pack/RFID qua năm SOAP operation và lưu snapshot trong Frappe. Từ `0.1.71`, Company bật **RFID SQL Account** dùng SQL Server cho pack/RFID; app chỉ thực thi câu `SELECT` có tham số và không gọi procedure ghi pack, kiểm kim hoặc xác nhận carton/container. Đây là lịch sử triển khai; runtime hiện tại chỉ dùng SQL.

### 7.3 Đối chiếu luồng SOAP cũ với bảng/cột SQL

Ngày mở rộng đối chiếu: 2026-12-04. Catalog SQL cho biết view/procedure nào tham chiếu object và cột nào; SOAP server ASMX không có trong workspace. Vì vậy, chỉ hai operation `CheckPackageWithContainer*` khớp trực tiếp tên và chữ ký procedure. Với các operation khác, phần dưới là **ánh xạ theo chức năng/model/view**, không phải bằng chứng ASMX gọi đúng object đó. Danh sách cột là các cột liên quan được tìm thấy, không phải toàn bộ cột của mỗi bảng.

#### A. Luồng app RFID trước 0.1.75: nạp booking và đối chiếu pack

Đây là 5 SOAP operation app từng gọi. Cột SOAP đọc/ghi được xác nhận trong client cũ; cột SQL là ánh xạ tốt nhất từ view/procedure và schema hiện có.

| SOAP operation | Model/cột SOAP app dùng | Bảng/cột SQL tương ứng | Độ chắc chắn |
| --- | --- | --- | --- |
| `QueryBookingDividPage` | Gửi `doNo`, `containerShipStatus`, `isDel`, `IsChange`, `ChangeFlag`; lấy `innerBookingId`, `dispBookingId`, `BookingRequestNo`, `conPreShipPackCnt`, `conActShipPackCnt`, `modifyTime`. | View `V_Booking` phát booking ID, request no, trạng thái và số pack dự kiến/thực tế. Dependency: `T_BOOKING(InnerBookingId, DispBookingId, BookingRequestNo, BookingType, BookingShipStatus, IsDel)`, `T_BOOKING_CONTAINER(InnerBookingId, InnerContainerId, IsVirtual, IsDel)`, `T_CONTAINER(InnerContainerId, ContainerShipStatus, IsDel, isChange, Storage, UsedStorage)`, `T_CONTAINER_SET(InnerContainerId, ConPreShipPackCnt, ConActShipPackCnt, IsDel)`. `T_BOOKING.ModifyTime` tồn tại nhưng không nằm trong output dependency của `V_Booking`; nguồn `modifyTime` SOAP cần xác minh ở ASMX. | Candidate theo `V_Booking` và field SOAP; không thấy mã ASMX để chốt query thực tế. |
| `QueryBookingDetail` | Gửi `bookingID`; lấy `innerContainerId`, `dispContainerId`, `orderNo`, `doNo`, `setCode`, `sampleCode`, `UsedpackNum`, `quantity`, `warehouse`, `IsDel`, `IsVirtual`. | Ứng viên: `T_BOOKING_CONTAINER(InnerBookingId, InnerContainerId, IsVirtual, IsDel)`, `T_CONTAINER(InnerContainerId, DispContainerId)`, `T_BOOKING_SUBDO_DETAIL(BookingRequestNo, PONo, DONo, SubDoNo, SetCode, ShipmentQuantity, LoadQuantity)`, `T_DO_INFO(OrderNo, DONo, ProductOrderNo, Warehouse, ETAWH)`, `T_SET_INFO(OrderNo, DONo, SetCode, Quantity, IsDel)`, `V_ALLPACK(InnerPackNum, DispPackNum, OrderNo, DONo, SetCode, SampleCode, QtyPerSet, IsDel)`. `V_T_PACK_RFIDSCAN` kết hợp booking/container/DO với `V_ALLPACK`, nhưng output view không có đủ `InnerContainerId`, `UsedpackNum`, `quantity`, `warehouse`; những field này cần thêm projection/join ở server hoặc nguồn khác. | Mapping theo `PrePackingModel` và các view/bảng có liên quan; cột nguồn của một số field chưa chốt được. |
| `GetPackListByPage` | Lọc `IsDel=0`, `DONo`, `SampleCode`; lấy `InnerPackNum`, `DispPackNum`, PO/DO/set/sample/item, `QtyPerSet`, warehouse, ship-to port. | View `V_Pack` có đúng các field trả về. Nguồn chính: `T_PACK(InnerPackNum, DispPackNum, OrderNo, DONo, SetCode, SampleCode, ScanType, QtyPerSet, PackType, Factory, WorkShop, IsDel, SSCC)`, `T_DO_INFO(DONo, ProductOrderNo, Warehouse, ShipToPortCode, ShipToPort, Address, Telephone)`, `T_PO_INFO(OrderNo, ItemCode, Item, IsDel, RepresentativeSampleCode)`, `T_MST_PACK(PackType, TypeCode, Length, Width, Height, Volume, Weight)`. `V_Pack` còn lấy `T_PACK_DETAIL.InnerPackNum, IsMetalCheck` và `T_SET_SHIPMENT.PackWeight`. | Khớp field SOAP với output `V_Pack`; operation-to-view vẫn là suy luận. |
| `UserLogin` | Gửi `UserId`, `Password`, `UserType`, `UserStatus`, `IsDel`, `LoginIP`, `LoginDevice`; client kiểm `UserLoginResult`. | Ứng viên xác thực: `T_USER(UserId, Password, UserType, UserStatus, IsDel, LoginIP, LoginDevice, LoginTime)`. `V_User` cũng project `Password`, `OldPassword`, `RePassword`; đây chỉ là cấu trúc view, không có giá trị nào được đọc. | Suy luận theo model `UserInfo`; không kiểm tra implementation xác thực. |
| `GetPackDetailList` | Gửi pack ID/PO/DO/set và `IsDel=0`; lấy `InnerPackNum`, `DispPackNum`, PO/DO/set, RFID, SKU, màu/cỡ và `IsMetalCheck`. | View `V_PackDetail` phát các field này. Dependency: `T_PACK_DETAIL(InnerPackNum, DispPackNum, OrderNo, DONo, SetCode, RFID, SKUCode, IsDel, IsMetalCheck)`, `T_ORDER_DETAIL(OrderNo, DetailNo, SKUCode, ColorCode, Color, SizeCode, Size, PatternDimensionCode, SampleCode, ItemCode, Item)`, `T_SET_DETAIL(OrderNo, DONo, SetCode, ColorCode, Color, SizeCode, Size, PatternDimensionCode)`. SQL lưu RFID dạng `binary(32)`; view trả `RFID` dạng chuỗi. | Khớp output `V_PackDetail`; operation-to-view và cách serialize RFID cần xác nhận ở ASMX. |

#### B. Luồng PO/DO, import đơn và mapping

SOAP liên quan gồm `GetOrderListByPage`, `GetOrderDoList`, `GetOrderPODetailList`, `GetOrderSetList`, `GetOrderSetDetailList`, `ImportOrderExcelInfo`, các method `GetMapping*`/`UpdatePODOMapping` và các method xóa mapping.

- Procedure `P_ImportOrderExcel` tham chiếu staging `S_ORDER_DETAIL`, `S_SET_DETAIL`, rồi nhóm bảng `T_PO_INFO`, `T_PO_ADD_INFO`, `T_DO_INFO`, `T_ORDER_DETAIL`, `T_SET_INFO`, `T_SET_DETAIL`, `T_SET_SHIPMENT`, `T_CONTAINER_SET`, `T_PACK` và `T_BASIC_INFO`.
- Các cột nghiệp vụ chính: `T_PO_INFO(OrderNo, RevisionNo, SampleCode, ItemCode, Item, DocumentStatus, ETAWH, IsDel)`; `T_PO_ADD_INFO(OrderNo, VendorCode, Vendor, ManagementFactoryCode, BranchFactoryCode, AllocationOrderNumber)`; `T_DO_INFO(OrderNo, DONo, ProductOrderNo, ItemCode, ETAWH, Warehouse, ShipToPortCode, ShipToPort, IsDel)`; `T_ORDER_DETAIL(OrderNo, DetailNo, SKUCode, ColorCode, SizeCode, PatternDimensionCode, SampleCode, OrderQty_Pcs, IsDel)`.
- Set và mapping: `T_SET_INFO(OrderNo, DONo, SetCode, Quantity, IsDel)`; `T_SET_DETAIL(OrderNo, DONo, SetCode, SetDetailNo, Quantity, ColorCode, SizeCode, QtyPerSet, PickingUnit, IsDel)`; `T_SET_MAPPING(OrderNo, DONo, SetCode, Quantity, OriginalOrderNo, OriginalDONo, OriginalSetCode, AssignedQuantity)`; `T_SET_SHIPMENT(OrderNo, DONo, SetCode, Quantity, PackCnt, PreShipPackCnt, ActShipPackCnt, SetShipStatus, IsDel)`.
- View `V_PoInfo`/`V_DoInfo` nối PO/DO với sample, ETA, item, mapping set và số pack/container. `T_SET_MAPPING` xuất hiện trong các view mapping nhưng không có FK khai báo. Tên procedure xác nhận import SQL; các SOAP operation cụ thể chưa được liên kết trực tiếp với procedure.

#### C. Luồng set, đóng carton, RFID và xóa carton

SOAP liên quan gồm nhóm `GetSet*`, `GetSetDetail*`, `GetPack*`, `GetPackDetailList`, `GetRFIDData`, `SaveSetPack`, `SaveSetPackBasic`, `SavePack`, `DeletePack`, `SaveCartonNo` và nhóm random pack.

- Đọc set: `V_Set` tham chiếu `T_SET_INFO(DONo, OrderNo, SetCode, Quantity, IsDel)`, `T_SET_DETAIL(DONo, SetCode, QtyPerSet, PickingUnit)`, `T_SET_SHIPMENT(DONo, SetCode, PackCnt, PackType, PackWeight, SetShipStatus)`, `T_PACK_NUM(DONo, SetCode, StartNum, EndNum)`, `T_DO_INFO(DONo, ProductOrderNo, ShipToPortCode, Warehouse)`, `T_PO_INFO(OrderNo, SampleCode, ItemCode, Item, Year)` và `T_MST_PACK(PackType, TypeCode, Length, Width, Height, Volume, Weight)`. Procedure `P_SetCartonNo` còn tham chiếu `T_PACK_NUM_DETAIL(DONo, SetCode, FirstNum, Factory, WorkShop, StartNum, EndNum, CurrentNum, IsBreak, IsOver)`.
- Đọc detail: `V_SetDetail` dùng `T_SET_DETAIL(OrderNo, DONo, SetCode, SetDetailNo, Quantity, ColorCode, Color, SizeCode, Size, QtyPerSet, PickingUnit, IsDel)` và `T_PO_INFO(OrderNo, SampleCode, ItemCode, Item)`.
- Lưu pack: `P_SaveSetPack` và `P_SPLSaveSetPack` tham chiếu/ghi `T_PACK`, `T_PACK_DETAIL`, `T_PACK_RECORD`, `T_PACK_DETAIL_RECORD`, `T_PACK_NUM`, `T_PACK_NUM_DETAIL`, `T_SET_INFO`, `T_SET_SHIPMENT`, `T_CBM_INFO` và `T_METALCHECK_DETAIL`. Cột chính ở `T_PACK`: `InnerPackNum, DispPackNum, OrderNo, DONo, SetCode, SampleCode, PackType, ScanType, QtyPerSet, Factory, WorkShop, IsDel, SSCC, packkey`; `T_PACK_DETAIL`: `InnerPackNum, DispPackNum, OrderNo, DONo, SetCode, RFID, SKUCode, IsDel, IsMetalCheck, MetalCheckTime`. Với detail XML, dependency metadata xác nhận bảng được dùng nhưng không liệt kê hết column-level operation.
- Random pack: `P_SaveRandom` ghi `T_MST_RANDOM(AssortID, DONo, Year, SeasonCode, ItemCode, FactorySequenceNumber, SetCode, SkuQtyInfo, InputState, IsUsed, Remarks)` và `T_MST_RANDOM_DETAIL(Id, PatternDimensionCode, ColorCode, Color, SizeCode, Size, Qty)`; `P_DeleteMstRandom` tham chiếu ID của hai bảng này, `P_SPLSaveSetPack` tham chiếu header `T_MST_RANDOM`. `T_RANDOM_SET_NUM(OrderNo, SampleCode, ItemCode, Year, DONo, SetCode, SetNum)` có cấu trúc liên quan số set nhưng không có dependency tĩnh tìm được. Tên SOAP `SaveRandom` gần khớp procedure `P_SaveRandom`; luồng runtime vẫn cần ASMX để xác nhận.
- Lưu pack: `P_SaveSetPack` và `P_SPLSaveSetPack` tham chiếu/ghi `T_PACK`, `T_PACK_DETAIL`, `T_PACK_RECORD`, `T_PACK_DETAIL_RECORD`, `T_PACK_NUM`, `T_PACK_NUM_DETAIL`, `T_SET_INFO`, `T_SET_SHIPMENT`, `T_CBM_INFO` và `T_METALCHECK_DETAIL`. Cột chính ở `T_PACK`: `InnerPackNum, DispPackNum, OrderNo, DONo, SetCode, SampleCode, PackType, ScanType, QtyPerSet, Factory, WorkShop, IsDel, SSCC, packkey`; `T_PACK_DETAIL`: `InnerPackNum, DispPackNum, OrderNo, DONo, SetCode, RFID, SKUCode, IsDel, IsMetalCheck, MetalCheckTime`. Với detail XML, dependency metadata xác nhận bảng được dùng nhưng không liệt kê hết column-level operation.
- Xóa pack: `P_DeletePack` chuyển record sang `T_PACK_DELETE`, `T_PACK_DETAIL_DELETE`, `T_PACK_RECORD`, `T_PACK_DETAIL_RECORD`; cập nhật cờ xóa ở pack/detail và có tham chiếu container/metal-check/set shipment. Các cột audit `IsDel, Deleter, DeleteTime, Modifyer, ModifyTime, OperateTime, Type` giúp lưu vết thao tác.

#### D. Luồng booking, container và phân bổ pre-pack

SOAP liên quan gồm `QueryBookingDividPage`, `QueryBookingDetail`, `ActLoadDetail`, `GetMissingPackInfoByInnerContainerID`, `AddOrUpdateBooking`, `AddOrUpdateContainer`, `SubmitPrePacking*`, `UpdateBooking*`, `UpdateContainer*`, `deleteBooking`, `deleteContainer` và các method trạng thái.

- View `V_Booking` tổng hợp `T_BOOKING(InnerBookingId, DispBookingId, BookingRequestNo, BookingType, ShiptoPortCode, ShiptoPort, BookingShipStatus, IsDel, ActualEXF, InvoiceNo, DateOfInvoice, LCNo, LCPublishDate, LastClickTime, ClickCount)`, `T_BOOKING_CONTAINER(InnerBookingId, InnerContainerId, IsVirtual, IsDel)`, `T_CONTAINER(InnerContainerId, ContainerShipStatus, IsDel, Storage, UsedStorage)` và `T_CONTAINER_SET(InnerContainerId, ConPreShipPackCnt, ConActShipPackCnt, IsDel)`.
- View `V_Container` trả `InnerContainerId, DispContainerId, TypeCode, SealNumber, ETD, PreEFD, ShipType, Length, Width, Height, ShiptoPortCode, ShiptoPort, ConPreShipPackCnt, ConActShipPackCnt, Storage, UsedStorage, ContainerShipStatus, isChange`; các nguồn chính là `T_CONTAINER`, `T_MST_CONTAINER` và `T_CONTAINER_SET`.
- `P_UpdateBooking` ghi booking/container: `T_BOOKING(InnerBookingId, BookingRequestNo, ShiptoPortCode, ShiptoPort)`, `T_BOOKING_CONTAINER(InnerBookingId, InnerContainerId, IsVirtual, IsDel)`, `T_CONTAINER(ContainerType, ContainerShipStatus, DispContainerId, ETD, PreEFD, SealNumber, ShipType, Storage, ShiptoPort, isChange)`. Procedure đọc dữ liệu lịch sử từ `T_BOOKING_HISTORY`/`T_BOOKING_SET_HISTORY` và cập nhật `T_BOOKING_SUBDO_DETAIL`; cột pre-pack đáng chú ý: `BookingRequestNo, PONo, DONo, SubDoNo, SetCode, ShipmentQuantity, LoadQuantity, STATUS`.

#### E. Luồng quét tải carton vào container

SOAP `CheckPackageWithContainer` và `CheckPackageWithContainerRFID` trùng tên procedure và chữ ký tham số (`InnerContainerId`, pack number, DO, user, số lượng; bản RFID thêm `InnerPackNum`, `SetCode`, `PackType`). Đây là ánh xạ SQL chắc nhất.

- Procedure đọc `T_BOOKING(InnerBookingId, BookingRequestNo, BookingType, IsDel)`, `T_BOOKING_CONTAINER(InnerBookingId, InnerContainerId, IsDel, IsVirtual)`, `T_CONTAINER(InnerContainerId, DispContainerId, ContainerShipStatus, SealNumber, Storage, ShiptoPort, IsDel)`, `T_DO_INFO(DONo, Warehouse, IsDel)`, `T_PACK/ V_ALLPACK(InnerPackNum, DispPackNum, DONo, SetCode, SampleCode, PackType)` và `T_MST_PACK(PackType, Length, Width, Height)`.
- Procedure cập nhật liên kết tải `T_CONTAINER_PACK(InnerContainerId, InnerPackNum, ActShipTime, IsDel, SealNumber, SubDo, Creater, CreateTime)` và tổng hợp `T_CONTAINER_SET(InnerContainerId, DONo, SetCode, ConPreShipPackCnt, ConActShipPackCnt, ConSPLPreShipPackCnt, strSubDo, IsDel)`.
- Quy tắc booking/set phụ thuộc `T_BOOKING_SUBDO_DETAIL(BookingRequestNo, DONo, SubDoNo, SetCode, ShipmentQuantity, LoadQuantity, ModifyTime)` và mapping `T_SET_MAPPING(DONo, OriginalDONo, SetCode, OriginalSetCode)`. Cả hai procedure còn tham chiếu `T_BASIC_INFO(Type, Value, IsDel)` cho cấu hình và bản RFID có đọc `T_PACK_DELETE(InnerPackNum)`.
- Các SOAP `CheckPackageDelete`, `CheckChangeContainerPack`, `GetBookingScanFlag`, `GetConActShipPackCnt*` cùng nghiệp vụ nhưng chưa ánh xạ được từng method tới SQL module riêng.

#### F. Luồng shipment, packing list, stock và discrepancy

SOAP liên quan gồm `GetActPackingListDetail*`, `GetPackingListDetail`, `GetG1ExportDetail`, `GetStock*`, `GetDiscrepancyList`, `QueryShipmentResultReceiveBy*`, `QueryTSETSHIPMENTPackCnt` và `UpdateTSETSHIPMENTPackCnt`.

- Packing/stock: `V_Pack` dùng cột pack, DO, item, warehouse, ship-to port và kích thước carton nêu ở luồng A/C. `V_Stock` nối `T_BOOKING_CONTAINER(InnerContainerId, IsDel, IsVirtual)`, `T_CONTAINER_SET(InnerContainerId, DONo, SetCode, ConActShipPackCnt, IsDel)`, `T_DO_INFO(DONo, OrderNo, ProductOrderNo)`, `T_PO_INFO(OrderNo, IsDel)`, `T_SET_DETAIL(DONo, SetCode, ColorCode, SizeCode, PatternDimensionCode, QtyPerSet, IsDel)` và `T_SET_SHIPMENT(DONo, SetCode, PackCnt, Quantity, IsDel)`.
- Discrepancy: `V_DiscrepancyQuery` dùng `T_CONTAINER_PACK(InnerPackNum, ActShipTime)`, `T_PACK(InnerPackNum, DispPackNum, OrderNo, DONo, SetCode)`, `T_PO_INFO/ T_PO_INFO_HISTORY(OrderNo, DocumentStatus)` và `T_SET_SHIPMENT(OrderNo, DONo, SetCode, Quantity)`; view phát `Order_Qty`, `Pack_Qty`, `Ship_Qty`, `DiscrepancyCartonNo`.
- Các bảng nhận shipment có schema tương ứng `T_SHIPMENTRESULTRECEIVEBYDO(DONo, SubDoNo, TransportationMethod, ActualEXF, InvoiceNo, DateOfInvoice, LCNo, LCPublishDate, Comment)`, `...BYCONTAINER(DONo, SubDoNo, DispContainerId, ContainerType, SealNumber)`, `...BYPACK(DONo, SubDoNo, DispContainerId, SetCode, DispPackNum, PackKey, SSCC)`, `...BYSET(DONo, DispContainerId, SubDoNo, SetCode, SetTypeCode, ConActShipPackCnt, DispPackNum, Length, Width, Height, Weight, GrossWeight)` và `...BYSKU(DONo, SubDoNo, DispContainerId, SetCode, SKUCode, QtyPerSet)`. Các bảng này đang rỗng theo metadata và không có static SQL dependency tìm được; coi là schema ứng viên cho nhóm SOAP nhận kết quả, chưa thể xác nhận runtime.

#### G. Luồng kiểm kim và bad tag

SOAP liên quan gồm `AddMetalCheckRFID`, `GetMetalCheckDetail`, `GetMetalCheckDetailExport`, `SaveBadTag`, `GetBadTag`, `GetContactinfo` và trạng thái chức năng kiểm kim.

- Procedure `P_MetalCheckRFID` tham chiếu `T_METALCHECK_DETAIL(RFID, IsDel, Modifyer, ModifyTime)` và ghi lịch sử vào `T_METALCHECK_DETAIL_RECORD(OrderNo, DetailNo, SKUCode, BaggingAddress, RFID, IsDel, Creater, CreateTime, OperateTime, Type)`.
- View `V_MetalCheckDetail` kết hợp `T_METALCHECK_DETAIL(RFID, SKUCode, IsDel, Creater, CreateTime, Modifyer, ModifyTime)`, `T_ORDER_DETAIL(SKUCode, ItemCode, SampleCode, ColorCode, Color, SizeCode, Size, PatternDimensionCode)` và `T_USER(UserId, UserName)`; output có RFID, SKU/item, màu/cỡ, người thao tác và thời gian.
- `P_SaveBadTag` ghi `T_BADTAG(ReportDate, FactoryCode, FactoryName, TagSupplier, SampleCode, OrderNo, DetectedDate, Quantity, Reason, Remark, DONo, SetCode, POtotal, Contactinfo, Workshop, TagSupplierID)`. `V_BADTAG` trả `SetCode, DONo, ReportDate`.
- `P_SaveSetPack` còn liên hệ `T_METALCHECK_FUNCTION(WorkShop, MetalCheckFlag, IsDel)` và `T_METALCHECK_DETAIL`; cờ `T_PACK_DETAIL.IsMetalCheck`/`MetalCheckTime` lưu trạng thái theo RFID.

#### H. Luồng tài khoản, phân quyền và cấu hình

SOAP liên quan gồm `UserLogin`, `ChangeUserPassword`, `GetUser*`, `SaveUser`, `DeleteUser`, role/menu/function, `Get/Set/UpdateLoginSettingInfo`, `Get/SetDBSetting`, version, SKU whitelist và danh mục.

- User: `P_SaveUser`/`P_DeleteUser` tham chiếu `T_USER`; các field nghiệp vụ gồm `UserId, UserName, Password, UserType, UserStatus, Sex, Duty, Tel, Mobile, Address, Comment, LoginIP, LoginDevice, LoginTime, IsDel` và audit. `V_User` hiển thị các field này cùng `OldPassword`, `RePassword`, `IsOnline`, `SaveType`. Không đọc giá trị mật khẩu; cần kiểm tra quyền/projection trước khi trả view này qua SOAP.
- Role/menu: schema gồm `T_ROLE_INFO(RoleID, RoleName, Remarks, IsDel)`, `T_ROLE_FUNCTION(UserType, RootID, MenuID, FunID)`, `T_FUNCTION(FunID, MenuID, BtnID, BtnName, Sort)`, `T_MENU_INFO(MenuID, PageLevel, ParentID, PageName, ModuleClassName, OpenFlag, Sort)`. `V_User` dùng `T_ROLE_INFO`; dependency cụ thể của SOAP role/menu không xác định từ SQL catalog.
- Cấu hình client: `T_LOGINSETTING_INFO(HostName, HostIp, CpuNmae, DispName, macId, HostId, ServerAddress, ServerPort, UpdatePath, rfidLanguage, AppVersion, PrintWay, CartonLabel, PrinterName, PrintPage, Factory, WorkShop, ReadInterval, OneScanInterval, ReaderPath, AntennaIP, AntennaPort, AntennaNumber, AntennaPower, Sensitivity, ConsecutivePower, CreateTime)`. `T_BASIC_INFO(Type, Value, IsDel)` là bảng cấu hình chung được nhiều procedure tham chiếu.
- SKU whitelist: `P_SaveSKU`/`P_DeleteSKU` dùng `T_SKU_WhiteList(SKUCode, Comment, IsDel, Creater, CreateTime, Modifyer, ModifyTime, Deleter, DeleteTime)`.

#### I. Các khoảng trống đối chiếu

- Không thể kết luận chính xác từng method trong 245 SOAP operation gọi SQL object nào chỉ từ WSDL và SQL database. SOAP server có thể gọi view/procedure, chạy SQL inline, dùng dynamic SQL hoặc đi qua service khác.
- `sys.dm_sql_referenced_entities` cho biết dependency tĩnh cấp module; một số procedure nhận XML và viết bảng detail nhưng metadata không liệt kê hết column-level mapping. Tên bảng/field được nêu ở các trường hợp này là schema/module evidence, không phải log thực thi.
- Với operation không có procedure/view phụ thuộc tương ứng, báo cáo chỉ ghi bảng/cột ứng viên theo model và tên nghiệp vụ. Cần mã ASMX hoặc query trace được phê duyệt để xác nhận tuyệt đối.

### 6.4 Chất lượng ràng buộc và lưu ý vận hành

- Không có foreign key constraint nào được khai báo. Do đó quan hệ PO/DO/set/pack/booking/container nhiều khả năng được giữ bằng quy tắc trong ứng dụng hoặc stored procedure. Metadata này không cho biết hiện có orphan record hay không; chưa chạy kiểm tra dữ liệu đó.
- 22 bảng không khai báo primary key: `T_BOOKING_CONTAINER`, `T_BOOKING_FROM_SPL`, `T_BOOKING_HISTORY`, `T_BOOKING_SET_FROM_SPL`, `T_BOOKING_SET_HISTORY`, `T_BOOKING_SUBDO_DETAIL`, `T_CONTAINER_SET`, `T_DISCREPANCY_LIST`, `T_DO_INFO_FROM_SPL`, `T_DO_INFO_HISTORY`, `T_METALCHECK_FUNCTION`, `T_METALCHECK_FUNCTION_HISTORY`, `T_MST_RANDOM_DETAIL`, `T_ORDER_DETAIL_FROM_SPL`, `T_ORDER_DETAIL_HISTORY`, `T_SET_DETAIL_FROM_SPL`, `T_SET_DETAIL_HISTORY`, và 5 bảng `T_SHIPMENTRESULTRECEIVEBY*`. Thiếu PK không tự chứng minh có dòng trùng; trước khi thay đổi cần kiểm tra unique index, cách ghi đồng thời và các truy vấn phụ thuộc.
- `T_USER` có cột `Password` kiểu `varchar(50)`. Chỉ xem metadata nên chưa thể xác định cách lưu là hash hay dạng khác; không truy vấn giá trị. Nên xác nhận cách xử lý mật khẩu trong mã xác thực phía server.
- Dependency catalog không bắt được mọi tham chiếu tạo bằng dynamic SQL hoặc một số đối tượng phụ thuộc ngoài database. Cần mã server ASMX để chốt chính xác SOAP method nào gọi procedure/view nào.
- WSDL còn công bố `GetComboBoxItem(strSql:string)`. Schema SQL không chứng minh đầu vào này được thực thi trực tiếp, nhưng nên rà soát implementation/ủy quyền/parameterization phía ASMX trước khi cho phép truy cập rộng.

### 6.5 Kết luận tích hợp

Schema và procedure xác nhận được các miền dữ liệu chính: booking/container, pack/RFID, PO/DO/set và metal check. Dependency phía SQL hỗ trợ mạnh cho ánh xạ SOAP theo chức năng, đặc biệt hai operation xác nhận carton vào container. Tuy vậy, liên kết giữa SOAP và database vẫn là ánh xạ theo hợp đồng WSDL cộng với dependency SQL; muốn chứng minh đầy đủ luồng runtime cần kiểm tra mã server ASMX hoặc log truy vấn được phép chia sẻ.

### 7.6 Khảo sát dữ liệu đóng thùng thực tế và phương án lưu hằng ngày (2026-12-16)
Đã kết nối trực tiếp named instance `192.168.1.249\RFID_HOAN_THANH`, database `UNIQLO` bằng ODBC Driver 17, `Encrypt=yes;TrustServerCertificate=yes;ApplicationIntent=ReadOnly`; chỉ chạy `SELECT` vào bảng nghiệp vụ và catalog, không gọi procedure, không ghi dữ liệu. Login được thử có quyền `SELECT` trên `T_PACK`, `T_PACK_DETAIL`, `T_PACK_DELETE`, `T_PACK_RECORD`. Không lưu thông tin đăng nhập trong tài liệu hoặc mã nguồn. Thời gian server khi kiểm tra: 2026-12-16 10:12, lệch UTC +07:00. Số liệu là snapshot của database đang hoạt động, thay đổi giữa các truy vấn.

| Nguồn | Kết quả khảo sát | Vai trò |
| --- | --- | --- |
| `dbo.T_PACK` | Khoảng 278,7 nghìn carton, `InnerPackNum` là PK; 100% `ScanType='RFID'`, `IsDel=0`; `CreateTime` từ 2025-07-25 đến hiện tại. `ModifyTime` và `DeleteTime` đều NULL ở thời điểm khảo sát. | Header carton, số carton hiển thị `DispPackNum`, PO `OrderNo`, `DONo`, `SetCode`, `SampleCode`, `QtyPerSet`, `PackType`, `Factory`, `WorkShop`, `packkey`, `SSCC`, `CreateTime`, cờ xóa. `SSCC` rỗng ở toàn bộ dòng khảo sát; không dùng làm khóa. |
| `dbo.T_PACK_DETAIL` | Khoảng 988 nghìn RFID thuộc khoảng 82,9 nghìn carton; PK `RFID` (`binary(32)`), `CreateTime` từ 2026-06-19. Mọi dòng có `SKUCode` và `IsDel=0` trong snapshot. | RFID/SKU, trạng thái kiểm kim (`IsMetalCheck`, `MetalCheckTime`), thời điểm tạo/xóa; liên kết `InnerPackNum`. RFID cũ trước 2026-06-19 không có trong bảng này; không suy diễn rằng carton cũ không chứa hàng. |
| `dbo.T_PACK_DELETE`, `dbo.T_PACK_DETAIL_DELETE` | Khoảng 70,6 nghìn và 83,7 nghìn bản ghi lịch sử xóa; `ID` là PK, `OperateTime` là thời điểm sự kiện. Ngày 2026-12-15 có 21 sự kiện xóa carton (21 `InnerPackNum`). Không có carton xóa nào còn cùng `InnerPackNum` trong `T_PACK` tại lúc kiểm tra. | Phải nhập để phản ánh xóa sau khi đã sao lưu; chỉ lấy `T_PACK` sẽ bỏ sót carton biến mất. |
| `dbo.T_PACK_RECORD`, `dbo.T_PACK_DETAIL_RECORD` | Có sự kiện `Type=0` và `Type=2` trong ngày khảo sát; PK `ID`, có `OperateTime`. | Nhật ký bổ sung để đối chiếu, không coi là danh sách carton hiện hành vì có thể lặp lại/có trạng thái cũ. |

Mẫu tải: 2026-12-15 có 794 carton mới, 9.368 dòng chi tiết sản phẩm; 2026-12-14 có 735 carton, 8.940 dòng chi tiết. Với hai ngày này, 1.529 carton được tạo đều có detail; số detail mỗi carton bằng `QtyPerSet`. Đây chỉ là đối soát mẫu, không bảo đảm toàn bộ lịch sử. Khoảng 145 nghìn carton `T_PACK` có `CreateTime` trước 2026-06-19, trong khi bảng detail hiện hành không có dòng nào trước ngày đó. Không thấy index với cột khóa `CreateTime`/`ModifyTime`/`DeleteTime` của `T_PACK`, cũng không thấy index trên `OperateTime` ở `T_PACK_DELETE`/`T_PACK_RECORD`; quét theo ngày trên bảng hiện có có thể tốn tài nguyên. `T_PACK_DETAIL` có index theo `CreateTime` và `InnerPackNum`.

**Quy tắc mã nghiệp vụ do người dùng xác nhận:** `T_PACK.SampleCode` mới là mã gốc dùng cho báo cáo; lấy hai ký tự đầu làm **mã thị trường**, phần còn lại làm **mã hàng**. Ví dụ `01217H060C` ⇒ thị trường `01`, mã hàng `217H060C`; `01317H001A` ⇒ `01` / `317H001A`; `25217H001B` ⇒ `25` / `217H001B`. `V_Pack.ItemCode` như `211-491661(71-21)` là mã sản phẩm khác, không thay cho mã hàng này. `ShipToPortCode`/`ShipToPort` là cảng đến, không dùng để suy ra mã thị trường. Chỉ tách mã khi `SampleCode` có ít nhất 3 ký tự; mã thiếu hoặc ngắn cần ghi nhận lỗi thay vì tự đoán.

Mẫu ngày 2026-12-15 sau khi tách mã và nhóm `V_PackDetail` theo màu/size (không lấy giá trị RFID):

| `InnerPackNum` / số thùng | Mã gốc | Thị trường | Mã hàng | `ColorCode` | `Color` | `SizeCode` | `Size` | Số lượng |
| --- | --- | --- | --- | --- | --- | --- | --- | ---: |
| `1498765` / `00910` | `01217H060C` | `01` | `217H060C` | `37` | BROWN | `006` | XL | 12 |
| `1498762` / `01756` | `01217H060C` | `01` | `217H060C` | `37` | BROWN | `005` | L | 12 |
| `1498749` / `00310` | `01317H001A` | `01` | `317H001A` | `30` | NATURAL | `005` | L | 24 |
| `1498747` / `00158` | `01317H001A` | `01` | `317H001A` | `30` | NATURAL | `005` | L | 24 |
| `1498740` / `00006` | `25217H001B` | `25` | `217H001B` | `00` | WHITE | `003` | S | 8 |

Dữ liệu trả về/Frappe bắt buộc gồm **cả** `ColorCode`, `Color`, `SizeCode`, `Size`, số lượng nhóm, mã hàng, mã thị trường và khóa carton/PO/DO/ngày để đối soát. Giữ mã màu/size dạng chuỗi để không mất số 0 đầu (`00`, `006`); không dùng tên thay mã hoặc ngược lại. Không cần lưu mã RFID. Với carton cũ không có detail, `QtyPerSet` cho tổng thùng nhưng không chứng minh được phân bố màu/size; đánh dấu chưa có chi tiết.

**Đồng bộ vào Frappe:** Đã thêm job `daily_long` và DocType `Finished Good Pack Archive` theo quy tắc dưới đây; cần migrate và cấu hình tài khoản SQL trên site trước khi chạy. Chưa thực hiện backfill dữ liệu cũ.
1. Chốt phạm vi nghiệp vụ: nguồn trên là carton **đã được tạo/đóng gói**, không phải xác nhận **đã sản xuất xong** hoặc **đã xuất hàng**. Nếu yêu cầu là hoàn tất sản xuất, cần đối chiếu trạng thái công đoạn với chủ hệ thống. Nếu cần biết đã tải container, đọc `T_CONTAINER_PACK` riêng; không dùng thời điểm tải làm thời điểm đóng gói.
2. Backfill carton hiện hành theo `T_PACK.InnerPackNum`, phân trang/đọc theo khóa ngoài giờ vận hành. Đếm và nhóm detail theo `InnerPackNum`, `ColorCode`/`Color`, `SizeCode`/`Size`/`SKUCode` trong SQL; không chuyển/lưu mã RFID trong Frappe. Với carton trước 2026-06-19 không có detail, đánh dấu thiếu phân bố màu/size, vẫn giữ `QtyPerSet` làm tổng thùng. Thùng bị xóa đọc `T_PACK_DELETE` + `T_PACK_DETAIL_DELETE`, giữ trạng thái xóa. Dùng tài khoản SQL chỉ có `SELECT` và kết nối qua mạng tin cậy/TLS với chứng chỉ được xác thực trước khi vận hành.
3. Job hằng ngày chạy sau khi ngày SQL (+07:00) kết thúc: đọc `T_PACK` với `CreateTime >= ? AND CreateTime < ?`, nhóm detail của các carton chọn và tái đọc carton có detail phát sinh muộn theo `T_PACK_DETAIL.CreateTime`. Đọc sự kiện xóa qua `T_PACK_DELETE.OperateTime` theo khoảng nửa mở `[đầu ngày, đầu ngày sau)`. Job bắt kịp ngày thiếu kể từ checkpoint, chạy lại ba ngày gần nhất, ghi checkpoint sau từng ngày thành công; cần backfill thủ công nếu chậm hơn ba ngày. Upsert theo Company + `InnerPackNum` + nhóm màu/size/SKU, lưu sự kiện xóa gần nhất qua `T_PACK_DELETE.ID`. Không log credentials; giữ bản ghi xóa để đối soát.
4. Đối soát số carton, tổng `QtyPerSet`, tổng chi tiết đã nhóm và số sự kiện xóa mỗi ngày; cảnh báo khi thiếu/trùng, lưu lỗi từng batch và cho chạy lại. `T_PACK` không có thời điểm sửa đáng tin trong snapshot, vì vậy watermark `ModifyTime` sẽ bỏ sót cập nhật; cần định kỳ đối chiếu lại carton hiện hành theo khóa và nhật ký `T_PACK_RECORD`. Đánh giá tải SQL với DBA trước khi chạy daily/backfill; cân nhắc index thời gian trên nguồn **chỉ khi DBA phê duyệt**, không tự tạo index.

Truy vấn kiểm tra ngày mẫu (chỉ đọc, tham số hóa khi đưa vào job):
```sql
SELECT p.InnerPackNum, p.DispPackNum, p.OrderNo, p.DONo, p.SetCode,
       p.SampleCode, LEFT(p.SampleCode, 2) AS MarketCode,
       SUBSTRING(p.SampleCode, 3, LEN(p.SampleCode)) AS ProductCode,
       p.QtyPerSet, p.IsDel, p.CreateTime
FROM dbo.T_PACK AS p
WHERE p.CreateTime >= ? AND p.CreateTime < ?;

SELECT d.InnerPackNum, d.SKUCode, d.ColorCode, d.Color,
       d.SizeCode, d.Size, COUNT_BIG(*) AS Quantity
FROM dbo.V_PackDetail AS d
WHERE d.InnerPackNum = ? AND d.IsDel = 0
GROUP BY d.InnerPackNum, d.SKUCode, d.ColorCode, d.Color, d.SizeCode, d.Size;

SELECT x.ID, x.InnerPackNum, x.OperateTime, x.Type
FROM dbo.T_PACK_DELETE AS x
WHERE x.OperateTime >= ? AND x.OperateTime < ?;
```
`V_PackDetail` đã cung cấp màu/size trong truy vấn mẫu; cần kiểm tra join bên trong view không nhân số lượng trên các carton khác và đánh giá plan/tải trước khi vận hành. Trước triển khai cần quyết định retention, phân quyền xem dữ liệu, cách xử lý carton bị xóa, và có cần backfill toàn bộ lịch sử hay chỉ từ ngày bắt đầu đồng bộ.

### 7.7 Trạng thái Load Cont và thùng trong container (khảo sát 2026-12-16)

Khảo sát trực tiếp `UNIQLO` bằng `SELECT` chỉ đọc trên schema, định nghĩa view/procedure và dữ liệu mẫu. Ảnh phần mềm có bộ lọc booking `Created`, `Pre Loading`, `Pre Loading Finished`, `Truck Loading`, `Shipped`. Hai bảng trạng thái trong nguồn là `T_BOOKING.BookingShipStatus` và `T_CONTAINER.ContainerShipStatus`. `V_Booking.T_BookingShipStatus` là mã booking dạng chuỗi; `V_Booking.BookingShipStatus` lại là **MIN** trạng thái các container, không nên nhầm hai cột. Ảnh booking `B26121100002`, `B26121000005`, `B26100200006`, `B26092400001` hiển thị `Truck Loading`; cả bốn có `T_BOOKING.BookingShipStatus=3` trong nguồn. Mã `2` xuất hiện với booking còn ở giai đoạn trước khi tải, tương ứng ứng viên `Pre Loading Finished`; chưa thấy mã `0`/`1` trên booking/container hiện hành, nên chưa thể chứng minh quy tắc `Created`/`Pre Loading` ở DB từ snapshot này. Đối chiếu thêm UI/server gốc nếu cần hai trạng thái sớm đó.

**Hai mốc độc lập cho mỗi thùng:** `T_CONTAINER_PACK(InnerPackNum, InnerContainerId, IsDel=0, ActShipTime)` là liên kết thùng **đã quét xếp lên container**; SQL của `CheckPackageWithContainer*` chèn `ActShipTime=GETDATE()` và đổi trạng thái container/booking sang `3`, không xác nhận đã rời kho. `T_CONTAINER(ContainerShipStatus=4, ActEFD IS NOT NULL, IsDel=0)` là chỉ báo **Shipped theo phần mềm nguồn**, ngày `ActEFD` không có giờ. `3` là `Truck Loading` khi thùng đã xếp. Không có liên kết thì thùng `Not Loaded` dù booking liên quan có trạng thái khác; thiếu/xung đột mã hoặc nhiều container phải là `Unknown`, không đoán đã xuất. `T_BOOKING_CONTAINER` nối container với booking nhưng có thể thiếu; `BookingShipStatus` chỉ là trạng thái booking, không thay trạng thái thùng. `T_CONTAINER_RECORD` không có dòng lúc kiểm tra. Không có bằng chứng vận đơn/giao hàng đích đến chỉ từ cờ `4`.

Snapshot 2026-12-16 khoảng 13:24 (+07:00): 231.355 liên kết thùng-container đang hiệu lực, tất cả có `ActShipTime`; 3.107 liên kết thuộc container mã `3`, 228.248 thuộc mã `4`. Container chưa xóa: mã `2` có 1.438 (không có `ActEFD`), mã `3` có 968 (không có `ActEFD`), mã `4` có 1.051 (đều có `ActEFD`). Booking chưa xóa: mã `2` có 637, mã `3` có 17, mã `4` có 917. Có 1.713 container không có liên kết booking đang hiệu lực theo điều kiện `IsDel=0, IsVirtual=0`; không suy ra booking từ số container. Không thấy thùng nào có trên một liên kết `T_CONTAINER_PACK` hiệu lực ở snapshot, nhưng vẫn phải xử lý nếu sau này xảy ra. Năm thùng mẫu (`1498765`, `1498762`, `1498749`, `1498747`, `1498740`) chưa có liên kết container ở lần kiểm tra. Thùng `1498900` tải lúc 2026-12-16 12:33, container mã `3`, `ActEFD=NULL`, booking mã `3`; thùng `1498114` tải lúc 2026-12-15 08:51, container mã `4`, `ActEFD=2026-12-15`, booking mã `4`.

Truy vấn mẫu theo **khóa `InnerPackNum`** (không dùng `DispPackNum` vì không duy nhất; tham số hóa):
```sql
SELECT cp.InnerPackNum, cp.ActShipTime, c.InnerContainerId, c.DispContainerId,
       c.ContainerShipStatus, c.ActEFD, b.InnerBookingId, b.BookingShipStatus
FROM dbo.T_CONTAINER_PACK AS cp
JOIN dbo.T_CONTAINER AS c ON c.InnerContainerId = cp.InnerContainerId AND c.IsDel = 0
LEFT JOIN dbo.T_BOOKING_CONTAINER AS bc ON bc.InnerContainerId = c.InnerContainerId
    AND bc.IsDel = 0 AND bc.IsVirtual = 0
LEFT JOIN dbo.T_BOOKING AS b ON b.InnerBookingId = bc.InnerBookingId AND b.IsDel = 0
WHERE cp.InnerPackNum = ? AND cp.IsDel = 0;
```
`T_CONTAINER_PACK` có PK `(InnerContainerId, InnerPackNum)` nhưng không có leading index `InnerPackNum` trong khảo sát; đọc hàng loạt theo pack có thể quét bảng. `T_CONTAINER.ActEFD`/`ModifyTime` và `T_CONTAINER_PACK.ActShipTime` không có index thời gian; DBA cần xem plan trước khi backfill lớn, không tự sửa DB nguồn. Kết quả chỉ phản ánh **trạng thái hiện tại lúc đọc**, không phải trạng thái lịch sử tại ngày đóng thùng. Đồng bộ Frappe lưu `load_status` theo thùng (`Not Loaded` / `Truck Loading` / `Shipped` / `Unknown`), đồng thời lưu mã và nhãn `booking_status` độc lập; không áp bộ lọc booking `Pre Loading Finished` cho thùng chưa xếp. Job cập nhật thùng đóng ngày cũ nếu `ActShipTime`, `ActEFD` hoặc `ModifyTime` trong ngày đồng bộ; chạy lại khoảng gần nhất để nhận thay đổi muộn. Những thay đổi nguồn ngoài cửa sổ hoặc không cập nhật cột thời gian cần backfill/đối soát lại; backfill một khoảng chỉ làm mới thùng đã lưu hoặc có hoạt động trong khoảng ấy. Thùng xóa không còn liên kết container phải giữ `is_deleted` độc lập và đặt trạng thái `Unknown`; không suy ra thùng đó chưa từng xuất.

## 8. Catalog 245 operation

Ký hiệu:
- Tham số trong ngoặc là phần tử request và kiểu dữ liệu WSDL.
- => T là kiểu phần tử MethodResult.
- ref=a,b nghĩa là response trả lại các phần tử đó.
- => void nghĩa là response không có phần tử MethodResult.

```text
ActLoadDetail(bookingId:string, innerContainerId:string) => ArrayOfPrePackingModel
AddMetalCheckRFID(lstMetalCheckDETAIL:ArrayOfMetalCheckDETAIL, user:UserInfo, strError:string) => boolean | ref=strError
AddOrUpdateBooking(bookingmodel:BookingModel, userName:string, isEdti:boolean, errMsg:string) => boolean | ref=errMsg
AddOrUpdateBookingHistory(bookingmodel:BookingHistoryModel, userName:string, errMsg:string) => boolean | ref=errMsg
AddOrUpdateContainer(bookingId:string, containerModel:ContainerModel, userName:string, isEdti:boolean, errMsg:string) => boolean | ref=errMsg
AddOrUpdateContainerInternal(bookingId:string, containerModel:ContainerModel, userName:string, isEdti:boolean, errMsg:string) => boolean | ref=errMsg
CanUpdatePoInfo(poheadinfo:PoHeadInfo) => boolean
CartonScanConfirm(cartonScanModel:CartonScanModel, CSC_Url_Value:string, CSC_TimeOut_Value:string, strError:string) => boolean | ref=strError
ChangeUserPassword(user:UserInfo, ChangeUser:UserInfo, strError:string) => boolean | ref=strError
CheckBookingRecord(lst:ArrayOfBookingContainerSendInfo, InnerBookingId:string, strError:string) => boolean | ref=lst,strError
CheckChangeContainerPack(BookingId:string, strError:string) => boolean | ref=strError
CheckCloudLog(strError:string) => boolean | ref=strError
checkCSCapi(type:string, CSC_Flag_Value:string, CSC_Url_Value:string, CSC_TimeOut_Value:string, strError:string) => boolean | ref=CSC_Flag_Value,CSC_Url_Value,CSC_TimeOut_Value,strError
CheckDiscrepancyList(POList:ArrayOfString, strError:string) => boolean | ref=POList,strError
CheckPackageDelete(lstInnerPackNum:ArrayOfString, errMsg:string) => void | ref=errMsg
CheckPackageWithContainer(innerContainerId:string, dspPackNum:string, dono:string, userName:string, loadNum:int, sampleCode:string, shiptoPort:string, occupancyStorageRatio:decimal, warehouse:string, isRemind:string, errMsg:string) => void | ref=sampleCode,shiptoPort,occupancyStorageRatio,warehouse,isRemind,errMsg
CheckPackageWithContainerRFID(innerContainerId:string, dspPackNum:string, innerPackNum:string, dono:string, userName:string, loadNum:int, setCode:string, packType:string, shiptoPort:string, occupancyStorageRatio:decimal, warehouse:string, isRemind:string, errMsg:string) => void | ref=shiptoPort,occupancyStorageRatio,warehouse,isRemind,errMsg
CheckPickingUnit(set:SetInfo, lstSet:ArrayOfSetInfo, strError:string) => boolean | ref=lstSet,strError
CheckSetInCludeNormal(model:PackInfo, lstRFID:ArrayOfPoDetailInfo, DoNo:string, SetCode:string, strError:string) => boolean | ref=DoNo,SetCode,strError
ClearLoginTime(user:UserInfo, ClearUser:UserInfo, strError:string) => boolean | ref=strError
CloseDo(model:DoInfo, user:UserInfo, strError:string) => boolean | ref=strError
deleteBooking(bookingID:string, userName:string, errMsg:string) => boolean | ref=errMsg
deleteContainer(bookingId:string, containerID:string, userName:string, errMsg:string) => boolean | ref=errMsg
deleteContainerInternal(bookingId:string, containerID:string, userName:string, errMsg:string) => boolean | ref=errMsg
DeleteContainerType(model:ContainerTypeInfo, user:UserInfo, strError:string) => boolean | ref=strError
DeletePack(packList:ArrayOfPackInfo, user:UserInfo, strError:string) => boolean | ref=strError
DeletePackType(model:PackTypeInfo, user:UserInfo, strError:string) => boolean | ref=strError
DeletePODOMappingByDONo(model:PODOMappingModel, strError:string) => boolean | ref=strError
DeletePODOMappingByOrderNo(model:PODOMappingModel, strError:string) => boolean | ref=strError
DeleteRoleByID(roleID:int, strError:string) => boolean | ref=strError
DeleteSKUList(model:SKUListInfo, user:UserInfo, strError:string) => boolean | ref=strError
DeleteUser(model:UserInfo, user:UserInfo, strError:string) => boolean | ref=strError
DelPackRandom(Id:string, strError:string) => boolean | ref=strError
GetActOrderSum(poexportInfo:ArrayOfPoExportInfo, pono:string, strError:string) => boolean | ref=poexportInfo,strError
GetActOrderSumByDoNo(poexportInfo:ArrayOfPoExportInfo, pono:string, dono:string, strError:string) => boolean | ref=poexportInfo,strError
GetActPackingListDetail(containerID:string, doNO:string) => ArrayOfActPackingListInfoModel
GetActPackingListDetailByHoldUser(containerID:string, doNO:string) => ArrayOfActPackingListInfoModel
GetActWSSum(poexportInfo:ArrayOfPoExportInfo, pono:string, workshop:string, strError:string) => boolean | ref=poexportInfo,strError
GetActWSSumByDoNo(poexportInfo:ArrayOfPoExportInfo, pono:string, dono:string, workshop:string, strError:string) => boolean | ref=poexportInfo,strError
GetALLStockList(modelList:ArrayOfStockInfo, model:StockInfo, strError:string) => boolean | ref=modelList,strError
GetAppVersionByVersion(model:AppVersionInfo, strError:string) => boolean | ref=model,strError
GetBadTag(model:BadTaginfo, user:UserInfo, strError:string) => boolean | ref=model,strError
GetBasicInfoByKey(key:string) => string
GetBookingFlg() => string
GetBookingScanFlag(bookingID:string, innerContainerID:string) => boolean
GetCartonInfo(poexportInfo:ArrayOfPoExportInfo, pono:string, strError:string) => boolean | ref=poexportInfo,strError
GetCartonSum(poexportInfo:ArrayOfPoExportInfo, pono:string, strError:string) => boolean | ref=poexportInfo,strError
GetCartonSumByDoNo(poexportInfo:ArrayOfPoExportInfo, pono:string, dono:string, strError:string) => boolean | ref=poexportInfo,strError
GetComboBoxItem(strSql:string) => ArrayOfComboBoxItem
GetComboBoxItemByKey(key:string, comboxBoxItemList:ArrayOfComboBoxItem, strError:string) => boolean | ref=comboxBoxItemList,strError
GetCompanyName(OrderNo:string, strError:string) => string | ref=strError
GetConActShipPackCnt(containerId:string, dono:string, setcode:string) => int
GetConActShipPackCntInternal(containerId:string, dono:string, setcode:string) => int
GetConfig(model:HttpRequestConfig, strError:string) => boolean | ref=model,strError
getConPreShipPackCntByID(innerContainerId:string) => boolean
getConPreShipPackCntByIDInternal(innerContainerId:string) => boolean
GetContactinfo() => ArrayOfBadTaginfo
GetContainer() => ArrayOfMSTContainerModel
GetContainerInternal() => ArrayOfMSTContainerModel
GetContainerType(model:ContainerTypeInfo, user:UserInfo, strError:string) => boolean | ref=model,strError
GetContainerTypeListByPage(modelList:ArrayOfContainerTypeInfo, model:ContainerTypeInfo, page:DividPage, user:UserInfo, strError:string) => boolean | ref=modelList,page,strError
GetDBSetting(type:string, SetValue:string, strError:string) => boolean | ref=SetValue,strError
GetDelPackForExprot(modelList:ArrayOfPackInfo, model:PackInfo, strError:string) => boolean | ref=modelList,strError
GetDelPackList(modelList:ArrayOfPackInfo, model:PackInfo, page:DividPage, user:UserInfo, strError:string) => boolean | ref=modelList,page,strError
GetDelReason() => ArrayOfDelReason
GetDiscrepancyList(modelList:ArrayOfDiscrepancyInfo, model:DiscrepancyInfo, strError:string) => boolean | ref=modelList,strError
GetDOInfoList(doModelList:ArrayOfDoInfo, model:DoInfo, strError:string) => boolean | ref=doModelList,strError
GetDOInfoListByCondition(doModelList:ArrayOfDoInfo, model:DoInfo, strError:string) => boolean | ref=doModelList,strError
GetDOInfoListByExcelCondition(doModelList:ArrayOfDoInfo, lstExcelInfo:ArrayOfDoInfo, strError:string) => boolean | ref=doModelList,strError
GetDoList(modelList:ArrayOfDoInfo, model:DoInfo, user:UserInfo, strError:string) => boolean | ref=modelList,strError
GetEPCCheckItem() => ArrayOfEPCCheckItem
GetFactCode(orderNo:string, strError:string) => string | ref=strError
GetG1ExportDetail(container:string, doNO:string) => ArrayOfG1DetailModel
GetInitCartonNum(Num:int, strError:string) => boolean | ref=Num,strError
GetItemcodeByNo(dono:string) => ArrayOfString
GetMappingDoInfoByCondition(mappingDOModelList:ArrayOfMappingDoInfoModel, model:MappingDoInfoModel, strError:string) => boolean | ref=mappingDOModelList,strError
GetMappingDoInfoNewByCondition(mappingDOModelList:ArrayOfMappingDoInfoModel, model:MappingDoInfoModel, page:DividPage, strError:string) => boolean | ref=mappingDOModelList,page,strError
GetMappingPoInfoNewByCondition(mappingPOModelList:ArrayOfMappingPoInfoModel, model:MappingPoInfoModel, page:DividPage, strError:string) => boolean | ref=mappingPOModelList,page,strError
GetMetalCheckDetail(lstMetalCheckResult:ArrayOfMetalCheckResult, model:MetalCheckResult) => boolean | ref=lstMetalCheckResult
GetMetalCheckDetailExport(lstMetalCheckDETAIL:ArrayOfMetalCheckResult, model:MetalCheckResult) => boolean | ref=lstMetalCheckDETAIL
GetMinContainerPackDate(InnerBookingId:string, strError:string) => dateTime | ref=strError
GetMissingPackInfoByInnerContainerID(innerContainerID:string, lstPackInfo:ArrayOfPackInfo) => boolean | ref=lstPackInfo
getMstContainerByID(containerTypeCode:string) => ArrayOfMSTContainerModel
GetMstRandomInfo(packRandomHeader:PackRandom, DONo:string, strError:string) => boolean | ref=packRandomHeader,strError
GetMstRandomListByPage(modelList:ArrayOfPackRandom, model:PackRandom, page:DividPage, strError:string) => boolean | ref=modelList,page,strError
GetNewBookingID() => string
GetNewContainerID() => string
GetNoChangeFlg() => string
GetOrderDoList(modelList:ArrayOfDoInfo, model:PoInfo, strError:string) => boolean | ref=modelList,strError
GetOrderListByPage(modelList:ArrayOfPoInfo, model:PoInfo, page:DividPage, user:UserInfo, strError:string) => boolean | ref=modelList,page,strError
GetOrderPOAddList(modelList:ArrayOfPoAddInfo, model:PoInfo, strError:string) => boolean | ref=modelList,strError
GetOrderPODetailList(modelList:ArrayOfPoDetailInfo, model:PoInfo, strError:string) => boolean | ref=modelList,strError
GetOrderQtyCode(orderNo:string, strError:string) => decimal | ref=strError
GetOrderSetDetailList(modelList:ArrayOfSetDetailInfo, model:PoInfo, strError:string) => boolean | ref=modelList,strError
GetOrderSetList(modelList:ArrayOfSetInfo, model:PoInfo, strError:string) => boolean | ref=modelList,strError
GetPack(model:PackInfo, user:UserInfo, strError:string) => boolean | ref=model,strError
GetPackBasicBySet(model:PackInfo, set:SetInfo, user:UserInfo, strError:string) => boolean | ref=model,strError
GetPackDetailList(modelList:ArrayOfPackDetailInfo, model:PackDetailInfo, user:UserInfo, strError:string) => boolean | ref=modelList,strError
GetPackForExprot(modelList:ArrayOfPackInfo, model:PackInfo, strError:string) => boolean | ref=modelList,strError
GetPackingListConst(innerContainerId:string, dateOfEncasement:string, address:string, tel:string) => void | ref=dateOfEncasement,address,tel
GetPackingListDetail(containerID:string) => ArrayOfPackingListDetailModel
GetPackList(modelList:ArrayOfPackInfo, model:PackInfo, user:UserInfo, strError:string) => boolean | ref=modelList,strError
GetPackListByPage(modelList:ArrayOfPackInfo, model:PackInfo, page:DividPage, user:UserInfo, strError:string) => boolean | ref=modelList,page,strError
GetPackRandomDetailList(modelList:ArrayOfPackRandomDetail, model:PackRandomDetail, strError:string) => boolean | ref=modelList,strError
GetPackRandomInfo(DONo:string, skuQtyInfo:string, packRandomModel:PackRandom, strError:string) => boolean | ref=packRandomModel,strError
GetPackSum(packCount:int, qtyPerCount:int, model:PackInfo, user:UserInfo, strError:string) => boolean | ref=packCount,qtyPerCount,strError
GetPackType(model:PackTypeInfo, user:UserInfo, strError:string) => boolean | ref=model,strError
GetPackTypeCBM(lst:ArrayOfCBMInfo, orderNo:string, setCode:string) => boolean | ref=lst
GetPackTypeList(modelList:ArrayOfPackTypeInfo, model:PackTypeInfo, user:UserInfo, strError:string) => boolean | ref=modelList,strError
GetPackTypeListByOrderNo(modelList:ArrayOfPackTypeInfo, orderNo:string, strError:string) => boolean | ref=modelList,strError
GetPackTypeListByOrderNoSetCode(modelList:ArrayOfPackTypeInfo, orderNo:string, setCode:string, strError:string) => boolean | ref=modelList,strError
GetPackTypeListByPage(modelList:ArrayOfPackTypeInfo, model:PackTypeInfo, page:DividPage, user:UserInfo, strError:string) => boolean | ref=modelList,page,strError
GetPoDetailList(modelList:ArrayOfPoDetailInfo, model:PoDetailInfo, user:UserInfo, strError:string) => boolean | ref=modelList,strError
GetPODOFlag(strError:string) => string | ref=strError
GetPoexport(poExportInfo:ArrayOfPoExportInfo, pono:string, strError:string) => boolean | ref=poExportInfo,strError
GetPoexportByWorkShop(poExportInfo:ArrayOfPoExportInfo, pono:string, strError:string) => boolean | ref=poExportInfo,strError
GetPoHead(poHeadInfoo:ArrayOfPoHeadInfo, pono:string, sampleCode:string, itemCode:string, productOrderNo:string, strError:string) => boolean | ref=poHeadInfoo,strError
GetPoHeader(poInfo:PoInfo, DONo:string, strError:string) => boolean | ref=poInfo,strError
GetPOInfoList(poInfoModelList:ArrayOfPoInfo, OrderPlanNumber:string, strError:string) => boolean | ref=poInfoModelList,strError
GetPreexportInfo(poexportInfo:ArrayOfPoExportInfo, dispContainerId:string, unContainer:boolean, strError:string) => boolean | ref=poexportInfo,strError
GetPrePickListSum(poexportInfo:ArrayOfPoExportInfo, dispContainerId:string, unContainer:boolean, strError:string) => boolean | ref=poexportInfo,strError
GetPreSetRandomCode(DONo:string, setCode:string, strError:string) => boolean | ref=strError
GetRandomInfo(RandomInfo:ArrayOfPoExportInfo, dono:string, strError:string) => boolean | ref=RandomInfo,strError
GetRandomName(strError:string) => string | ref=strError
GetRFIDData(pack:PackInfo, lstRFID:ArrayOfPoDetailInfo, user:UserInfo, strError:string) => boolean | ref=pack,lstRFID,strError
GetRoleByUserType(userType:int, strError:string) => ArrayOfT_ROLE_FUNCTION | ref=strError
GetRoleList(modelList:ArrayOfRoleInfo, strError:string) => boolean | ref=modelList,strError
GetRoleListByPage(modelList:ArrayOfRoleInfo, model:RoleInfo, page:DividPage, user:UserInfo, strError:string) => boolean | ref=modelList,page,strError
GetRolesByRoleID(roleInfo:RoleInfo, errMsg:string) => boolean | ref=roleInfo,errMsg
GetSet(model:SetInfo, user:UserInfo, strError:string) => boolean | ref=model,strError
GetSetData(setInfo:ArrayOfSetCartonNoData, strPONo:string, dono:string, strSetCode:string, strPONoFlag:string, strError:string) => boolean | ref=setInfo,strError
GetSetDetail(lst:ArrayOfSetDetailInfo, doNo:string, setCode:string, strError:string) => boolean | ref=lst,strError
GetSetDetailData(setInfo:ArrayOfSetCartonNoData, cartonNoData:SetCartonNoData, strError:string) => boolean | ref=setInfo,strError
GetSetDetailList(modelList:ArrayOfSetDetailInfo, model:SetDetailInfo, user:UserInfo, strError:string) => boolean | ref=modelList,strError
GetSetList(modelList:ArrayOfSetInfo, model:SetInfo, user:UserInfo, strError:string) => boolean | ref=modelList,strError
GetSetListByPage(modelList:ArrayOfSetInfo, model:SetInfo, page:DividPage, user:UserInfo, strError:string) => boolean | ref=modelList,page,strError
GetSetListByPODO(setInfoList:ArrayOfSetInfoModel, model:SetInfoModel, strError:string) => boolean | ref=setInfoList,strError
GetSetRandomCode(model:SetInfo, user:UserInfo, strError:string) => boolean | ref=model,strError
GetSetSum(Quantity:int, TotalQty:int, model:SetInfo, user:UserInfo, strError:string) => boolean | ref=Quantity,TotalQty,strError
GetShiptoPort(shiptoPortModelList:ArrayOfShiptoPortModel) => void | ref=shiptoPortModelList
GetShiptoPortInternal(shiptoPortModelList:ArrayOfShiptoPortModel) => void | ref=shiptoPortModelList
GetSKUCheck(status:int, SKUCheck:int, strError:string) => boolean | ref=SKUCheck,strError
GetSKUCheckData(modelList:string, strError:string) => boolean | ref=modelList,strError
GetSKUCheckStatus(status:int, strError:string) => boolean | ref=status,strError
GetSKUDataInfo(skucode:string) => ArrayOfSKUDataInfo
GetSKUList(model:SKUListInfo, user:UserInfo, strError:string) => boolean | ref=model,strError
GetSKUListByPage(modelList:ArrayOfSKUListInfo, model:SKUListInfo, page:DividPage, user:UserInfo, strError:string) => boolean | ref=modelList,page,strError
GetSplSetCodeFlag(strError:string) => boolean | ref=strError
GetStockDetailList(modelList:ArrayOfStockDetailInfo, model:StockDetailInfo, strError:string) => boolean | ref=modelList,strError
GetStockListByPage(modelList:ArrayOfStockInfo, model:StockInfo, page:DividPage, strError:string) => boolean | ref=modelList,page,strError
GetUser(model:UserInfo, user:UserInfo, strError:string) => boolean | ref=model,strError
GetUserListByPage(modelList:ArrayOfUserInfo, model:UserInfo, page:DividPage, user:UserInfo, strError:string) => boolean | ref=modelList,page,strError
GetUserRoles(userType:int, strError:string) => ArrayOfRole_Model | ref=strError
GetWarehouse(warehouseModelList:ArrayOfWarehouseModel) => void | ref=warehouseModelList
GetWareHouseByDoNo(dono:string) => string
GetWarehouseByShipToPortCode(warehouseModelList:ArrayOfWarehouseModel, strShipToPortCode:string) => void | ref=warehouseModelList
GetWarehouseByShipToPortCodeInternal(warehouseModelList:ArrayOfWarehouseModel, strShipToPortCode:string) => void | ref=warehouseModelList
GetWorkShopCartonInfo(poexportInfo:ArrayOfPoExportInfo, dono:string, strError:string) => boolean | ref=poexportInfo,strError
GetWorkShopCartonSum(poexportInfo:ArrayOfPoExportInfo, pono:string, workshop:string, strError:string) => boolean | ref=poexportInfo,strError
GetWorkShopCartonSumByDONo(poexportInfo:ArrayOfPoExportInfo, pono:string, dono:string, workshop:string, strError:string) => boolean | ref=poexportInfo,strError
GetWorkshopInfoByPO(poexportInfo:ArrayOfPoExportInfo, orderNo:string, strError:string) => boolean | ref=poexportInfo,strError
HelloWorld() => string
HttpRequestSetCode(packRandomModel:PackRandom, setCode:string, AssortIdReturn:string, strError:string) => boolean | ref=setCode,AssortIdReturn,strError
ImportOrderExcelInfo(ExcelInfo:OrderExcelInfo, user:UserInfo, lstDo:ArrayOfDoInfo, strError:string) => boolean | ref=lstDo,strError
ImportUserExcelInfo(lstExcel:ArrayOfUserInfo, user:UserInfo, strError:string) => boolean | ref=strError
InsertEXFDataForExtractor(InnerBookingId:string, strError:string) => boolean | ref=strError
IsExistPackInContainer(bookingId:string, lstContainerId:ArrayOfContainerModel, strError:string) => boolean | ref=lstContainerId,strError
IsExistSameSetCode(DONo:string, Year:int, SeasonCode:string, ItemCode:string, FactorySequenceNumber:string, strSetCode:string, strError:string) => boolean | ref=strError
LoadNeedleFunction() => string
NeedleFunctionControl(openFlag:boolean, userName:string) => boolean
NeedleFunctionManage(openFlag:boolean, userName:string) => boolean
QueryBlackListByBusinessUnit(businessUnit:string) => string
QueryBookingByID(bookingId:string) => BookingModel
QueryBookingByIDInternal(bookingId:string) => BookingModel
QueryBookingDetail(bookingID:string) => ArrayOfPrePackingModel
QueryBookingDetailByID(bookingId:string) => ArrayOfContainerModel
QueryBookingDetailByIDInternal(bookingId:string) => ArrayOfContainerModel
QueryBookingDividPage(containerModelList:ArrayOfBookingModel, model:ContainerModel, doNo:string, page:DividPage, strError:string) => boolean | ref=containerModelList,page,strError
QueryBookingHistoryDetail(bookingModelList:ArrayOfBookingSetHistoryModel, model:BookingHistoryModel, strError:string) => boolean | ref=bookingModelList,strError
QueryBookingHistoryDividPage(containerModelList:ArrayOfBookingHistoryModel, model:BookingHistoryModel, page:DividPage, strError:string) => boolean | ref=containerModelList,page,strError
QueryBookingModel(model:BookingModel, innerBookingId:string, strError:string) => boolean | ref=model,strError
QueryBusinessUnitByInnerBooking(bookingID:string) => string
QueryContainer(dispContainerId:string, doNo:string, subDo:string, dispBookingId:string, sealNO:string, shipType:int, containerShipStatus:int, startPreEFD:string, endPreEFD:string, startPreETD:string, endPreETD:string, bookingRequestNo:string) => ArrayOfContainerModel
QueryContainerByID(container:string) => ContainerModel
QueryContainerByIDInternal(container:string) => ContainerModel
QueryContainerDetail(containerID:string) => ArrayOfPrePackingModel
QueryContainerDividPage(containerModelList:ArrayOfContainerModel, model:ContainerModel, doNo:string, page:DividPage, strError:string) => boolean | ref=containerModelList,page,strError
QueryContainerListPage(containerModelList:ArrayOfContainerModel, model:ContainerModel, page:DividPage, strError:string) => boolean | ref=containerModelList,page,strError
QueryExportBookingDetailByID(bookingId:string) => ArrayOfContainerModel
QueryG1ContainerByID(container:string) => ContainerModel
QueryMappingDoInfoDividPage(mappingDOModelList:ArrayOfMappingDoInfoModel, model:MappingDoInfoModel, page:DividPage, strError:string) => boolean | ref=mappingDOModelList,page,strError
QueryMappingPoInfoByDODividPage(mappingPOModelList:ArrayOfMappingPoInfoModel, model:MappingPoInfoModel, page:DividPage, strError:string) => boolean | ref=mappingPOModelList,page,strError
QueryMappingPoInfoDividPage(mappingPOModelList:ArrayOfMappingPoInfoModel, model:MappingPoInfoModel, page:DividPage, strError:string) => boolean | ref=mappingPOModelList,page,strError
QuerySetInof(do_No:string, productOrderNo:string, setCode:string, containerID:string, innerBookingId:string, sampleCode:string, model:int, warehouse:string) => ArrayOfPrePackingModel
QuerySetInofInternal(do_No:string, productOrderNo:string, setCode:string, containerID:string, innerBookingId:string, sampleCode:string, model:int, warehouse:string) => ArrayOfPrePackingModel
QuerySetMapping(resultList:ArrayOfPODOMappingModel, model:PODOMappingModel, strError:string) => boolean | ref=resultList,strError
QueryShipmentResultReceiveByContainer(lst:ArrayOfBookingContainerSendInfo, InnerBookingId:string, strError:string) => boolean | ref=lst,strError
QueryShipmentResultReceiveByDo(lst:ArrayOfBookingContainerSendInfo, InnerBookingId:string, strError:string) => boolean | ref=lst,strError
QueryShipmentResultReceiveByPack(lst:ArrayOfBookingContainerSendInfo, InnerBookingId:string, strError:string) => boolean | ref=lst,strError
QueryShipmentResultReceiveBySet(lst:ArrayOfBookingContainerSendInfo, InnerBookingId:string, strError:string) => boolean | ref=lst,strError
QueryShipmentResultReceiveBySKU(lst:ArrayOfBookingContainerSendInfo, InnerBookingId:string, strError:string) => boolean | ref=lst,strError
QueryTSETSHIPMENTPackCnt(lstResult:ArrayOfSetShipmentModel, strNewDONo:string, strNewSetCode:string, strError:string) => boolean | ref=lstResult,strError
QueryWhiteListByBusinessUnit(businessUnit:string) => string
SaveBadTag(model:BadTaginfo, user:UserInfo, strError:string) => boolean | ref=model,strError
SaveCartonNo(SetInfo:ArrayOfSetCartonNoData, strError:string) => boolean | ref=strError
SaveCartonNoData(SetInfo:ArrayOfSetCartonNoData, IsOver:int, strError:string) => boolean | ref=strError
SaveContainerType(model:ContainerTypeInfo, user:UserInfo, strError:string) => boolean | ref=model,strError
SavePack(model:PackInfo, user:UserInfo, strError:string) => boolean | ref=model,strError
SavePackType(model:PackTypeInfo, user:UserInfo, strError:string) => boolean | ref=strError
SaveRandom(model:PackRandom, user:UserInfo, SaveType:int, id:int, strError:string) => boolean | ref=model,id,strError
SaveRole(roleInfo:RoleInfo, user:UserInfo, funList:ArrayOfT_ROLE_FUNCTION, errMsg:string) => boolean | ref=errMsg
SaveSetListPackBasic(modelList:ArrayOfSetInfo, user:UserInfo, strError:string) => boolean | ref=strError
SaveSetPack(model:PackInfo, lstRFID:ArrayOfPoDetailInfo, scanTime:decimal, user:UserInfo, strError:string) => boolean | ref=model,strError
SaveSetPackBasic(model:PackInfo, user:UserInfo, strError:string) => boolean | ref=model,strError
SaveSKUList(model:SKUListInfo, user:UserInfo, strError:string) => boolean | ref=model,strError
SaveSplSetPack(model:PackInfo, packrandom:PackRandom, lstRFID:ArrayOfPoDetailInfo, user:UserInfo, strError:string) => boolean | ref=model,packrandom,strError
SaveUser(model:UserInfo, user:UserInfo, strError:string) => boolean | ref=model,strError
SelectLoginSettingInfo(infoModel:LoginSettingInfoModel, strError:string) => int | ref=strError
SetCartonNoAfterImport(ExcelInfo:OrderExcelInfo, strError:string) => boolean | ref=strError
SetDBSetting(strType:string, SetValue:string, strError:string) => boolean | ref=strError
SetLoginSettingInfo(infoModel:LoginSettingInfoModel, strError:string) => boolean | ref=strError
SubmitPrePackingBooking(containerModel:ContainerModel, prePackingModelList:ArrayOfPrePackingModel, userName:string, errMsg:string) => boolean | ref=errMsg
SubmitPrePackingContainer(containerModel:ContainerModel, prePackingModelList:ArrayOfPrePackingModel, userName:string, errMsg:string) => boolean | ref=errMsg
SubmitPrePackingContainerInternal(containerModel:ContainerModel, prePackingModelList:ArrayOfPrePackingModel, userName:string, errMsg:string) => boolean | ref=errMsg
SubmitPrePackingContainerList(innerBookingID:string, containerModelList:ArrayOfContainerModel, userName:string, errMsg:string) => boolean | ref=errMsg
UpdateBookingAndContainerStauts(innerBookingId:string, userName:string, status:int, errMsg:string) => boolean | ref=errMsg
UpdateBookingClickCount(innerBookingId:string) => boolean
UpdateBookingClickDateTime(innerBookingId:string) => boolean
UpdateBookingModel(model:BookingModel, strError:string) => boolean | ref=strError
UpdateBookingStatus(BookingId:string, status:int, userName:string, strError:string) => boolean | ref=strError
UpdateBookingType(innerBookingId:string, userName:string, errMsg:string) => boolean | ref=errMsg
UpdateContainerData(lst:ArrayOfContainerModel, strError:string) => boolean | ref=strError
UpdateContainerStauts(innerContainerId:string, userName:string, status:int, errMsg:string) => boolean | ref=errMsg
UpdateLoginSettingInfo(infoModel:LoginSettingInfoModel, strError:string) => boolean | ref=strError
UpdateNeedleFunctionControl(workShop:string, openFlag:boolean, userName:string) => boolean
UpdatePODOMapping(model:PODOMappingModel, strError:string) => boolean | ref=strError
UpdatePOHistory(OrderNo:string, ID:int, importStatus:int, Message:string, user:UserInfo, strError:string) => boolean | ref=strError
UpdatePoInfo(poheadinfo:PoHeadInfo) => boolean
UpdateProductNoInfo(lstExcelDoInfo:ArrayOfDoInfo, user:UserInfo) => boolean
UpdateStorageInContainer(containerModel:ContainerModel, errMsg:string) => boolean | ref=errMsg
UpdateStorageInContainerInternal(containerModel:ContainerModel, errMsg:string) => boolean | ref=errMsg
UpdateTSETSHIPMENTPackCnt(strNewDONo:string, strNewSetCode:string, strNewPackCnt:int, strError:string) => boolean | ref=strError
UserLogin(user:UserInfo, strError:string) => boolean | ref=user,strError
UserLoginTest(UserNo:string, Password:string) => string
VerifyAppVersion(appversion:AppVersionInfo, strError:string) => boolean | ref=appversion,strError
```

