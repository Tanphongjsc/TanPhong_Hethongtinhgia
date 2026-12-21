from decimal import Decimal, localcontext, ROUND_HALF_EVEN
from datetime import date, datetime
from apps.master_data.presentation import format_money, format_number, format_percent
from .scenario_constants import METHODS, STATUSES


def currency_places(snapshot, code=None):
    """Decimal places of the scenario currency from the saved sources (no query)."""
    code = code or (snapshot.get("inputs") or {}).get("currency")
    for row in snapshot.get("sources", []) or []:
        if isinstance(row, dict) and row.get("table") == "currency" and row.get("id") == code:
            return (row.get("fields") or {}).get("decimal_places")
    return None


def money(value, places, currency=""):
    """(rounded text, full-precision text) for a stored money string."""
    if value is None: return "—", "—"
    suffix = f" {currency}" if currency else ""
    return format_money(value, places) + suffix, format_number(value) + suffix


def decorate(record):
    snapshot = record.output_snapshot_jsonb or {}
    display = snapshot.get("display", record.scenario_context_jsonb.get("display", {}))
    result = snapshot.get("result", {})
    places = currency_places(snapshot, record.currency_code_id)
    record.display_product = display.get("product") or "—"
    record.display_sku = display.get("sku") or "—"
    record.display_channel = display.get("channel") or "—"
    record.display_date = record.scenario_context_jsonb.get("pricing_date", "")
    try: record.display_date = date.fromisoformat(record.display_date).strftime("%d/%m/%Y")
    except (TypeError, ValueError): record.display_date = "Chưa có ngày định giá"
    record.display_cost, record.display_cost_full = money(result.get("unit_cost"), places, record.currency_code_id if result.get("unit_cost") is not None else "")
    record.display_price, record.display_price_full = money(result.get("gross_price"), places)
    record.display_margin = format_percent(Decimal(result["actual_margin"])) if result.get("actual_margin") is not None else "—"
    record.display_status = dict(STATUSES).get(record.status, "Trạng thái dữ liệu cũ")
    record.display_method = dict(METHODS).get(record.pricing_method, "Phương pháp dữ liệu cũ")
    return record


RESULT_GROUPS = (
    ("Giá", (("gross_price", "Giá khách trả (gồm thuế)", True), ("listed_price", "Giá niêm yết theo quy tắc thuế", False), ("unit_cost", "Giá vốn", False))),
    ("Doanh thu và lợi nhuận", (("pre_tax_revenue", "Doanh thu trước phí, chưa thuế", False), ("net_revenue", "Doanh thu thuần sau phí và thuế", False), ("profit", "Lợi nhuận", False))),
)


def result_groups(snapshot, places=None, currency=""):
    """Grouped result tiles: money rounded per currency (full value in title), ratios as %."""
    result = snapshot.get("result", {})
    groups = []
    for title, names in RESULT_GROUPS:
        tiles = []
        for name, label, emphasis in names:
            value, full = money(result.get(name), places, currency)
            tiles.append({"key": name, "label": label, "value": value, "full": full, "emphasis": emphasis})
        groups.append({"title": title, "tiles": tiles})
    groups.append({"title": "Tỷ lệ", "tiles": [{"key": name, "label": label, "emphasis": False,
        "value": format_percent(Decimal(result[name])) if result.get(name) is not None else "—", "full": None}
        for name, label in (("actual_margin", "Biên lợi nhuận thực tế / giá khách trả"), ("actual_markup", "Tỷ lệ cộng thực tế / giá vốn"))]})
    return groups


def result_fields(snapshot):
    """Flat (label, text) pairs kept for callers that need every stored value."""
    return [(tile["label"], tile["full"] or tile["value"]) for group in result_groups(snapshot) for tile in group["tiles"]]


def waterfall_rows(snapshot, places=None):
    rows = []
    for original in snapshot.get("result", {}).get("waterfall", []):
        row = dict(original)
        row["display"], row["full"] = money(original.get("amount"), places)
        rows.append(row)
    return rows


def trace_rows(snapshot, name):
    for original in snapshot.get("result", {}).get(name, []):
        row = dict(original)
        for key in ("basis", "raw", "fixed", "floor", "cap", "amount"):
            value = original.get(key)
            with localcontext() as precision:
                precision.prec = 60
                row[key + "_display"] = format_number(Decimal(value).quantize(Decimal("0.00000001"), rounding=ROUND_HALF_EVEN)) if value is not None else "—"
        yield row


def display_date(value):
    if not value: return "Không giới hạn"
    try:
        parsed = datetime.fromisoformat(value)
        from django.utils import timezone
        if timezone.is_aware(parsed): parsed = timezone.localtime(parsed)
        # Midnight instants (dates saved as 00:00) show only the date.
        if "T" in value and (parsed.hour, parsed.minute, parsed.second) != (0, 0, 0): return parsed.strftime("%d/%m/%Y %H:%M")
        return parsed.strftime("%d/%m/%Y")
    except (ValueError, TypeError): return "Chưa có ngày hợp lệ"


def sources(snapshot):
    labels = {"channel_fee_rule": "Quy tắc phí kênh", "tax_rule": "Quy tắc thuế", "fx_rate": "Tỷ giá", "channel": "Kênh bán", "currency": "Tiền tệ", "product": "Sản phẩm"}
    for row in snapshot.get("sources", []):
        fields = row["fields"]
        yield {"label": labels.get(row["table"], "Nguồn dữ liệu"), "reference": row["id"],
            "code": fields.get("code", fields.get("fee_type", fields.get("tax_type", fields.get("rate_type", "")))),
            "rate": format_percent(fields.get("rate")) if row["table"] in ("channel_fee_rule", "tax_rule") else format_number(fields.get("rate")), "fixed": format_number(fields.get("fixed_amount")),
            "currency": fields.get("currency_code", ""), "from": display_date(fields.get("effective_from", fields.get("effective_at", ""))),
            "to": display_date(fields.get("effective_to", fields.get("valid_to", ""))), "reference_text": fields.get("source_reference", "")}
