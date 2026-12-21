"""Vietnamese presentation of stored results. All financial arithmetic is Decimal."""
from decimal import Decimal, ROUND_HALF_EVEN, localcontext
from django.urls import reverse
from apps.master_data.presentation import format_money, format_number, format_percent
from .comparison import difference, number
from .scenario_constants import METHODS
from .scenario_presentation import currency_places, display_date, trace_rows


# Rows where "better" is unambiguous for the seller (higher is better). Price and
# cost rows are never ranked: a lower or higher price is a business choice.
HIGHER_IS_BETTER = ("net_revenue", "profit", "actual_margin", "actual_markup")
LOWER_IS_BETTER = ("unit_cost", "fees", "tax")


def signed(value, suffix="", places=None):
    if value is None:
        return "—"
    text = format_money(value, places) if places is not None else format_number(value)
    if text.lstrip("-").strip("0,.") == "":
        return "0" + suffix
    return ("+" if value > 0 else "−" if value < 0 else "") + text.lstrip("-") + suffix


def scenario_places(scenario, fallback=None):
    places = currency_places(scenario.snapshot, scenario.currency)
    return places if places is not None else (fallback or {}).get(scenario.currency)


def column(scenario, fallback=None):
    snapshot = scenario.snapshot
    inputs, costing, display = snapshot["inputs"], snapshot["costing"], snapshot["display"]
    target = number(inputs["target"])
    places = scenario_places(scenario, fallback)
    source_places = places if costing["currency"] == scenario.currency else None
    return {"places": places,"id": scenario.record.pk, "code": scenario.record.code, "name": scenario.record.name,
        "date": display_date(inputs["pricing_date"]), "channel": display.get("channel") or "Không có kênh bán",
        "product": display.get("product") or "—", "sku": display.get("sku") or "Không có SKU",
        "currency": scenario.currency, "uom": display.get("uom") or "—", "status": "CALCULATED",
        "costing_url": reverse("costing:run_detail", args=[costing["public_id"]]),
        "costing_label": scenario.record.base_run.run_no, "costing_date": display_date(costing["effective_at"]),
        "source_cost": f"{format_money(costing['unit_cost'], source_places)} {costing['currency']}", "source_cost_full": f"{format_number(costing['unit_cost'])} {costing['currency']}",
        "method": dict(METHODS)[inputs["method"]],
        "target_margin": format_percent(target) if inputs["method"] == "MARGIN" else "—",
        "target_markup": format_percent(target) if inputs["method"] == "MARKUP" else "—",
        "target_profit": f"{format_money(target, places)} {scenario.currency}" if inputs["method"] == "PROFIT_PER_UNIT" else "—",
        "price": format_money(scenario.values["gross_price"], places), "price_full": format_number(scenario.values["gross_price"]), "margin": format_percent(scenario.values["actual_margin"]),
        "detail_url": reverse("pricing:scenario_detail", args=[scenario.record.pk]),
        "fees": list(trace_rows(snapshot, "fee_lines")), "taxes": list(trace_rows(snapshot, "tax_lines")),
        "fx": [dict(fx, display_at=display_date(fx.get("at"))) for fx in snapshot["trace"].get("fx", [])], "hash": snapshot["hash"], "trace_id": snapshot.get("trace_id", "—")}


def matrix(scenarios, baseline_id, fallback=None):
    baseline = next(s for s in scenarios if s.record.pk == baseline_id)
    same_currency = len({s.currency for s in scenarios}) == 1
    places = {s.record.pk: scenario_places(s, fallback) for s in scenarios}
    groups = []
    definitions = (("Giá thành và cấu thành giá", (("unit_cost", "Giá vốn", False), ("fees", "Tổng phí kênh bán", False), ("tax", "Tổng thuế", False))),
        ("Kết quả giá bán", (("gross_price", "Giá khách trả (gồm thuế)", False), ("pre_tax_revenue", "Doanh thu trước phí, chưa thuế", False),
            ("net_revenue", "Doanh thu thuần sau phí và thuế", False), ("profit", "Lợi nhuận", False),
            ("actual_margin", "Biên lợi nhuận thực tế / giá khách trả", True), ("actual_markup", "Tỷ lệ cộng thực tế / giá vốn", True))))
    for title, metrics in definitions:
        rows = []
        for key, label, ratio in metrics:
            cells = []
            for s in scenarios:
                value = s.values[key]
                absolute, relative = difference(value, baseline.values[key]) if ratio or same_currency else (None, None)
                if ratio and absolute is not None:
                    absolute *= Decimal(100)
                if relative is not None:
                    with localcontext() as precision:
                        precision.prec = 80
                        relative = relative.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
                direction = None if absolute is None or absolute == 0 else "up" if absolute > 0 else "down"
                tone = None
                if direction and key in HIGHER_IS_BETTER: tone = "good" if direction == "up" else "bad"
                elif direction and key in LOWER_IS_BETTER: tone = "good" if direction == "down" else "bad"
                cells.append({"id": s.record.pk, "value": format_percent(value) if ratio else f"{format_money(value, places[s.record.pk])} {s.currency}",
                    "full": None if ratio else f"{format_number(value)} {s.currency}", "raw": value,
                    "baseline": s.record.pk == baseline_id, "direction": direction, "tone": tone, "best": False,
                    "delta": signed(absolute, " điểm %" if ratio else f" {s.currency}", None if ratio else places[s.record.pk]),
                    "delta_full": signed(absolute, " điểm %" if ratio else f" {s.currency}"), "relative": signed(relative, "%"),
                    "comparable": ratio or same_currency})
            if key in HIGHER_IS_BETTER and (ratio or same_currency):
                values = [cell["raw"] for cell in cells if cell["raw"] is not None]
                if values and len(set(values)) > 1:
                    best = max(values)
                    for cell in cells: cell["best"] = cell["raw"] == best
            rows.append({"key": key, "label": label, "cells": cells, "ranked": key in HIGHER_IS_BETTER})
        groups.append({"title": title, "rows": rows})
    return {"groups": groups, "same_currency": same_currency, "baseline_id": baseline_id}


CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(value):
    """Spreadsheet apps evaluate cells starting with = + - @ (CSV/formula injection;
    also "+1.000 VND" deltas would render as #NAME?). A leading apostrophe keeps them text."""
    text = "" if value is None else str(value)
    return f"'{text}" if text.startswith(CSV_FORMULA_PREFIXES) else text


def csv_rows(selected, comparison):
    """Comparison matrix as plain text rows (Vietnamese headers) from presentation data only."""
    rows = [["Chỉ tiêu", *(f"{c['code']} — {c['name']}" + (" (mốc)" if c["id"] == comparison["baseline_id"] else "") for c in selected)]]
    for label, key in (("Sản phẩm", "product"), ("SKU", "sku"), ("Ngày định giá", "date"), ("Kênh bán", "channel"), ("Tiền tệ", "currency"),
            ("Ngày tính giá thành", "costing_date"), ("Giá vốn nguồn", "source_cost"), ("Phương pháp định giá", "method"),
            ("Biên lợi nhuận mục tiêu", "target_margin"), ("Tỷ lệ cộng mục tiêu / giá vốn", "target_markup"), ("Lợi nhuận mục tiêu / đơn vị", "target_profit")):
        rows.append([label, *(c[key] for c in selected)])
    for group in comparison["groups"]:
        rows.append([group["title"]])
        for row in group["rows"]:
            rows.append([row["label"], *(cell["value"] for cell in row["cells"])])
            rows.append([f"Chênh lệch so với mốc — {row['label']}", *("" if cell["baseline"] else (f"{cell['delta']} ({cell['relative']})" if cell["comparable"] else "Khác tiền tệ") for cell in row["cells"])])
    return [[csv_safe(value) for value in row] for row in rows]
