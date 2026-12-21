"""Vietnamese display vocabulary; persisted codes remain unchanged."""
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation, localcontext
from django.utils import timezone

ENUM_LABELS = {
    "B2B": "Doanh nghiệp / Đại lý", "RETAIL": "Bán lẻ", "ECOMMERCE": "Thương mại điện tử", "D2C": "Bán trực tiếp",
    "CALCULATED": "Đã tính", "PLANNED": "Kế hoạch", "STANDARD": "Chuẩn", "ACTUAL": "Thực tế", "SCENARIO": "Kịch bản",
    "INPUT": "Dữ liệu đầu vào", "CALCULATION": "Tính toán", "SUBTOTAL": "Tổng phụ", "OUTPUT": "Đầu ra", "INFO": "Thông tin",
    "INTERNAL": "Nội bộ", "SCREEN": "Màn hình", "QUOTE": "Báo giá", "CONTRACT": "Hợp đồng", "INVOICE": "Hóa đơn", "REPORT": "Báo cáo", "ALL": "Tất cả",
    "NOT_VALIDATED": "Chưa kiểm tra", "VALID": "Hợp lệ", "INVALID": "Không hợp lệ",
    "FACTORY_FIXED": "Chi phí cố định nhà máy", "FACTORY_VARIABLE": "Chi phí biến đổi nhà máy",
    "QA": "Đảm bảo chất lượng", "WAREHOUSE": "Kho vận", "EXPORT": "Xuất khẩu", "OTHER": "Khác",
    "NORMAL_CAPACITY": "Công suất bình thường", "MACHINE_HOUR": "Giờ máy", "LABOR_HOUR": "Giờ lao động",
    "KG": "Khối lượng (kg)", "UNIT": "Số đơn vị", "BATCH": "Số lô", "PALLET_DAY": "Ngày lưu pallet",
    "SHIPMENT": "Số chuyến hàng", "VALUE": "Giá trị", "CUSTOM": "Tùy chỉnh",
    "MACHINE": "Máy móc", "LABOR": "Nhân công", "WORK_CENTER": "Trung tâm sản xuất",
    "MONEY": "Tiền tệ", "NUMBER": "Số", "PERCENT": "Tỷ lệ phần trăm",
    "QUANTITY": "Số lượng", "BOOLEAN": "Có / Không", "TEXT": "Văn bản",
    "SYSTEM": "Hệ thống", "MANUAL": "Nhập thủ công", "LOOKUP": "Tra cứu",
    "FORMULA": "Công thức", "EXTERNAL": "Nguồn bên ngoài",
    "INVENTORY_COST": "Chi phí hàng tồn kho", "COMMERCIAL_COST": "Chi phí thương mại",
    "PRICING_ONLY": "Chỉ dùng cho giá bán", "ANALYTICS": "Phân tích",
    "MANUFACTURING": "Sản xuất", "LANDED": "Chi phí đến kho",
    "COST_TO_SERVE": "Chi phí phục vụ", "CHANNEL": "Kênh bán", "PRICING": "Giá bán",
    "HALF_UP": "Làm tròn nửa lên", "HALF_EVEN": "Làm tròn nửa về số chẵn",
    "UP": "Ra xa số 0", "DOWN": "Về phía số 0", "CEILING": "Về phía dương vô cùng",
    "FLOOR": "Về phía âm vô cùng",
    "ACTIVE": "Đang hoạt động", "INACTIVE": "Ngừng hoạt động",
    "DRAFT": "Nháp", "IN_REVIEW": "Chờ duyệt", "APPROVED": "Đã duyệt",
    "EFFECTIVE": "Đang hiệu lực", "RETIRED": "Ngừng hiệu lực", "REJECTED": "Bị từ chối",
    "FAILED": "Thất bại", "LOCKED": "Đã khóa", "SUPERSEDED": "Đã thay thế", "CANCELLED": "Đã hủy", "CALCULATED": "Đã tính",
    "RAW_MATERIAL": "Nguyên liệu", "PACKAGING": "Bao bì",
    "SEMI_FINISHED": "Bán thành phẩm", "FINISHED_GOOD": "Thành phẩm",
    "SERVICE": "Dịch vụ", "BY_PRODUCT": "Phụ phẩm",
    "FUTURE": "Sắp hiệu lực", "EXPIRED": "Hết hiệu lực",
    "UNDATED": "Chưa đặt hiệu lực",
    "PRIMARY": "Cấp 1 · Bao bì trực tiếp", "SECONDARY": "Cấp 2 · Bao bì nhóm",
    "TERTIARY": "Cấp 3 · Bao bì vận chuyển", "PALLET": "Kiện trên pallet", "CONTAINER": "Công-ten-nơ",
}


def display_label(code):
    # Unknown values are business technical codes, never rewritten or stored.
    return ENUM_LABELS.get(code, code)


def format_percent(value):
    if value is None: return "—"
    try: value = Decimal(str(value))
    except (InvalidOperation, ValueError): return "—"
    return f"{format_number(value * Decimal(100))}%" if value.is_finite() else "—"


def format_number(value):
    """Vietnamese separators, no insignificant zeroes; preserve all precision."""
    if value is None or value == "":
        return "—"
    try:
        number = Decimal(str(value))
        if not number.is_finite():
            return "—"
    except (InvalidOperation, ValueError):
        return str(value)
    formatted = format(number, ",f")
    if "." in formatted:
        formatted = formatted.rstrip("0").rstrip(".")
    return formatted.translate(str.maketrans({",": ".", ".": ","}))


def supplier_detail_fields(record):
    currency = record.default_currency_code
    return (("Mã", record.code), ("Tên nhà cung cấp", record.name), ("Mã số thuế", record.tax_code or "—"),
        ("Tiền tệ mặc định", f"{currency.code} — {currency.name}" if currency else "—"),
        ("Điều khoản thanh toán", record.payment_terms or "—"))


def unit_text(unit):
    """"Kilôgam (kg)" for a UoM; "—" when missing."""
    return f"{unit.name} ({unit.symbol})" if unit else "—"


def format_measure(value, unit):
    """Value with its unit symbol, e.g. "12,5 cm"; "—" when there is no value."""
    if value is None or value == "":
        return "—"
    return f"{format_number(value)} {unit.symbol}" if unit else format_number(value)


def supplier_price_amount(record):
    """Purchase unit prices may carry more decimals than the currency; keep them."""
    return f"{format_number(record.unit_price)} {record.currency_code_id} / {record.price_uom.symbol}"


def supplier_price_label(record):
    """"SUP01 / ITEM01 — 1.250.000 VND, từ 01/03/2026" (no database ids)."""
    return (f"{record.supplier.code} / {record.item.code} — {format_number(record.unit_price)} {record.currency_code_id}, "
        f"từ {record.effective_from:%d/%m/%Y}")


def supplier_price_period(record):
    end = f"{record.effective_to:%d/%m/%Y}" if record.effective_to else "không giới hạn"
    return f"{record.effective_from:%d/%m/%Y} – {end}"


def supplier_price_detail_fields(record):
    return (
        ("Nhà cung cấp", f"{record.supplier.code} — {record.supplier.name}"),
        ("Vật tư / Hàng hóa", f"{record.item.code} — {record.item.name}"),
        ("Đơn giá", supplier_price_amount(record)),
        ("Tiền tệ", f"{record.currency_code.code} — {record.currency_code.name}"),
        ("Đơn vị tính", unit_text(record.price_uom)),
        ("Số lượng tối thiểu", format_measure(record.min_qty, record.price_uom)),
        ("Đơn giá đã gồm thuế", "Có" if record.tax_inclusive else "Không"),
        ("Tỷ lệ thuế", format_percent(record.tax_rate)),
        ("Tỷ lệ thuế được khấu trừ", format_percent(record.tax_recoverable_ratio)),
        ("Hiệu lực từ ngày", record.effective_from.strftime("%d/%m/%Y")),
        ("Hiệu lực đến ngày", record.effective_to.strftime("%d/%m/%Y") if record.effective_to else "Không giới hạn"),
        ("Nguồn dữ liệu", display_label(record.source_type) if record.source_type else "—"),
        ("Tham chiếu / Số báo giá", record.source_reference or "—"),
    )


# Suggestions only (free-text columns): no validation or stored value changes.
SUPPLIER_PRICE_SOURCE_TYPES = ("QUOTE", "CONTRACT", "INVOICE", "MANUAL")
DIMENSION_LABELS = {
    "MASS": "Khối lượng", "LENGTH": "Chiều dài", "VOLUME": "Thể tích", "AREA": "Diện tích",
    "TIME": "Thời gian", "COUNT": "Số lượng đếm được", "MONEY": "Tiền tệ", "PERCENT": "Tỷ lệ",
}
DIMENSION_SUGGESTIONS = ("MASS", "LENGTH", "VOLUME", "AREA", "TIME", "COUNT")


def dimension_label(code):
    """"Khối lượng (MASS)" for known dimension codes; other codes stay raw."""
    if not code:
        return "—"
    label = DIMENSION_LABELS.get(code)
    return f"{label} ({code})" if label else code


def datalist_options(suggested, existing, label):
    """Suggested codes first, then distinct stored values; (value, hint) pairs."""
    values = dict.fromkeys((*suggested, *(value for value in existing if value)))
    return tuple((value, label(value) if label(value) != value else "") for value in values)


# Display only: form names, persisted labels and business codes stay unchanged.
UI_FIELD_LABELS = {
    "Sản lượng cơ sở đóng gói": "Số thành phẩm theo định mức bao bì",
    "Đơn vị cơ sở đóng gói": "Đơn vị thành phẩm đóng gói",
    "Tiền tệ kết quả": "Tiền tệ tính giá",
    "Nhãn hiển thị": "Tên hiển thị",
    "Loại dòng": "Vai trò của dòng",
    "Mã bộ lấy dữ liệu hệ thống": "Mã nguồn tính tự động",
    "Phạm vi hiển thị": "Nơi hiển thị",
    "Số chữ số làm tròn": "Số chữ số sau dấu phẩy",
    "Độ chính xác": "Số chữ số thập phân",
    "Thời gian thiết lập": "Thời gian chuẩn bị",
    "Tham chiếu / Số báo giá": "Số báo giá / Tài liệu tham chiếu",
}

UI_FIELD_HELP = {
    "Sản lượng cơ sở đóng gói": "Bảng định mức bao bì đã nhập đủ để đóng bao nhiêu thành phẩm? Ví dụ: định mức cho 1 túi chứa 50 gói thì nhập 1 và chọn đơn vị túi ở ô bên cạnh.",
    "Đơn vị cơ sở đóng gói": "Đơn vị của số thành phẩm theo định mức bao bì ở trên, ví dụ: túi 50 gói, hộp hoặc thùng. Chọn đúng đơn vị mà bảng định mức đang áp dụng.",
    "Loại dòng": "Chọn vai trò trong phương án: dữ liệu đầu vào, tổng phụ hoặc đầu ra. Dòng tổng giá thành cuối cùng phải chọn Đầu ra; nguồn dữ liệu của dòng được chọn riêng.",
}


def ui_field_label(label):
    text = str(label)
    if text.endswith((" ↑", " ↓")):
        return UI_FIELD_LABELS.get(text[:-2], text[:-2]) + text[-2:]
    return UI_FIELD_LABELS.get(text, label)


def format_money(value, places=None):
    """Display money rounded to the currency's decimal places (HALF_EVEN, like
    the Costing Run detail). Stored values are never changed; ``places=None``
    keeps full precision (format_number) because the currency is unknown."""
    if value is None or value == "":
        return "—"
    if places is None or places == "":
        return format_number(value)
    try:
        number = Decimal(str(value))
        places = int(places)
    except (InvalidOperation, ValueError, TypeError):
        return format_number(value)
    if not number.is_finite():
        return "—"
    with localcontext() as arithmetic:
        arithmetic.prec = 50
        number = number.quantize(Decimal(1).scaleb(-max(places, 0)), rounding=ROUND_HALF_EVEN)
    if number == 0:
        number = abs(number)  # Never show "-0".
    return format(number, ",f").translate(str.maketrans({",": ".", ".": ","}))


# A date-period annotation (selectors' ``date_status``: UNDATED/FUTURE/EFFECTIVE/
# EXPIRED) says only whether today falls in effective_from..effective_to. It is
# not the record lifecycle status, so it gets its own neutral vocabulary.
DATE_STATUS_LABELS = {
    "EFFECTIVE": "Trong kỳ hiệu lực", "FUTURE": "Chưa tới kỳ",
    "EXPIRED": "Hết kỳ", "UNDATED": "Chưa đặt kỳ",
}


def date_status_label(code):
    return DATE_STATUS_LABELS.get(code, display_label(code))
