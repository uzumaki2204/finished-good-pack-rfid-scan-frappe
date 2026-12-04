# Khảo sát luồng SOAP của WebService

Ngày khảo sát: 2026-12-03

## 1. Phạm vi và kết luận

Endpoint:

- Trang dịch vụ: http://192.168.1.249:3625/WebService.asmx
- WSDL: http://192.168.1.249:3625/WebService.asmx?WSDL
- Namespace: http://tempuri.org/
- Protocol: SOAP 1.1 và SOAP 1.2. Cả hai binding dùng cùng endpoint.

Trang dịch vụ liệt kê 244 operation. WSDL có 245 operation. HelloWorld chỉ xuất hiện trong WSDL.

Workspace có một client SOAP trong app finished-good-pack-rfid-scan-frappe. Client gọi 5 operation: UserLogin, QueryBookingDividPage, QueryBookingDetail, GetPackListByPage và GetPackDetailList. App dùng SOAP 1.1. Không thấy app này gọi các method ghi booking, container hoặc shipment.

Mã client nằm trong [soap.py](finished_good_pack_rfid_scan/soap.py). Frappe gọi client khi bắt đầu phiên, nạp booking hoặc làm mới snapshot. [service.py](finished_good_pack_rfid_scan/service.py)

## 2. Luồng SOAP thực tế của app RFID

```mermaid
flowchart LR
    A["Tablet yêu cầu bắt đầu hoặc nạp booking"] --> B["Frappe gọi SOAP"]
    B --> C["QueryBookingDividPage<br/>tìm booking"]
    C --> D["QueryBookingDetail<br/>lấy carton được phân bổ"]
    D --> E["GetPackListByPage<br/>lấy carton theo DO và sample"]
    E --> F{"Cần tải chi tiết RFID?"}
    F -->|Có| G["UserLogin"]
    G --> H["GetPackDetailList<br/>đọc RFID, SKU, màu, cỡ"]
    F -->|Không| I["Ghép source carton với PackInfo"]
    H --> I
    I --> J["Tạo booking snapshot"]
    J --> K["Lưu trong Frappe và cache"]
    K --> L["Tablet quét theo snapshot qua API Frappe"]
```

Thứ tự SOAP này được xác nhận trong mã. Client tìm booking bằng innerBookingId, dispBookingId hoặc BookingRequestNo. Nếu khớp nhiều bản ghi, client chọn bản có modifyTime mới nhất.

QueryBookingDividPage nhận mã tìm kiếm qua doNo. Client đặt containerShipStatus=99, isDel=0, IsChange=0 và ChangeFlag=false. Mỗi trang yêu cầu tối đa 10.000 bản ghi.

QueryBookingDetail nhận innerBookingId và trả danh sách PrePackingModel. Client dùng innerContainerId, orderNo, dONo, setCode, sampleCode, UsedpackNum, quantity, IsDel và IsVirtual.

GetPackListByPage tìm PackInfo theo DO và sampleCode, với IsDel=0. Client đối chiếu orderNo + DO + UsedpackNum trong PrePackingModel với orderNo + DO + DispPackNum trong PackInfo. Nếu sampleCode có ở cả hai nguồn, hai giá trị phải khớp. [plan.py](finished_good_pack_rfid_scan/plan.py)

Client bỏ qua carton ảo, carton đã xóa và source không có UsedpackNum. Client từ chối booking nếu conActShipPackCnt không lớn hơn 0. Carton không ghép được và carton không có RFID được báo riêng.

Khi cần chi tiết RFID, client gọi UserLogin rồi GetPackDetailList cho từng carton cần tải. Response cung cấp RFID, SKUCode, ColorCode, SizeCode và cờ kiểm kim. Lượt nạp đầy đủ tải chi tiết cho toàn bộ carton.

Refresh luôn đọc lại booking, pre-pack detail và danh sách pack. Redis cache tránh tải lại chi tiết RFID nếu dữ liệu chưa đổi. Cache hết hạn sau 30 phút. Client yêu cầu kiểm tra đầy đủ khi cache thiếu, đã quá 10 phút, số lượng planned/actual vừa khớp lại hoặc caller yêu cầu full. Client chỉ ghi cache sau khi đọc SOAP hoàn tất.

Frappe lưu snapshot booking và scan detail riêng. App không kết nối SQL Server. Tablet quét theo snapshot và gửi scan qua API Frappe. Luồng hoàn thành không gọi SOAP SavePack hay CheckPackageWithContainer. [service.py](finished_good_pack_rfid_scan/service.py)

## 3. Các nhóm luồng được mô tả trong SOAP

Những luồng sau được nhóm từ tên và mô tả operation. WSDL không xác nhận thứ tự gọi giữa các method, ngoài luồng RFID ở trên.

1. **Nhập đơn hàng và mapping PO/DO.** Lấy hoặc nhập PO/DO, đọc set và chi tiết, cập nhật lịch sử import, xem và cập nhật mapping PO–DO–set.
2. **Set, carton và RFID.** Đọc set, SKU và loại carton; lưu pack; đọc chi tiết RFID; xác nhận hoàn tất carton hoặc xóa carton.
3. **Booking và container.** Tạo hoặc cập nhật booking/container; xem pre-pack; phân bổ set vào booking/container; cập nhật thể tích và trạng thái.
4. **Quét tải hàng.** PDA gửi mã container, mã carton, DO và thông tin tải qua CheckPackageWithContainer hoặc CheckPackageWithContainerRFID. Có thêm method kiểm tra carton đã xóa, carton còn thiếu và trạng thái quét shipment.
5. **Shipment và báo cáo.** Truy vấn kết quả theo DO, container, set, pack hoặc SKU; cập nhật số pack theo DO/set; xuất Packing List, G1, stock và discrepancy.
6. **Kiểm kim.** Nạp hoặc đổi trạng thái chức năng; gửi và truy vấn chi tiết kiểm kim; quản lý bad tag.
7. **Tài khoản và cấu hình.** Đăng nhập, đổi mật khẩu, quản lý role/user, thiết lập login, cấu hình DB, phiên bản app, SKU whitelist và dữ liệu danh mục.

Service có cặp method Internal cho một số thao tác booking/container, warehouse và cảng. WSDL không giải thích quy tắc khác nhau giữa các cặp này.

## 4. Hợp đồng SOAP và kiểu dữ liệu chính

SOAP 1.1 dùng SOAPAction dạng http://tempuri.org/{Method}, Content-Type text/xml; charset=utf-8 và body có method trong namespace http://tempuri.org/. Client trong app gửi POST đến URL trong RFID SOAP Account. Client chuẩn hóa đường dẫn để kết thúc bằng /WebService.asmx.

Các model xuất hiện thường xuyên:

- BookingModel chứa inner/display booking ID, booking type, cảng, trạng thái, số container, số carton dự kiến/thực tế và thể tích.
- ContainerModel chứa inner/display container ID, booking, DO/SubDO, seal, loại container, trạng thái vận chuyển, thể tích và danh sách pre-pack.
- PrePackingModel chứa order/DO/set, quantity, pack count, container, warehouse, UsedpackNum, IsDel và IsVirtual.
- PackInfo chứa inner/display pack number, RFID, QtyPerSet, SKU/item, sample, nhà máy, workshop, cảng và warehouse. PackInfo kế thừa các field loại carton và thông tin đơn hàng.
- CartonScanModel chứa OrderNo, DONo, SetCode, QtyPerSet, DisPackNum, InnerPackNum, ItemCode, IsDisorder và SKUList.
- OrderExcelInfo chứa các sheet và danh sách PO, DO, SKU, set và set detail.

ArrayOfX là danh sách kiểu X. Nhiều method trả boolean cùng các tham số ref trong response. WSDL có 353 trường ref. Chín method không có phần tử MethodResult: GetShiptoPort, GetWarehouse, GetPackingListConst, GetWarehouseByShipToPortCode, CheckPackageWithContainer, GetShiptoPortInternal, GetWarehouseByShipToPortCodeInternal, CheckPackageWithContainerRFID và CheckPackageDelete. Các method này trả dữ liệu qua response field.

## 5. Ghi chú về tích hợp

- WSDL mô tả operation và kiểu dữ liệu. Nó không mô tả kiểm tra quyền, transaction hoặc quy tắc lỗi nghiệp vụ phía server.
- Endpoint được cung cấp dùng HTTP. UserLogin gửi thông tin đăng nhập trong SOAP body. Với môi trường production, bảo vệ đường truyền bằng TLS hoặc chỉ dùng trên mạng tin cậy.
- GetComboBoxItem nhận strSql:string để lấy dữ liệu combobox. WSDL không cho biết server giới hạn hoặc kiểm tra SQL ra sao.
- Các method Save, Delete, Update, Submit, Import, Insert, AddOrUpdate và một số method Check có thể làm thay đổi dữ liệu. Khảo sát này chỉ đọc WSDL, trang mô tả và mã client. Không gọi operation nghiệp vụ.
- tests/test_soap.py có test parser và SOAP fault bằng response giả lập. Không chạy test hoặc gọi SOAP trực tiếp trong lần khảo sát này.

## 6. Phân tích SQL Server `UNIQLO`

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

### 6.2 Các bảng chính và liên hệ với SOAP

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

Ở phía Frappe, app chỉ đọc booking/pack/RFID qua 5 SOAP operation được nêu ở mục 1–2 và lưu snapshot riêng. Các stored procedure ghi pack, kiểm kim hoặc xác nhận carton/container là dấu hiệu hệ thống SQL còn phục vụ những client khác, nhưng không được app RFID này gọi trong luồng đã rà soát.

### 6.3 Chất lượng ràng buộc và lưu ý vận hành

- Không có foreign key constraint nào được khai báo. Do đó quan hệ PO/DO/set/pack/booking/container nhiều khả năng được giữ bằng quy tắc trong ứng dụng hoặc stored procedure. Metadata này không cho biết hiện có orphan record hay không; chưa chạy kiểm tra dữ liệu đó.
- 22 bảng không khai báo primary key: `T_BOOKING_CONTAINER`, `T_BOOKING_FROM_SPL`, `T_BOOKING_HISTORY`, `T_BOOKING_SET_FROM_SPL`, `T_BOOKING_SET_HISTORY`, `T_BOOKING_SUBDO_DETAIL`, `T_CONTAINER_SET`, `T_DISCREPANCY_LIST`, `T_DO_INFO_FROM_SPL`, `T_DO_INFO_HISTORY`, `T_METALCHECK_FUNCTION`, `T_METALCHECK_FUNCTION_HISTORY`, `T_MST_RANDOM_DETAIL`, `T_ORDER_DETAIL_FROM_SPL`, `T_ORDER_DETAIL_HISTORY`, `T_SET_DETAIL_FROM_SPL`, `T_SET_DETAIL_HISTORY`, và 5 bảng `T_SHIPMENTRESULTRECEIVEBY*`. Thiếu PK không tự chứng minh có dòng trùng; trước khi thay đổi cần kiểm tra unique index, cách ghi đồng thời và các truy vấn phụ thuộc.
- `T_USER` có cột `Password` kiểu `varchar(50)`. Chỉ xem metadata nên chưa thể xác định cách lưu là hash hay dạng khác; không truy vấn giá trị. Nên xác nhận cách xử lý mật khẩu trong mã xác thực phía server.
- Dependency catalog không bắt được mọi tham chiếu tạo bằng dynamic SQL hoặc một số đối tượng phụ thuộc ngoài database. Cần mã server ASMX để chốt chính xác SOAP method nào gọi procedure/view nào.
- WSDL còn công bố `GetComboBoxItem(strSql:string)`. Schema SQL không chứng minh đầu vào này được thực thi trực tiếp, nhưng nên rà soát implementation/ủy quyền/parameterization phía ASMX trước khi cho phép truy cập rộng.

### 6.4 Kết luận tích hợp

Schema và procedure xác nhận được các miền dữ liệu chính: booking/container, pack/RFID, PO/DO/set và metal check. Dependency phía SQL hỗ trợ mạnh cho ánh xạ SOAP theo chức năng, đặc biệt hai operation xác nhận carton vào container. Tuy vậy, liên kết giữa SOAP và database vẫn là ánh xạ theo hợp đồng WSDL cộng với dependency SQL; muốn chứng minh đầy đủ luồng runtime cần kiểm tra mã server ASMX hoặc log truy vấn được phép chia sẻ.

## 7. Catalog 245 operation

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

