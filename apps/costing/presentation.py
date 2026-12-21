"""Read-only presentation of saved costing data; no ORM or cost calculations."""
import re
from urllib.parse import urlencode
from django.urls import reverse
from .run_constants import SOURCE_LABELS


TRACE_LABELS = {
    "Hệ số sản lượng": "Hệ số điều chỉnh theo sản lượng",
    "Số lượng theo đơn vị giá": "Số lượng tính tiền",
    "Số lượng sau hao hụt": "Lượng cần dùng sau thu hồi và hao hụt",
    "Giá trị được sử dụng": "Kết quả sau làm tròn",
    "Số chữ số": "Số chữ số sau dấu phẩy",
    "Đầu vào": "Giá trị đầu vào",
}
OPERATIONS = {
    "+": "Cộng (+)", "-": "Trừ / Đổi dấu (−)", "*": "Nhân (×)", "/": "Chia (÷)",
    "%": "Lấy phần dư (%)", "ROUND": "Làm tròn (ROUND)", "SUM": "Cộng tổng (SUM)",
    "MIN": "Lấy nhỏ nhất (MIN)", "MAX": "Lấy lớn nhất (MAX)", "ABS": "Lấy trị tuyệt đối (ABS)",
    "IF": "Chọn theo điều kiện (IF)", "AND": "Đồng thời (AND)", "OR": "Hoặc (OR)", "NOT": "Phủ định (NOT)",
}


def snapshot_fields(snapshot, table, reference):
    return snapshot.get("sources", {}).get(f"{table}:{reference}", {}).get("fields", {})


def saved_unit(snapshot, reference):
    if reference in (None, ""):
        return ""
    fields = snapshot_fields(snapshot, "uom", reference)
    return fields.get("name") or fields.get("code") or "Đơn vị đã lưu"


def source_identity(snapshot, source):
    fields, table = source.get("fields", {}), source.get("table", "")
    code, name = fields.get("code", ""), fields.get("name", "")
    parent = {
        "recipe_version": ("recipe", "recipe_id"),
        "packaging_config_version": ("packaging_config", "packaging_config_id"),
        "routing_version": ("routing", "routing_id"),
        "costing_scheme_version": ("costing_scheme", "scheme_id"),
        "formula_version": ("formula", "formula_id"),
        "resource_rate": ("resource", "resource_id"),
        "cost_pool_period": ("cost_pool", "pool_id"),
        "recipe_line": ("item", "component_item_id"),
        "packaging_line": ("item", "packaging_item_id"),
        "supplier_price": ("item", "item_id"),
        "sku_packaging_assignment": ("sku", "sku_id"),
    }.get(table)
    if parent and not name:
        data = snapshot_fields(snapshot, parent[0], fields.get(parent[1]))
        code, name = code or data.get("code", ""), data.get("name", "")
    if table == "routing_operation":
        code, name = fields.get("operation_code", ""), fields.get("operation_name", "")
    detail = ""
    if table == "supplier_price":
        supplier = snapshot_fields(snapshot, "supplier", fields.get("supplier_id"))
        detail = supplier.get("name") or supplier.get("code") or ""
    return code, name or SOURCE_LABELS.get(table, "Nguồn dữ liệu"), detail


def source_groups(snapshot):
    groups = {}
    for source in snapshot.get("sources", {}).values():
        table, fields = source.get("table", ""), source.get("fields", {})
        if table in ("supplier", "supplier_price", "resource_rate", "cost_pool", "cost_pool_period", "allocation_rule"):
            group = "Đơn giá và chi phí phân bổ"
        elif table.startswith(("recipe", "packaging", "routing", "sku_packaging")):
            group = "Định mức, bao bì và công đoạn"
        elif table.startswith(("costing_scheme", "formula")) or table == "cost_element":
            group = "Phương án và công thức"
        else:
            group = "Sản phẩm, vật tư và đơn vị"
        code, name, detail = source_identity(snapshot, source)
        groups.setdefault(group, []).append({"label": SOURCE_LABELS.get(table, "Nguồn dữ liệu"),
            "code": code, "name": name, "detail": detail, "reference": source.get("id"),
            "version": fields.get("version_no"), "from": fields.get("effective_from", fields.get("period_start")),
            "to": fields.get("effective_to", fields.get("period_end"))})
    return [{"title": title, "rows": rows} for title, rows in groups.items()]


def trace_presentation(run, line, steps):
    snapshot = run.version_snapshot_jsonb
    elements = {source.get("fields", {}).get("code", "").upper(): source.get("fields", {})
        for source in snapshot.get("sources", {}).values() if source.get("table") == "cost_element"}
    inputs = []
    formula_inputs = line.input_snapshot_jsonb.get("inputs", {}) if line.source_mode == "FORMULA" else {}
    for code, value in formula_inputs.items():
        fields = elements.get(code.upper(), {})
        inputs.append({"code": code, "name": fields.get("name", code), "value": value,
            "kind": fields.get("value_type"), "unit": fields.get("currency_code_id") if fields.get("value_type") == "MONEY" else saved_unit(snapshot, fields.get("default_uom_id"))})
    sections, materials = [], []
    for number, entry in enumerate(steps, 1):
        fields = dict(entry.get("fields", []))
        if {"Phép tính", "Đầu vào", "Kết quả"}.issubset(fields):
            if not sections or sections[-1]["kind"] != "calculations":
                sections.append({"kind": "calculations", "rows": []})
            operation = fields.get("Phép tính", "")
            sections[-1]["rows"].append({"operation": OPERATIONS.get(operation, operation),
                "arguments": fields.get("Đầu vào", []), "value": fields.get("Kết quả"),
                "title": entry.get("title", ""), "metadata": [(label, value) for label, value in entry.get("fields", [])
                    if label not in ("Phép tính", "Đầu vào", "Kết quả")]})
            continue
        facts = [{"label": TRACE_LABELS.get(label, label), "value": value,
            "percent": label in ("Tỷ lệ thu hồi", "Tỷ lệ hao hụt"),
            "code": label in ("Định mức", "Cấu hình", "Dòng", "Biểu thức"), "wide": label == "Biểu thức"}
            for label, value in entry.get("fields", [])]
        sections.append({"kind": "facts", "title": ("Làm tròn kết quả của khoản chi phí" if entry.get("title") == "Làm tròn tại ranh giới phần tử chi phí" else entry.get("title", "Chi tiết")), "number": number, "fields": facts,
            "expanded": entry.get("title") in ("Quy mô định mức", "Cơ sở đóng gói do người chạy xác định") or entry.get("title", "").startswith("Công thức ")})
        if "Giá tham chiếu" in fields and "Thành tiền" in fields:
            price = snapshot_fields(snapshot, "supplier_price", fields["Giá tham chiếu"])
            item = snapshot_fields(snapshot, "item", price.get("item_id"))
            materials.append({"title": item.get("name") or entry.get("title"), "code": item.get("code", ""), "supplier": fields.get("Nhà cung cấp"),
                "quantity": fields.get("Số lượng theo đơn vị giá"), "unit": fields.get("Đơn vị tính giá"),
                "price": fields.get("Đơn giá"), "currency": fields.get("Tiền tệ"), "amount": fields.get("Thành tiền")})
    for section in sections:
        if section["kind"] == "calculations" and section["rows"]:
            # Plain one-line summary from the saved steps; nothing is recomputed.
            section["count"], section["final"] = len(section["rows"]), section["rows"][-1]["value"]
    values = {"MONEY": "amount", "QUANTITY": "quantity", "NUMBER": "number_value", "PERCENT": "percent_value", "BOOLEAN": "boolean_value", "TEXT": "text_value"}
    currency = snapshot_fields(snapshot, "currency", getattr(run, "result_currency_code_id", None))
    return {"sections": sections, "materials": materials, "inputs": inputs, "places": currency.get("decimal_places"),
        "money": line.value_type == "MONEY",
        "value": getattr(line, values.get(line.value_type, "text_value"), None),
        "unit": line.currency_code_id or line.input_snapshot_jsonb.get("unit_label", "")}

# --- Failed-run guidance -----------------------------------------------------
# Maps the stored error ``code`` (CostingError.code) to a plain title, a "what to
# check" hint (docs/user-guide/10 error tree) and the screen where the data is
# fixed. The original engine message stays visible underneath; it is never
# rewritten. Unknown codes fall back to the stage, then to a generic guide.
_LINKS = {
    "supplier_price": ("master_data:supplier_price_list", "Mở Giá nhà cung cấp"),
    "conversion": ("master_data:uom_conversion_list", "Mở Quy đổi đơn vị"),
    "resource_rate": ("bom:resource_rate_list", "Mở Đơn giá nguồn lực"),
    "formula": ("formula_engine:formula_list", "Mở Công thức"),
    "bom": ("bom:bom_list", "Mở Định mức nguyên vật liệu"),
    "packaging": ("bom:packaging_list", "Mở Cấu hình bao bì"),
    "routing": ("bom:routing_list", "Mở Quy trình sản xuất"),
    "allocation": ("bom:allocation_rule_list", "Mở Quy tắc phân bổ"),
    "cost_pool": ("bom:cost_pool_list", "Mở Nhóm chi phí chung"),
    "scheme": (None, "Mở phương án tính giá thành"),
}
RUN_ERROR_GUIDES = {
    "MISSING_PRICE": ("Chưa có giá nhà cung cấp phù hợp", "Kiểm tra giá của vật tư: trạng thái Đang hiệu lực, kỳ áp dụng chứa ngày tính giá, đơn vị giá, tiền tệ trùng tiền tệ kết quả, số lượng tối thiểu và nhà cung cấp đang hoạt động.", "supplier_price"),
    "AMBIGUOUS_PRICE": ("Có nhiều giá nhà cung cấp cùng phù hợp", "Hệ thống không tự chọn giá. Kết thúc hiệu lực hoặc chỉnh kỳ áp dụng để tại ngày tính giá chỉ còn đúng một giá phù hợp cho vật tư.", "supplier_price"),
    "MISSING_CONVERSION": ("Thiếu quy đổi đơn vị", "Thêm quy đổi giữa hai đơn vị nêu trong thông báo (chiều thuận hoặc nghịch đều được), có hiệu lực tại ngày tính giá. Khác đại lượng (ví dụ hộp và kg) cần quy đổi riêng theo vật tư.", "conversion"),
    "AMBIGUOUS_CONVERSION": ("Có nhiều quy đổi đơn vị cùng phù hợp", "Giữ đúng một quy đổi cho cặp đơn vị tại ngày tính giá; không để trùng giữa quy đổi chung và quy đổi riêng theo vật tư.", "conversion"),
    "MISSING_RATE": ("Chưa có đơn giá nguồn lực", "Kiểm tra đơn giá của nguồn lực: trạng thái Đang hiệu lực, kỳ áp dụng chứa ngày tính giá và tiền tệ trùng tiền tệ kết quả.", "resource_rate"),
    "AMBIGUOUS_RATE": ("Có nhiều đơn giá nguồn lực cùng phù hợp", "Tại một ngày, mỗi nguồn lực chỉ được có một đơn giá đang hiệu lực; loại đơn giá không được dùng để tự chọn.", "resource_rate"),
    "MISSING_SOURCE": ("Thiếu dữ liệu có hiệu lực tại ngày tính giá", "Kiểm tra dữ liệu nêu trong thông báo: có phiên bản Đang hiệu lực, đúng sản phẩm/SKU và kỳ áp dụng chứa ngày tính giá.", None),
    "AMBIGUOUS_SOURCE": ("Có nhiều dữ liệu cùng hiệu lực", "Hệ thống không tự chọn bản mới nhất. Kết thúc hiệu lực hoặc chỉnh kỳ áp dụng để tại ngày tính giá chỉ còn đúng một bản phù hợp.", None),
    "FORMULA_ERROR": ("Lỗi khi tính công thức", "Mở công thức liên quan: kiểm tra đủ biến, kiểu và đơn vị tương thích, không chia cho 0. Phiên bản đã chốt cần tạo phiên bản mới để sửa.", "formula"),
    "CALCULATION_ERROR": ("Không tính được giá trị số", "Kiểm tra số liệu đầu vào và công thức: giá trị quá lớn hoặc phép tính không hợp lệ.", "formula"),
    "PRECISION_OVERFLOW": ("Kết quả vượt độ chính xác lưu trữ", "Đặt số chữ số làm tròn ở phần tử chi phí hoặc ở dòng của phương án, hoặc kiểm tra số liệu quá lớn.", "scheme"),
    "INVALID_INPUT": ("Dữ liệu nhập thủ công chưa hợp lệ", "Nhập đủ mọi ô nhập thủ công, đúng kiểu và trong giới hạn tối thiểu/tối đa của phương án, rồi tính lại.", None),
    "MISSING_DENOMINATOR": ("Thiếu số liệu kỳ để phân bổ chi phí chung", "Nhập công suất bình thường và đơn vị công suất cho số liệu kỳ của nhóm chi phí chung.", "cost_pool"),
    "UNSUPPORTED_ALLOCATION_DRIVER": ("Tiêu thức phân bổ chưa được hỗ trợ", "Hiện chỉ hỗ trợ phân bổ theo công suất bình thường, không kèm điều kiện hoặc công thức.", "allocation"),
    "UNSUPPORTED_CAPACITY": ("Sản lượng vượt công suất bình thường", "Giảm sản lượng cần tính hoặc kiểm tra công suất bình thường của kỳ; chưa có quy tắc xử lý phần vượt công suất.", "cost_pool"),
    "MISSING_FX": ("Khác tiền tệ, chưa hỗ trợ quy đổi tỷ giá", "Giá thành chưa quy đổi tỷ giá. Dùng giá, đơn giá và chi phí cùng tiền tệ với tiền tệ kết quả của lần tính.", None),
    "UNSUPPORTED_TAX": ("Giá mua có thuế chưa được hỗ trợ", "Giá thành chưa xử lý thuế mua hàng. Dùng giá nhà cung cấp chưa gồm thuế, thuế suất 0.", "supplier_price"),
    "UNSUPPORTED_SUBSTITUTION": ("Định mức có thành phần tùy chọn hoặc thay thế", "Chưa có quy tắc chọn thành phần thay thế. Tạo phiên bản định mức mới không đánh dấu tùy chọn/thay thế.", "bom"),
    "UNSUPPORTED_PACKAGING_CONDITION": ("Bao bì có điều kiện thị trường hoặc mẫu in", "Chưa hỗ trợ chọn bao bì theo thị trường hoặc mẫu in; dùng phiên bản bao bì không kèm điều kiện.", "packaging"),
    "UNSUPPORTED_SOURCE": ("Nguồn dữ liệu của dòng phương án chưa được hỗ trợ", "Đổi dòng sang nguồn được hỗ trợ (hệ thống, nhập thủ công hoặc công thức) trong phiên bản phương án mới.", "scheme"),
    "SOURCE_LIMIT": ("Dữ liệu nguồn vượt giới hạn của một lần tính", "Thu hẹp dữ liệu nguồn hoặc gửi mã tham chiếu cho người phụ trách.", None),
    "SYSTEM_ERROR": ("Lỗi hệ thống khi tính giá", "Gửi mã tham chiếu bên dưới cho người phụ trách. Không tự suy đoán kết quả.", None),
}
_STAGE_GUIDES = {
    "bom": ("Định mức nguyên vật liệu chưa hợp lệ", "Kiểm tra phiên bản định mức đang hiệu lực: sản lượng, tỷ lệ thu hồi, hao hụt và các thành phần.", "bom"),
    "packaging": ("Cấu hình bao bì chưa hợp lệ", "Chọn SKU, nhập sản lượng và đơn vị cơ sở đóng gói; kiểm tra gán bao bì chính và các thành phần bao bì.", "packaging"),
    "routing": ("Quy trình sản xuất chưa hợp lệ", "Kiểm tra công đoạn: nguồn lực chính, đơn vị thời gian, thời gian không âm và sản lượng cơ sở.", "routing"),
    "supplier_price": ("Giá nhà cung cấp chưa hợp lệ", "Kiểm tra đơn giá, đơn vị và kỳ áp dụng của giá nhà cung cấp.", "supplier_price"),
    "resource_rate": ("Đơn giá nguồn lực chưa hợp lệ", "Kiểm tra số tiền, tiền tệ và kỳ áp dụng của đơn giá nguồn lực.", "resource_rate"),
    "conversion": ("Quy đổi đơn vị chưa hợp lệ", "Kiểm tra hệ số và phạm vi vật tư của quy đổi đơn vị.", "conversion"),
    "allocation": ("Phân bổ chi phí chung chưa hợp lệ", "Kiểm tra quy tắc phân bổ, số liệu kỳ, đơn vị công suất và tiền tệ.", "allocation"),
    "formula": ("Lỗi khi tính công thức", "Kiểm tra kết quả công thức đúng kiểu và tiền tệ của lần tính.", "formula"),
    "manual": ("Dữ liệu nhập thủ công chưa hợp lệ", "Nhập lại các ô nhập thủ công trong giới hạn đã cấu hình, rồi tính lại.", None),
    "currency": ("Khác tiền tệ, chưa hỗ trợ quy đổi tỷ giá", "Dùng phần tử chi phí cùng tiền tệ với tiền tệ kết quả của lần tính.", "scheme"),
}
_DEFAULT_GUIDE = ("Cấu hình hoặc dữ liệu chưa hợp lệ", "Mở phương án tính giá thành và chọn Kiểm tra cấu hình; xem thông báo chi tiết bên dưới.", "scheme")
# MISSING_SOURCE/AMBIGUOUS_SOURCE name the missing source in the message.
_SOURCE_LABELS = (("quy tắc phân bổ", "allocation"), ("số liệu kỳ", "cost_pool"), ("định mức", "bom"),
    ("bao bì", "packaging"), ("quy trình", "routing"), ("phương án", "scheme"))
_CODE_IN_MESSAGE = re.compile(r"(?:vật tư|nguồn lực) (\S+)")


def run_error_guides(errors, scheme_url=None):
    """[{title, hint, url, link_label, message, code}] for the stored run errors."""
    guides = []
    for error in errors or ():
        code, stage, message = error.get("code") or "", error.get("stage") or "", error.get("message") or ""
        title, hint, target = RUN_ERROR_GUIDES.get(code) or _STAGE_GUIDES.get(stage) or _DEFAULT_GUIDE
        if code in ("MISSING_SOURCE", "AMBIGUOUS_SOURCE"):
            target = next((key for words, key in _SOURCE_LABELS if words in message), "scheme")
        if code == "MISSING_FX":
            target = {"supplier_price": "supplier_price", "resource_rate": "resource_rate", "allocation": "cost_pool"}.get(stage, "scheme")
        url, label = None, None
        if target:
            name, label = _LINKS[target]
            url = scheme_url if target == "scheme" else reverse(name)
            match = _CODE_IN_MESSAGE.search(message) if target in ("supplier_price", "conversion", "resource_rate") else None
            if url and match:
                url += "?" + urlencode({"q": match.group(1).rstrip(".,;:")})
        guides.append({"title": title, "hint": hint, "url": url, "link_label": label if url else None, "message": message, "code": code})
    return guides
