"""Read-only home page: setup checklist, items needing attention and recent results."""
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET

from apps.pricing.scenario_presentation import display_date

from .access import require_access
from . import overview_selectors as selectors

STATE_LABELS = {"ready": "Đã có", "expired": "Hết hiệu lực", "activate": "Cần kích hoạt", "missing": "Chưa có"}


def _setup_levels(counts):
    levels, done, required = [], 0, 0
    for number, title, why, steps in selectors.SETUP_LEVELS:
        rows = []
        for key, label, step_why, url_name, is_required, minimum in steps:
            usable, total = counts[key], counts.get(f"{key}__total")
            expired = counts.get(f"{key}__expired")
            state = ("ready" if usable >= minimum else "expired" if expired else "activate" if total else "missing")
            required += is_required
            done += is_required and state == "ready"
            rows.append({"key": key, "label": label, "why": step_why, "url": reverse(url_name), "required": is_required,
                "usable": usable, "total": total, "state": state, "state_label": STATE_LABELS[state], "minimum": minimum})
        levels.append({"number": number, "title": title, "why": why, "steps": rows})
    return levels, done, required


def _attention(counts):
    return [{"key": key, "label": label, "count": counts[key], "url": f"{reverse(url_name)}?{query}"}
        for key, label, url_name, query in selectors.ATTENTION_ITEMS if counts[key]]


def _with_pricing_date(scenarios):
    for scenario in scenarios:
        value = scenario.scenario_context_jsonb.get("pricing_date")
        scenario.display_date = display_date(value) if value else "—"
    return scenarios


@require_GET
def overview(request):
    workspace = require_access(request, resource="run")
    organization = workspace.organization
    counts = selectors.overview_counts(organization=organization)
    levels, done, required = _setup_levels(counts)
    attention = _attention(counts)
    context = {
        "page_title": "Tổng quan",
        "page_description": "Tiến độ thiết lập dữ liệu theo thứ tự khởi tạo, việc cần xử lý và kết quả tính gần đây.",
        "resource_label": "tổng quan", "breadcrumbs": (("Tổng quan", None),),
        "setup_levels": levels, "setup_done": done, "setup_required": required,
        "attention_items": attention,
        "expiring_prices": selectors.expiring_prices(organization=organization) if counts["expiring_prices"] else [],
        "recent_runs": selectors.recent_runs(organization=organization),
        "recent_scenarios": _with_pricing_date(selectors.recent_scenarios(organization=organization)),
        "attention_days": selectors.ATTENTION_DAYS,
    }
    return render(request, "master_data/overview.html", context)
