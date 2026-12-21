# Đánh giá UI/UX — 12/2026

## Context

Anh/chị yêu cầu đọc toàn bộ code giao diện và chỉ ra những chỗ gây khó dùng, kèm hướng xử lý. Phạm vi đã đọc:
- 160 template;
- `static/src/tailwind.css` và 3 file JS;
- views, forms và presentation của 6 app;
- các tài liệu `docs/ui-redesign/*` và `docs/user-guide/*`.

Đợt redesign trước (10/2026) chủ yếu là **đổi giao diện** (reskin): design system, focus, responsive, a11y. Nó **cố ý không đụng tới luồng nghiệp vụ** (giữ native select, không trang tổng quan, không autocomplete). Anh/chị đã đồng ý cho đề xuất vượt qua các ràng buộc đó. Đầu ra lần này gồm báo cáo và lộ trình sửa, chưa sửa code.

**Nhận định chung:** về kỹ thuật, nền FE làm tốt: a11y, focus lỗi, HTMX giữ filter trên URL, chống double-submit cho form thường, dialog xác nhận. Vấn đề lớn nằm ở **luồng công việc và cách trình bày nghiệp vụ**:
- người dùng không biết bắt đầu từ đâu;
- không thấy được phiên bản nào đang được dùng;
- lỗi không chỉ ra cần sửa ở đâu;
- số tiền hiển thị 8 chữ số lẻ;
- nhiều thao tác một chiều không có cảnh báo.

---

## 1. Mười điểm nghẽn lớn nhất (đã xác minh trong source)

| # | Vấn đề | Bằng chứng | Ảnh hưởng |
|---|---|---|---|
| 1 | **Không đi hết luồng bằng UI.** Routing, Đơn giá nguồn lực và Quy tắc phân bổ không có nút kích hoạt. Kỳ chi phí chung không có màn hình. Phiên bản EFFECTIVE không có ngày kết thúc thì không bao giờ thay được, vì không có thao tác "ngừng hiệu lực". | `apps/bom/routing_urls.py` (không có route activate); `apps/bom/activation.py:27-36`; GAP_REGISTER | Người dùng bị kẹt, phải nhờ sửa DB |
| 2 | **Run thất bại không chỉ ra chỗ cần sửa.** UI chỉ hiện `error.message`. `error.code` (MISSING_PRICE…) có lưu nhưng không dùng. Người dùng phải tự dò cây lỗi 10 bước trong `docs/user-guide/10`. | `templates/costing/runs/partials/detail_content.html:21` | Mỗi lần lỗi tốn rất nhiều thời gian dò |
| 3 | **Tiền hiển thị tới 8 chữ số lẻ**, ví dụ "89.972,4137931 VND", trên tile kết quả, waterfall và bảng so sánh. | `apps/pricing/engine/solver.py:5,11`; `apps/master_data/presentation.py:54-67` giữ toàn bộ precision; test `apps/pricing/test_comparison.py:193` đang khóa hành vi này | Khó đọc, dễ sai khi báo cáo |
| 4 | **Thao tác một chiều không cảnh báo:** <br>• Run tự chuyển sang LOCKED ngay sau khi tính, không giải thích.<br>• "Tính giá bán" khóa kịch bản vĩnh viễn, không có hộp xác nhận.<br>• Chọn trạng thái "Đang hiệu lực" trong form phí/thuế sẽ khóa bản ghi ngay. | `apps/costing/run_services.py:95`; `templates/pricing/scenarios/partials/detail_content.html:39`; `apps/pricing/forms.py:82` | Người dùng mất khả năng sửa mà không biết trước |
| 5 | **"Đang hiệu lực" mang hai nghĩa.** Badge trạng thái theo ngày dùng cùng nhãn và cùng màu xanh với trạng thái EFFECTIVE, nên một giá hoặc phiên bản Nháp vẫn hiện xanh "Đang hiệu lực". | `apps/master_data/selectors.py:181-183`; `templates/components/status_badge.html:2`; `apps/bom/selectors.py:44` | Hiểu nhầm Nháp là đang được dùng để tính |
| 6 | **Danh sách và trang chi tiết mở phiên bản MỚI NHẤT, không phải phiên bản ĐANG HIỆU LỰC.** | `apps/bom/views.py:73`, `packaging_views.py:74` (`order_by("-version_no").first()`); các `*_rows.html` chỉ có `latest_status` | Không biết phiên bản nào đang được dùng để tính |
| 7 | **Dropdown lớn không tìm kiếm được:** vật tư, sản phẩm, SKU, nhà cung cấp, nguồn lực, phần tử chi phí. Một số filter chỉ hiện mã. | `apps/master_data/forms.py:28` (`ReferenceChoiceField` = native select); `selectors.py:140-155` | Nhập liệu chậm, dễ chọn nhầm |
| 8 | **Nhập số không thống nhất:** <br>• Hiển thị dùng `1.234,5`, nhưng ô nhập là `type=number`, phải dùng dấu chấm và không có phân cách nghìn.<br>• Tỷ lệ % có nơi nhập 10, có nơi nhập 0,1 (BOM/Pricing so với giá NCC/Run/Formula test). | `apps/master_data/forms.py:19` (`CompactNumberInput`); `forms.py:263`; `apps/costing/run_forms.py:57`; `apps/formula_engine/forms.py:89` | Nhập sai một bậc ×100, hoặc gặp lỗi khó hiểu |
| 9 | **Mất filter khi xem hoặc sửa bản ghi.** Link chi tiết, Quay lại, Hủy và redirect sau khi xóa đều về URL danh sách trống. | các `*_rows.html`; `reference_data_detail_content.html:22`; `apps/master_data/deletion.py:223` | Làm việc theo lô rất mệt |
| 10 | **Không có trang khởi đầu và luồng hướng dẫn.** `/` chuyển thẳng tới "Phần tử chi phí". Sidebar có 28 mục, thứ tự không theo quy trình LEVEL 0→8; nhóm "TỔNG QUAN" chỉ có 1 mục. | `config/urls.py:24`; `apps/master_data/navigation.py` | Người mới không biết bắt đầu từ đâu |

---

## 2. Chi tiết theo nhóm

### A. Điều hướng & luồng công việc
- **Không có trang Tổng quan.** Đề xuất trang `/` gồm:
  - checklist thiết lập theo LEVEL 0–8, đếm bản ghi và trạng thái hiệu lực của từng bước, link tới màn hình tương ứng;
  - các Run và Kịch bản gần đây;
  - các cảnh báo cần xử lý: Run thất bại, giá sắp hết hạn, phiên bản Nháp chưa kích hoạt.
- **Sidebar:**
  - Sắp lại theo luồng: Danh mục nền → Sản phẩm → Mua hàng → Sản xuất → Công thức & phương án → Tính giá thành → Giá bán.
  - Icon đang trùng nhau: `layers`×2, `arrow-left-right`×3, `package`×2 (`templatetags/ui_tags.py`).
  - Thêm ô lọc menu.
- **Không nối được bước kế tiếp:**
  - Run chi tiết không có nút "Tạo kịch bản giá bán từ lần tính này". Form kịch bản chỉ prefill từ `?source=<scenario>` (`apps/pricing/scenario_views.py:70-73`).
  - Trang NCC và Vật tư không có danh sách "Giá NCC" kèm nút thêm có prefill.
  - Trang Sản phẩm không liệt kê SKU.
- **Breadcrumb không có tên bản ghi hiện tại** (`views.py:122`). Nhãn quay lại có 3 cách viết khác nhau.
- **Activation lỗi render ngay trên URL POST.** F5 sẽ gửi lại form, nút Back trả về 405, và sidebar mất highlight. Chỗ bị: `apps/master_data/views.py:361`, `apps/bom/views.py:285`, `packaging_views.py:345`, `formula_engine/views.py:221`.

### B. Vòng đời phiên bản & trạng thái
- **Thiếu thao tác:**
  - "Ngừng hiệu lực / Thay thế phiên bản đang hiệu lực" cho BOM, Bao bì, Routing, Formula và Giá NCC.
  - Kích hoạt Routing.
  - Hành động trạng thái cho Đơn giá nguồn lực và Quy tắc phân bổ: hiện có badge và filter nhưng không có cách đổi trạng thái.
- **Filter còn trạng thái không bao giờ xảy ra** (Chờ duyệt / Đã duyệt), vì activation đi thẳng DRAFT→EFFECTIVE (`apps/bom/constants.py:5-7`).
- **Lỗi activation:**
  - Dừng ở lỗi đầu tiên.
  - Không chỉ ra dòng hoặc bản ghi bị lỗi (`templates/bom/partials/activation_errors.html`).
  - Lỗi trùng kỳ không nói là trùng với công thức nào, dù việc kiểm tra quét cả các recipe khác của sản phẩm (`apps/bom/services.py:210-214`).
  - Hướng xử lý: trả lỗi có cấu trúc (dòng, trường, thông điệp) kèm link, và hiện checklist sẵn sàng cạnh nút Kích hoạt.
- **Formula "Tạo phiên bản mới"** sao chép bản mới nhất chứ không phải bản đang xem (`formula_engine/views.py:159`). Formula và Routing cũng thiếu thao tác sao chép trên từng dòng.
- **Thông báo "Phiên bản đã chốt…" chỉ là chữ.** Cần đặt nút "Tạo phiên bản mới từ vN" ngay trong thông báo.
- **Giá NCC đang EFFECTIVE vẫn sửa trực tiếp được**, chỉ kèm một ghi chú xám (`reference_data_actions.html:2-5`, `apps/master_data/services.py:180`). Hướng xử lý: chặn sửa, hoặc cảnh báo màu vàng và thêm thao tác "Tạo giá kỳ mới".

### C. Số liệu & định dạng
- **Hiển thị tiền:** làm tròn theo `currency.decimal_places` (VND = 0). Giữ full precision trong tooltip và phần diễn giải. Không đổi giá trị đã lưu.
  - Thêm filter `vn_money(value, currency)` trong `apps/master_data/presentation.py`.
  - Run detail đã làm đúng cách này: `apps/costing/run_views.py:99-107`, có thể tái dùng logic.
- **Tile kết quả kịch bản không có đơn vị tiền tệ** (`apps/pricing/scenario_presentation.py:25-33`). Ngày tính hiện thừa "00:00" (`:53`).
- **Run chi tiết làm nổi "Giá thành tổng"** thay vì "Giá thành / 1 đơn vị" (`detail_content.html:23-24`). Danh sách Run cũng hiện tổng, trong khi kịch bản giá dùng đơn giá.
- **Ô nhập số:**
  - Đổi sang `type=text inputmode=decimal`, chấp nhận cả `,` và `.` (parse ở server).
  - Hiện dòng xem trước đã định dạng, ví dụ "= 1.250.000 VND / kg".
  - Gắn hậu tố đơn vị hoặc tiền tệ vào ô.
- **Thống nhất nhập % là "10 = 10%"** cho mọi trường tỷ lệ: thuế giá NCC, input thủ công của Run, input kiểm thử Formula.
- **Mã định danh Run là UUID**, xuất hiện ở danh sách, dropdown kịch bản, ma trận so sánh và màn hình xác nhận xóa. Đề xuất số dễ đọc, ví dụ `GT-2026-000123`. Lưu ý: cần thêm cột hoặc sinh từ dữ liệu sẵn có. Vì DB do bên ngoài quản lý, cần thống nhất với người phụ trách schema.

### D. Form & nhập liệu
- **Combobox tìm kiếm** cho mọi `ReferenceChoiceField` có danh sách lớn: Item, Product, SKU, Supplier, Resource, CostElement.
  - Dùng HTMX gọi endpoint tìm kiếm, theo cùng pattern với catalogue Formula (`templates/formula_engine/partials/studio_content.html:5`).
  - Fallback: native select khi tắt JS.
- **Lọc lựa chọn phụ thuộc:**
  - đơn vị của dòng BOM/Bao bì lọc theo vật tư, mặc định là đơn vị gốc (tái dùng pattern work center → resource ở `apps/bom/routing_forms.py:105-108`);
  - Run: tự chọn đơn vị theo `product.costing_uom`, tiền tệ mặc định VND, tự chọn phương án nếu chỉ có một.
- **Mã nhập tay phải khớp chính xác**, nên chuyển thành dropdown lấy từ dữ liệu đang có:
  - `jurisdiction_code`, `transaction_type`, `fx_rate_type` (`apps/pricing/scenario_forms.py:42-44`);
  - `fee_type`, `tax_type`… (`apps/pricing/forms.py:44`);
  - mã resolver SYSTEM `MATERIAL_COST`… (`apps/costing/forms.py:83`);
  - `dimension_code` (`apps/master_data/forms.py:55,162`): đang được hard-code `MASS`/`LENGTH` ở `apps/product/forms.py:54-56`;
  - `source_type` của giá NCC;
  - "Mã công đoạn" của dòng BOM;
  - "Mã công thức tham chiếu" của quy tắc phân bổ.
- **Ẩn các lựa chọn chưa hỗ trợ** (nguồn LOOKUP/EXTERNAL, `apps/costing/forms.py:69`).
- **Form kịch bản giá:**
  - sắp lại thứ tự: Sản phẩm → SKU → Lần tính nguồn → Kênh → Phương pháp → Mục tiêu;
  - chỉ hiện ô mục tiêu của phương pháp đã chọn (Alpine `x-show`);
  - tự sinh mã;
  - thêm nút "Lưu và tính giá";
  - khi chưa có Run đã khóa thì hiện link "Chạy tính giá thành".
- **Form Run:** đưa SKU và Phương án lên ngay sau Sản phẩm. Xem trước các phiên bản BOM/Routing/Bao bì sẽ được dùng tại ngày tính.
- **Cảnh báo khi có thay đổi chưa lưu:**
  - drawer đang đóng khi nhấn Esc hoặc click nền (`templates/components/drawer.html:1-2`);
  - mở dòng khác sẽ thay editor;
  - nút Hủy trong studio;
  - chưa có `beforeunload` ở đâu cả.
- **Drawer `max-w-md`** nhưng form chia 2 cột theo breakpoint màn hình nên bị chật. Truyền `drawer_wide` hoặc dùng 1 cột.
- **Tóm tắt lỗi dùng `field.label` thô**, chưa qua `|ui_label`, nên lệch tên với nhãn ô (`templates/partials/form_errors.html:5`).
- **Thêm "Lưu và thêm mới"** cho giá NCC, SKU và dòng BOM.
- **Formula Studio:**
  - thêm gutter số dòng và link "Đến vị trí lỗi" dùng `FormulaError.position`;
  - thêm nút Chèn cho hàm;
  - gợi ý đang dùng dấu "−" Unicode (`studio_content.html:11`), dễ gây lỗi parse khi copy;
  - xác nhận khi ngừng một bộ kiểm thử.

### E. Danh sách
- **Giữ ngữ cảnh danh sách:** truyền `?next=` (query hiện tại) qua link chi tiết, sửa và xóa. Dùng giá trị đó cho Quay lại, Hủy, breadcrumb và redirect sau khi lưu/xóa.
- **Phân trang:** thêm số trang, Đầu/Cuối và dòng "1–25 / 340" (`templates/components/pagination.html`). Dòng BOM, dòng Run và dòng phương án không nên phân trang, vì người dùng cần xem trọn cấu trúc.
- **Cột tên luôn dạng "mã — tên":**
  - hiện đang chỉ có mã: ĐVT, quy đổi, filter (`uom_rows.html:6`, `uom_conversion_rows.html:4-7`);
  - gộp giá với đơn vị: "1.250.000 VND / kg · gồm thuế";
  - gộp giá trị với đơn vị đo: "12,5 cm".
- **Link vào chi tiết:** dòng giá NCC không có link (`supplier_price_rows.html:4`). Routing, Resource và Cost pool cũng không link mã.
- **Bảng rộng `whitespace-nowrap`:**
  - cột thao tác cố định bên phải (sticky);
  - ẩn cột ít dùng dưới `md`;
  - dòng BOM, Bao bì, Routing có 11–12 cột.
- **Sắp xếp theo cột enum** đang theo mã tiếng Anh ẩn, không theo nhãn tiếng Việt (`apps/master_data/constants.py:34`).
- **Cột "Phiên bản đang hiệu lực"** cho danh sách BOM, Bao bì, Routing và Formula.

### F. Phản hồi & an toàn thao tác
- **Double-submit trên form HTMX:**
  - Dòng BOM, Bao bì, Routing và Formula Studio thiếu `hx-disabled-elt`, mà guard trong `static/js/app.js:35` bỏ qua form có `hx-post`. Rủi ro tạo trùng dòng hoặc trùng phiên bản.
  - Hướng xử lý: guard toàn cục trong `htmx:beforeRequest`, khóa nút submit của chính form đó.
- **`hx-disabled-elt="button"`** ở `templates/pricing/scenarios/partials/detail_content.html:39` vô hiệu hóa **mọi** nút trên trang. Sửa thành `find button`.
- **Panel xóa dòng BOM** focus ngay vào "Xác nhận xóa" (`templates/bom/partials/line_editor.html:1`, vì Hủy là thẻ `<a>`). Chỉ một lần nhấn Enter là xóa. Phải focus vào nút Hủy.
- **Xác nhận và giải thích trước các thao tác một chiều:** Tính giá bán, Kích hoạt, chuyển phí/thuế sang hiệu lực. Thêm banner trạng thái "Đã khóa — không sửa được; muốn cập nhật thì…" trên Run và Kịch bản.
- **Component:**
  - Toast lỗi vẫn dùng icon ✓ và `role=status` (`templates/components/toast.html:2`).
  - `#request-error` không có nút đóng (`templates/base/base.html:27`).
  - Nút primary dạng link luôn kèm icon ↗ "liên kết ngoài" (`templates/components/button.html:2`).
  - Kiểu nguy hiểm được đoán từ chuỗi nhãn "Xác nhận xóa" / "Ngừng" / "Xóa" (`button.html:4`, `modal.html:6`). Thêm tham số `variant` rõ ràng.
- **Nút theo quyền:** BOM, Bao bì và Formula không kiểm tra quyền, trong khi Routing có. Delete tag cũng không kiểm tra (`apps/master_data/templatetags/deletion_tags.py`). Hiện chưa gây hại vì `InternalAccess` cho phép tất cả, nhưng nên làm thống nhất.
- **Nút xóa phiên bản** nằm phía trên header, tách khỏi phiên bản nó xóa. Nên chuyển vào khu vực phiên bản.

### G. Màn hình kết quả (Run / Kịch bản / So sánh)
- **Run:**
  - làm nổi giá thành/đơn vị;
  - hiện nhãn trước, mã sau;
  - chuyển thời gian bắt đầu/kết thúc và Trace ID vào phần "Thông tin kỹ thuật";
  - khi thất bại, nút chính là "Sửa dữ liệu & chạy lại".
- **Lỗi Run có hướng dẫn hành động:** ánh xạ `error.code` sang tiêu đề dễ hiểu, gợi ý kiểm tra và link tới màn hình cần sửa (dựa trên cây lỗi trong `docs/user-guide/10`). Loại bỏ chữ "Run", "rate_type", "FX", "bộ chọn điều kiện" khỏi thông điệp hiển thị cho người dùng.
- **Kịch bản:**
  - làm nổi "Giá khách trả", tách nhóm doanh thu/lợi nhuận và nhóm tỷ lệ;
  - bỏ ghi chú kỹ thuật (hash, "làm tròn lưu trữ 8 chữ số") khỏi phần chính;
  - không hiện id DB ("Bản ghi #12").
- **So sánh:**
  - tô màu chênh lệch tăng/giảm, in đậm giá trị tốt nhất mỗi hàng;
  - thêm xuất Excel/CSV và CSS in (`@media print`);
  - tick checkbox không nên swap toàn bộ khối (đang làm mất focus, `templates/pricing/comparison/partials/content.html:4`).
- **Bảng bước tính trong diễn giải** cần một dòng tóm tắt dễ hiểu, ví dụ "Nguyên liệu = Σ(lượng × đơn giá) = 41.200 VND", trước phần chi tiết kỹ thuật.

### H. Thuật ngữ & mã kỹ thuật lộ ra người dùng
- **Ghi chú "hệ thống chưa làm…" hiện cho người dùng cuối:**
  - `apps/bom/views.py:25`;
  - `templates/bom/partials/detail_content.html:34`;
  - `templates/bom/overhead/partials/detail_content.html:16`;
  - `templates/costing/partials/detail_content.html:31`.
  
  Rút gọn thành một tooltip "Giới hạn hiện tại".
- **Help text có tiếng Anh hoặc từ kỹ thuật**, ví dụ "DB lưu 0,20" (`apps/pricing/scenario_forms.py:77`).
- **aria-label chứa pk:** "Xem nhà cung cấp 17", "dòng {{ line.pk }}". Nhãn xóa của quy đổi là "#42" (`apps/master_data/deletion.py:69-78`).
- **Tên trạng thái phiên bản có 3 cách viết.** "Hàng tồn kho" và "Theo dõi tồn kho" dùng lẫn cho cùng một trường.

### I. Những điểm đang làm tốt (giữ nguyên)
- Focus vào ô lỗi đầu tiên và tóm tắt lỗi có anchor.
- `aria-invalid` / `aria-describedby`, skip link, `caption`, `scope`.
- Filter, sort và page nằm trên URL; khôi phục đúng khi dùng history.
- Search có debounce.
- Chống double-submit cho form thường; Run có idempotency key.
- Modal/drawer có focus trap và đóng bằng Esc.
- Xóa có kiểm tra blocker và token chống sửa đồng thời.
- Nhãn hiển thị tập trung ở `presentation.py`.
- Run hiển thị giá/đơn vị đã làm tròn theo tiền tệ.
- Waterfall giá bán và bảng phí có cơ sở, sàn và trần.
- Cảnh báo khi so sánh khác tiền tệ.

---

## 3. Lộ trình đề xuất

**P0 — Sửa nhanh, rủi ro thấp, chỉ FE (1–2 ngày).** Chỉ chạm template, CSS, JS và presentation.
1. Chống double-submit cho mọi form HTMX: guard toàn cục `htmx:beforeRequest` trong `static/js/app.js`. Sửa `hx-disabled-elt="button"` thành `find button`.
2. Focus nút Hủy ở panel xóa dòng BOM (`templates/bom/partials/line_editor.html`).
3. Toast/alert:
   - icon và role theo mức độ (`toast.html`);
   - nút đóng cho `#request-error`;
   - tham số `variant` cho `button.html`/`modal.html`, bỏ cách đoán theo chuỗi nhãn;
   - bỏ icon ↗ ở nút primary.
4. Nhãn trạng thái theo ngày tách khỏi EFFECTIVE: "Trong kỳ / Chưa tới kỳ / Hết kỳ", màu trung tính (`apps/master_data/presentation.py`, `status_badge.html`).
5. Filter `vn_money` làm tròn theo tiền tệ, áp dụng cho tile kết quả kịch bản, waterfall, so sánh và danh sách. Gắn mã tiền tệ vào tile. Cập nhật các test đang kỳ vọng 8 chữ số lẻ (`apps/pricing/test_comparison*.py` và test liên quan).
6. `form_errors.html` dùng `|ui_label`. aria-label dùng mã thay vì pk. Bỏ "00:00" ở ngày tính.
7. Run chi tiết: làm nổi giá thành/đơn vị; banner giải thích trạng thái Đã khóa; nút "Tạo kịch bản giá bán" dẫn tới `?base_run=` (form kịch bản cần đọc tham số này).

**P1 — Luồng và nhập liệu (1–2 tuần).** FE kèm chỉnh view/form nhỏ.
1. Combobox tìm kiếm dùng chung (widget và endpoint HTMX), áp dụng cho Item, Product, SKU, Supplier, Resource, CostElement.
2. Giữ ngữ cảnh danh sách (`?next=`); phân trang có số trang và tổng bản ghi; link vào chi tiết ở mọi dòng.
3. Run thất bại: bảng ánh xạ `error.code` → hướng dẫn và link sửa (`apps/costing/presentation.py` cùng template detail).
4. Xác nhận trước "Tính giá bán" và trước khi phí/thuế chuyển sang hiệu lực.
5. Activation lỗi chuyển sang redirect + messages (PRG). Lỗi trả kèm dòng/bản ghi và link.
6. Mã nhập tay → dropdown (pricing codes, resolver code, `dimension_code`, `source_type`). Ẩn LOOKUP/EXTERNAL.
7. Form kịch bản và form Run: sắp lại thứ tự, mặc định thông minh, chỉ hiện ô mục tiêu đang chọn, nút "Lưu và tính giá".
8. Ô nhập số dạng text (decimal), xem trước có định dạng, nhập % thống nhất.
9. Cảnh báo thay đổi chưa lưu cho drawer, editor và studio.

**P2 — Tính năng luồng (cần BE và service, phải theo quy tắc DB-first).**
1. Trang Tổng quan: checklist thiết lập, việc cần xử lý, Run/Kịch bản gần đây. Sắp lại sidebar.
2. Thao tác Ngừng hiệu lực / Thay thế phiên bản; Kích hoạt Routing; trạng thái cho Đơn giá nguồn lực và Quy tắc phân bổ.
   - Cần service mới kèm trigger và fixture test trong các file `apps/*/testing.py`.
   - Không tạo migration.
3. Cột và bộ chọn "Phiên bản đang hiệu lực"; checklist sẵn sàng trước khi kích hoạt.
4. Xuất Excel/CSV và CSS in cho So sánh và Run.
5. Mã Run dễ đọc (cần thống nhất schema).

**P3 — Trau chuốt.**
- Formula Studio: số dòng, nhảy tới vị trí lỗi, chèn hàm.
- Sticky cột thao tác.
- Thống nhất pattern editor: drawer cho cả BOM.
- Liên kết các bản ghi liên quan.
- Chuẩn hóa thuật ngữ.

---

## 4. Cách kiểm chứng khi triển khai (cho các đợt sau)
- `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/test.ps1` để chạy toàn bộ suite; cập nhật các test đang khóa 8 chữ số lẻ.
- `python scripts/audit_ui_contract.py compare` và `python scripts/verify_ui_static.py`.
- Test trình duyệt: `$env:COSTING_BROWSER_TESTS="1"`; xem lại ảnh trong `artifacts/screenshots/`.
- `python manage.py verify_costing_demo` / `verify_pricing_demo`: giá trị golden đã lưu phải giữ nguyên. Chỉ cách hiển thị thay đổi.
- `npm run build` sau khi sửa `static/src/tailwind.css`.

## 5. Quyết định của chủ sản phẩm (11/12/2026)

- Hiển thị tiền làm tròn theo số lẻ của tiền tệ (VND 0, USD 2); giá trị đầy đủ xem trong tooltip và phần Diễn giải. Giá trị lưu không đổi.
- Mọi ô tỷ lệ nhập theo quy ước "10 = 10%" (lưu vẫn là 0,1).
- Được làm: thay thế/ngừng hiệu lực phiên bản (BOM, Bao bì, Công thức); kích hoạt phiên bản Quy trình; kích hoạt/ngừng hiệu lực Đơn giá nguồn lực và Quy tắc phân bổ.
- Giá NCC đang hiệu lực: vẫn sửa được như cũ, kèm cảnh báo mạnh và thao tác "Tạo giá kỳ mới".
- Ràng buộc: giữ nguyên nghiệp vụ cốt lõi; mọi thay đổi nghiệp vụ khác phải hỏi trước; không đánh đổi hiệu năng; không over-engineering.
